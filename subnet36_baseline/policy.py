from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

import bittensor as bt

from .config import BaselineSettings

STOP_WORDS = {
    "a",
    "an",
    "and",
    "at",
    "button",
    "click",
    "complete",
    "field",
    "for",
    "form",
    "go",
    "in",
    "into",
    "navigate",
    "on",
    "open",
    "page",
    "please",
    "step",
    "submit",
    "task",
    "the",
    "then",
    "to",
    "with",
}

INTENT_KEYWORDS = (
    "submit",
    "save",
    "continue",
    "next",
    "confirm",
    "checkout",
    "search",
    "login",
    "sign in",
    "register",
    "send",
    "book",
    "order",
)


@dataclass(frozen=True)
class Decision:
    actions: list[dict[str, Any]]
    summary: str
    strategy: str
    task_signature: str
    prompt_excerpt: str
    task_url: str
    selectors: list[str]
    outcome_hint: str


def _compact(text: str, *, limit: int = 160) -> str:
    normalized = " ".join((text or "").split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3] + "..."


def _selector_exists(selector: str, html: str) -> bool:
    selector = (selector or "").strip()
    html = html or ""
    if not selector or not html:
        return False
    if selector.startswith("#"):
        token = selector[1:]
        return f'id="{token}"' in html or f"id='{token}'" in html
    name_match = re.match(r"\[name=['\"](.+?)['\"]\]", selector)
    if name_match:
        token = name_match.group(1)
        return f'name="{token}"' in html or f"name='{token}'" in html
    return selector in html


def _tests_complete(tests: list[dict[str, Any]], *, current_url: str, html: str) -> bool:
    completion_signals = 0
    for test in tests:
        test_type = str(test.get("type") or "").lower()
        if test_type == "url_matches":
            completion_signals += 1
            pattern = str(test.get("pattern") or "").strip().lower()
            if pattern and pattern not in current_url.lower():
                return False
        elif test_type == "text_contains":
            completion_signals += 1
            needle = str(test.get("text") or "").strip().lower()
            if needle and needle not in html.lower():
                return False
        elif test_type == "element_exists":
            selector = str(test.get("selector") or "").strip()
            if selector:
                if not _selector_exists(selector, html):
                    return False
    return completion_signals > 0


def _task_signature(task: dict[str, Any]) -> str:
    prompt = str(task.get("prompt") or "")
    url = str(task.get("url") or "")
    tests = task.get("tests") if isinstance(task.get("tests"), list) else []
    normalized_tests = []
    for item in tests[:5]:
        if isinstance(item, dict):
            normalized_tests.append(
                {
                    "type": item.get("type"),
                    "selector": item.get("selector"),
                    "pattern": item.get("pattern"),
                    "text": item.get("text"),
                }
            )
    material = f"{prompt}|{url}|{normalized_tests}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]


def _extract_tests(task: dict[str, Any]) -> list[dict[str, Any]]:
    tests = task.get("tests")
    if not isinstance(tests, list):
        return []
    return [item for item in tests if isinstance(item, dict)]


def _extract_selectors(tests: list[dict[str, Any]]) -> list[str]:
    selectors: list[str] = []
    for test in tests:
        selector = str(test.get("selector") or "").strip()
        if selector and selector not in selectors:
            selectors.append(selector)
    return selectors


def _same_destination(task_url: str, current_url: str) -> bool:
    if not task_url or not current_url:
        return False
    try:
        task_split = urlsplit(task_url)
        current_split = urlsplit(current_url)
    except Exception:
        return task_url == current_url
    return (
        task_split.scheme,
        task_split.netloc,
        task_split.path,
    ) == (
        current_split.scheme,
        current_split.netloc,
        current_split.path,
    )


def _build_selector(tag: str, attrs: dict[str, str]) -> str | None:
    if attrs.get("id"):
        return f"#{attrs['id']}"
    if attrs.get("name"):
        return f"[name='{attrs['name']}']"
    if attrs.get("data-testid"):
        return f"[data-testid='{attrs['data-testid']}']"
    if attrs.get("aria-label"):
        return f"[aria-label='{attrs['aria-label']}']"
    if tag == "a" and attrs.get("href"):
        return f"a[href='{attrs['href']}']"
    if tag and attrs.get("type"):
        return f"{tag}[type='{attrs['type']}']"
    return tag if tag else None


class _ElementParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements: list[dict[str, Any]] = []
        self._stack: list[dict[str, Any]] = []
        self._labels_by_for: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key: value or "" for key, value in attrs}
        if tag in {"input", "select"}:
            self.elements.append(
                {
                    "tag": tag,
                    "attrs": attr_map,
                    "text": "",
                    "selector": _build_selector(tag, attr_map),
                    "label_text": "",
                }
            )
            return
        if tag in {"button", "a", "label", "textarea", "option"}:
            self._stack.append({"tag": tag, "attrs": attr_map, "text_parts": []})

    def handle_data(self, data: str) -> None:
        if self._stack:
            self._stack[-1]["text_parts"].append(data)

    def handle_endtag(self, tag: str) -> None:
        if not self._stack or self._stack[-1]["tag"] != tag:
            return
        current = self._stack.pop()
        text = _compact(" ".join(current["text_parts"]), limit=80)
        element = {
            "tag": current["tag"],
            "attrs": current["attrs"],
            "text": text,
            "selector": _build_selector(current["tag"], current["attrs"]),
            "label_text": "",
        }
        if current["tag"] == "label" and current["attrs"].get("for") and text:
            self._labels_by_for[current["attrs"]["for"]] = text
        self.elements.append(element)

    def normalized_elements(self) -> list[dict[str, Any]]:
        for element in self.elements:
            element_id = str(element.get("attrs", {}).get("id") or "")
            if element_id and element_id in self._labels_by_for:
                element["label_text"] = self._labels_by_for[element_id]
        return self.elements


def _parse_elements(html: str) -> list[dict[str, Any]]:
    parser = _ElementParser()
    parser.feed(html or "")
    return parser.normalized_elements()


def _prompt_keywords(prompt: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z0-9@._-]+", (prompt or "").lower())
    return [token for token in tokens if len(token) > 2 and token not in STOP_WORDS]


def _prompt_intents(prompt: str) -> list[str]:
    lowered = (prompt or "").lower()
    hits = [keyword for keyword in INTENT_KEYWORDS if keyword in lowered]
    return hits or ["submit", "continue"]


def _candidate_haystack(element: dict[str, Any]) -> str:
    attrs = element.get("attrs", {})
    return " ".join(
        [
            str(element.get("tag") or ""),
            str(element.get("text") or ""),
            str(element.get("label_text") or ""),
            str(attrs.get("id") or ""),
            str(attrs.get("name") or ""),
            str(attrs.get("placeholder") or ""),
            str(attrs.get("aria-label") or ""),
            str(attrs.get("type") or ""),
            str(attrs.get("class") or ""),
        ]
    ).lower()


def _extract_quoted_text(prompt: str) -> str | None:
    match = re.search(r"['\"]([^'\"]{2,80})['\"]", prompt or "")
    if match:
        return match.group(1).strip()
    return None


def _extract_search_text(prompt: str, settings: BaselineSettings) -> str:
    quoted = _extract_quoted_text(prompt)
    if quoted:
        return quoted
    for pattern in (r"search for ([^.,;]+)", r"find ([^.,;]+)", r"look for ([^.,;]+)"):
        match = re.search(pattern, (prompt or "").lower())
        if match:
            return _compact(match.group(1), limit=64)
    return settings.default_search_text


def _value_for_element(element: dict[str, Any], *, prompt: str, settings: BaselineSettings) -> str:
    haystack = _candidate_haystack(element)
    email_match = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", prompt or "", flags=re.I)
    if "email" in haystack:
        return email_match.group(0) if email_match else settings.default_email
    if any(token in haystack for token in ("phone", "tel", "mobile")):
        return settings.default_phone
    if any(token in haystack for token in ("address", "street")):
        return settings.default_address
    if "company" in haystack:
        return settings.default_company
    if "password" in haystack:
        return settings.default_password
    if any(token in haystack for token in ("search", "query")):
        return _extract_search_text(prompt, settings)
    if any(token in haystack for token in ("name", "user")):
        return settings.default_name
    quoted = _extract_quoted_text(prompt)
    if quoted:
        return quoted
    return settings.default_name


def _is_fillable(element: dict[str, Any]) -> bool:
    if element.get("tag") not in {"input", "textarea", "select"}:
        return False
    attrs = element.get("attrs", {})
    input_type = str(attrs.get("type") or "").lower()
    if input_type in {"hidden", "checkbox", "radio", "file", "submit"}:
        return False
    if str(attrs.get("value") or "").strip():
        return False
    return bool(element.get("selector"))


def _best_input_action(
    elements: list[dict[str, Any]],
    *,
    selectors: list[str],
    prompt: str,
    settings: BaselineSettings,
) -> tuple[dict[str, Any] | None, str]:
    candidates: list[tuple[int, dict[str, Any], str]] = []
    prompt_words = _prompt_keywords(prompt)
    for element in elements:
        if not _is_fillable(element):
            continue
        haystack = _candidate_haystack(element)
        score = 0
        selector = str(element.get("selector") or "")
        if selector in selectors:
            score += 120
        for keyword in ("email", "name", "search", "password", "phone", "address", "company"):
            if keyword in haystack and keyword in prompt.lower():
                score += 30
            elif keyword in haystack:
                score += 10
        for word in prompt_words:
            if word in haystack:
                score += 6
        candidates.append((score, element, selector))

    if not candidates:
        bt.logging.debug("[baseline_policy] input candidates=[] selected_score=None")
        return None, "no_fillable_input_found"

    candidates.sort(key=lambda item: item[0], reverse=True)
    _score, element, selector = candidates[0]
    bt.logging.debug(
        f"[baseline_policy] input candidates={[(score, candidate_selector) for score, _, candidate_selector in candidates[:5]]} "
        f"selected_score={_score}"
    )
    value = _value_for_element(element, prompt=prompt, settings=settings)
    action_type = "select" if element.get("tag") == "select" else "input"
    return {
        "type": action_type,
        "selector": selector,
        "value": value,
    }, f"fill_{element.get('tag')}_{selector}"


def _best_click_action(
    elements: list[dict[str, Any]],
    *,
    selectors: list[str],
    prompt: str,
) -> tuple[dict[str, Any] | None, str]:
    candidates: list[tuple[int, dict[str, Any]]] = []
    prompt_words = _prompt_keywords(prompt)
    prompt_intents = _prompt_intents(prompt)
    for element in elements:
        if element.get("tag") not in {"button", "a", "input"}:
            continue
        selector = str(element.get("selector") or "")
        if not selector:
            continue
        haystack = _candidate_haystack(element)
        score = 0
        if selector in selectors:
            score += 120
        if "submit" in haystack:
            score += 35
        for intent in prompt_intents:
            if intent in haystack:
                score += 25
        for word in prompt_words:
            if word in haystack:
                score += 6
        if score > 0:
            candidates.append((score, element))

    if not candidates:
        bt.logging.debug("[baseline_policy] click candidates=[] selected_score=None")
        return None, "no_click_target_found"

    candidates.sort(key=lambda item: item[0], reverse=True)
    _score, element = candidates[0]
    bt.logging.debug(
        f"[baseline_policy] click candidates={[(score, str(candidate.get('selector') or '')) for score, candidate in candidates[:5]]} "
        f"selected_score={_score}"
    )
    return {
        "type": "click",
        "selector": str(element.get("selector")),
    }, f"click_{element.get('selector')}"


def decide_next_action(payload: dict[str, Any], *, settings: BaselineSettings) -> Decision:
    task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
    html = str(payload.get("snapshot_html") or "")
    current_url = str(payload.get("url") or "")
    step_index = int(payload.get("step_index") or 0)
    prompt = str(task.get("prompt") or "")
    task_url = str(task.get("url") or "")
    tests = _extract_tests(task)
    selectors = _extract_selectors(tests)
    task_signature = _task_signature(task)
    prompt_excerpt = _compact(prompt, limit=120)
    elements = _parse_elements(html)

    if _tests_complete(tests, current_url=current_url, html=html):
        return Decision(
            actions=[],
            summary=f"{task_signature} already satisfies verifiable tests",
            strategy="stop_success_hint",
            task_signature=task_signature,
            prompt_excerpt=prompt_excerpt,
            task_url=task_url,
            selectors=selectors,
            outcome_hint="success_hint",
        )

    if task_url and (step_index == 0 or not current_url or not _same_destination(task_url, current_url)):
        return Decision(
            actions=[{"type": "navigate", "url": task_url}],
            summary=f"{task_signature} navigate to task url",
            strategy="navigate_to_task_url",
            task_signature=task_signature,
            prompt_excerpt=prompt_excerpt,
            task_url=task_url,
            selectors=selectors,
            outcome_hint="in_progress",
        )

    input_action, input_strategy = _best_input_action(
        elements,
        selectors=selectors,
        prompt=prompt,
        settings=settings,
    )
    if input_action is not None:
        return Decision(
            actions=[input_action],
            summary=f"{task_signature} {input_strategy}",
            strategy=input_strategy,
            task_signature=task_signature,
            prompt_excerpt=prompt_excerpt,
            task_url=task_url,
            selectors=selectors,
            outcome_hint="in_progress",
        )

    click_action, click_strategy = _best_click_action(
        elements,
        selectors=selectors,
        prompt=prompt,
    )
    if click_action is not None:
        return Decision(
            actions=[click_action],
            summary=f"{task_signature} {click_strategy}",
            strategy=click_strategy,
            task_signature=task_signature,
            prompt_excerpt=prompt_excerpt,
            task_url=task_url,
            selectors=selectors,
            outcome_hint="in_progress",
        )

    return Decision(
        actions=[],
        summary=f"{task_signature} no safe action found",
        strategy="stop_no_safe_action",
        task_signature=task_signature,
        prompt_excerpt=prompt_excerpt,
        task_url=task_url,
        selectors=selectors,
        outcome_hint="no_action_found",
    )

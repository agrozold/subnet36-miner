from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .config import load_settings
from .observability import ensure_parent, utc_now_iso


class BaselineStateStore:
    def __init__(self, path: Path | None = None):
        self.path = path or load_settings().state_path
        self._lock = threading.Lock()

    def _default_state(self) -> dict[str, Any]:
        return {
            "updated_at": None,
            "recent_task_patterns": [],
            "recent_failures": [],
            "recent_successful_action_strategies": [],
            "history_cursors": {},
        }

    def load(self) -> dict[str, Any]:
        ensure_parent(self.path)
        if not self.path.exists():
            return self._default_state()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return self._default_state()
        if not isinstance(payload, dict):
            return self._default_state()
        merged = self._default_state()
        merged.update(payload)
        return merged

    def save(self, payload: dict[str, Any]) -> None:
        ensure_parent(self.path)
        payload["updated_at"] = utc_now_iso()
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")

    @staticmethod
    def _append_capped(items: list[dict[str, Any]], row: dict[str, Any], *, limit: int = 25) -> list[dict[str, Any]]:
        rows = [row, *items]
        return rows[:limit]

    def record_history_outcomes(
        self,
        *,
        task_signature: str,
        prompt_excerpt: str,
        history: list[dict[str, Any]],
    ) -> dict[str, int]:
        with self._lock:
            state = self.load()
            cursor_map = state.setdefault("history_cursors", {})
            last_processed = int(cursor_map.get(task_signature, -1))
            failures = 0
            successes = 0

            sorted_history = sorted(
                [item for item in history if isinstance(item, dict)],
                key=lambda item: int(item.get("step", -1)),
            )

            for item in sorted_history:
                step = int(item.get("step", -1))
                if step <= last_processed:
                    continue

                action_type = str(item.get("action") or "unknown")
                text = str(item.get("text") or "")
                exec_ok = bool(item.get("exec_ok", True))
                error = str(item.get("error") or "")
                row = {
                    "at": utc_now_iso(),
                    "task_signature": task_signature,
                    "prompt_excerpt": prompt_excerpt,
                    "step": step,
                    "action_type": action_type,
                    "text": text[:160],
                }
                if exec_ok:
                    successes += 1
                    strategy_row = dict(row)
                    strategy_row["reason"] = "step_execution_ok"
                    state["recent_successful_action_strategies"] = self._append_capped(
                        state.get("recent_successful_action_strategies", []),
                        strategy_row,
                    )
                else:
                    failures += 1
                    failure_row = dict(row)
                    failure_row["error"] = error[:240]
                    state["recent_failures"] = self._append_capped(
                        state.get("recent_failures", []),
                        failure_row,
                    )

                last_processed = max(last_processed, step)

            cursor_map[task_signature] = last_processed
            if len(cursor_map) > 100:
                for stale_key in list(cursor_map.keys())[:-100]:
                    cursor_map.pop(stale_key, None)

            self.save(state)
            return {"successes": successes, "failures": failures}

    def remember_task_pattern(
        self,
        *,
        task_signature: str,
        prompt_excerpt: str,
        task_url: str,
        selectors: list[str],
        last_action: dict[str, Any] | None,
        last_strategy: str,
        outcome_hint: str,
    ) -> None:
        with self._lock:
            state = self.load()
            patterns = list(state.get("recent_task_patterns", []))
            updated = False

            for item in patterns:
                if item.get("task_signature") != task_signature:
                    continue
                item["seen_count"] = int(item.get("seen_count", 0)) + 1
                item["last_seen"] = utc_now_iso()
                item["prompt_excerpt"] = prompt_excerpt
                item["task_url"] = task_url
                item["selectors"] = selectors[:6]
                item["last_strategy"] = last_strategy
                item["outcome_hint"] = outcome_hint
                item["last_action"] = last_action
                updated = True
                break

            if not updated:
                patterns.insert(
                    0,
                    {
                        "task_signature": task_signature,
                        "prompt_excerpt": prompt_excerpt,
                        "task_url": task_url,
                        "selectors": selectors[:6],
                        "seen_count": 1,
                        "last_seen": utc_now_iso(),
                        "last_strategy": last_strategy,
                        "outcome_hint": outcome_hint,
                        "last_action": last_action,
                    },
                )

            state["recent_task_patterns"] = patterns[:25]
            self.save(state)

    def health_summary(self) -> dict[str, Any]:
        with self._lock:
            state = self.load()
            return {
                "updated_at": state.get("updated_at"),
                "task_patterns": len(state.get("recent_task_patterns", [])),
                "recent_failures": len(state.get("recent_failures", [])),
                "recent_successful_action_strategies": len(state.get("recent_successful_action_strategies", [])),
                "latest_task_patterns": state.get("recent_task_patterns", [])[:3],
                "latest_failures": state.get("recent_failures", [])[:3],
                "latest_successful_action_strategies": state.get("recent_successful_action_strategies", [])[:3],
            }

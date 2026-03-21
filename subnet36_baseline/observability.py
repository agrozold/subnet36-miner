from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import BaselineSettings, load_settings

_WRITE_LOCK = threading.Lock()
_LOGGER_LOCK = threading.Lock()
_LOGGER: logging.Logger | None = None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def get_logger() -> logging.Logger:
    global _LOGGER
    if _LOGGER is not None:
        return _LOGGER

    with _LOGGER_LOCK:
        if _LOGGER is not None:
            return _LOGGER

        logger = logging.getLogger("subnet36_baseline")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
            logger.addHandler(handler)
        _LOGGER = logger
        return logger


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    ensure_parent(path)
    with _WRITE_LOCK:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def log_event(event_type: str, *, settings: BaselineSettings | None = None, **payload: Any) -> dict[str, Any]:
    active_settings = settings or load_settings()
    record = {
        "ts": utc_now_iso(),
        "event": event_type,
        **payload,
    }
    append_jsonl(active_settings.log_path, record)

    summary = (
        str(payload.get("summary") or "")
        or str(payload.get("strategy") or "")
        or str(payload.get("error") or "")
        or str(payload.get("task_signature") or "")
    )
    logger = get_logger()
    if summary:
        logger.info("%s | %s", event_type, summary)
    else:
        logger.info("%s", event_type)
    return record


def read_recent_events(path: Path, *, limit: int = 200) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    out: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            out.append(payload)
    return out

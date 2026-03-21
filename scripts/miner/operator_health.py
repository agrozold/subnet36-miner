#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from subnet36_baseline.config import load_settings
from subnet36_baseline.observability import read_recent_events
from subnet36_baseline.state import BaselineStateStore


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'").strip('"'))


def _fetch_health(url: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            body = response.read().decode("utf-8")
        payload = json.loads(body)
        if isinstance(payload, dict):
            if payload.get("agent") != "subnet36-baseline":
                return {
                    "ok": False,
                    "error": "unexpected_service_on_port",
                    "payload": payload,
                }
            return {"ok": True, "payload": payload}
    except urllib.error.URLError as exc:
        return {"ok": False, "error": str(exc)}
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"invalid_json: {exc}"}
    return {"ok": False, "error": "unexpected_health_payload"}


def _required_env_summary() -> dict[str, str]:
    summary = {}
    for key in ("AGENT_NAME", "GITHUB_URL", "AGENT_IMAGE"):
        value = os.getenv(key, "").strip()
        summary[key] = "set" if value else "missing"
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect local Subnet 36 baseline miner health.")
    parser.add_argument("--env-file", default=".env", help="Optional env file to load before inspection.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args()

    _load_env_file((ROOT_DIR / args.env_file).resolve() if not Path(args.env_file).is_absolute() else Path(args.env_file))

    settings = load_settings()
    state_store = BaselineStateStore(settings.state_path)
    health = _fetch_health(settings.health_url)
    state_summary = state_store.health_summary()
    recent_events = read_recent_events(settings.log_path, limit=200)
    recent_errors = [item for item in recent_events if str(item.get("event") or "").endswith("error")][-5:]

    payload = {
        "agent_health": health,
        "required_env": _required_env_summary(),
        "settings": {
            "health_url": settings.health_url,
            "state_path": str(settings.state_path),
            "log_path": str(settings.log_path),
        },
        "state": state_summary,
        "recent_errors": recent_errors,
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"health_url={settings.health_url}")
    print(f"agent_api={'ok' if health.get('ok') else 'down'}")
    if not health.get("ok"):
        print(f"agent_error={health.get('error', '')}")
    print("required_env:")
    for key, status in payload["required_env"].items():
        print(f"  {key}={status}")
    print(
        "state:"
        f" patterns={state_summary.get('task_patterns', 0)}"
        f" failures={state_summary.get('recent_failures', 0)}"
        f" strategies={state_summary.get('recent_successful_action_strategies', 0)}"
    )
    if state_summary.get("latest_task_patterns"):
        print("latest_task_patterns:")
        for item in state_summary["latest_task_patterns"]:
            print(
                f"  {item.get('task_signature')} | seen={item.get('seen_count', 0)}"
                f" | strategy={item.get('last_strategy', '')}"
                f" | outcome={item.get('outcome_hint', '')}"
            )
    if recent_errors:
        print("recent_errors:")
        for item in recent_errors:
            print(f"  {item.get('ts')} | {item.get('event')} | {item.get('error', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

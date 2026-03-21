from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_str(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_path(name: str, default: str) -> Path:
    raw = _env_str(name, default)
    path = Path(raw)
    if path.is_absolute():
        return path
    return (Path.cwd() / path).resolve()


@dataclass(frozen=True)
class BaselineSettings:
    agent_host: str
    agent_port: int
    state_path: Path
    log_path: Path
    default_name: str
    default_email: str
    default_phone: str
    default_address: str
    default_company: str
    default_password: str
    default_search_text: str

    @property
    def health_url(self) -> str:
        return f"http://{self.agent_host}:{self.agent_port}/health"


def load_settings() -> BaselineSettings:
    return BaselineSettings(
        agent_host=_env_str("BASELINE_AGENT_HOST", "127.0.0.1"),
        agent_port=_env_int("BASELINE_AGENT_PORT", 8092),
        state_path=_env_path("BASELINE_STATE_PATH", "data/subnet36_baseline_state.json"),
        log_path=_env_path("BASELINE_LOG_PATH", "data/subnet36_baseline_events.jsonl"),
        default_name=_env_str("BASELINE_DEFAULT_NAME", "Subnet 36 Operator"),
        default_email=_env_str("BASELINE_DEFAULT_EMAIL", "miner@example.com"),
        default_phone=_env_str("BASELINE_DEFAULT_PHONE", "+15555550100"),
        default_address=_env_str("BASELINE_DEFAULT_ADDRESS", "123 Miner Lane"),
        default_company=_env_str("BASELINE_DEFAULT_COMPANY", "Subnet 36 Miner"),
        default_password=_env_str("BASELINE_DEFAULT_PASSWORD", "ChangeMe123!"),
        default_search_text=_env_str("BASELINE_DEFAULT_SEARCH_TEXT", "subnet 36"),
    )

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from main import create_app


def test_health_endpoint_reports_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("BASELINE_STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("BASELINE_LOG_PATH", str(tmp_path / "events.jsonl"))
    monkeypatch.setenv("BASELINE_AGENT_HOST", "127.0.0.1")
    monkeypatch.setenv("BASELINE_AGENT_PORT", "8000")

    client = TestClient(create_app())
    response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["state_path"].endswith("state.json")
    assert payload["log_path"].endswith("events.jsonl")


def test_act_navigates_to_task_url_on_first_step(tmp_path, monkeypatch):
    monkeypatch.setenv("BASELINE_STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("BASELINE_LOG_PATH", str(tmp_path / "events.jsonl"))

    client = TestClient(create_app())
    response = client.post(
        "/act",
        json={
            "task": {
                "id": "task-1",
                "url": "https://example.com/checkout",
                "prompt": "Go to the checkout page and submit the form",
                "tests": [{"type": "url_matches", "pattern": "checkout"}],
            },
            "url": "https://example.com/home",
            "snapshot_html": "<html><body>Home</body></html>",
            "step_index": 0,
            "history": [],
        },
    )

    assert response.status_code == 200
    actions = response.json()
    assert actions == [{"type": "navigate", "url": "https://example.com/checkout"}]


def test_act_records_failures_and_chooses_input(tmp_path, monkeypatch):
    state_path = tmp_path / "state.json"
    monkeypatch.setenv("BASELINE_STATE_PATH", str(state_path))
    monkeypatch.setenv("BASELINE_LOG_PATH", str(tmp_path / "events.jsonl"))
    monkeypatch.setenv("BASELINE_DEFAULT_EMAIL", "operator@example.com")

    client = TestClient(create_app())
    response = client.post(
        "/act",
        json={
            "task": {
                "id": "task-2",
                "url": "https://example.com/form",
                "prompt": "Enter your email and submit the form",
                "tests": [
                    {"type": "element_exists", "selector": "#email"},
                    {"type": "element_exists", "selector": "#submit_button"},
                ],
            },
            "url": "https://example.com/form",
            "snapshot_html": (
                "<html><body>"
                "<label for='email'>Email</label>"
                "<input id='email' name='email' value='' />"
                "<button id='submit_button'>Submit</button>"
                "</body></html>"
            ),
            "step_index": 1,
            "history": [
                {"step": 0, "action": "click", "exec_ok": False, "error": "button not ready"},
            ],
        },
    )

    assert response.status_code == 200
    actions = response.json()
    assert actions == [{"type": "input", "selector": "#email", "value": "operator@example.com"}]

    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert len(state["recent_failures"]) == 1
    assert state["recent_failures"][0]["action_type"] == "click"

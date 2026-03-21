from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request

from subnet36_baseline.config import load_settings
from subnet36_baseline.observability import log_event
from subnet36_baseline.policy import decide_next_action
from subnet36_baseline.state import BaselineStateStore


def create_app() -> FastAPI:
    settings = load_settings()
    state_store = BaselineStateStore(settings.state_path)
    app = FastAPI(title="Subnet 36 Baseline Agent", version="0.1.0")
    app.state.settings = settings
    app.state.state_store = state_store

    @app.get("/health")
    async def health() -> dict[str, Any]:
        summary = state_store.health_summary()
        return {
            "status": "ok",
            "agent": "subnet36-baseline",
            "health_url": settings.health_url,
            "state_path": str(settings.state_path),
            "log_path": str(settings.log_path),
            "state": summary,
        }

    @app.post("/act")
    async def act(request: Request) -> list[dict[str, Any]]:
        try:
            payload = await request.json()
        except Exception as exc:
            log_event("act_error", settings=settings, error=f"invalid_json: {exc}")
            raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

        if not isinstance(payload, dict):
            log_event("act_error", settings=settings, error="payload_not_object")
            raise HTTPException(status_code=400, detail="Payload must be a JSON object")

        task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
        history = payload.get("history") if isinstance(payload.get("history"), list) else []
        prompt = str(task.get("prompt") or "")
        task_url = str(task.get("url") or "")
        incoming_summary = {
            "task_id": str(task.get("id") or ""),
            "task_url": task_url,
            "prompt": " ".join(prompt.split())[:160],
            "step_index": int(payload.get("step_index") or 0),
        }
        log_event("task_received", settings=settings, summary=f"{incoming_summary['step_index']} {incoming_summary['prompt']}", **incoming_summary)

        decision = decide_next_action(payload, settings=settings)
        state_store.record_history_outcomes(
            task_signature=decision.task_signature,
            prompt_excerpt=decision.prompt_excerpt,
            history=[item for item in history if isinstance(item, dict)],
        )
        action_payload = decision.actions[0] if decision.actions else None
        state_store.remember_task_pattern(
            task_signature=decision.task_signature,
            prompt_excerpt=decision.prompt_excerpt,
            task_url=decision.task_url,
            selectors=decision.selectors,
            last_action=action_payload,
            last_strategy=decision.strategy,
            outcome_hint=decision.outcome_hint,
        )
        log_event(
            "action_chosen",
            settings=settings,
            task_signature=decision.task_signature,
            strategy=decision.strategy,
            summary=decision.summary,
            actions=decision.actions,
            outcome_hint=decision.outcome_hint,
        )
        if not decision.actions:
            log_event(
                "task_outcome",
                settings=settings,
                task_signature=decision.task_signature,
                summary=decision.summary,
                outcome_hint=decision.outcome_hint,
            )
        return decision.actions

    return app


app = create_app()

"""Internal read API for shadow results; the gateway proxies it to the terminal's Shadow panel."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from signal_service.drift import DRIFT_WINDOW, drift_report
from signal_service.shadow_book import ShadowState, ShadowStore

_EMPTY_GROUP: dict[str, Any] = {"trades": 0, "net_pnl": "0", "fees": "0", "win_rate": None}
_EMPTY_COUNTS = {
    "decisions": 0,
    "allowed": 0,
    "blocked": 0,
    "open": 0,
    "no_features": 0,
    "error": 0,
    "model_replaced": 0,
}


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _group_json(group: dict[str, Any]) -> dict[str, Any]:
    return {
        "trades": group["trades"],
        "net_pnl": str(group["net_pnl"]),
        "fees": str(group["fees"]),
        "win_rate": _text(group["win_rate"]),
    }


def _model_json(state: ShadowState) -> dict[str, Any]:
    model = state.model
    return {
        "name": model.name if model else None,
        "version": model.version if model else None,
        "loaded": model is not None,
        "reason": state.reason,
    }


def shadow_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/shadow")

    @router.get("/summary")
    def summary(request: Request) -> dict[str, Any]:
        state: ShadowState = request.app.state.shadow
        store: ShadowStore = request.app.state.shadow_store
        body: dict[str, Any] = {
            "model": _model_json(state),
            "enabled": state.enabled,
            "since": None,
            "days_observed": 0,
            "counts": dict(_EMPTY_COUNTS),
            "allowed": dict(_EMPTY_GROUP),
            "blocked": dict(_EMPTY_GROUP),
            "all": dict(_EMPTY_GROUP),
        }
        if state.model is None:
            return body
        found = store.summary(state.model.name, state.model.version)
        body["since"] = _iso(found["since"])
        if found["since"] is not None:
            body["days_observed"] = (datetime.now(UTC) - found["since"]).days
        body["counts"] = found["counts"]
        for name in ("allowed", "blocked", "all"):
            body[name] = _group_json(found[name])
        return body

    @router.get("/drift")
    def drift(request: Request) -> dict[str, Any]:
        state: ShadowState = request.app.state.shadow
        store: ShadowStore = request.app.state.shadow_store
        model = state.model
        rows = store.recent_features(model.name, model.version, DRIFT_WINDOW) if model else []
        report = drift_report(model.drift_reference if model else None, rows)
        return {
            "model": _model_json(state),
            "status": report.status,
            "samples": report.samples,
            "window": DRIFT_WINDOW,
            "features": [{"name": f.name, "psi": f.psi, "status": f.status} for f in report.features],
        }

    @router.get("/decisions")
    def decisions(request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict[str, Any]]:
        store: ShadowStore = request.app.state.shadow_store
        return [
            {
                "model_version": row["model_version"],
                "decision_time": _iso(row["decision_time"]),
                "probability": row["probability"],
                "would_allow": row["would_allow"],
                "status": row["status"],
                "reason": row["reason"],
                "entry_price": _text(row["entry_price"]),
                "exit_price": _text(row["exit_price"]),
                "net_pnl": _text(row["net_pnl"]),
            }
            for row in store.decisions(limit)
        ]

    return router

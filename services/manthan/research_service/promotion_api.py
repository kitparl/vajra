"""Promotion gate endpoints: read the gate report, and promote shadow -> paper only when it passes.

Promotion is an explicit human action. The gate never changes status by itself, and nothing here touches orders
or risk limits.
"""

from dataclasses import asdict
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException

from research_service.experiment_api import model_json
from research_service.model_registry import STATUS_SHADOW, InvalidTransition, ModelRegistry, ModelVersion
from research_service.promotion_gate import GateReport, evaluate
from research_service.signal_client import SignalClient, SignalUnavailable


def promotion_router(registry: ModelRegistry, signal: SignalClient | None) -> APIRouter:
    router = APIRouter(prefix="/api/v1/models")

    def shadow_model(model_id: UUID) -> ModelVersion:
        model = registry.get_model(model_id)
        if model is None:
            raise HTTPException(404, detail="model not found")
        if model.status != STATUS_SHADOW:
            raise HTTPException(409, detail=f"model status {model.status} is not {STATUS_SHADOW}")
        return model

    def report_for(model: ModelVersion) -> GateReport:
        if signal is None:
            raise HTTPException(503, detail="signal-service is not configured (SIGNAL_BASE_URL)")
        try:
            summary = signal.shadow_summary()
        except SignalUnavailable as error:
            raise HTTPException(503, detail=str(error)) from error
        return evaluate(summary, model.name, model.version)

    @router.get("/{model_id}/gate")
    def gate(model_id: UUID) -> dict[str, Any]:
        return asdict(report_for(shadow_model(model_id)))

    @router.post("/{model_id}/promote")
    def promote(model_id: UUID) -> dict[str, Any]:
        model = shadow_model(model_id)
        report = report_for(model)
        if not report.passed:
            raise HTTPException(409, detail=asdict(report))
        try:
            return model_json(registry.promote_to_paper(model_id, report))
        except InvalidTransition as error:
            raise HTTPException(409, detail=str(error)) from error

    return router

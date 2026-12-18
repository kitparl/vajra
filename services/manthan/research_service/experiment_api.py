import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from vajra_common.core_client import CoreClient
from vajra_strategies import SmaCross
from vajra_strategies.features import FEATURE_NAMES

from research_service.backtest_api import Bps, NonNegative
from research_service.backtest_store import plain
from research_service.market_data import RangeRequest, closed_end, load_market
from research_service.model_export import MANIFEST_FILE, export_bundle
from research_service.model_registry import (
    STATUS_CANDIDATE,
    STATUS_PAPER,
    STATUS_SHADOW,
    ArtifactIntegrityError,
    CandidateModel,
    ExperimentRecord,
    InvalidTransition,
    ModelRegistry,
    ModelVersion,
    code_hash,
)
from research_service.regime_filter import ExperimentResult, RegimeFilterParams, run_experiment

# only models not yet past shadow can be (re-)exported; paper, live and retired are refused
EXPORTABLE_STATUSES = (STATUS_CANDIDATE, STATUS_SHADOW)


class RegimeFilterRequest(RangeRequest):
    threshold: float = Field(default=0.5, ge=0, le=1)
    fast: int = 20
    slow: int = 60
    slippage_bps: Bps = Decimal("2")
    fee_rate: NonNegative | None = None


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _params_json(symbol: str, params: RegimeFilterParams, start: datetime, end: datetime) -> dict[str, Any]:
    """Params as run (fee_rate resolved, range clipped to closed candles), Decimals as strings."""
    values = {k: plain(v) if isinstance(v, Decimal) else v for k, v in asdict(params).items()}
    return {"symbol": symbol, "start": _iso(start), "end": _iso(end)} | values


def _candidate(result: ExperimentResult, params: dict[str, Any]) -> CandidateModel | None:
    if result.status != "ok" or result.final_model is None:
        return None
    window = result.metrics["final_model"]
    return CandidateModel(
        model=result.final_model,
        train_start=datetime.fromisoformat(window["train_start"]),
        train_end=datetime.fromisoformat(window["train_end"]),
        features=list(FEATURE_NAMES),
        params={**params, "drift_reference": result.drift_reference},
        threshold=params["threshold"],
    )


def model_json(model: ModelVersion) -> dict[str, Any]:
    return {
        "id": str(model.id),
        "name": model.name,
        "version": model.version,
        "experiment_id": str(model.experiment_id),
        "created_at": _iso(model.created_at),
        "train_start": _iso(model.train_start),
        "train_end": _iso(model.train_end),
        "features": model.features,
        "params": model.params,
        "threshold": model.threshold,
        "artifact_path": model.artifact_path,
        "artifact_sha256": model.artifact_sha256,
        "status": model.status,
    }


def _experiment_json(experiment: ExperimentRecord, model: ModelVersion | None) -> dict[str, Any]:
    return {
        "id": str(experiment.id),
        "created_at": _iso(experiment.created_at),
        "symbol": experiment.symbol,
        "range_start": _iso(experiment.range_start),
        "range_end": _iso(experiment.range_end),
        "params": experiment.params,
        "status": experiment.status,
        "reason": experiment.reason,
        "error": experiment.error,
        "metrics": experiment.metrics,
        "code_hash": experiment.code_hash,
        "model_version": None if model is None else model_json(model),
    }


def experiment_router(core: CoreClient, registry: ModelRegistry, clock: Callable[[], datetime]) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.post("/experiments/regime-filter", status_code=201)
    def create_experiment(request: RegimeFilterRequest) -> dict[str, Any]:
        end, live_edge = closed_end(request.start, request.end, clock)
        try:
            SmaCross(request.fast, request.slow)
        except ValueError as error:
            raise HTTPException(422, detail=f"invalid strategy params: {error}") from error
        info, candles = load_market(core, request.symbol, request.start, end, live_edge)
        params = RegimeFilterParams(
            slippage_bps=request.slippage_bps,
            fee_rate=info.taker_fee if request.fee_rate is None else request.fee_rate,
            contract_value=info.contract_value,
            fast=request.fast,
            slow=request.slow,
            threshold=request.threshold,
        )
        params_json = _params_json(request.symbol, params, request.start, end)
        candidate: CandidateModel | None = None
        error_text: str | None = None
        try:
            result = run_experiment(candles, params, request.start, end)
            candidate = _candidate(result, params_json)
        except Exception as error:  # noqa: BLE001 - every failure must still be logged as an experiment
            result = ExperimentResult("failed", None, {})
            candidate = None
            error_text = f"{type(error).__name__}: {error}"
        experiment, model = registry.record(
            symbol=request.symbol,
            range_start=request.start,
            range_end=end,
            params=params_json,
            status=result.status,
            reason=result.reason,
            error=error_text,
            metrics=result.metrics,
            code=code_hash(),
            candidate=candidate,
        )
        return _experiment_json(experiment, model)

    @router.get("/experiments/{experiment_id}")
    def get_experiment(experiment_id: UUID) -> dict[str, Any]:
        experiment = registry.get_experiment(experiment_id)
        if experiment is None:
            raise HTTPException(404, detail="experiment not found")
        return _experiment_json(experiment, registry.model_for_experiment(experiment_id))

    @router.get("/experiments")
    def list_experiments(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict[str, Any]]:
        return [_experiment_json(e, registry.model_for_experiment(e.id)) for e in registry.list_experiments(limit)]

    @router.get("/models")
    def list_models() -> list[dict[str, Any]]:
        return [model_json(m) for m in registry.list_models()]

    @router.get("/models/{model_id}")
    def get_model(model_id: UUID) -> dict[str, Any]:
        model = registry.get_model(model_id)
        if model is None:
            raise HTTPException(404, detail="model not found")
        return model_json(model)

    @router.post("/models/{model_id}/export")
    def export_model(model_id: UUID) -> dict[str, Any]:
        return export(model_id, paper=False)

    @router.post("/models/{model_id}/export-paper")
    def export_paper(model_id: UUID) -> dict[str, Any]:
        return export(model_id, paper=True)

    def export(model_id: UUID, *, paper: bool) -> dict[str, Any]:
        model = registry.get_model(model_id)
        if model is None:
            raise HTTPException(404, detail="model not found")
        if model.status not in ((STATUS_PAPER,) if paper else EXPORTABLE_STATUSES):
            raise HTTPException(409, detail=f"model status {model.status} cannot be exported")
        try:
            with registry.export_lock(model_id):
                bundle = export_bundle(model, registry.artifacts_dir)
                raw = (bundle / MANIFEST_FILE).read_bytes()
            if not paper:
                model = registry.mark_shadow(model_id)
        except (ArtifactIntegrityError, InvalidTransition) as error:
            raise HTTPException(409, detail=str(error)) from error
        result = {"model_version": model_json(model), "bundle_path": str(bundle), "manifest": json.loads(raw)}
        if paper:
            result["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
        return result

    return router

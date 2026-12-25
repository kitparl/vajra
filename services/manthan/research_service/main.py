"""research-service: features, backtests, training, model registry."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI
from vajra_common.core_client import CoreClient
from vajra_common.db import create_engine_from
from vajra_common.health import health_router
from vajra_common.settings import DatabaseSettings

from research_service.backtest_api import backtest_router, utc_now
from research_service.backtest_store import BacktestStore
from research_service.experiment_api import experiment_router
from research_service.history_api import history_router
from research_service.history_store import HistoryStore
from research_service.model_registry import ModelRegistry
from research_service.promotion_api import promotion_router
from research_service.settings import ResearchSettings
from research_service.signal_client import SignalClient

SCHEMA = "research"


def create_app(
    settings: DatabaseSettings | None = None,
    research_settings: ResearchSettings | None = None,
    core: CoreClient | None = None,
    clock: Callable[[], datetime] | None = None,
    signal: SignalClient | None = None,
) -> FastAPI:
    engine = create_engine_from(settings or DatabaseSettings())
    research_settings = research_settings or ResearchSettings()
    owned_core = core is None
    core = core or CoreClient(research_settings.core_base_url)
    owned_signal = signal is None and bool(research_settings.signal_base_url)
    if owned_signal:
        signal = SignalClient(str(research_settings.signal_base_url))
    clock = clock or utc_now

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if owned_core:
            core.close()
        if owned_signal and signal is not None:
            signal.close()

    app = FastAPI(title="ResearchService", lifespan=lifespan)
    app.include_router(health_router(engine))
    app.include_router(backtest_router(core, BacktestStore(engine), clock))
    app.include_router(history_router(HistoryStore(engine)))
    registry = ModelRegistry(engine, research_settings.artifacts_dir)
    app.include_router(experiment_router(core, registry, clock))
    app.include_router(promotion_router(registry, signal))
    return app

"""signal-service: runs strategies and promoted models, publishes signals."""

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy import Engine
from vajra_common.core_client import CoreClient
from vajra_common.db import create_engine_from
from vajra_common.health import health_router
from vajra_common.settings import DatabaseSettings
from vajra_strategies import SmaCross

from signal_service.alerts import PAPER_MODEL_UNAVAILABLE, SHADOW_MODEL_UNAVAILABLE, WARN, AlertOutbox
from signal_service.heartbeat import Heartbeat
from signal_service.paper_api import paper_router
from signal_service.paper_filter import PaperState
from signal_service.paper_store import PaperStore
from signal_service.publisher import SignalPublisher
from signal_service.settings import (
    ChallengerSettings,
    HeartbeatSettings,
    PaperSettings,
    ShadowSettings,
    StrategySettings,
)
from signal_service.shadow_api import shadow_router
from signal_service.shadow_book import ShadowBook, ShadowState, ShadowStore
from signal_service.shadow_model import BundleRejected, ShadowModel, load_bundle
from signal_service.signal_log import SignalLog
from signal_service.sma_cross_runner import SmaCrossRunner

SCHEMA = "signal"
log = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _settings_from_env[S: (ShadowSettings, ChallengerSettings)](kind: type[S]) -> S | None:
    """None when the env vars are invalid: a typo in .env turns that model off, never signal-service."""
    try:
        return kind()
    except ValidationError as error:
        log.error("invalid %s, that model is off: %s", kind.__name__, error)
        return None


def _load_shadow(settings: ShadowSettings | None, strategy: StrategySettings, engine: Engine) -> ShadowState:
    """The champion: off on any load failure, with one alert; start-up and trading go on."""
    if settings is None:
        return _unavailable("shadow", "invalid shadow settings: SHADOW_MODEL must be 'enabled' or 'disabled'", engine)
    if settings.shadow_model == "disabled":
        return ShadowState(enabled=False, model=None, reason=None)
    return _load_state("shadow", settings.shadow_model_dir, strategy, engine)


def _load_challenger(
    settings: ChallengerSettings | None, champion: ShadowModel | None, strategy: StrategySettings, engine: Engine
) -> ShadowState:
    """A second shadow model. It needs a loaded champion of the same kind and another version to compare with."""
    if settings is None:
        reason = "invalid challenger settings: CHALLENGER_MODEL must be 'enabled' or 'disabled'"
        return _unavailable("challenger", reason, engine)
    if settings.challenger_model == "disabled":
        return ShadowState(enabled=False, model=None, reason=None)
    if champion is None:
        log.error("challenger is off: champion is not loaded")
        return ShadowState(enabled=True, model=None, reason="champion is not loaded")
    state = _load_state("challenger", settings.challenger_model_dir, strategy, engine)
    if state.model is None:
        return state
    if state.model.name != champion.name:
        reason = f"challenger is another kind of model: {state.model.name}, champion is {champion.name}"
        return _unavailable("challenger", reason, engine)
    if state.model.version == champion.version:
        return _unavailable("challenger", f"challenger is the champion's own version v{champion.version}", engine)
    return state


def _load_state(role: str, directory: Path, strategy: StrategySettings, engine: Engine) -> ShadowState:
    try:
        model = load_bundle(directory, strategy.sma_fast, strategy.sma_slow, strategy.sma_symbol)
    except Exception as error:  # anything unexpected must not stop signal-service either
        reason = error.reason if isinstance(error, BundleRejected) else f"unexpected load error: {error}"
        return _unavailable(role, reason, engine)
    log.info("%s model %s v%s loaded", role, model.name, model.version)
    return ShadowState(enabled=True, model=model, reason=None)


def _unavailable(role: str, reason: str, engine: Engine) -> ShadowState:
    log.error("%s model unavailable, it is off: %s", role, reason)
    try:
        AlertOutbox(engine).insert(_utc_now(), SHADOW_MODEL_UNAVAILABLE, WARN, f"{role} model unavailable: {reason}")
    except Exception:
        log.exception("could not store SHADOW_MODEL_UNAVAILABLE alert")
    return ShadowState(enabled=True, model=None, reason=reason)


def _load_paper(strategy: StrategySettings, engine: Engine) -> PaperState:
    """Invalid configuration leaves BUY closed while the runner continues to process SELL."""
    pin = None
    try:
        settings = PaperSettings()
        if settings.paper_model == "disabled":
            return PaperState()
        if not re.fullmatch("[0-9a-f]{64}", settings.paper_model_manifest_sha256):
            raise BundleRejected("invalid or missing PAPER_MODEL_MANIFEST_SHA256")
        pin = settings.paper_model_manifest_sha256
        model = load_bundle(
            settings.paper_model_dir, strategy.sma_fast, strategy.sma_slow, strategy.sma_symbol, paper_pin=pin
        )
        log.info("paper model %s v%s loaded", model.name, model.version)
        return PaperState(enabled=True, model=model, pin=pin)
    except Exception as error:
        reason = error.reason[:200] if isinstance(error, BundleRejected) else f"load failed: {type(error).__name__}"
        log.error("paper entries disabled: %s", reason)
    try:
        AlertOutbox(engine).insert(_utc_now(), PAPER_MODEL_UNAVAILABLE, WARN, f"paper model unavailable: {reason}")
    except Exception:
        log.exception("could not store PAPER_MODEL_UNAVAILABLE alert")
    return PaperState(enabled=True, pin=pin, reason=reason)


def create_app(
    settings: DatabaseSettings | None = None,
    heartbeat_settings: HeartbeatSettings | None = None,
    strategy_settings: StrategySettings | None = None,
    shadow_settings: ShadowSettings | None = None,
    challenger_settings: ChallengerSettings | None = None,
) -> FastAPI:
    heartbeat_settings = heartbeat_settings or HeartbeatSettings()
    strategy_settings = strategy_settings or StrategySettings()
    shadow_settings = shadow_settings or _settings_from_env(ShadowSettings)
    challenger_settings = challenger_settings or _settings_from_env(ChallengerSettings)
    engine = create_engine_from(settings or DatabaseSettings())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if strategy_settings.strategy == "none":
            yield
            return
        publisher = SignalPublisher(heartbeat_settings.kafka_bootstrap)
        core: CoreClient | None = None
        if strategy_settings.strategy == "heartbeat":
            runner = Heartbeat(SignalLog(engine), publisher, heartbeat_settings).run()
        else:
            core = CoreClient(str(strategy_settings.core_base_url))
            strategy = SmaCross(strategy_settings.sma_fast, strategy_settings.sma_slow)
            app.state.shadow = _load_shadow(shadow_settings, strategy_settings, engine)
            champion = app.state.shadow.model
            app.state.challenger = _load_challenger(challenger_settings, champion, strategy_settings, engine)
            models = [m for m in (champion, app.state.challenger.model) if m is not None]
            symbol = strategy_settings.sma_symbol
            if champion is not None:
                ShadowStore(engine).retire_open_of_other_versions(champion.name, [m.version for m in models], symbol)
            books = [ShadowBook(engine, m, strategy, symbol, _utc_now) for m in models]
            if heartbeat_settings.trading_mode == "PAPER":
                app.state.paper = _load_paper(strategy_settings, engine)
            sma_runner = SmaCrossRunner(
                SignalLog(engine),
                publisher,
                core,
                strategy,
                strategy_settings,
                heartbeat_settings.trading_mode,
                book=books[0] if books else None,
                challenger=books[1] if len(books) > 1 else None,
                paper=app.state.paper,
            )
            runner = sma_runner.run()
        task = asyncio.create_task(runner)
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await publisher.stop()
            if core is not None:
                core.close()

    app = FastAPI(title="SignalService", lifespan=lifespan)
    app.state.shadow = ShadowState(enabled=False, model=None, reason=None)  # replaced at start-up for sma_cross
    app.state.challenger = ShadowState(enabled=False, model=None, reason=None)
    app.state.shadow_store = ShadowStore(engine)
    app.include_router(health_router(engine))
    app.include_router(shadow_router())
    app.state.paper = PaperState()
    app.state.paper_store = PaperStore(engine)
    app.include_router(paper_router())
    return app

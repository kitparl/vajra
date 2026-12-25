"""Champion vs challenger: loading the second shadow model and stepping both books."""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from signal_service.alerts import SHADOW_ERROR, SHADOW_MODEL_UNAVAILABLE
from signal_service.main import create_app
from signal_service.settings import ChallengerSettings, HeartbeatSettings, ShadowSettings, StrategySettings
from signal_service.shadow_book import ShadowBook
from signal_service.shadow_model import BundleRejected
from signal_service.signal_log import SignalLog, SignalRow
from signal_service.sma_cross_runner import SmaCrossRunner
from sqlalchemy import Engine, text
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle, SmaCross

SERVICE_ROOT = Path(__file__).resolve().parents[1]
CHAMPION_DIR, CHALLENGER_DIR = Path("/champion"), Path("/challenger")
NOW = datetime(2026, 1, 1, 12, 5, 30, tzinfo=UTC)
LONG_CROSS_UP = [100] * 250 + [99, 104]


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        for table in ("paper_decision", "signal_log", "shadow_decision", "alert_outbox"):
            conn.execute(text(f"delete from signal.{table}"))
    yield eng
    eng.dispose()


def _alerts(engine: Engine) -> list[tuple[str, str]]:
    with engine.connect() as conn:
        return [(r[0], r[1]) for r in conn.execute(text("select code, message from signal.alert_outbox order by id"))]


# --- start-up ------------------------------------------------------------------------------------


class _RecordingRunner:
    last: _RecordingRunner

    def __init__(self, *_: object, book: object = None, challenger: object = None, **__: object) -> None:
        self.book, self.challenger = book, challenger
        _RecordingRunner.last = self

    async def run(self) -> None:
        return None


def _start(
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    bundles: dict[Path, Any],
    challenger: ChallengerSettings | None = None,
    champion: str = "enabled",
) -> Any:
    def _load(directory: Path, *_: object) -> Any:
        if directory not in bundles:
            raise BundleRejected("manifest missing or unreadable")
        return bundles[directory]

    monkeypatch.setattr("signal_service.main.load_bundle", _load)
    monkeypatch.setattr("signal_service.main.SmaCrossRunner", _RecordingRunner)
    shadow = ShadowSettings(shadow_model=champion, shadow_model_dir=CHAMPION_DIR)  # type: ignore[arg-type]
    strategy = StrategySettings(core_base_url="http://core:8081")
    app = create_app(settings, HeartbeatSettings(kafka_bootstrap="localhost:1"), strategy, shadow, challenger)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    return app


def _on() -> ChallengerSettings:
    return ChallengerSettings(challenger_model="enabled", challenger_model_dir=CHALLENGER_DIR)


def test_challenger_off_by_default(
    engine: Engine, settings: DatabaseSettings, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _start(settings, monkeypatch, {CHAMPION_DIR: fake_model(), CHALLENGER_DIR: fake_model(version=2)})

    assert app.state.challenger.enabled is False
    assert isinstance(_RecordingRunner.last.book, ShadowBook)
    assert _RecordingRunner.last.challenger is None
    assert _alerts(engine) == []


def test_both_models_loaded(
    engine: Engine, settings: DatabaseSettings, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _start(settings, monkeypatch, {CHAMPION_DIR: fake_model(), CHALLENGER_DIR: fake_model(version=2)}, _on())

    assert (app.state.shadow.model.version, app.state.challenger.model.version) == (1, 2)
    assert isinstance(_RecordingRunner.last.challenger, ShadowBook)
    assert _RecordingRunner.last.challenger is not _RecordingRunner.last.book
    assert _alerts(engine) == []


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [({}, "challenger is the champion's own version"), ({"name": "other", "version": 2}, "challenger is another kind")],
)
def test_model_that_cannot_be_compared_is_refused(
    engine: Engine,
    settings: DatabaseSettings,
    fake_model: Any,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, Any],
    reason: str,
) -> None:
    app = _start(settings, monkeypatch, {CHAMPION_DIR: fake_model(), CHALLENGER_DIR: fake_model(**overrides)}, _on())

    assert app.state.challenger.model is None
    assert app.state.challenger.reason.startswith(reason)
    assert _RecordingRunner.last.challenger is None
    ((code, message),) = _alerts(engine)
    assert code == SHADOW_MODEL_UNAVAILABLE
    assert "challenger" in message


def test_broken_challenger_leaves_champion_running(
    engine: Engine, settings: DatabaseSettings, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _start(settings, monkeypatch, {CHAMPION_DIR: fake_model()}, _on())

    assert isinstance(_RecordingRunner.last.book, ShadowBook)
    assert (app.state.challenger.enabled, app.state.challenger.model) == (True, None)
    ((code, message),) = _alerts(engine)
    assert code == SHADOW_MODEL_UNAVAILABLE
    assert message == "challenger model unavailable: manifest missing or unreadable"


def test_invalid_challenger_setting_only_turns_challenger_off(
    engine: Engine, settings: DatabaseSettings, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHALLENGER_MODEL", "true")

    app = _start(settings, monkeypatch, {CHAMPION_DIR: fake_model()})

    assert isinstance(_RecordingRunner.last.book, ShadowBook)
    assert "CHALLENGER_MODEL" in app.state.challenger.reason
    assert [code for code, _ in _alerts(engine)] == [SHADOW_MODEL_UNAVAILABLE]


@pytest.mark.parametrize(("champion", "alerts"), [("enabled", 1), ("disabled", 0)])
def test_challenger_not_loaded_without_champion(
    engine: Engine,
    settings: DatabaseSettings,
    fake_model: Any,
    monkeypatch: pytest.MonkeyPatch,
    champion: str,
    alerts: int,
) -> None:
    app = _start(settings, monkeypatch, {CHALLENGER_DIR: fake_model(version=2)}, _on(), champion)

    assert (app.state.challenger.model, app.state.challenger.reason) == (None, "champion is not loaded")
    assert _RecordingRunner.last.challenger is None
    assert len(_alerts(engine)) == alerts  # only the champion's own alert


def test_restart_keeps_open_rows_of_both_versions(
    engine: Engine, settings: DatabaseSettings, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert = text(
        "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, created_at, status) "
        "values (:id, 'tiny', :v, 'BTCUSD', :t, :t, 'open')"
    )
    with engine.begin() as conn:
        for version in (1, 2, 3):
            conn.execute(insert, {"id": uuid.uuid4(), "v": version, "t": NOW})

    _start(settings, monkeypatch, {CHAMPION_DIR: fake_model(), CHALLENGER_DIR: fake_model(version=2)}, _on())

    with engine.connect() as conn:
        rows = conn.execute(text("select model_version, status from signal.shadow_decision order by 1")).all()
    assert [tuple(r) for r in rows] == [(1, "open"), (2, "open"), (3, "model_replaced")]


# --- runner --------------------------------------------------------------------------------------


def _live(minute: int, closes: list[int]) -> list[Candle]:
    """Final candles ending at 12:<minute>, plus the snapshot one minute later."""
    first = datetime(2026, 1, 1, 12, 0, tzinfo=UTC) + timedelta(minutes=minute - len(closes) + 1)
    return [
        Candle(first + timedelta(minutes=i), Decimal(c), Decimal(c), Decimal(c), Decimal(c), Decimal(1))
        for i, c in enumerate([*closes, 0])
    ]


class _Core:
    def __init__(self, candles: list[Candle]) -> None:
        self.rows = candles

    def candles(self, *_: object) -> list[Candle]:
        return self.rows

    def position_size(self, *_: object) -> int:
        return 0


class _Publisher:
    def __init__(self) -> None:
        self.published: list[uuid.UUID] = []

    async def publish(self, row: SignalRow) -> None:
        self.published.append(row.signal_id)

    async def publish_alert(self, alert: object) -> None:
        pass


class _Setup:
    def __init__(self, engine: Engine, champion: Any, challenger: Any | None) -> None:
        self.now = NOW
        self.core = _Core([])
        self.publisher = _Publisher()
        strategy = SmaCross(fast=2, slow=3)
        books = [m and ShadowBook(engine, m, strategy, "BTCUSD", lambda: self.now) for m in (champion, challenger)]
        self.runner = SmaCrossRunner(
            SignalLog(engine),
            self.publisher,
            self.core,  # type: ignore[arg-type]
            strategy,
            StrategySettings(core_base_url="http://core:8081", sma_fast=2, sma_slow=3),
            "PAPER",
            clock=lambda: self.now,
            book=books[0],
            challenger=books[1],
        )

    def tick(self, minutes_later: int, closes: list[int]) -> None:
        self.now = NOW + timedelta(minutes=minutes_later)
        self.core.rows = _live(4 + minutes_later, closes)
        asyncio.run(self.runner.tick())


def _decisions(engine: Engine) -> list[tuple[int, datetime, uuid.UUID | None, bool | None, str]]:
    sql = text(
        "select model_version, decision_time, signal_id, would_allow, status from signal.shadow_decision "
        "order by decision_time, model_version"
    )
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sql)]  # type: ignore[misc]


def _signals(engine: Engine) -> list[tuple[str, datetime]]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text("select side, candle_time from signal.signal_log order by 2"))]  # type: ignore[misc]


def test_both_books_record_the_same_buy(engine: Engine, fake_model: Any) -> None:
    setup = _Setup(engine, fake_model(p=0.7), fake_model(p=0.2, version=2))

    setup.tick(0, LONG_CROSS_UP)

    decided = datetime(2026, 1, 1, 12, 4, tzinfo=UTC)
    (signal_id,) = setup.publisher.published
    assert _decisions(engine) == [(1, decided, signal_id, True, "open"), (2, decided, signal_id, False, "open")]


def test_signals_identical_with_and_without_challenger(engine: Engine, fake_model: Any) -> None:
    results = []
    for challenger in (None, fake_model(p=0.2, version=2)):
        with engine.begin() as conn:
            conn.execute(text("delete from signal.signal_log"))
            conn.execute(text("delete from signal.shadow_decision"))
        setup = _Setup(engine, fake_model(), challenger)
        closes = list(LONG_CROSS_UP)
        for minute, close in enumerate([104, 105, 95, 94, 94, 99, 104, 105]):
            setup.tick(minute, closes)
            closes.append(close)
        champion = [row[1:2] + row[3:] for row in _decisions(engine) if row[0] == 1]
        results.append((_signals(engine), champion))

    assert len(results[0][0]) == 2
    assert results[0] == results[1]


def test_failing_challenger_never_stops_champion(engine: Engine, fake_model: Any) -> None:
    setup = _Setup(engine, fake_model(), fake_model(version=2, fail=True))

    setup.tick(0, LONG_CROSS_UP)

    assert len(setup.publisher.published) == 1
    assert [(d[0], d[4]) for d in _decisions(engine)] == [(1, "open"), (2, "error")]
    ((code, message),) = _alerts(engine)
    assert code == SHADOW_ERROR
    assert message.startswith("challenger step failed")


def test_alert_throttle_is_per_book(engine: Engine, fake_model: Any) -> None:
    setup = _Setup(engine, fake_model(fail=True), fake_model(version=2, fail=True))

    for minutes_later in (0, 5):
        setup.tick(minutes_later, LONG_CROSS_UP)

    assert [m.split(" step")[0] for _, m in _alerts(engine)] == ["shadow", "challenger"]


def test_challenger_starts_with_the_newest_candle_only(engine: Engine, fake_model: Any) -> None:
    old_trade = [*LONG_CROSS_UP, 105, 95, 94, 94]
    _Setup(engine, fake_model(), None).tick(-6, LONG_CROSS_UP)
    setup = _Setup(engine, fake_model(), fake_model(version=2))

    setup.tick(0, old_trade)
    assert {d[0] for d in _decisions(engine)} == {1}  # the old BUY never counts for the challenger

    setup.tick(2, [*old_trade, 99, 104])
    assert [d[0] for d in _decisions(engine)][-2:] == [1, 2]

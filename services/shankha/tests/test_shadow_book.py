import json
import random
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from research_service.backtester import run_backtest
from signal_service.alerts import SHADOW_MODEL_UNAVAILABLE
from signal_service.main import create_app
from signal_service.settings import HeartbeatSettings, ShadowSettings, StrategySettings
from signal_service.shadow_book import ShadowBook, ShadowStore
from sqlalchemy import Engine, text
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle, SmaCross
from vajra_strategies.features import history_needed
from vajra_strategies.fills import entry_price, exit_price, trade_pnl

SERVICE_ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 1, 1, 8, 0, tzinfo=UTC)
FAST, SLOW = 2, 3
# 250 flat candles give the features their history; then BUY at 104 (index 251), SELL at 95 (index 253)
TRADE = [100] * 250 + [99, 104, 105, 95, 94]
DECISION, ENTRY, SELL, EXIT = 251, 252, 253, 254


def _candles(closes: Sequence[float], start: datetime = T0) -> list[Candle]:
    """Opens differ from closes so entry/exit fills visibly use the next candle's open."""
    rows = []
    for i, c in enumerate(closes):
        close = Decimal(str(c))
        open_ = close + Decimal("0.25")
        rows.append(Candle(start + timedelta(minutes=i), open_, open_ + 1, close - 1, close, Decimal(1)))
    return rows


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        conn.execute(text("delete from signal.shadow_decision"))
        conn.execute(text("delete from signal.alert_outbox"))
    yield eng
    eng.dispose()


def _book(engine: Engine, model: Any) -> ShadowBook:
    return ShadowBook(engine, model, SmaCross(FAST, SLOW), "BTCUSD", lambda: T0)


def _no_signal(_: datetime) -> uuid.UUID | None:
    return None


def _rows(engine: Engine) -> list[dict[str, Any]]:
    sql = text("select * from signal.shadow_decision order by decision_time")
    with engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(sql)]


def _step_through(book: ShadowBook, candles: list[Candle], first: int, last: int) -> None:
    """One step per newly closed candle, as the runner sees them."""
    for newest in range(first, last + 1):
        book.step(candles[: newest + 1], _no_signal)


def _walk() -> list[Candle]:
    rng = random.Random(3)
    walk = [100.0]
    for _ in range(400):
        walk.append(max(50.0, walk[-1] + rng.choice([-2, -1, 0, 1, 2]) + rng.random()))
    return _candles([100] * 250 + [round(w, 2) for w in walk])


@pytest.mark.parametrize("candles_per_step", [1, 60, 400])  # more than 1: the laptop slept, candles came back in bulk
def test_virtual_trade_matches_run_backtest(engine: Engine, fake_model: Any, candles_per_step: int) -> None:
    candles = _walk()
    model = fake_model()
    strategy = SmaCross(FAST, SLOW)
    book = _book(engine, model)

    for newest in [*range(240, len(candles) - 1, candles_per_step), len(candles) - 1]:
        book.step(candles[: newest + 1], _no_signal)

    expected = [
        t
        for t in run_backtest(candles, strategy, model.contract_value, model.fee_rate, model.slippage_bps).trades
        if not t.closed_at_end
    ]
    closed = [r for r in _rows(engine) if r["status"] == "closed"]
    assert len(expected) > 5
    assert [
        (
            r["decision_time"],
            r["entry_time"],
            r["entry_price"],
            r["exit_time"],
            r["exit_price"],
            r["fees"],
            r["net_pnl"],
        )
        for r in closed
    ] == [(t.decision_time, t.entry_time, t.entry_price, t.exit_time, t.exit_price, t.fees, t.pnl) for t in expected]
    assert [r["gross_pnl"] for r in closed] == [t.pnl + t.fees for t in expected]
    assert all(r["status"] in ("closed", "open") for r in _rows(engine))


def test_open_decision_records_verdict_and_closes_with_fills(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)
    model = fake_model(p=0.4)

    _step_through(_book(engine, model), candles, 240, EXIT)

    (row,) = _rows(engine)
    entry = entry_price(candles[ENTRY].open, model.slippage_bps)
    exit_ = exit_price(candles[EXIT].open, model.slippage_bps)
    pnl = trade_pnl(entry, exit_, model.fee_rate, model.contract_value)
    assert row["decision_time"] == candles[DECISION].open_time
    assert (row["probability"], row["would_allow"], row["status"]) == (0.4, False, "closed")
    assert set(row["features"]) == set(model.features)
    assert (row["model_name"], row["model_version"], row["symbol"]) == ("tiny", 1, "BTCUSD")
    assert (row["entry_time"], row["entry_price"]) == (candles[ENTRY].open_time, entry)
    assert row["exit_decision_time"] == candles[SELL].open_time
    assert (row["exit_time"], row["exit_price"]) == (candles[EXIT].open_time, exit_)
    assert (row["gross_pnl"], row["fees"], row["net_pnl"]) == (pnl.gross, pnl.fees, pnl.net)


def test_row_waits_open_until_fill_candles_close(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)
    book = _book(engine, fake_model())

    book.step(candles[: DECISION + 1], _no_signal)
    assert [(r["status"], r["entry_time"]) for r in _rows(engine)] == [("open", None)]

    book.step(candles[: SELL + 1], _no_signal)
    (row,) = _rows(engine)
    assert (row["status"], row["exit_decision_time"], row["exit_price"]) == ("open", candles[SELL].open_time, None)


def test_no_features_recorded(engine: Engine, fake_model: Any) -> None:
    candles = _candles([100] * 5 + [99, 104])  # BUY on the last candle, far less than history_needed

    _book(engine, fake_model()).step(candles, _no_signal)

    (row,) = _rows(engine)
    assert (row["status"], row["probability"], row["would_allow"], row["features"]) == ("no_features", None, None, None)
    assert row["decision_time"] == candles[-1].open_time


def test_restart_resumes_open_decision(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)
    _step_through(_book(engine, fake_model()), candles, 240, ENTRY)  # entry filled, then the service stops

    restarted = _book(engine, fake_model())
    restarted.step(candles[: EXIT + 1], _no_signal)  # SELL cross happened while down
    restarted.step(candles[: EXIT + 1], _no_signal)
    _book(engine, fake_model()).step(candles[: EXIT + 1], _no_signal)

    (row,) = _rows(engine)
    assert (row["status"], row["exit_decision_time"]) == ("closed", candles[SELL].open_time)
    assert row["exit_price"] == exit_price(candles[EXIT].open, Decimal("2"))


def test_restart_while_flat_records_entries_missed_since_the_last_exit(engine: Engine, fake_model: Any) -> None:
    candles = _candles([*TRADE, 94, 94, 99, 104, 105, 95, 94])
    _step_through(_book(engine, fake_model()), candles, 240, EXIT)  # first trade closed, then the service stops

    _book(engine, fake_model()).step(candles, _no_signal)

    second_buy = next(
        c.open_time
        for i, c in enumerate(candles)
        if i > EXIT and SmaCross(FAST, SLOW).decide(candles[: i + 1], 0) == "BUY"
    )
    assert [(r["decision_time"], r["status"]) for r in _rows(engine)] == [
        (candles[DECISION].open_time, "closed"),
        (second_buy, "closed"),
    ]


def test_first_start_ignores_entries_before_the_model_was_deployed(engine: Engine, fake_model: Any) -> None:
    book = _book(engine, fake_model())

    book.step(_candles(TRADE), _no_signal)
    book.step(_candles([*TRADE, 94]), _no_signal)

    assert _rows(engine) == []


def test_missed_entry_without_feature_history_in_the_window_is_not_recorded(engine: Engine, fake_model: Any) -> None:
    """The fetch window is capped, so its oldest candles have no history: that is not a real `no_features` case."""
    candles = _candles([*TRADE, 94])
    book = _book(engine, fake_model())
    book.step(candles[:DECISION], _no_signal)

    book.step(candles[DECISION - SLOW :], _no_signal)

    assert _rows(engine) == []


def test_history_start_covers_candles_not_yet_checked_while_flat(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)
    book = _book(engine, fake_model())

    book.step(candles[:DECISION], _no_signal)

    next_unchecked = candles[DECISION].open_time
    assert book.history_start() == next_unchecked - timedelta(minutes=history_needed(SLOW) - 1)


def test_history_start_covers_open_decision(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)
    book = _book(engine, fake_model())
    assert book.history_start() is None

    _step_through(book, candles, 240, ENTRY)

    # the running book has checked the entry candle; a restarted one must re-check from the entry candle
    assert book.history_start() == candles[ENTRY + 1].open_time - timedelta(minutes=SLOW)
    assert _book(engine, fake_model()).history_start() == candles[ENTRY].open_time - timedelta(minutes=SLOW)


def test_history_gap_marks_error(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)
    _step_through(_book(engine, fake_model()), candles, 240, ENTRY)

    _book(engine, fake_model()).step(candles[SELL : EXIT + 1], _no_signal)  # window starts after entry_time

    (row,) = _rows(engine)
    assert (row["status"], row["reason"], row["exit_price"]) == ("error", "history_gap", None)


def test_model_error_marks_row_error_and_raises(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)

    with pytest.raises(RuntimeError, match="model broke"):
        _book(engine, fake_model(fail=True)).step(candles[: DECISION + 1], _no_signal)

    (row,) = _rows(engine)
    assert row["status"] == "error"
    assert "model broke" in row["reason"]


def test_summary_and_decisions(engine: Engine, fake_model: Any) -> None:
    candles = _candles(TRADE)
    _step_through(_book(engine, fake_model(p=0.9)), candles, 240, EXIT)
    _book(engine, fake_model(version=2)).step(_candles([100] * 5 + [99, 104]), _no_signal)
    store = ShadowStore(engine)

    summary = store.summary("tiny", 1)
    (row,) = _rows(engine)[1:]  # TRADE starts at T0 too, so version 1's row sorts second

    assert summary["since"] == candles[DECISION].open_time
    assert summary["counts"] == {
        "decisions": 1,
        "allowed": 1,
        "blocked": 0,
        "open": 0,
        "no_features": 0,
        "error": 0,
        "model_replaced": 0,
    }
    assert summary["allowed"] == {"trades": 1, "net_pnl": row["net_pnl"], "fees": row["fees"], "win_rate": Decimal(0)}
    assert summary["blocked"] == {"trades": 0, "net_pnl": Decimal(0), "fees": Decimal(0), "win_rate": None}
    assert summary["all"] == summary["allowed"]
    assert store.summary("tiny", 2)["counts"]["no_features"] == 1
    assert store.summary("tiny", 9)["since"] is None

    decisions = store.decisions(10)
    assert [d["model_version"] for d in decisions] == [1, 2]  # newest decision_time first
    assert decisions[0]["net_pnl"] == row["net_pnl"]
    assert set(decisions[0]) == {
        "model_version",
        "decision_time",
        "probability",
        "would_allow",
        "status",
        "reason",
        "entry_price",
        "exit_price",
        "net_pnl",
    }
    assert len(store.decisions(1)) == 1


class _RecordingRunner:
    instances: list[_RecordingRunner] = []

    def __init__(self, *args: object, book: object = None, **kwargs: object) -> None:
        self.book = book
        _RecordingRunner.instances.append(self)

    async def run(self) -> None:
        return None


def _alert_codes(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return [r[0] for r in conn.execute(text("select code from signal.alert_outbox order by id"))]


def _start(
    settings: DatabaseSettings, shadow: ShadowSettings | None, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, int]:
    _RecordingRunner.instances = []
    monkeypatch.setattr("signal_service.main.SmaCrossRunner", _RecordingRunner)
    strategy = StrategySettings(core_base_url="http://core:8081")
    app = create_app(settings, HeartbeatSettings(kafka_bootstrap="localhost:1"), strategy, shadow)
    with TestClient(app) as client:
        status = client.get("/health").status_code
    return app, status


def test_runner_publishes_when_shadow_unavailable(
    engine: Engine, settings: DatabaseSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, status = _start(settings, ShadowSettings(shadow_model="enabled", shadow_model_dir=tmp_path), monkeypatch)

    assert status == 200
    assert [r.book for r in _RecordingRunner.instances] == [None]
    assert _alert_codes(engine) == [SHADOW_MODEL_UNAVAILABLE]
    assert (app.state.shadow.enabled, app.state.shadow.model) == (True, None)
    assert "manifest" in app.state.shadow.reason


def test_invalid_shadow_setting_turns_shadow_off_not_the_service(
    engine: Engine, settings: DatabaseSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHADOW_MODEL", "true")  # a typo in .env must never stop signal-service

    app, status = _start(settings, None, monkeypatch)

    assert status == 200
    assert [r.book for r in _RecordingRunner.instances] == [None]
    assert _alert_codes(engine) == [SHADOW_MODEL_UNAVAILABLE]
    assert (app.state.shadow.enabled, app.state.shadow.model) == (True, None)
    assert "SHADOW_MODEL" in app.state.shadow.reason


def test_shadow_disabled_has_no_book_and_no_alert(
    engine: Engine, settings: DatabaseSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, status = _start(settings, ShadowSettings(shadow_model="disabled"), monkeypatch)

    assert status == 200
    assert [r.book for r in _RecordingRunner.instances] == [None]
    assert _alert_codes(engine) == []
    assert (app.state.shadow.enabled, app.state.shadow.model, app.state.shadow.reason) == (False, None, None)


def test_loaded_model_gets_a_book(
    engine: Engine, settings: DatabaseSettings, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = fake_model()
    monkeypatch.setattr("signal_service.main.load_bundle", lambda *_: model)

    app, status = _start(settings, ShadowSettings(shadow_model="enabled"), monkeypatch)

    assert status == 200
    (runner,) = _RecordingRunner.instances
    assert isinstance(runner.book, ShadowBook)
    assert (app.state.shadow.enabled, app.state.shadow.model, app.state.shadow.reason) == (True, model, None)
    assert isinstance(app.state.shadow_store, ShadowStore)
    assert _alert_codes(engine) == []


def _seed_row(engine: Engine, minute: int, version: int, status: str) -> None:
    sql = text(
        "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, created_at, status) "
        "values (:id, 'tiny', :v, 'BTCUSD', :t, :t, :status)"
    )
    with engine.begin() as conn:
        conn.execute(sql, {"id": uuid.uuid4(), "v": version, "t": T0 + timedelta(minutes=minute), "status": status})


def _statuses(engine: Engine) -> dict[int, str]:
    sql = text("select model_version, status from signal.shadow_decision")
    with engine.connect() as conn:
        return {v: s for v, s in conn.execute(sql)}


def test_retire_open_of_other_versions_marks_old_open_rows(engine: Engine) -> None:
    _seed_row(engine, 0, 1, "open")
    _seed_row(engine, 1, 2, "open")

    changed = ShadowStore(engine).retire_open_of_other_versions("tiny", [2], "BTCUSD")

    assert changed == 1
    assert _statuses(engine) == {1: "model_replaced", 2: "open"}


def test_retire_ignores_closed_rows(engine: Engine) -> None:
    _seed_row(engine, 0, 1, "closed")

    changed = ShadowStore(engine).retire_open_of_other_versions("tiny", [2], "BTCUSD")

    assert changed == 0
    assert _statuses(engine) == {1: "closed"}


def _seed_features(engine: Engine, minute: int, version: int, features: dict[str, float] | None) -> None:
    sql = text(
        "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, created_at, "
        "status, features) values (:id, 'tiny', :v, 'BTCUSD', :t, :t, 'closed', cast(:f as jsonb))"
    )
    params = {"id": uuid.uuid4(), "v": version, "t": T0 + timedelta(minutes=minute), "f": json.dumps(features)}
    with engine.begin() as conn:
        conn.execute(sql, params | {"f": None if features is None else params["f"]})


def test_recent_features_newest_first_skips_null_features_and_other_versions(engine: Engine) -> None:
    _seed_features(engine, 0, 1, {"a": 0.0})
    _seed_features(engine, 1, 1, None)
    _seed_features(engine, 2, 2, {"a": 2.0})
    _seed_features(engine, 3, 1, {"a": 3.0})
    _seed_features(engine, 4, 1, {"a": 4.0})

    assert ShadowStore(engine).recent_features("tiny", 1, 2) == [{"a": 4.0}, {"a": 3.0}]
    assert ShadowStore(engine).recent_features("tiny", 1, 10) == [{"a": 4.0}, {"a": 3.0}, {"a": 0.0}]

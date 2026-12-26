"""Shadow book: a fully virtual, long-only SMA book that records what the shadow model would have done.

It reads closed candles and writes only signal.shadow_decision. It never touches signals, positions or orders.
Fills follow `run_backtest`: entry and exit at the next candle's open with adverse slippage, fees on both legs.
"""

import json
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Engine, text
from vajra_strategies import Candle, SmaCross
from vajra_strategies.features import entry_features, history_needed
from vajra_strategies.fills import entry_price, exit_price, trade_pnl

from signal_service.drift import DRIFT_WINDOW, DriftReport, drift_report
from signal_service.model_comparison import Pair
from signal_service.shadow_model import ShadowModel

OPEN = "open"
CLOSED = "closed"
NO_FEATURES = "no_features"
ERROR = "error"
HISTORY_GAP = "history_gap"
MODEL_REPLACED = "model_replaced"
_MINUTE = timedelta(minutes=1)
_MAX_REASON = 200


@dataclass(frozen=True)
class ShadowState:
    """What start-up loaded for the champion or the challenger.

    enabled is its .env switch; model is None when it is not running.
    """

    enabled: bool
    model: ShadowModel | None
    reason: str | None


@dataclass(frozen=True)
class ShadowDecision:
    id: UUID
    model_name: str
    model_version: int
    symbol: str
    signal_id: UUID | None
    decision_time: datetime
    created_at: datetime
    probability: float | None
    would_allow: bool | None
    features: dict[str, float] | None
    status: str
    reason: str | None = None
    entry_time: datetime | None = None
    entry_price: Decimal | None = None
    exit_decision_time: datetime | None = None
    exit_time: datetime | None = None
    exit_price: Decimal | None = None
    gross_pnl: Decimal | None = None
    fees: Decimal | None = None
    net_pnl: Decimal | None = None


_COLUMNS = [f.name for f in fields(ShadowDecision)]
_MUTABLE = _COLUMNS[_COLUMNS.index("status") :]


def _group(trades: int, net: Decimal, fees: Decimal, wins: int) -> dict[str, Any]:
    return {
        "trades": trades,
        "net_pnl": net,
        "fees": fees,
        "win_rate": Decimal(wins) / Decimal(trades) if trades else None,
    }


class ShadowStore:
    """Table signal.shadow_decision."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def open_decision(self, model_name: str, model_version: int, symbol: str) -> ShadowDecision | None:
        sql = text(
            f"select {', '.join(_COLUMNS)} from signal.shadow_decision "
            "where model_name = :n and model_version = :v and symbol = :s and status = 'open'"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"n": model_name, "v": model_version, "s": symbol}).first()
        return ShadowDecision(*row) if row else None

    def retire_open_of_other_versions(self, model_name: str, keep_versions: Collection[int], symbol: str) -> int:
        """Mark open rows of versions that no longer run as model_replaced; returns how many rows changed."""
        sql = text(
            "update signal.shadow_decision set status = :replaced "
            "where model_name = :n and model_version <> all(:keep) and symbol = :s and status = 'open'"
        )
        with self._engine.begin() as conn:
            result = conn.execute(
                sql, {"replaced": MODEL_REPLACED, "n": model_name, "keep": list(keep_versions), "s": symbol}
            )
        return result.rowcount

    def flat_since(self, model_name: str, model_version: int, symbol: str) -> datetime | None:
        """Newest candle this model version's rows already account for (last SELL or decision); None without rows."""
        sql = text(
            "select max(coalesce(exit_decision_time, decision_time)) from signal.shadow_decision "
            "where model_name = :n and model_version = :v and symbol = :s"
        )
        with self._engine.connect() as conn:
            return conn.execute(sql, {"n": model_name, "v": model_version, "s": symbol}).scalar()

    def insert(self, decision: ShadowDecision) -> None:
        """A unique conflict (same candle, or a second open row) means it is already recorded: do nothing."""
        values = ", ".join("cast(:features as jsonb)" if c == "features" else f":{c}" for c in _COLUMNS)
        sql = text(
            f"insert into signal.shadow_decision ({', '.join(_COLUMNS)}) values ({values}) on conflict do nothing"
        )
        params = vars(decision) | {"features": json.dumps(decision.features) if decision.features else None}
        with self._engine.begin() as conn:
            conn.execute(sql, params)

    def update(self, decision: ShadowDecision) -> None:
        assignments = ", ".join(f"{c} = :{c}" for c in _MUTABLE)
        sql = text(f"update signal.shadow_decision set {assignments} where id = :id")
        with self._engine.begin() as conn:
            conn.execute(sql, {c: getattr(decision, c) for c in [*_MUTABLE, "id"]})

    def summary(self, model_name: str, model_version: int) -> dict[str, Any]:
        """Counts over all rows of one model version; P&L groups over its closed rows only."""
        params = {"n": model_name, "v": model_version}
        where = "where model_name = :n and model_version = :v"
        counts_sql = text(
            "select count(*), count(*) filter (where would_allow), count(*) filter (where not would_allow), "
            "count(*) filter (where status = 'open'), count(*) filter (where status = 'no_features'), "
            "count(*) filter (where status = 'error'), count(*) filter (where status = 'model_replaced'), "
            f"min(decision_time) from signal.shadow_decision {where}"
        )
        groups_sql = text(
            "select would_allow, count(*), coalesce(sum(net_pnl), 0), coalesce(sum(fees), 0), "
            f"count(*) filter (where net_pnl > 0) from signal.shadow_decision {where} and status = 'closed' "
            "group by would_allow"
        )
        with self._engine.connect() as conn:
            decisions, allowed, blocked, open_, no_features, error, replaced, since = conn.execute(
                counts_sql, params
            ).one()
            groups = {
                allow: (n, Decimal(net), Decimal(fee), wins)
                for allow, n, net, fee, wins in conn.execute(groups_sql, params)
            }
        empty = (0, Decimal(0), Decimal(0), 0)
        allow_g, block_g = groups.get(True, empty), groups.get(False, empty)
        totals = tuple(a + b for a, b in zip(allow_g, block_g, strict=True))
        return {
            "since": since,
            "counts": {
                "decisions": decisions,
                "allowed": allowed,
                "blocked": blocked,
                "open": open_,
                "no_features": no_features,
                "error": error,
                "model_replaced": replaced,
            },
            "allowed": _group(*allow_g),
            "blocked": _group(*block_g),
            "all": _group(*totals),
        }

    def recent_features(self, model_name: str, model_version: int, limit: int) -> list[dict[str, float]]:
        """Stored features of one model version's newest decisions; rows without features are skipped."""
        sql = text(
            "select features from signal.shadow_decision "
            "where model_name = :n and model_version = :v and features is not null "
            "order by decision_time desc, created_at desc limit :limit"
        )
        with self._engine.connect() as conn:
            return [row[0] for row in conn.execute(sql, {"n": model_name, "v": model_version, "limit": limit})]

    def pairs(self, model_name: str, champion_version: int, challenger_version: int) -> list[Pair]:
        """Trades closed for both versions, oldest first. Anything only one of them has is not comparable."""
        sql = text(
            "select a.decision_time, a.would_allow, a.net_pnl, b.would_allow, b.net_pnl "
            "from signal.shadow_decision a join signal.shadow_decision b "
            "on b.model_name = a.model_name and b.symbol = a.symbol and b.decision_time = a.decision_time "
            "where a.model_name = :n and a.model_version = :champion and b.model_version = :challenger "
            "and a.status = 'closed' and b.status = 'closed' order by a.decision_time"
        )
        params = {"n": model_name, "champion": champion_version, "challenger": challenger_version}
        with self._engine.connect() as conn:
            return [Pair(*row) for row in conn.execute(sql, params)]

    def decisions(self, limit: int, hide_version: int | None = None) -> list[dict[str, Any]]:
        """Newest first, across every model version except `hide_version` (it repeats the champion's trades)."""
        sql = text(
            "select model_version, decision_time, probability, would_allow, status, reason, "
            "entry_price, exit_price, net_pnl from signal.shadow_decision "
            "where model_version is distinct from cast(:hide as integer) "
            "order by decision_time desc, created_at desc limit :limit"
        )
        with self._engine.connect() as conn:
            return [dict(row._mapping) for row in conn.execute(sql, {"limit": limit, "hide": hide_version})]

    def first_seen(self, symbol: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Per decision candle with start <= open time < end the earliest time any model version stored it."""
        sql = text(
            "select decision_time, min(created_at) as seen_at from signal.shadow_decision "
            "where symbol = :s and decision_time >= :start and decision_time < :end "
            "group by decision_time order by decision_time"
        )
        with self._engine.connect() as conn:
            return [dict(row._mapping) for row in conn.execute(sql, {"s": symbol, "start": start, "end": end})]


class ShadowBook:
    """One model, one symbol. Flat until `decide(closed, 0)` says BUY; long until `decide(closed, 1)` says SELL.

    Independent of core's real position, so risk rejections or the kill switch do not change its outcomes.
    """

    def __init__(
        self, engine: Engine, model: ShadowModel, strategy: SmaCross, symbol: str, clock: Callable[[], datetime]
    ) -> None:
        self._store = ShadowStore(engine)
        self._model = model
        self._strategy = strategy
        self._symbol = symbol
        self._clock = clock
        self._checked: tuple[UUID, datetime] | None = None  # (open row, newest candle already checked for SELL)
        self._checked_flat: datetime | None = None  # newest candle already checked for BUY

    def drift(self) -> DriftReport:
        """Drift of this model version's newest stored features against its training reference. Read-only."""
        rows = self._store.recent_features(self._model.name, self._model.version, DRIFT_WINDOW)
        return drift_report(self._model.drift_reference, rows)

    def history_start(self) -> datetime | None:
        """Oldest candle open time the next step needs; None on a first start, when only the newest candle counts."""
        row = self._open()
        if row is not None:
            return self._needed_from(row)
        checked = self._flat_checked_until()
        # features of the first unchecked candle: it is itself one of the `history_needed` candles
        return None if checked is None else checked + _MINUTE - (history_needed(self._strategy.slow) - 1) * _MINUTE

    def step(self, closed: Sequence[Candle], signal_id_for: Callable[[datetime], UUID | None]) -> None:
        """Replay every closed candle not yet checked, in order, exactly as `run_backtest` would.

        Several candles arrive at once after downtime (core backfills them), so one step may close the open
        decision and record further trades. Each decision reads only candles up to its own decision candle.
        """
        while True:
            row = self._open()
            if row is not None and self._advance(row, closed).status == OPEN:
                return
            if not self._record_next_entry(closed, signal_id_for):
                return

    def _open(self) -> ShadowDecision | None:
        return self._store.open_decision(self._model.name, self._model.version, self._symbol)

    def _needed_from(self, row: ShadowDecision) -> datetime:
        """Oldest candle needed: the fill candle's predecessor, or `slow` candles before the next SELL check."""
        slow_span = self._strategy.slow * _MINUTE
        if row.exit_decision_time is not None:
            return row.exit_decision_time
        if row.entry_time is None:
            return row.decision_time - slow_span
        if self._checked is not None and self._checked[0] == row.id:
            return self._checked[1] + _MINUTE - slow_span
        return row.entry_time - slow_span

    def _advance(self, row: ShadowDecision, closed: Sequence[Candle]) -> ShadowDecision:
        if closed[0].open_time > self._needed_from(row):
            failed = replace(row, status=ERROR, reason=HISTORY_GAP)
            self._store.update(failed)
            return failed
        updated = row
        if updated.entry_time is None:
            updated = self._fill_entry(updated, closed)
        if updated.entry_time is not None and updated.exit_decision_time is None:
            updated = self._find_exit(updated, closed)
        if updated.exit_decision_time is not None:
            updated = self._fill_exit(updated, closed)
        if updated != row:
            self._store.update(updated)
        if updated.entry_time is not None and updated.exit_decision_time is None:
            self._checked = (updated.id, closed[-1].open_time)
        return updated

    def _fill_entry(self, row: ShadowDecision, closed: Sequence[Candle]) -> ShadowDecision:
        nxt = next((c for c in closed if c.open_time > row.decision_time), None)
        if nxt is None:
            return row
        return replace(row, entry_time=nxt.open_time, entry_price=entry_price(nxt.open, self._model.slippage_bps))

    def _find_exit(self, row: ShadowDecision, closed: Sequence[Candle]) -> ShadowDecision:
        """Check every candle from the entry candle on (as `run_backtest` does) not yet checked by this instance."""
        assert row.entry_time is not None
        first = row.entry_time
        if self._checked is not None and self._checked[0] == row.id:
            first = max(first, self._checked[1] + _MINUTE)
        slow = self._strategy.slow
        for index, candle in enumerate(closed):
            if candle.open_time < first:
                continue
            if self._strategy.decide(closed[max(0, index - slow) : index + 1], 1) == "SELL":
                return replace(row, exit_decision_time=candle.open_time)
        return row

    def _fill_exit(self, row: ShadowDecision, closed: Sequence[Candle]) -> ShadowDecision:
        assert row.entry_price is not None and row.exit_decision_time is not None
        nxt = next((c for c in closed if c.open_time > row.exit_decision_time), None)
        if nxt is None:
            return row
        price = exit_price(nxt.open, self._model.slippage_bps)
        pnl = trade_pnl(row.entry_price, price, self._model.fee_rate, self._model.contract_value)
        return replace(
            row,
            exit_time=nxt.open_time,
            exit_price=price,
            gross_pnl=pnl.gross,
            fees=pnl.fees,
            net_pnl=pnl.net,
            status=CLOSED,
        )

    def _flat_checked_until(self) -> datetime | None:
        """Newest candle already checked for BUY, also across a restart; None when this version never ran before."""
        stored = self._store.flat_since(self._model.name, self._model.version, self._symbol)
        return max((t for t in (stored, self._checked_flat) if t is not None), default=None)

    def _record_next_entry(self, closed: Sequence[Candle], signal_id_for: Callable[[datetime], UUID | None]) -> bool:
        """Record the first BUY among the unchecked candles; False when there is none.

        A first start checks only the newest candle, so nothing from before the deployment counts as evidence. Older
        candles without full feature history (the fetch window is capped) are skipped, not recorded as `no_features`.
        """
        checked = self._flat_checked_until()
        newest = len(closed) - 1
        slow = self._strategy.slow
        for index, candle in enumerate(closed):
            if index != newest and (checked is None or index + 1 < history_needed(slow)):
                continue
            if checked is not None and candle.open_time <= checked:
                continue
            if self._strategy.decide(closed[max(0, index - slow) : index + 1], 0) == "BUY":
                self._record_entry(closed[: index + 1], signal_id_for)
                return True
        self._checked_flat = closed[-1].open_time
        return False

    def _record_entry(self, closed: Sequence[Candle], signal_id_for: Callable[[datetime], UUID | None]) -> None:
        """Store the model's verdict for a BUY decided on `closed[-1]`."""
        model = self._model
        decision_time = closed[-1].open_time
        slow = self._strategy.slow
        features = entry_features(closed[-history_needed(slow) :], self._strategy.fast, slow)
        row = ShadowDecision(
            id=uuid4(),
            model_name=model.name,
            model_version=model.version,
            symbol=self._symbol,
            signal_id=signal_id_for(decision_time),
            decision_time=decision_time,
            created_at=self._clock(),
            probability=None,
            would_allow=None,
            features=None,
            status=NO_FEATURES,
        )
        if features is None:
            self._store.insert(row)
            return
        try:
            probability = model.probability(features)
        except Exception as exc:
            self._store.insert(
                replace(row, features=features, status=ERROR, reason=f"model error: {exc}"[:_MAX_REASON])
            )
            raise
        self._store.insert(
            replace(
                row, probability=probability, would_allow=probability >= model.threshold, features=features, status=OPEN
            )
        )

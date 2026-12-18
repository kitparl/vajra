"""Paper entry audit. Only the transaction that wins the candle can enqueue a BUY."""

import json
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Engine, text

from signal_service.paper_filter import PaperDecision, PaperState

if TYPE_CHECKING:
    from signal_service.signal_log import SignalRow


class PaperStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def exists(self, strategy: str, symbol: str, candle: datetime) -> bool:
        sql = text(
            "select exists(select 1 from signal.paper_decision "
            "where strategy=:strategy and symbol=:symbol and decision_time=:candle)"
        )
        with self._engine.connect() as conn:
            return bool(conn.scalar(sql, {"strategy": strategy, "symbol": symbol, "candle": candle}))

    def record(self, row: SignalRow, state: PaperState, decision: PaperDecision) -> bool:
        sql = text("""
            insert into signal.paper_decision
            (strategy, symbol, decision_time, manifest_sha256, model_name, model_version,
             features, probability, threshold, verdict, reason, signal_id)
            values (:strategy, :symbol, :candle_time, :pin, :name, :version,
                    cast(:features as jsonb), :probability, :threshold, :verdict, :reason, :signal_id)
            on conflict (strategy, symbol, decision_time) do nothing returning verdict
        """)
        model = state.model
        params = (
            vars(row)
            | vars(decision)
            | {
                "pin": state.pin,
                "name": model.name if model else None,
                "version": model.version if model else None,
                "threshold": model.threshold if model else None,
                "features": json.dumps(decision.features, allow_nan=False) if decision.features else None,
                "signal_id": row.signal_id if decision.verdict == "allow" else None,
            }
        )
        with self._engine.begin() as conn:
            if conn.scalar(sql, params) is None:
                return False
            if decision.verdict == "allow":
                row.insert_into(conn)
            return True

    def counts(self, pin: str | None) -> dict[str, int]:
        counts = dict.fromkeys(("allow", "block", "no_features", "error"), 0)
        if pin is not None:
            sql = text(
                "select verdict, count(*) from signal.paper_decision where manifest_sha256=:pin group by verdict"
            )
            with self._engine.connect() as conn:
                counts.update({key: value for key, value in conn.execute(sql, {"pin": pin})})
        return counts

    def decisions(self, limit: int) -> list[dict[str, object]]:
        sql = text("""
            select strategy, symbol, decision_time, created_at, manifest_sha256, model_name, model_version,
                   probability, threshold, verdict, reason, signal_id
            from signal.paper_decision order by decision_time desc, created_at desc limit :limit
        """)
        with self._engine.connect() as conn:
            return [dict(row) for row in conn.execute(sql, {"limit": limit}).mappings()]

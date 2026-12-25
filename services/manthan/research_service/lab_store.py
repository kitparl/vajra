import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, text


@dataclass(frozen=True)
class StrategyRun:
    strategy: str
    mode: str
    phase: str
    params: dict[str, Any]
    metrics: dict[str, Any]
    passed: bool
    code_hash: str


class LabStore:
    """Table research.strategy_run: every try, failed ones too, so nobody can quietly pick the best of many."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(
        self,
        strategy: str,
        mode: str,
        phase: str,
        period: tuple[datetime, datetime],
        params: dict[str, Any],
        metrics: dict[str, Any],
        passed: bool,
        code_hash: str,
    ) -> StrategyRun:
        sql = text(
            "insert into research.strategy_run "
            "(strategy, mode, phase, range_start, range_end, params, metrics, passed, code_hash) values "
            "(:strategy, :mode, :phase, :start, :end, cast(:params as jsonb), cast(:metrics as jsonb), :passed, :code)"
        )
        values = {
            "strategy": strategy,
            "mode": mode,
            "phase": phase,
            "start": period[0],
            "end": period[1],
            "params": json.dumps(params),
            "metrics": json.dumps(metrics),
            "passed": passed,
            "code": code_hash,
        }
        with self._engine.begin() as conn:
            conn.execute(sql, values)
        return StrategyRun(strategy, mode, phase, params, metrics, passed, code_hash)

    def latest(self, strategy: str, mode: str, phase: str) -> StrategyRun | None:
        sql = text(
            "select strategy, mode, phase, params, metrics, passed, code_hash from research.strategy_run "
            "where strategy = :strategy and mode = :mode and phase = :phase order by id desc limit 1"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"strategy": strategy, "mode": mode, "phase": phase}).first()
        return None if row is None else StrategyRun(*row)

    def count(self) -> int:
        with self._engine.connect() as conn:
            return int(conn.execute(text("select count(*) from research.strategy_run")).scalar_one())

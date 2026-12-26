"""Read-only REST client for signal-service's evidence (research may not read the signal schema)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx2


class SignalUnavailable(Exception):
    """signal-service could not be reached, is not configured, or did not answer 200."""


@dataclass(frozen=True)
class PaperSignal:
    signal_id: UUID
    side: str
    candle_time: datetime  # open time of the candle it was decided on
    expired: bool


@dataclass(frozen=True)
class SignalHistory:
    fast: int
    slow: int
    signals: list[PaperSignal]


class SignalClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 5.0,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        self._http = httpx2.Client(base_url=base_url, timeout=timeout_seconds, transport=transport)

    def shadow_summary(self) -> dict[str, Any]:
        body: dict[str, Any] = self._get("/api/v1/shadow/summary")
        return body

    def momentum_decisions(self, symbol: str) -> list[dict[str, Any]]:
        """Decisions of the momentum paper trial, newest first; 400 days are more than the trial has."""
        rows: list[dict[str, Any]] = self._get("/api/v1/momentum/decisions", {"symbol": symbol, "limit": "400"})
        return rows

    def signals(self, strategy: str, symbol: str, start: datetime, end: datetime) -> SignalHistory:
        """Signals decided on candles in [start, end), oldest first, and the SMA lengths signal-service runs with."""
        body = self._get("/api/v1/signals", {"strategy": strategy, **_period(symbol, start, end)})
        found = [
            PaperSignal(UUID(s["signal_id"]), s["side"], datetime.fromisoformat(s["candle_time"]), s["expired"])
            for s in body["signals"]
        ]
        return SignalHistory(body["fast"], body["slow"], found)

    def crossings(self, symbol: str, start: datetime, end: datetime) -> dict[datetime, datetime]:
        """Candle of each SMA crossing up -> when signal-service first looked at it (shadow catches up later)."""
        rows = self._get("/api/v1/signals/crossings", _period(symbol, start, end))
        return {datetime.fromisoformat(r["decision_time"]): datetime.fromisoformat(r["seen_at"]) for r in rows}

    def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        try:
            response = self._http.get(path, params=params)
        except httpx2.TransportError as error:
            raise SignalUnavailable(f"signal-service unreachable: {error}") from error
        if response.status_code != 200:
            raise SignalUnavailable(f"signal-service returned {response.status_code} for {path}")
        try:
            return response.json()
        except ValueError as error:
            raise SignalUnavailable(f"signal-service returned invalid JSON for {path}") from error

    def close(self) -> None:
        self._http.close()


def _period(symbol: str, start: datetime, end: datetime) -> dict[str, str]:
    return {"symbol": symbol, "from": start.isoformat(), "to": end.isoformat()}

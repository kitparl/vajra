"""Read-only REST client for signal-service's evidence (research may not read the signal schema)."""

from typing import Any

import httpx2


class SignalUnavailable(Exception):
    """signal-service could not be reached, is not configured, or did not answer 200."""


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

"""Read-only REST client for signal-service's shadow evidence (research may not read the signal schema)."""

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
        path = "/api/v1/shadow/summary"
        try:
            response = self._http.get(path)
        except httpx2.TransportError as error:
            raise SignalUnavailable(f"signal-service unreachable: {error}") from error
        if response.status_code != 200:
            raise SignalUnavailable(f"signal-service returned {response.status_code} for {path}")
        try:
            body: dict[str, Any] = response.json()
        except ValueError as error:
            raise SignalUnavailable(f"signal-service returned invalid JSON for {path}") from error
        return body

    def close(self) -> None:
        self._http.close()

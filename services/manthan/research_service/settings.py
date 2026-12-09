from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings


class ResearchSettings(BaseSettings):
    """Read from env vars CORE_BASE_URL (core-service REST base URL, the only source of candles)
    ARTIFACTS_DIR (model files; relative paths are relative to the service working directory)
    and optionally SIGNAL_BASE_URL (without it the promotion gate answers 503)."""

    core_base_url: str = Field(min_length=1)
    artifacts_dir: Path = Path("research-artifacts")
    signal_base_url: str | None = None  # SIGNAL_BASE_URL: signal-service REST base URL, the source of shadow evidence

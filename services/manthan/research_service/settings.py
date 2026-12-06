from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings


class ResearchSettings(BaseSettings):
    """Read from env vars CORE_BASE_URL (core-service REST base URL, the only source of candles)
    and ARTIFACTS_DIR (model files; relative paths are relative to the service working directory)."""

    core_base_url: str = Field(min_length=1)
    artifacts_dir: Path = Path("research-artifacts")

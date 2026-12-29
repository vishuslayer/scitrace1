import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    artifact_root: Path
    max_upload_bytes: int
    max_rows: int
    max_columns: int
    allow_registration: bool


def get_settings() -> Settings:
    """Read on each call so tests and processes pick up their own environment."""
    return Settings(
        database_url=os.getenv("DATABASE_URL", "sqlite:///./scitrace.db"),
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        artifact_root=Path(os.getenv("ARTIFACT_ROOT", "./artifacts")).resolve(),
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_MB", "100")) * 1024 * 1024,
        max_rows=int(os.getenv("MAX_ROWS", "1000000")),
        max_columns=int(os.getenv("MAX_COLUMNS", "500")),
        allow_registration=os.getenv("ALLOW_REGISTRATION", "false").lower() == "true",
    )

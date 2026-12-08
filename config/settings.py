"""Application settings loaded from environment variables."""

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    db_host: str
    db_port: int
    db_user: str
    db_password: str
    db_name: str
    source_schema: str
    target_schema: str
    log_level: str
    metadata_export_path: Path


def load_settings() -> Settings:
    """Load and validate settings, with the project .env file as a convenience."""
    load_dotenv(PROJECT_ROOT / ".env")

    required = ("DB_HOST", "DB_USER", "DB_PASSWORD")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise ValueError(f"Missing required environment variables: {', '.join(missing)}")

    try:
        db_port = int(os.getenv("DB_PORT", "5432"))
    except ValueError as exc:
        raise ValueError("DB_PORT must be an integer") from exc
    if not 1 <= db_port <= 65535:
        raise ValueError("DB_PORT must be between 1 and 65535")

    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL")

    export_path = Path(
        os.getenv("METADATA_EXPORT_PATH", str(PROJECT_ROOT / "metadata" / "orbis_metadata.csv"))
    )
    if not export_path.is_absolute():
        export_path = PROJECT_ROOT / export_path

    return Settings(
        db_host=os.environ["DB_HOST"],
        db_port=db_port,
        db_user=os.environ["DB_USER"],
        db_password=os.environ["DB_PASSWORD"],
        db_name=os.getenv("DB_NAME", "datalake"),
        source_schema=os.getenv("SOURCE_SCHEMA", "orbis"),
        target_schema=os.getenv("TARGET_SCHEMA", "dev_omop"),
        log_level=log_level,
        metadata_export_path=export_path,
    )

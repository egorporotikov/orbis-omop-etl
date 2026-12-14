"""Validate and optionally load a transformed PERSON CSV into PostgreSQL."""

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import PROJECT_ROOT, load_settings
from load.person_csv_loader import load_person_csv
from load.person_loader_common import DEFAULT_PERSON_LOAD_BATCH_SIZE


class JsonLogFormatter(logging.Formatter):
    """Render log records as one JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        standard_fields = set(logging.makeLogRecord({}).__dict__)
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", record.getMessage()),
            "message": record.getMessage(),
        }
        payload.update(
            {
                key: value
                for key, value in record.__dict__.items()
                if key not in standard_fields and not key.startswith("_")
            }
        )
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def _configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(getattr(logging, level))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-csv",
        type=Path,
        default=PROJECT_ROOT / "data" / "output" / "person.csv",
        help="Validated PERSON CSV (default: data/output/person.csv).",
    )
    parser.add_argument(
        "--report-csv",
        type=Path,
        default=PROJECT_ROOT / "data" / "output" / "person_load_validation_report.csv",
        help="Path for the load validation report.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Insert eligible rows. Without this flag the run is read-only.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_PERSON_LOAD_BATCH_SIZE,
        help=f"Rows processed per batch (default: {DEFAULT_PERSON_LOAD_BATCH_SIZE}).",
    )
    args = parser.parse_args()

    logger = logging.getLogger("orbis_omop.person_loader")
    engine = None
    try:
        settings = load_settings()
        _configure_logging(settings.log_level)
        logger = logging.getLogger("orbis_omop.person_loader")
        engine = create_database_engine(settings)
        result = load_person_csv(
            engine,
            args.input_csv,
            args.report_csv,
            target_schema=settings.target_schema,
            execute=args.execute,
            batch_size=args.batch_size,
        )
        logger.info(
            "PERSON load run completed",
            extra={
                "event": "person_load_completed",
                "input_rows": result.input_rows,
                "valid_rows": result.valid_rows,
                "existing_rows": result.existing_rows,
                "loaded_rows": result.loaded_rows,
                "invalid_rows": result.invalid_rows,
                "dry_run": result.dry_run,
                "report_path": str(result.report_path),
            },
        )
        return 0
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        if not logging.getLogger().handlers:
            _configure_logging("INFO")
            logger = logging.getLogger("orbis_omop.person_loader")
        logger.error(
            "PERSON load run failed",
            extra={
                "event": "person_load_failed",
                "error_type": type(exc).__name__,
            },
        )
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())

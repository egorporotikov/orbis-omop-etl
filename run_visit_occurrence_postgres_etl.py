"""Run the in-memory, read-only ORBIS-to-OMOP VISIT_OCCURRENCE pipeline."""

import argparse
import logging
import sys

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import load_settings
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
)
from extract.visit_occurrence_postgres_extract import (
    SelectionMode,
    extract_visit_occurrence_postgres,
)
from reporting.visit_occurrence_report import (
    log_visit_occurrence_quality_diagnostics,
)
from transform.visit_occurrence_transform import transform_visit_occurrence
from validation.visit_occurrence_validation import validate_visit_occurrence


LOGGER = logging.getLogger("orbis_omop.visit_occurrence_postgres")


def run_visit_occurrence_postgres_etl(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    selection_mode: SelectionMode = "completed",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract and transform visits without writing source data to disk."""
    falls, fall_statuses = extract_visit_occurrence_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
    )
    candidates, status_records = transform_visit_occurrence(falls, fall_statuses)
    return validate_visit_occurrence(candidates, status_records)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--row-limit",
        type=int,
        default=DEFAULT_POSTGRES_ROW_LIMIT,
        help="Maximum fall rows to extract (default: 50).",
    )
    parser.add_argument(
        "--selection-mode",
        choices=("completed", "all"),
        default="completed",
        help="Select completed falls before applying the row limit, or all falls.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    engine = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        visits, quality_report = run_visit_occurrence_postgres_etl(
            engine,
            source_schema=settings.source_schema,
            batch_size=args.batch_size,
            row_limit=args.row_limit,
            selection_mode=args.selection_mode,
        )
        log_visit_occurrence_quality_diagnostics(quality_report, LOGGER)
        LOGGER.info(
            "VISIT_OCCURRENCE PostgreSQL run complete: %d valid visits",
            len(visits),
        )
        return 0
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("VISIT_OCCURRENCE PostgreSQL run failed (%s)", type(exc).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())

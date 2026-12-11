"""Run the in-memory, read-only ORBIS-to-OMOP PERSON PostgreSQL pipeline."""

import argparse
import logging
import sys

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import load_settings
from extract.person_postgres_extract import extract_person_postgres
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
)
from transform.person_transform import transform_person
from validation.person_validation import validate_person_records


LOGGER = logging.getLogger("orbis_omop.person_postgres")


def run_person_postgres_etl(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract and transform PERSON rows without writing source data to disk."""
    source = extract_person_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
    )
    transformed = transform_person(source)
    return validate_person_records(source, transformed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--row-limit",
        type=int,
        default=DEFAULT_POSTGRES_ROW_LIMIT,
        help="Maximum joined PERSON rows to extract (default: 50).",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    engine = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        valid_person, quality_report = run_person_postgres_etl(
            engine,
            source_schema=settings.source_schema,
            batch_size=args.batch_size,
            row_limit=args.row_limit,
        )
        LOGGER.info(
            "PERSON PostgreSQL run complete: %d valid rows, %d quality records",
            len(valid_person),
            len(quality_report),
        )
        return 0
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("PERSON PostgreSQL run failed (%s)", type(exc).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())

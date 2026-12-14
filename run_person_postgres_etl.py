"""Run the in-memory, read-only ORBIS-to-OMOP PERSON PostgreSQL pipeline."""

import argparse
import logging
import sys
from dataclasses import dataclass

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import load_settings
from extract.person_postgres_extract import (
    PersonSelectionMode,
    extract_person_postgres,
)
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
)
from load.person_load import load_person
from load.person_loader_common import LoadResult
from reporting.person_quality_report import (
    log_person_quality_summary,
    summarize_person_quality,
)
from shared.person_gender_mapping import (
    get_default_person_gender_mapper,
    summarize_person_gender_mapping,
)
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.vocabulary_repository import VocabularyRepository
from transform.person_transform import transform_person
from validation.person_validation import validate_person_records


LOGGER = logging.getLogger("orbis_omop.person_postgres")
MAX_END_TO_END_DRY_RUN_ROWS = 50


@dataclass(frozen=True)
class PersonPostgresDryRunResult:
    """Aggregate outcome of a read-only PERSON extraction-to-loader run."""

    source_records: int
    valid_records: int
    rejected_records: int
    quality_records: int
    valid_records_with_warnings: int
    load_result: LoadResult


def run_person_postgres_etl(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    target_schema: str = "dev_omop",
    selection_mode: PersonSelectionMode = "all",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract and transform PERSON rows without writing source data to disk."""
    valid_person, quality_records, _ = _run_person_postgres_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        target_schema=target_schema,
        selection_mode=selection_mode,
    )
    return valid_person, quality_records


def _run_person_postgres_pipeline(
    engine: Engine,
    *,
    source_schema: str,
    batch_size: int,
    row_limit: int | None,
    target_schema: str,
    selection_mode: PersonSelectionMode,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    """Run the shared in-memory extraction, transformation, and validation path."""
    gender_mapper = get_default_person_gender_mapper()
    target_metrics = gender_mapper.validate_targets(
        ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    )
    LOGGER.info(
        "PERSON gender target validation passed: %d concepts",
        target_metrics["gender_target_concepts_validated"],
    )
    source = extract_person_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
        target_schema=target_schema,
    )
    gender_metrics = summarize_person_gender_mapping(source, gender_mapper)
    LOGGER.info(
        "PERSON gender mapping summary: %s",
        ", ".join(f"{metric}={value}" for metric, value in gender_metrics.items()),
    )
    transformed = transform_person(source, gender_mapper=gender_mapper)
    valid_person, quality_records = validate_person_records(
        source,
        transformed,
        gender_mapper=gender_mapper,
    )
    quality_metrics = summarize_person_quality(
        source,
        valid_person,
        quality_records,
        gender_mapper,
    )
    log_person_quality_summary(quality_metrics, LOGGER)
    return valid_person, quality_records, quality_metrics


def run_person_postgres_end_to_end_dry_run(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int = DEFAULT_POSTGRES_ROW_LIMIT,
    target_schema: str = "dev_omop",
    selection_mode: PersonSelectionMode = "all",
) -> PersonPostgresDryRunResult:
    """Validate and dry-run PERSON loading for at most 50 source records."""
    if (
        not isinstance(row_limit, int)
        or isinstance(row_limit, bool)
        or not 1 <= row_limit <= MAX_END_TO_END_DRY_RUN_ROWS
    ):
        raise ValueError(
            f"end-to-end dry-run row_limit must be between 1 and "
            f"{MAX_END_TO_END_DRY_RUN_ROWS}"
        )

    valid_person, _, quality_metrics = _run_person_postgres_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        target_schema=target_schema,
        selection_mode=selection_mode,
    )
    load_result = load_person(
        engine,
        valid_person,
        target_schema=target_schema,
        execute=False,
        batch_size=min(batch_size, MAX_END_TO_END_DRY_RUN_ROWS),
        in_memory_identifier_index=True,
    )
    if not load_result.dry_run or load_result.loaded_rows:
        raise RuntimeError("PERSON end-to-end dry-run unexpectedly attempted a write")

    return PersonPostgresDryRunResult(
        source_records=quality_metrics["source_records"],
        valid_records=quality_metrics["valid_records"],
        rejected_records=quality_metrics["rejected_records"],
        quality_records=quality_metrics["quality_records"],
        valid_records_with_warnings=quality_metrics["valid_records_with_warnings"],
        load_result=load_result,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--row-limit",
        type=int,
        default=DEFAULT_POSTGRES_ROW_LIMIT,
        help="Maximum joined PERSON rows to extract (default: 50).",
    )
    parser.add_argument(
        "--selection-mode",
        choices=("all", "missing-in-omop"),
        default="all",
        help=(
            "Source selection: all joined PERSON rows, or only non-cancelled rows "
            "with valid birth dates whose IDs are absent from OMOP."
        ),
    )
    parser.add_argument(
        "--end-to-end-dry-run",
        action="store_true",
        help=(
            "Also validate the OMOP target and check existing PERSON IDs without "
            f"writing; this mode is capped at {MAX_END_TO_END_DRY_RUN_ROWS} source rows."
        ),
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    engine = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        if args.end_to_end_dry_run:
            result = run_person_postgres_end_to_end_dry_run(
                engine,
                source_schema=settings.source_schema,
                batch_size=args.batch_size,
                row_limit=args.row_limit,
                target_schema=settings.target_schema,
                selection_mode=args.selection_mode,
            )
            LOGGER.info(
                "PERSON end-to-end dry-run complete: source_records=%d "
                "valid_records=%d rejected_records=%d quality_records=%d "
                "valid_records_with_warnings=%d existing_id_conflicts=%d "
                "new_rows_ready=%d loaded_rows=%d",
                result.source_records,
                result.valid_records,
                result.rejected_records,
                result.quality_records,
                result.valid_records_with_warnings,
                result.load_result.existing_rows,
                result.load_result.valid_rows - result.load_result.existing_rows,
                result.load_result.loaded_rows,
            )
        else:
            valid_person, quality_report = run_person_postgres_etl(
                engine,
                source_schema=settings.source_schema,
                batch_size=args.batch_size,
                row_limit=args.row_limit,
                target_schema=settings.target_schema,
                selection_mode=args.selection_mode,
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

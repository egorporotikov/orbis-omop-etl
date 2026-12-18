"""Run the in-memory, read-only ORBIS-to-OMOP PERSON PostgreSQL pipeline."""

import argparse
import logging
import sys
from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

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
from shared.db_engine import database_engine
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
    person_ids: Iterable[int] | None = None,
    exclude_cancelled: bool = False,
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
        person_ids=person_ids,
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
        exclude_cancelled=exclude_cancelled,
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


def run_person_postgres_single_patient_load(
    engine: Engine,
    person_id: int,
    *,
    authorized: bool = False,
    execute: bool = False,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    target_schema: str = "dev_omop",
    selection_mode: PersonSelectionMode = "missing-in-omop",
) -> PersonPostgresDryRunResult:
    """Run the shared pipeline for one selected ID, writing only when authorized."""
    if not isinstance(person_id, int) or isinstance(person_id, bool):
        raise ValueError("person_id must be an integer")
    if selection_mode != "missing-in-omop":
        raise ValueError("single-patient PERSON loads require missing-in-omop selection")
    if execute and not authorized:
        raise ValueError("single-patient PERSON execution requires explicit authorization")

    valid_person, quality_records, quality_metrics = _run_person_postgres_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=1,
        target_schema=target_schema,
        selection_mode=selection_mode,
        person_ids=[person_id],
        exclude_cancelled=True,
    )
    if execute and (
        quality_metrics["source_records"] != 1
        or quality_metrics["valid_records"] != 1
        or quality_metrics["rejected_records"] != 0
    ):
        raise ValueError("single-patient PERSON execution requires exactly one valid source row")

    load_result = load_person(
        engine,
        valid_person,
        target_schema=target_schema,
        execute=execute,
        batch_size=batch_size,
    )
    return PersonPostgresDryRunResult(
        source_records=quality_metrics["source_records"],
        valid_records=quality_metrics["valid_records"],
        rejected_records=quality_metrics["rejected_records"],
        quality_records=len(quality_records),
        valid_records_with_warnings=quality_metrics["valid_records_with_warnings"],
        load_result=load_result,
    )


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
        default="missing-in-omop",
        help=(
            "Source selection: all joined PERSON rows, or only non-cancelled rows "
            "with valid birth dates whose IDs are absent from OMOP."
        ),
    )
    parser.add_argument(
        "--end-to-end-dry-run",
        action="store_true",
        help=(
            "Compatibility option; the read-only end-to-end dry-run is the default "
            f"and is capped at {MAX_END_TO_END_DRY_RUN_ROWS} source rows."
        ),
    )
    parser.add_argument(
        "--person-id",
        type=int,
        help="Select one source patient for a single-patient dry-run or execution.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Insert the selected single patient; requires explicit authorization.",
    )
    parser.add_argument(
        "--authorize-single-patient-load",
        action="store_true",
        help="Explicitly authorize the one-patient PostgreSQL write when used with --execute.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.execute and not args.authorize_single_patient_load:
        parser.error("--execute requires --authorize-single-patient-load")
    if args.authorize_single_patient_load and not args.execute:
        parser.error("--authorize-single-patient-load requires --execute")
    if args.execute and args.person_id is None:
        parser.error("--execute requires --person-id")
    if args.execute and args.selection_mode != "missing-in-omop":
        parser.error("--execute requires --selection-mode missing-in-omop")
    if args.execute and args.row_limit != 1:
        parser.error("--execute requires --row-limit 1")
    if args.person_id is not None and args.row_limit != 1:
        parser.error("--person-id requires --row-limit 1")

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            if args.person_id is not None:
                result = run_person_postgres_single_patient_load(
                    engine,
                    args.person_id,
                    authorized=args.authorize_single_patient_load,
                    execute=args.execute,
                    source_schema=settings.source_schema,
                    batch_size=args.batch_size,
                    target_schema=settings.target_schema,
                    selection_mode=args.selection_mode,
                )
                LOGGER.info(
                    "PERSON single-patient %s complete: source_records=%d "
                    "valid_records=%d rejected_records=%d quality_records=%d "
                    "existing_id_conflicts=%d new_rows_ready=%d loaded_rows=%d",
                    "load" if args.execute else "dry-run",
                    result.source_records,
                    result.valid_records,
                    result.rejected_records,
                    result.quality_records,
                    result.load_result.existing_rows,
                    result.load_result.valid_rows - result.load_result.existing_rows,
                    result.load_result.loaded_rows,
                )
            else:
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
            return 0
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.exception("PERSON PostgreSQL run failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())

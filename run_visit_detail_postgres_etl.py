"""Run the in-memory, read-only experimental VISIT_DETAIL pipeline."""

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
from extract.visit_detail_postgres_extract import extract_visit_detail_postgres
from extract.visit_occurrence_postgres_extract import extract_visit_occurrence_postgres
from reporting.visit_detail_report import log_visit_detail_quality_diagnostics
from shared.vocabulary import ConceptLookup, VocabularyRepository
from transform.visit_detail_transform import (
    VISIT_DETAIL_SOURCE_COLUMNS,
    transform_visit_detail_candidates,
)
from transform.visit_occurrence_transform import (
    parse_integer,
    transform_visit_occurrence,
)
from validation.visit_detail_validation import (
    ApprovedVisitDetailConcepts,
    validate_visit_detail_candidates,
)
from validation.visit_occurrence_validation import validate_visit_occurrence


LOGGER = logging.getLogger("orbis_omop.visit_detail_postgres")


def run_visit_detail_postgres_etl(
    engine: Engine,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    approved_concepts: ApprovedVisitDetailConcepts | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Validate detail intervals against in-memory transformed parent visits."""
    falls, fall_statuses = extract_visit_occurrence_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode="completed",
    )
    visit_candidates, visit_status_records = transform_visit_occurrence(
        falls,
        fall_statuses,
    )
    valid_parent_visits, parent_quality = validate_visit_occurrence(
        visit_candidates,
        visit_status_records,
    )

    raw_fall_ids = [
        row["fallid"]
        for row in falls.to_dict(orient="records")
        if not pd.isna(row["fallid"])
    ]
    attendance_records = extract_visit_detail_postgres(
        engine,
        fall_ids=raw_fall_ids,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
    )
    source_records = _attach_transformed_parents(
        falls,
        valid_parent_visits,
        parent_quality,
        attendance_records,
    )
    candidates = transform_visit_detail_candidates(source_records)
    vocabulary_repository = VocabularyRepository(engine, schema=target_schema)
    concept_lookup = ConceptLookup(vocabulary_repository)
    return validate_visit_detail_candidates(
        candidates,
        approved_concepts=approved_concepts,
        concept_lookup=concept_lookup,
    )


def _attach_transformed_parents(
    falls: pd.DataFrame,
    valid_parent_visits: pd.DataFrame,
    parent_quality: pd.DataFrame,
    attendance_records: pd.DataFrame,
) -> pd.DataFrame:
    """Match attendance fall IDs to validated visits using the visit ID parser."""
    falls_by_id: dict[int, dict[str, object]] = {}
    for row in falls.to_dict(orient="records"):
        fall_id = parse_integer(row["fallid"])
        if fall_id is not None:
            falls_by_id.setdefault(fall_id, row)

    parents_by_id = {
        parse_integer(row["visit_occurrence_id"]): row
        for row in valid_parent_visits.to_dict(orient="records")
        if parse_integer(row["visit_occurrence_id"]) is not None
    }
    parent_status_by_id = {
        parse_integer(row["fallid"]): row["record_status"]
        for row in parent_quality.to_dict(orient="records")
        if row["record_type"] == "fall"
        and parse_integer(row["fallid"]) is not None
    }

    source_records: list[dict[str, object]] = []
    for attendance in attendance_records.to_dict(orient="records"):
        fall_id = parse_integer(attendance["fallid"])
        source_fall = falls_by_id.get(fall_id) if fall_id is not None else None
        parent = parents_by_id.get(fall_id) if fall_id is not None else None
        parent_status = "missing"
        if source_fall is not None:
            if parent is not None:
                parent_status = "valid"
            else:
                validation_status = parent_status_by_id.get(fall_id)
                if validation_status == "invalid":
                    parent_status = "invalid"
                elif validation_status in {"pending_classification", "pending_review"}:
                    parent_status = "pending"

        source_records.append(
            {
                "fallid": attendance["fallid"],
                "persnr": source_fall["persnr"] if source_fall is not None else pd.NA,
                "falltyp": source_fall["falltyp"] if source_fall is not None else pd.NA,
                "fallaufenthaltid": attendance["fallaufenthaltid"],
                "movementtype": attendance["movementtype"],
                "staytypeid": attendance["staytypeid"],
                "beginn": attendance["beginn"],
                "ende": attendance["ende"],
                "visit_occurrence_id": (
                    parent["visit_occurrence_id"] if parent is not None else pd.NA
                ),
                "parent_status": parent_status,
                "parent_person_id": parent["person_id"] if parent is not None else pd.NA,
                "parent_visit_start_datetime": (
                    parent["visit_start_datetime"] if parent is not None else pd.NaT
                ),
                "parent_visit_end_datetime": (
                    parent["visit_end_datetime"] if parent is not None else pd.NaT
                ),
            }
        )
    return pd.DataFrame(source_records, columns=VISIT_DETAIL_SOURCE_COLUMNS)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--row-limit",
        type=int,
        default=DEFAULT_POSTGRES_ROW_LIMIT,
        help="Maximum completed falls and attendance rows per source (default: 50).",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    engine = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        load_ready, pending, quality_records = run_visit_detail_postgres_etl(
            engine,
            source_schema=settings.source_schema,
            target_schema=settings.target_schema,
            batch_size=args.batch_size,
            row_limit=args.row_limit,
        )
        log_visit_detail_quality_diagnostics(quality_records, LOGGER)
        LOGGER.info(
            "VISIT_DETAIL prototype complete: %d load-ready, %d pending",
            len(load_ready),
            len(pending),
        )
        return 0
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("VISIT_DETAIL prototype failed (%s)", type(exc).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())

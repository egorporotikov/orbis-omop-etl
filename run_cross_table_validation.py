"""Run aggregate, read-only PERSON/VISIT and OMOP vocabulary validation."""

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
from extract.visit_occurrence_postgres_extract import SelectionMode
from reporting.visit_occurrence_report import summarize_visit_occurrence_quality
from shared.visit_occurrence_mapping import resolve_approved_visit_concept_rules
from run_visit_occurrence_postgres_etl import run_visit_occurrence_postgres_etl
from transform.person_transform import transform_person
from transform.visit_occurrence_transform import ApprovedVisitConceptRules
from validation.cross_table_validation import summarize_person_visit_references
from validation.person_validation import validate_person_records
from validation.vocabulary_validation import validate_omop_vocabulary


LOGGER = logging.getLogger("orbis_omop.cross_table_validation")


def run_cross_table_validation(
    engine: Engine,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    selection_mode: SelectionMode = "completed",
    rules: ApprovedVisitConceptRules | None = None,
) -> dict[str, dict[str, int]]:
    """Validate a visit-selected PERSON cohort and required vocabulary concepts.

    VISIT concepts come from the approved mapping registry unless the caller passes rules; they are
    never defaulted, so an incomplete approval cannot quietly produce unclassified visits.
    """
    approved_rules = (
        rules
        if rules is not None
        else resolve_approved_visit_concept_rules(
            engine, target_schema=target_schema
        ).rules
    )
    visits, visit_quality = run_visit_occurrence_postgres_etl(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
        rules=approved_rules,
    )
    visit_person_ids = visits["person_id"].dropna().tolist()
    person_source = extract_person_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=None,
        person_ids=visit_person_ids,
    )
    person_transformed = transform_person(person_source)
    valid_person, person_quality = validate_person_records(
        person_source,
        person_transformed,
    )
    visit_metrics, _ = summarize_visit_occurrence_quality(visit_quality)

    return {
        "visit_quality": visit_metrics,
        "person_cohort": {
            "visit_cohort_person_ids": len(set(visit_person_ids)),
            "person_records_extracted": len(person_source),
            "valid_person_records": len(valid_person),
            "person_quality_records": len(person_quality),
        },
        "referential": summarize_person_visit_references(valid_person, visits),
        "vocabulary": validate_omop_vocabulary(engine, target_schema),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--row-limit",
        type=int,
        default=DEFAULT_POSTGRES_ROW_LIMIT,
        help="Maximum selected fall rows (default: 50).",
    )
    parser.add_argument(
        "--selection-mode",
        choices=("completed", "all"),
        default="completed",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    engine: Engine | None = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        statistics = run_cross_table_validation(
            engine,
            source_schema=settings.source_schema,
            target_schema=settings.target_schema,
            batch_size=args.batch_size,
            row_limit=args.row_limit,
            selection_mode=args.selection_mode,
        )
        for section, metrics in statistics.items():
            for metric, count in metrics.items():
                LOGGER.info("Cross-table validation %s.%s=%d", section, metric, count)
        return 0
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("Cross-table validation failed (%s)", type(exc).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())

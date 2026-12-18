"""Run the in-memory, read-only ORBIS-to-OMOP VISIT_OCCURRENCE pipeline."""

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from typing import Any

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
)
from extract.visit_occurrence_postgres_extract import (
    SelectionMode,
    extract_visit_occurrence_postgres,
)
from load.visit_occurrence_load import VisitLoadResult, load_visit_occurrence
from reporting.visit_occurrence_report import (
    log_visit_occurrence_quality_diagnostics,
)
from shared.db_engine import database_engine
from shared.visit_occurrence_mapping import (
    compare_visit_mapping_shadow,
    create_visit_catalog_resolver,
    load_visit_mapping_config,
    validate_visit_target_concepts,
)
from shared.vocabulary import ConceptLookup, VocabularyRepository
from transform.visit_occurrence_transform import transform_visit_occurrence
from validation.visit_occurrence_validation import validate_visit_occurrence


LOGGER = logging.getLogger("orbis_omop.visit_occurrence_postgres")


@dataclass(frozen=True)
class VisitOccurrencePostgresLoadResult:
    """Aggregate outcome of a single-visit end-to-end run."""

    source_fall_records: int
    valid_visits: int
    rejected_falls: int
    load_result: VisitLoadResult


def _run_visit_occurrence_pipeline(
    engine: Engine,
    *,
    source_schema: str,
    batch_size: int,
    row_limit: int | None,
    selection_mode: SelectionMode,
    visit_ids: list[int] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    falls, fall_statuses = extract_visit_occurrence_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
        visit_ids=visit_ids,
    )
    candidates, status_records = transform_visit_occurrence(falls, fall_statuses)
    visits, quality_records = validate_visit_occurrence(candidates, status_records)
    return falls, visits, quality_records


def _validate_single_visit_id(visit_id: int) -> None:
    if not isinstance(visit_id, int) or isinstance(visit_id, bool):
        raise ValueError("visit_id must be an integer")
    from transform.visit_occurrence_transform import is_omop_integer

    if not is_omop_integer(visit_id):
        raise ValueError("visit_id must fit the signed 32-bit integer range")


def run_visit_occurrence_end_to_end_dry_run(
    engine: Engine,
    visit_id: int,
    *,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    target_schema: str = "dev_omop",
) -> VisitOccurrencePostgresLoadResult:
    """Validate one completed source visit and check target references without writing."""
    _validate_single_visit_id(visit_id)
    falls, visits, quality_records = _run_visit_occurrence_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=1,
        selection_mode="completed",
        visit_ids=[visit_id],
    )
    load_result = load_visit_occurrence(
        engine,
        visits,
        target_schema=target_schema,
    )
    fall_quality = quality_records.loc[quality_records["record_type"] == "fall"]
    return VisitOccurrencePostgresLoadResult(
        source_fall_records=len(falls),
        valid_visits=len(visits),
        rejected_falls=int(fall_quality["record_status"].ne("included").sum()),
        load_result=load_result,
    )


def run_visit_occurrence_single_visit_load(
    engine: Engine,
    visit_id: int,
    *,
    authorized: bool = False,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    target_schema: str = "dev_omop",
) -> VisitOccurrencePostgresLoadResult:
    """Load exactly one valid completed source visit after explicit authorization."""
    _validate_single_visit_id(visit_id)
    if not authorized:
        raise ValueError("single-visit VISIT_OCCURRENCE execution requires explicit authorization")
    falls, visits, quality_records = _run_visit_occurrence_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=1,
        selection_mode="completed",
        visit_ids=[visit_id],
    )
    if len(falls) != 1 or len(visits) != 1:
        raise ValueError("execution requires exactly one valid completed source visit")
    load_result = load_visit_occurrence(
        engine,
        visits,
        target_schema=target_schema,
        execute=True,
    )
    fall_quality = quality_records.loc[quality_records["record_type"] == "fall"]
    return VisitOccurrencePostgresLoadResult(
        source_fall_records=len(falls),
        valid_visits=len(visits),
        rejected_falls=int(fall_quality["record_status"].ne("included").sum()),
        load_result=load_result,
    )


def run_visit_occurrence_postgres_etl(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    selection_mode: SelectionMode = "completed",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract and transform visits without writing source data to disk."""
    _, visits, quality_records = _run_visit_occurrence_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
    )
    return visits, quality_records


def run_visit_occurrence_mapping_shadow(
    engine: Engine,
    *,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    selection_mode: SelectionMode = "completed",
    mapping_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Report shared-vocabulary VISIT mapping status for the same rows, without applying anything.

    Read-only by construction: extraction and the catalog resolver both run through
    ``read_only_connection``, no concept id is written into the candidates, nothing is approved,
    and the transform and validation paths are untouched.
    """
    config = load_visit_mapping_config() if mapping_config is None else mapping_config
    resolver = create_visit_catalog_resolver(
        engine,
        config=config,
        source_schema=source_schema,
        target_schema=target_schema,
    )
    falls, fall_statuses = extract_visit_occurrence_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
    )
    candidates, _status_records = transform_visit_occurrence(falls, fall_statuses)
    summary = compare_visit_mapping_shadow(
        candidates,
        resolver,
        source_field=str(config["source_field"]),
        language=str(config.get("language", "de")),
    )
    approval_statuses: dict[str, int] = {}
    for record in config["mappings"]:
        status = str(record["approval_status"])
        approval_statuses[status] = approval_statuses.get(status, 0) + 1
    concept_lookup = ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    return {
        **summary,
        "source_field": str(config["source_field"]),
        "catalog_id": int(config["source_catalog_id"]),
        "binding_status": str(config["catalog_binding"]["status"]),
        "mapping_approval_statuses": dict(sorted(approval_statuses.items())),
        "applied_to_transformation": False,
        "approval_gate_bypassed": False,
        "target_concepts": [
            {
                "concept_id": item["concept_id"],
                "status": item["status"],
                "installed_vocabulary_version": item["installed_vocabulary_version"],
                "issues": list(item["issues"]),
            }
            for item in validate_visit_target_concepts(config, concept_lookup)
        ],
    }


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
    parser.add_argument(
        "--visit-id",
        type=int,
        help="Select one ORBIS fall for an end-to-end dry-run or controlled load.",
    )
    parser.add_argument(
        "--end-to-end-dry-run",
        action="store_true",
        help="Check one completed visit against target PERSON, Vocabulary, and VISIT_OCCURRENCE tables without writing.",
    )
    parser.add_argument(
        "--mapping-shadow",
        action="store_true",
        help="Report shared-vocabulary mapping status for the selected rows without applying anything.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Insert one valid completed visit; requires explicit authorization.",
    )
    parser.add_argument(
        "--authorize-single-visit-load",
        action="store_true",
        help="Explicitly authorize the single-visit PostgreSQL write when used with --execute.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.execute and not args.authorize_single_visit_load:
        parser.error("--execute requires --authorize-single-visit-load")
    if args.execute and args.end_to_end_dry_run:
        parser.error("--execute cannot be combined with --end-to-end-dry-run")
    if args.authorize_single_visit_load and not args.execute:
        parser.error("--authorize-single-visit-load requires --execute")
    if args.execute and args.visit_id is None:
        parser.error("--execute requires --visit-id")
    if args.end_to_end_dry_run and args.visit_id is None:
        parser.error("--end-to-end-dry-run requires --visit-id")
    if args.visit_id is not None and args.row_limit != 1:
        parser.error("--visit-id requires --row-limit 1")
    if args.visit_id is not None and args.selection_mode != "completed":
        parser.error("--visit-id requires --selection-mode completed")
    if args.mapping_shadow and args.execute:
        parser.error("--mapping-shadow cannot be combined with --execute")
    if args.mapping_shadow and args.authorize_single_visit_load:
        parser.error("--mapping-shadow cannot be combined with --authorize-single-visit-load")
    if args.mapping_shadow and args.visit_id is not None:
        parser.error("--mapping-shadow is aggregate-only and cannot be combined with --visit-id")

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            if args.visit_id is not None:
                if args.execute:
                    result = run_visit_occurrence_single_visit_load(
                        engine,
                        args.visit_id,
                        authorized=args.authorize_single_visit_load,
                        source_schema=settings.source_schema,
                        batch_size=args.batch_size,
                        target_schema=settings.target_schema,
                    )
                else:
                    result = run_visit_occurrence_end_to_end_dry_run(
                        engine,
                        args.visit_id,
                        source_schema=settings.source_schema,
                        batch_size=args.batch_size,
                        target_schema=settings.target_schema,
                    )
                LOGGER.info(
                    "VISIT_OCCURRENCE single-visit %s complete: source_falls=%d "
                    "valid_visits=%d rejected_falls=%d existing_id_conflicts=%d "
                    "loaded_rows=%d",
                    "load" if args.execute else "dry-run",
                    result.source_fall_records,
                    result.valid_visits,
                    result.rejected_falls,
                    result.load_result.existing_id_conflicts,
                    result.load_result.loaded_rows,
                )
            else:
                if args.mapping_shadow:
                    report = run_visit_occurrence_mapping_shadow(
                        engine,
                        source_schema=settings.source_schema,
                        target_schema=settings.target_schema,
                        batch_size=args.batch_size,
                        row_limit=args.row_limit,
                        selection_mode=args.selection_mode,
                    )
                    LOGGER.info(
                        "VISIT_OCCURRENCE mapping shadow report: %s",
                        json.dumps(report, sort_keys=True, default=str),
                    )
                    LOGGER.info(
                        "VISIT_OCCURRENCE mapping shadow complete: records=%d, matching=%d, "
                        "differing=%d, unresolved=%d, binding_status=%s, "
                        "applied_to_transformation=%s, approval_gate_bypassed=%s",
                        report["records"],
                        report["matching"],
                        report["differing"],
                        report["unresolved"],
                        report["binding_status"],
                        report["applied_to_transformation"],
                        report["approval_gate_bypassed"],
                    )
                    return 0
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


if __name__ == "__main__":
    sys.exit(main())

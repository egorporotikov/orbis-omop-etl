"""Run the in-memory, read-only ORBIS-to-OMOP VISIT_OCCURRENCE pipeline."""

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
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
from shared.visit_care_site_resolution import resolve_visit_occurrence_care_site_units
from shared.visit_occurrence_mapping import (
    MAPPING_MODE_APPROVED,
    MAPPING_MODE_SHADOW,
    compare_visit_mapping_shadow,
    create_visit_catalog_resolver,
    describe_visit_adapter_blockers,
    load_visit_mapping_config,
    resolve_approved_visit_concept_rules,
    resolve_visit_mapping_mode,
    validate_visit_target_concepts,
)
from shared.vocabulary import ConceptLookup, VocabularyRepository
from transform.visit_occurrence_transform import (
    ApprovedVisitConceptRules,
    transform_visit_occurrence,
)
from validation.visit_occurrence_validation import validate_visit_occurrence


LOGGER = logging.getLogger("orbis_omop.visit_occurrence_postgres")


@dataclass(frozen=True)
class VisitOccurrencePostgresLoadResult:
    """Aggregate outcome of a single-visit end-to-end run."""

    source_fall_records: int
    valid_visits: int
    rejected_falls: int
    load_result: VisitLoadResult
    care_site_rule_id: str | None = None
    care_site_states: dict[str, int] = field(default_factory=dict)


def _run_visit_occurrence_pipeline(
    engine: Engine,
    *,
    source_schema: str,
    batch_size: int,
    row_limit: int | None,
    selection_mode: SelectionMode,
    visit_ids: list[int] | None = None,
    rules: ApprovedVisitConceptRules | None = None,
    target_schema: str = "dev_omop",
    care_site_config: dict[str, Any] | None = None,
    resolve_care_site_units: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    falls, fall_statuses = extract_visit_occurrence_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
        visit_ids=visit_ids,
    )
    care_site_resolution: dict[str, Any] = {
        "rule": None,
        "assignments": None,
        "state_summary": {},
        "reason": "care_site_resolution_skipped",
        "attendance_row_count": 0,
        "verified_unit_count": 0,
    }
    if resolve_care_site_units:
        care_site_resolution = resolve_visit_occurrence_care_site_units(
            engine,
            case_ids=falls["fallid"].tolist(),
            source_schema=source_schema,
            target_schema=target_schema,
            config=care_site_config,
            batch_size=batch_size,
        )
    candidates, status_records = transform_visit_occurrence(
        falls,
        fall_statuses,
        rules=rules,
        care_site_assignments=care_site_resolution["assignments"],
    )
    visits, quality_records = validate_visit_occurrence(candidates, status_records, rules=rules)
    return falls, visits, quality_records, care_site_resolution


def _validate_single_visit_id(visit_id: int) -> None:
    if not isinstance(visit_id, int) or isinstance(visit_id, bool):
        raise ValueError("visit_id must be an integer")
    from transform.visit_occurrence_transform import is_omop_integer

    if not is_omop_integer(visit_id):
        raise ValueError("visit_id must fit the signed 32-bit integer range")


def _rule_id(resolution: dict[str, Any]) -> str | None:
    """Return the CS-D9 rule id behind a care-site resolution, for aggregate reporting only."""
    rule = resolution.get("rule")
    return getattr(rule, "rule_id", None)


def run_visit_occurrence_end_to_end_dry_run(
    engine: Engine,
    visit_id: int,
    *,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    target_schema: str = "dev_omop",
    rules: ApprovedVisitConceptRules | None = None,
) -> VisitOccurrencePostgresLoadResult:
    """Validate one completed source visit and check target references without writing."""
    _validate_single_visit_id(visit_id)
    falls, visits, quality_records, care_site_resolution = _run_visit_occurrence_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=1,
        selection_mode="completed",
        visit_ids=[visit_id],
        rules=rules,
        target_schema=target_schema,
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
        care_site_rule_id=_rule_id(care_site_resolution),
        care_site_states=dict(care_site_resolution["state_summary"]),
    )


def run_visit_occurrence_single_visit_load(
    engine: Engine,
    visit_id: int,
    *,
    authorized: bool = False,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    target_schema: str = "dev_omop",
    rules: ApprovedVisitConceptRules | None = None,
) -> VisitOccurrencePostgresLoadResult:
    """Load exactly one valid completed source visit after explicit authorization."""
    _validate_single_visit_id(visit_id)
    if not authorized:
        raise ValueError("single-visit VISIT_OCCURRENCE execution requires explicit authorization")
    if rules is None:
        raise ValueError(
            "single-visit VISIT_OCCURRENCE execution requires approved VISIT concept rules; "
            "shadow mode supplies no concepts"
        )
    falls, visits, quality_records, care_site_resolution = _run_visit_occurrence_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=1,
        selection_mode="completed",
        visit_ids=[visit_id],
        rules=rules,
        target_schema=target_schema,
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
        care_site_rule_id=_rule_id(care_site_resolution),
        care_site_states=dict(care_site_resolution["state_summary"]),
    )


def run_visit_occurrence_postgres_pipeline(
    engine: Engine,
    *,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    selection_mode: SelectionMode = "completed",
    rules: ApprovedVisitConceptRules | None = None,
    target_schema: str = "dev_omop",
    care_site_config: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Run the aggregate read-only pipeline and also return the CS-D9 care-site resolution."""
    return _run_visit_occurrence_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
        rules=rules,
        target_schema=target_schema,
        care_site_config=care_site_config,
    )


def run_visit_occurrence_postgres_etl(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    selection_mode: SelectionMode = "completed",
    rules: ApprovedVisitConceptRules | None = None,
    target_schema: str = "dev_omop",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract and transform visits without writing source data to disk."""
    _falls, visits, quality_records, _resolution = run_visit_occurrence_postgres_pipeline(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode=selection_mode,
        rules=rules,
        target_schema=target_schema,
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
    reference_rules: ApprovedVisitConceptRules | None = None,
) -> dict[str, Any]:
    """Report shared-vocabulary VISIT mapping status for the same rows, without applying anything.

    Read-only by construction: extraction and the catalog resolver both run through
    ``read_only_connection``, no concept id is written into the candidates, nothing is approved,
    and the transform and validation paths are untouched. ``reference_rules`` only chooses what the
    resolver result is compared against (approved registry rules or the candidate column); it is
    never written into the candidates.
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
        reference_rules=reference_rules,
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
        "approval_adapter": describe_visit_adapter_blockers(config),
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
        "--mapping-mode",
        choices=(MAPPING_MODE_SHADOW, MAPPING_MODE_APPROVED),
        help=(
            "Where VISIT concepts come from. Default approved resolves them from the mapping "
            "registry and refuses to run while the approval is incomplete; shadow applies nothing."
        ),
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
    if args.mapping_shadow and args.mapping_mode == MAPPING_MODE_APPROVED:
        parser.error("--mapping-shadow cannot be combined with --mapping-mode approved")
    mapping_mode = (
        MAPPING_MODE_SHADOW if args.mapping_shadow else resolve_visit_mapping_mode(args.mapping_mode)
    )
    if mapping_mode == MAPPING_MODE_SHADOW and (args.execute or args.authorize_single_visit_load):
        parser.error(
            "--mapping-mode shadow supplies no concepts and cannot be combined with a write"
        )

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            resolved = None
            rules = None
            if mapping_mode == MAPPING_MODE_APPROVED:
                resolved = resolve_approved_visit_concept_rules(
                    engine, target_schema=settings.target_schema
                )
                rules = resolved.rules
                LOGGER.info(
                    "VISIT_OCCURRENCE approved mapping resolved: %s",
                    json.dumps(resolved.as_report(), sort_keys=True, default=str),
                )
            if args.visit_id is not None:
                if args.execute:
                    result = run_visit_occurrence_single_visit_load(
                        engine,
                        args.visit_id,
                        authorized=args.authorize_single_visit_load,
                        source_schema=settings.source_schema,
                        batch_size=args.batch_size,
                        target_schema=settings.target_schema,
                        rules=rules,
                    )
                else:
                    result = run_visit_occurrence_end_to_end_dry_run(
                        engine,
                        args.visit_id,
                        source_schema=settings.source_schema,
                        batch_size=args.batch_size,
                        target_schema=settings.target_schema,
                        rules=rules,
                    )
                LOGGER.info(
                    "VISIT_OCCURRENCE single-visit %s complete: source_falls=%d "
                    "valid_visits=%d rejected_falls=%d existing_id_conflicts=%d "
                    "loaded_rows=%d care_site_rule=%s care_site_states=%s",
                    "load" if args.execute else "dry-run",
                    result.source_fall_records,
                    result.valid_visits,
                    result.rejected_falls,
                    result.load_result.existing_id_conflicts,
                    result.load_result.loaded_rows,
                    result.care_site_rule_id,
                    json.dumps(result.care_site_states, sort_keys=True),
                )
            else:
                if args.mapping_shadow:
                    shadow_config = load_visit_mapping_config()
                    reference_rules = None
                    if describe_visit_adapter_blockers(shadow_config)["activatable"]:
                        reference_rules = resolve_approved_visit_concept_rules(
                            engine,
                            config=shadow_config,
                            target_schema=settings.target_schema,
                        ).rules
                    report = run_visit_occurrence_mapping_shadow(
                        engine,
                        source_schema=settings.source_schema,
                        target_schema=settings.target_schema,
                        batch_size=args.batch_size,
                        row_limit=args.row_limit,
                        selection_mode=args.selection_mode,
                        mapping_config=shadow_config,
                        reference_rules=reference_rules,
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
                (
                    _falls,
                    visits,
                    quality_report,
                    care_site_resolution,
                ) = run_visit_occurrence_postgres_pipeline(
                    engine,
                    source_schema=settings.source_schema,
                    batch_size=args.batch_size,
                    row_limit=args.row_limit,
                    selection_mode=args.selection_mode,
                    rules=rules,
                    target_schema=settings.target_schema,
                )
                log_visit_occurrence_quality_diagnostics(
                    quality_report,
                    LOGGER,
                    visits=visits,
                    mapping_status={
                        "mapping_mode": mapping_mode,
                        "concepts_applied": rules is not None,
                        "concepts_from": (
                            "local_mapping_registry" if rules is not None else "none"
                        ),
                        "approved_by": getattr(rules, "approved_by", None),
                        "approved_at": (
                            rules.approved_at.isoformat()
                            if rules is not None
                            else None
                        ),
                        "care_site_rule": _rule_id(care_site_resolution),
                    },
                )
                LOGGER.info(
                    "VISIT_OCCURRENCE case care_site states (rule=%s, attendances_read=%d, "
                    "verified_units=%d): %s",
                    _rule_id(care_site_resolution),
                    care_site_resolution["attendance_row_count"],
                    care_site_resolution["verified_unit_count"],
                    json.dumps(care_site_resolution["state_summary"], sort_keys=True),
                )
                LOGGER.info(
                    "VISIT_OCCURRENCE PostgreSQL run complete: %d valid visits "
                    "(mapping_mode=%s, concepts_applied=%s)",
                    len(visits),
                    mapping_mode,
                    rules is not None,
                )
            return 0
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("VISIT_OCCURRENCE PostgreSQL run failed (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""Run the ORBIS-to-OMOP VISIT_DETAIL pipeline with read-only and guarded load paths."""

import argparse
import json
import logging
import sys
from collections.abc import Callable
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
from extract.visit_detail_postgres_extract import extract_visit_detail_postgres
from extract.visit_occurrence_postgres_extract import extract_visit_occurrence_postgres
from load.visit_detail_load import VisitDetailLoadResult, load_visit_detail
from reporting.visit_detail_report import log_visit_detail_quality_diagnostics
from shared.db_engine import database_engine
from shared.visit_detail_mapping import (
    MAPPING_MODE_APPROVED,
    MAPPING_MODES,
    MAPPING_MODE_SHADOW,
    create_visit_detail_catalog_resolver,
    load_visit_detail_mapping_config,
    resolve_approved_visit_detail_concepts,
    resolve_mapping_mode,
    summarize_visit_detail_mapping_shadow,
)
from shared.vocabulary import ConceptLookup, VocabularyRepository
from shared.visit_occurrence_mapping import resolve_approved_visit_concept_rules
from transform.visit_detail_transform import (
    CARE_SITE_RULE_DEFAULT,
    CARE_SITE_ORG_COLUMNS,
    CARE_SITE_RULE_NONE,
    OMOP_VISIT_DETAIL_COLUMNS,
    VISIT_DETAIL_SOURCE_COLUMNS,
    resolve_care_site_rule,
    transform_visit_detail_candidates,
)
from transform.visit_occurrence_transform import (
    ApprovedVisitConceptRules,
    is_omop_integer,
    parse_integer,
    transform_visit_occurrence,
)
from validation.visit_detail_validation import (
    ApprovedVisitDetailConcepts,
    validate_visit_detail_candidates,
)
from validation.visit_occurrence_validation import validate_visit_occurrence


LOGGER = logging.getLogger("orbis_omop.visit_detail_postgres")


@dataclass(frozen=True)
class VisitDetailPostgresLoadResult:
    """Aggregate outcome of a single-attendance end-to-end run."""

    source_attendance_records: int
    parent_fall_records: int
    valid_details: int
    pending_details: int
    load_result: VisitDetailLoadResult


def _run_visit_detail_pipeline(
    engine: Engine,
    *,
    source_schema: str,
    target_schema: str,
    batch_size: int,
    row_limit: int | None,
    approved_concepts: ApprovedVisitDetailConcepts | None = None,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    fall_ids: list[int] | None = None,
    detail_ids: list[int] | None = None,
    attendance_records: pd.DataFrame | None = None,
    shadow_observer: Callable[[pd.DataFrame], None] | None = None,
    visit_rules: ApprovedVisitConceptRules | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Extract attendance rows and their parent visits, transform, and validate.

    ``shadow_observer`` receives the transformed candidate frame before validation. It is
    observation only: it never changes candidate values, approved concepts, or the return value.

    ``visit_rules`` classifies the parent visits the details are validated against. Parent
    classification is a reviewer-approved decision too, so it is never defaulted here.
    """
    if visit_rules is None:
        raise ValueError(
            "VISIT_DETAIL parent visits require approved VISIT concept rules; they are resolved "
            "from the mapping registry and are never defaulted"
        )
    falls, fall_statuses = extract_visit_occurrence_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        selection_mode="completed",
        visit_ids=fall_ids,
    )
    visit_candidates, visit_status_records = transform_visit_occurrence(
        falls,
        fall_statuses,
        rules=visit_rules,
    )
    valid_parent_visits, parent_quality = validate_visit_occurrence(
        visit_candidates,
        visit_status_records,
        rules=visit_rules,
    )

    if attendance_records is None:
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
    candidates = transform_visit_detail_candidates(
        source_records,
        care_site_rule=care_site_rule,
    )
    if shadow_observer is not None:
        shadow_observer(candidates)
    vocabulary_repository = VocabularyRepository(engine, schema=target_schema)
    concept_lookup = ConceptLookup(vocabulary_repository)
    load_ready, pending, quality_records = validate_visit_detail_candidates(
        candidates,
        approved_concepts=approved_concepts,
        concept_lookup=concept_lookup,
    )
    return falls, attendance_records, load_ready, pending, quality_records


def run_visit_detail_postgres_etl(
    engine: Engine,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    approved_concepts: ApprovedVisitDetailConcepts | None = None,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    shadow_observer: Callable[[pd.DataFrame], None] | None = None,
    visit_rules: ApprovedVisitConceptRules | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Validate detail intervals against in-memory transformed parent visits."""
    _, _, load_ready, pending, quality_records = _run_visit_detail_pipeline(
        engine,
        source_schema=source_schema,
        target_schema=target_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        approved_concepts=approved_concepts,
        care_site_rule=care_site_rule,
        shadow_observer=shadow_observer,
        visit_rules=visit_rules,
    )
    return load_ready, pending, quality_records


def run_visit_detail_mapping_shadow(
    engine: Engine,
    *,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    mapping_config: dict[str, Any] | None = None,
    visit_rules: ApprovedVisitConceptRules | None = None,
) -> dict[str, Any]:
    """Report shared-vocabulary mapping status for the same rows, without applying anything.

    Read-only by construction: the vocabulary repository resolves through
    ``read_only_connection``, no concept id is written into the candidates, the validator and
    loader run exactly as before, and no approval is created.
    """
    config = load_visit_detail_mapping_config() if mapping_config is None else mapping_config
    resolver = create_visit_detail_catalog_resolver(
        engine,
        config=config,
        source_schema=source_schema,
        target_schema=target_schema,
    )
    reports: list[dict[str, Any]] = []

    def observe(candidates: pd.DataFrame) -> None:
        reports.append(summarize_visit_detail_mapping_shadow(candidates, resolver, config=config))

    load_ready, pending, _ = run_visit_detail_postgres_etl(
        engine,
        source_schema=source_schema,
        target_schema=target_schema,
        batch_size=batch_size,
        row_limit=row_limit,
        care_site_rule=care_site_rule,
        shadow_observer=observe,
        visit_rules=visit_rules,
    )
    report = reports[0] if reports else summarize_visit_detail_mapping_shadow(
        pd.DataFrame(
            columns=[
                "visit_detail_concept_id",
                "visit_detail_type_concept_id",
                "_movementtype_integer",
                "_staytypeid_integer",
            ]
        ),
        resolver,
        config=config,
    )
    return {
        **report,
        "pipeline_load_ready": len(load_ready),
        "pipeline_pending": len(pending),
    }


def _validate_single_detail_id(visit_detail_id: int) -> None:
    if not isinstance(visit_detail_id, int) or isinstance(visit_detail_id, bool):
        raise ValueError("visit_detail_id must be an integer")
    if not is_omop_integer(visit_detail_id):
        raise ValueError("visit_detail_id must fit the signed 32-bit integer range")


def _select_single_attendance(
    engine: Engine,
    visit_detail_id: int,
    *,
    source_schema: str,
    batch_size: int,
) -> pd.DataFrame:
    return extract_visit_detail_postgres(
        engine,
        source_schema=source_schema,
        batch_size=batch_size,
        row_limit=1,
        detail_ids=[visit_detail_id],
    )


def run_visit_detail_end_to_end_dry_run(
    engine: Engine,
    visit_detail_id: int,
    *,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    approved_concepts: ApprovedVisitDetailConcepts | None = None,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    visit_rules: ApprovedVisitConceptRules | None = None,
) -> VisitDetailPostgresLoadResult:
    """Resolve one selected attendance row and check target references without writing."""
    _validate_single_detail_id(visit_detail_id)
    attendance = _select_single_attendance(
        engine,
        visit_detail_id,
        source_schema=source_schema,
        batch_size=batch_size,
    )
    fall_id = parse_integer(attendance["fallid"].iloc[0]) if len(attendance) == 1 else None
    if fall_id is None:
        return VisitDetailPostgresLoadResult(
            source_attendance_records=len(attendance),
            parent_fall_records=0,
            valid_details=0,
            pending_details=0,
            load_result=load_visit_detail(
                engine,
                pd.DataFrame(columns=OMOP_VISIT_DETAIL_COLUMNS),
                target_schema=target_schema,
            ),
        )

    falls, _, load_ready, pending, _ = _run_visit_detail_pipeline(
        engine,
        source_schema=source_schema,
        target_schema=target_schema,
        batch_size=batch_size,
        row_limit=1,
        approved_concepts=approved_concepts,
        care_site_rule=care_site_rule,
        fall_ids=[fall_id],
        detail_ids=[visit_detail_id],
        attendance_records=attendance,
        visit_rules=visit_rules,
    )
    return VisitDetailPostgresLoadResult(
        source_attendance_records=len(attendance),
        parent_fall_records=len(falls),
        valid_details=len(load_ready),
        pending_details=len(pending),
        load_result=load_visit_detail(
            engine,
            load_ready,
            target_schema=target_schema,
        ),
    )


def run_visit_detail_single_load(
    engine: Engine,
    visit_detail_id: int,
    *,
    authorized: bool = False,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    approved_concepts: ApprovedVisitDetailConcepts | None = None,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    visit_rules: ApprovedVisitConceptRules | None = None,
) -> VisitDetailPostgresLoadResult:
    """Load exactly one selected attendance row after explicit authorization."""
    _validate_single_detail_id(visit_detail_id)
    if not authorized:
        raise ValueError(
            "single-attendance VISIT_DETAIL execution requires explicit authorization"
        )
    if approved_concepts is None:
        raise ValueError(
            "single-attendance VISIT_DETAIL execution requires a reviewed approved "
            "concept pair; nothing is auto-approved"
        )
    if visit_rules is None:
        raise ValueError(
            "single-attendance VISIT_DETAIL execution requires approved VISIT concept rules "
            "for its parent visit; nothing is defaulted"
        )

    attendance = _select_single_attendance(
        engine,
        visit_detail_id,
        source_schema=source_schema,
        batch_size=batch_size,
    )
    fall_id = parse_integer(attendance["fallid"].iloc[0]) if len(attendance) == 1 else None
    if fall_id is None:
        raise ValueError(
            "execution requires exactly one selected attendance row for visit_detail_id"
        )

    falls, _, load_ready, pending, _ = _run_visit_detail_pipeline(
        engine,
        source_schema=source_schema,
        target_schema=target_schema,
        batch_size=batch_size,
        row_limit=1,
        approved_concepts=approved_concepts,
        care_site_rule=care_site_rule,
        fall_ids=[fall_id],
        detail_ids=[visit_detail_id],
        attendance_records=attendance,
        visit_rules=visit_rules,
    )
    if len(falls) != 1 or len(load_ready) != 1:
        raise ValueError(
            "execution requires exactly one load-ready VISIT_DETAIL row from one "
            "valid completed parent visit"
        )
    return VisitDetailPostgresLoadResult(
        source_attendance_records=len(attendance),
        parent_fall_records=len(falls),
        valid_details=len(load_ready),
        pending_details=len(pending),
        load_result=load_visit_detail(
            engine,
            load_ready,
            target_schema=target_schema,
            execute=True,
        ),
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
                "oebeneid_station": attendance.get("oebeneid_station", pd.NA),
                "oebeneid_department": attendance.get("oebeneid_department", pd.NA),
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
    return pd.DataFrame(
        source_records,
        columns=(*VISIT_DETAIL_SOURCE_COLUMNS, *CARE_SITE_ORG_COLUMNS),
    )


_APPROVAL_FLAGS = (
    "approved_detail_concept_id",
    "approved_detail_type_concept_id",
    "approved_by",
    "approved_at",
    "approved_provenance",
)


def approval_flag_values(args: argparse.Namespace) -> tuple[object, ...]:
    """The five manual approval flags as given, so a caller can check them without inferring."""
    return tuple(getattr(args, flag, None) for flag in _APPROVAL_FLAGS)


def build_approved_concepts(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> ApprovedVisitDetailConcepts | None:
    values = approval_flag_values(args)
    if all(value is None for value in values):
        return None
    if any(value is None for value in values):
        parser.error(
            "the approved concept flags must all be provided together; approvals are "
            "never inferred"
        )
    try:
        return ApprovedVisitDetailConcepts(
            visit_detail_concept_id=args.approved_detail_concept_id,
            visit_detail_type_concept_id=args.approved_detail_type_concept_id,
            approved_by=args.approved_by,
            approved_at=args.approved_at,
            provenance=args.approved_provenance,
        )
    except ValueError as exc:
        parser.error(str(exc))
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--row-limit",
        type=int,
        default=DEFAULT_POSTGRES_ROW_LIMIT,
        help="Maximum completed falls and attendance rows per source (default: 50).",
    )
    parser.add_argument(
        "--visit-detail-id",
        type=int,
        help="Source fallaufenthaltid for a single-record dry-run or authorized load.",
    )
    parser.add_argument(
        "--end-to-end-dry-run",
        action="store_true",
        help="Run the single-record path without writing to the target schema.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Write the single selected VISIT_DETAIL row; requires explicit authorization.",
    )
    parser.add_argument(
        "--authorize-single-visit-detail-load",
        action="store_true",
        help="Explicitly authorize the single-attendance PostgreSQL write with --execute.",
    )
    parser.add_argument(
        "--approved-detail-concept-id",
        type=int,
        help="Reviewed visit_detail_concept_id; requires the other approval flags.",
    )
    parser.add_argument(
        "--approved-detail-type-concept-id",
        type=int,
        help="Reviewed visit_detail_type_concept_id; requires the other approval flags.",
    )
    parser.add_argument("--approved-by", help="Reviewer identity for the approved concept pair.")
    parser.add_argument(
        "--approved-at",
        help="ISO date of the review for the approved concept pair.",
    )
    parser.add_argument(
        "--approved-provenance",
        help="Provenance reference for the approved concept pair.",
    )
    parser.add_argument(
        "--care-site-rule",
        default=CARE_SITE_RULE_DEFAULT,
        help=(
            "Organization level for care_site_id: station_then_department (default, decision "
            "CS-D2), none, station, or department. Unresolvable units stay null."
        ),
    )
    parser.add_argument(
        "--mapping-shadow",
        action="store_true",
        help=(
            "Read-only shadow report of the shared vocabulary mapping engine for the same "
            "aggregate rows. Applies no concepts and cannot be combined with --execute."
        ),
    )
    parser.add_argument(
        "--mapping-mode",
        choices=MAPPING_MODES,
        default=MAPPING_MODE_SHADOW,
        help=(
            "shadow (default) resolves nothing into the pipeline, as before; approved resolves "
            "the concept pair automatically from the mapping registry and the installed "
            "vocabulary and refuses to run while any mapping is pending."
        ),
    )
    args = parser.parse_args()
    if args.execute and not args.authorize_single_visit_detail_load:
        parser.error("--execute requires --authorize-single-visit-detail-load")
    if args.mapping_shadow and args.execute:
        parser.error("--mapping-shadow is read-only and cannot be combined with --execute")
    if args.authorize_single_visit_detail_load and not args.execute:
        parser.error("--authorize-single-visit-detail-load requires --execute")
    if args.execute and args.visit_detail_id is None:
        parser.error("--execute requires --visit-detail-id")
    if args.end_to_end_dry_run and args.visit_detail_id is None:
        parser.error("--end-to-end-dry-run requires --visit-detail-id")
    if args.visit_detail_id is not None and args.row_limit != 1:
        parser.error("--visit-detail-id requires --row-limit 1")
    if args.mapping_shadow and args.visit_detail_id is not None:
        parser.error("--mapping-shadow reports the aggregate path; omit --visit-detail-id")
    try:
        mapping_mode = resolve_mapping_mode(args.mapping_mode)
    except ValueError as exc:
        parser.error(str(exc))
    if mapping_mode == MAPPING_MODE_APPROVED and args.mapping_shadow:
        parser.error(
            "--mapping-mode approved applies resolved concepts, --mapping-shadow applies "
            "nothing; choose one"
        )
    if mapping_mode == MAPPING_MODE_APPROVED and any(
        value is not None for value in approval_flag_values(args)
    ):
        parser.error(
            "--mapping-mode approved reads the approval from the mapping registry only; "
            "the --approved-* flags are the separate manual path and are never merged into it"
        )
    approved_concepts = build_approved_concepts(args, parser)
    try:
        care_site_rule = resolve_care_site_rule(args.care_site_rule)
    except ValueError as exc:
        parser.error(str(exc))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            try:
                visit_resolved = resolve_approved_visit_concept_rules(
                    engine, target_schema=settings.target_schema
                )
            except ValueError as exc:
                LOGGER.error(
                    "VISIT_OCCURRENCE approved mapping mode refused, so parent visits cannot "
                    "be classified: %s", exc
                )
                return 1
            visit_rules = visit_resolved.rules
            LOGGER.info(
                "VISIT_OCCURRENCE parent-visit concepts resolved: %s",
                json.dumps(visit_resolved.as_report(), sort_keys=True, default=str),
            )
            if mapping_mode == MAPPING_MODE_APPROVED:
                try:
                    resolved = resolve_approved_visit_detail_concepts(
                        engine,
                        target_schema=settings.target_schema,
                    )
                except ValueError as exc:
                    LOGGER.error("VISIT_DETAIL approved mapping mode refused: %s", exc)
                    return 1
                approved_concepts = resolved.approvals
                LOGGER.info(
                    "VISIT_DETAIL approved mapping resolved: %s",
                    json.dumps(resolved.as_report(), sort_keys=True, default=str),
                )

            if args.visit_detail_id is not None:
                result = (
                    run_visit_detail_single_load(
                        engine,
                        args.visit_detail_id,
                        authorized=args.authorize_single_visit_detail_load,
                        source_schema=settings.source_schema,
                        target_schema=settings.target_schema,
                        batch_size=args.batch_size,
                        approved_concepts=approved_concepts,
                        care_site_rule=care_site_rule,
                        visit_rules=visit_rules,
                    )
                    if args.execute
                    else run_visit_detail_end_to_end_dry_run(
                        engine,
                        args.visit_detail_id,
                        source_schema=settings.source_schema,
                        target_schema=settings.target_schema,
                        batch_size=args.batch_size,
                        approved_concepts=approved_concepts,
                        care_site_rule=care_site_rule,
                        visit_rules=visit_rules,
                    )
                )
                LOGGER.info(
                    "VISIT_DETAIL single-record run: %d source rows, %d parent falls, "
                    "%d load-ready, %d pending, %d loaded, dry_run=%s, conflicts=%d",
                    result.source_attendance_records,
                    result.parent_fall_records,
                    result.valid_details,
                    result.pending_details,
                    result.load_result.loaded_rows,
                    result.load_result.dry_run,
                    result.load_result.existing_id_conflicts,
                )
                return 0

            if args.mapping_shadow:
                report = run_visit_detail_mapping_shadow(
                    engine,
                    source_schema=settings.source_schema,
                    target_schema=settings.target_schema,
                    batch_size=args.batch_size,
                    row_limit=args.row_limit,
                    care_site_rule=care_site_rule,
                    visit_rules=visit_rules,
                )
                LOGGER.info(
                    "VISIT_DETAIL mapping shadow report: %s",
                    json.dumps(report, sort_keys=True, default=str),
                )
                LOGGER.info(
                    "VISIT_DETAIL mapping shadow complete: applied_to_transformation=%s, "
                    "approval_gate_bypassed=%s, approval_activatable=%s",
                    report["applied_to_transformation"],
                    report["approval_gate_bypassed"],
                    report["adapter"]["activatable"],
                )
                return 0

            load_ready, pending, quality_records = run_visit_detail_postgres_etl(
                engine,
                source_schema=settings.source_schema,
                target_schema=settings.target_schema,
                batch_size=args.batch_size,
                row_limit=args.row_limit,
                approved_concepts=approved_concepts,
                care_site_rule=care_site_rule,
                visit_rules=visit_rules,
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


if __name__ == "__main__":
    sys.exit(main())

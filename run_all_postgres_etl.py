"""Run all three production pipelines read-only against one shared database engine.

The stages run in dependency order, PERSON, VISIT_OCCURRENCE, VISIT_DETAIL, and reuse the
existing aggregate read-only paths, so every stage executes through
extract.postgres_utils.read_only_connection and nothing can write: this command exposes no
--execute flag and no authorization flag. Per-record target dry-runs and the guarded
single-record loads stay in the individual runners with unchanged guards.

Sharing one engine means one connection pool and one configuration path; it does not mean
one transaction. Extract and validate calls still get their own read-only connection.
"""

import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
)
from reporting.visit_detail_report import log_visit_detail_quality_diagnostics
from run_person_postgres_etl import (
    MAX_END_TO_END_DRY_RUN_ROWS,
    run_person_postgres_end_to_end_dry_run,
)
from run_visit_detail_postgres_etl import (
    build_approved_concepts,
    run_visit_detail_postgres_etl,
)
from run_visit_occurrence_postgres_etl import (
    run_visit_occurrence_postgres_etl,
    run_visit_occurrence_postgres_pipeline,
)
from shared.db_engine import database_engine
from shared.visit_occurrence_mapping import resolve_approved_visit_concept_rules
from transform.visit_detail_transform import (
    CARE_SITE_RULE_DEFAULT,
    resolve_care_site_rule,
)
from transform.visit_occurrence_transform import ApprovedVisitConceptRules
from validation.visit_detail_validation import ApprovedVisitDetailConcepts


LOGGER = logging.getLogger("orbis_omop.run_all_postgres_etl")
PERSON_STAGE = "person"
VISIT_OCCURRENCE_STAGE = "visit_occurrence"
VISIT_DETAIL_STAGE = "visit_detail"
STAGE_ORDER = (PERSON_STAGE, VISIT_OCCURRENCE_STAGE, VISIT_DETAIL_STAGE)
STATUS_OK = "ok"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"


@dataclass(frozen=True)
class StageContext:
    """Aggregate-only run parameters shared by every stage."""

    source_schema: str
    target_schema: str
    batch_size: int
    row_limit: int
    care_site_rule: str
    approved_concepts: ApprovedVisitDetailConcepts | None
    visit_rules: ApprovedVisitConceptRules | None = None


@dataclass(frozen=True)
class StageOutcome:
    """Aggregate stage result; never contains record values or identifiers."""

    stage: str
    status: str
    detail: str


def _person_stage(engine: Engine, context: StageContext) -> str:
    row_limit = min(context.row_limit, MAX_END_TO_END_DRY_RUN_ROWS)
    result = run_person_postgres_end_to_end_dry_run(
        engine,
        source_schema=context.source_schema,
        batch_size=context.batch_size,
        row_limit=row_limit,
        target_schema=context.target_schema,
        selection_mode="missing-in-omop",
    )
    load_result = result.load_result
    return (
        f"row_limit={row_limit} source_records={result.source_records} "
        f"valid_records={result.valid_records} rejected_records={result.rejected_records} "
        f"quality_records={result.quality_records} "
        f"valid_records_with_warnings={result.valid_records_with_warnings} "
        f"existing_id_conflicts={load_result.existing_rows} "
        f"new_rows_ready={load_result.valid_rows - load_result.existing_rows} "
        f"loaded_rows={load_result.loaded_rows} dry_run={load_result.dry_run}"
    )


def _visit_rules(engine: Engine, context: StageContext) -> ApprovedVisitConceptRules:
    """Approved VISIT concept rules from the mapping registry; never defaulted."""
    if context.visit_rules is not None:
        return context.visit_rules
    return resolve_approved_visit_concept_rules(
        engine, target_schema=context.target_schema
    ).rules


def _visit_occurrence_stage(engine: Engine, context: StageContext) -> str:
    rules = _visit_rules(engine, context)
    _falls, visits, quality_records, care_site_resolution = (
        run_visit_occurrence_postgres_pipeline(
            engine,
            source_schema=context.source_schema,
            batch_size=context.batch_size,
            row_limit=context.row_limit,
            selection_mode="completed",
            rules=rules,
            target_schema=context.target_schema,
        )
    )
    fall_quality = quality_records.loc[quality_records["record_type"] == "fall"]
    rejected_falls = int(fall_quality["record_status"].ne("included").sum())
    assigned = int(
        care_site_resolution["state_summary"].get("first_valid_station", 0)
    )
    return (
        f"row_limit={context.row_limit} valid_visits={len(visits)} "
        f"rejected_falls={rejected_falls} mapping_mode=approved "
        f"concepts_from=local_mapping_registry approved_by={rules.approved_by} "
        f"approved_at={rules.approved_at.isoformat()} "
        f"care_site_rule={getattr(care_site_resolution['rule'], 'rule_id', None)} "
        f"care_site_from_first_station={assigned} "
        f"care_site_states={care_site_resolution['state_summary']}"
    )


def _visit_detail_stage(engine: Engine, context: StageContext) -> str:
    visit_rules = _visit_rules(engine, context)
    load_ready, pending, quality_records = run_visit_detail_postgres_etl(
        engine,
        source_schema=context.source_schema,
        target_schema=context.target_schema,
        batch_size=context.batch_size,
        row_limit=context.row_limit,
        approved_concepts=context.approved_concepts,
        care_site_rule=context.care_site_rule,
        visit_rules=visit_rules,
    )
    log_visit_detail_quality_diagnostics(quality_records, LOGGER)
    approval_state = (
        "approval_pending" if context.approved_concepts is None else "approval_supplied"
    )
    return (
        f"row_limit={context.row_limit} load_ready={len(load_ready)} "
        f"pending={len(pending)} care_site_rule={context.care_site_rule} {approval_state}"
    )


DEFAULT_STAGES: dict[str, Callable[[Engine, StageContext], str]] = {
    PERSON_STAGE: _person_stage,
    VISIT_OCCURRENCE_STAGE: _visit_occurrence_stage,
    VISIT_DETAIL_STAGE: _visit_detail_stage,
}


def resolve_stages(stages: str) -> tuple[str, ...]:
    """Return the requested stages in the fixed dependency order."""
    requested = {value.strip() for value in stages.split(",") if value.strip()}
    unknown = sorted(requested.difference(STAGE_ORDER))
    if unknown:
        raise ValueError(
            "unknown stage: "
            + ", ".join(unknown)
            + "; available stages: "
            + ", ".join(STAGE_ORDER)
        )
    if not requested:
        raise ValueError("at least one stage must be selected")
    return tuple(stage for stage in STAGE_ORDER if stage in requested)


def run_readiness_stages(
    engine: Engine,
    context: StageContext,
    *,
    stages: tuple[str, ...] = STAGE_ORDER,
    registry: dict[str, Callable[[Engine, StageContext], str]] | None = None,
) -> tuple[StageOutcome, ...]:
    """Run the selected aggregate read-only stages in dependency order."""
    active_registry = DEFAULT_STAGES if registry is None else registry
    outcomes: list[StageOutcome] = []
    for stage in STAGE_ORDER:
        if stage not in stages:
            outcomes.append(StageOutcome(stage, STATUS_SKIPPED, "not selected"))
            continue
        try:
            detail = active_registry[stage](engine, context)
        except (OSError, ValueError, SQLAlchemyError) as exc:
            LOGGER.error("%s stage failed (%s)", stage, type(exc).__name__)
            LOGGER.debug("%s stage traceback", stage, exc_info=True)
            outcomes.append(StageOutcome(stage, STATUS_FAILED, f"{type(exc).__name__}"))
            continue
        LOGGER.info("%s stage complete: %s", stage, detail)
        outcomes.append(StageOutcome(stage, STATUS_OK, detail))
    return tuple(outcomes)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--row-limit",
        type=int,
        default=DEFAULT_POSTGRES_ROW_LIMIT,
        help=(
            "Source row cap per stage (default: 50). The PERSON stage is additionally "
            f"capped at {MAX_END_TO_END_DRY_RUN_ROWS} rows by its own guard."
        ),
    )
    parser.add_argument(
        "--stages",
        default=",".join(STAGE_ORDER),
        help=(
            "Comma-separated subset of stages to run; the dependency order is always "
            f"{', '.join(STAGE_ORDER)}."
        ),
    )
    parser.add_argument(
        "--care-site-rule",
        default=CARE_SITE_RULE_DEFAULT,
        help=(
            "Organization level for the VISIT_DETAIL care_site_id: station_then_department "
            "(default, decision CS-D2), none, station, or department."
        ),
    )
    parser.add_argument(
        "--approved-detail-concept-id",
        type=int,
        help="Reviewed visit_detail_concept_id; read-only signal, requires all approval flags.",
    )
    parser.add_argument(
        "--approved-detail-type-concept-id",
        type=int,
        help="Reviewed visit_detail_type_concept_id; requires all approval flags.",
    )
    parser.add_argument(
        "--approved-by",
        help="Reviewer identity for the approved concept pair; never inferred.",
    )
    parser.add_argument("--approved-at", help="ISO date of the review.")
    parser.add_argument("--approved-provenance", help="Provenance reference for the review.")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.row_limit < 1:
        parser.error("--row-limit must be at least 1")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    try:
        stages = resolve_stages(args.stages)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        care_site_rule = resolve_care_site_rule(args.care_site_rule)
    except ValueError as exc:
        parser.error(str(exc))
    approved_concepts = build_approved_concepts(args, parser)

    try:
        settings = load_settings()
    except ValueError as exc:
        LOGGER.error("configuration failed (%s)", type(exc).__name__)
        return 1

    context = StageContext(
        source_schema=settings.source_schema,
        target_schema=settings.target_schema,
        batch_size=args.batch_size,
        row_limit=args.row_limit,
        care_site_rule=care_site_rule,
        approved_concepts=approved_concepts,
    )
    try:
        with database_engine(settings) as engine:
            outcomes = run_readiness_stages(engine, context, stages=stages)
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("run failed before staging completed (%s)", type(exc).__name__)
        return 1

    status_by_stage = ", ".join(f"{outcome.stage}={outcome.status}" for outcome in outcomes)
    failures = sum(1 for outcome in outcomes if outcome.status == STATUS_FAILED)
    LOGGER.info(
        "pipeline readiness summary: %s | stages=%d failed=%d writes=0",
        status_by_stage,
        sum(1 for outcome in outcomes if outcome.status != STATUS_SKIPPED),
        failures,
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

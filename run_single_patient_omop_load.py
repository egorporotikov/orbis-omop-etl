"""Single-patient OMOP dry-run: one ORBIS patient, all five OMOP tables, read-only only.

Decision of 2026-12-23 (Option B): exactly one ``--person-id`` selects a patient and this runner
prepares - never writes - every dependent record for PERSON, VISIT_OCCURRENCE, VISIT_DETAIL,
CARE_SITE (reference validation only) and CONDITION_OCCURRENCE, in strict parent-first order.

Reuse is the rule (AGENTS.md mapping discipline): the runner contains no extraction, mapping,
transformation or validation logic of its own. Every stage delegates to the existing shared
components - the PERSON pipeline, the VISIT_OCCURRENCE aggregate pipeline (registry-approved
rules), the VISIT_DETAIL pipeline (signed concept pair from the shared registry), the CS-D9
care-site resolution, and the CONDITION approved path with its mandatory title gate and the
signed CD-D13 deduplication including grandfathering.

Safety properties, each asserted by ``tests/test_single_patient_omop_load.py``:

* read-only by construction: no ``--execute``, no authorization flag, no loader call, no INSERT
  statement anywhere; every database access goes through ``read_only_connection``;
* every candidate row is classified into exactly one of ``already_in_target``, ``load_ready``,
  ``pending``, ``excluded``, ``invalid`` - an existing parent is reused, a missing parent is
  ``pending`` and is NEVER treated as already stored;
* mapping refusals (unsigned/revoked approval) fail the stage and apply no concept; pending
  mappings are never auto-approved;
* the log and the returned report are aggregate-only: no patient identifiers, no source codes,
  no row values.
"""

import argparse
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    fetch_dataframe,
    read_only_connection,
)
from extract.visit_care_site_postgres_extract import (
    extract_case_attendance_units,
    fetch_care_site_reference_ids,
)
from extract.visit_occurrence_postgres_extract import extract_visit_occurrence_postgres
from reporting.condition_report import log_condition_quality_diagnostics
from reporting.visit_detail_report import log_visit_detail_quality_diagnostics
from reporting.visit_occurrence_report import log_visit_occurrence_quality_diagnostics
from run_person_postgres_etl import _run_person_postgres_pipeline
from run_visit_detail_postgres_etl import _run_visit_detail_pipeline
from run_condition_occurrence_single_load import (
    _extract_person_frames,
    _resolve_catalog_years,
    _title_states_for_rows,
)
from shared.condition_deduplication import (
    DEDUP_STATE_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SELECTED,
    DEDUP_STATE_SUPERSEDED,
    apply_cd_d13_selection,
    deduplication_decision,
)
from shared.condition_mapping_analysis import ConditionConceptAnalyzer
from shared.condition_occurrence_mapping import (
    ConditionCodeResolver,
    load_condition_mapping_config,
    resolve_approved_condition_concepts,
)
from shared.db_engine import database_engine
from shared.visit_care_site_resolution import resolve_visit_occurrence_care_site_units
from shared.visit_detail_mapping import resolve_approved_visit_detail_concepts
from shared.visit_occurrence_mapping import resolve_approved_visit_concept_rules
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository
from transform.condition_occurrence_transform import (
    ApprovedConditionRules,
    transform_condition_occurrence,
)
from transform.visit_detail_transform import CARE_SITE_RULE_DEFAULT, resolve_care_site_rule
from transform.visit_occurrence_transform import (
    ApprovedVisitConceptRules,
    is_omop_integer,
    parse_integer,
    transform_visit_occurrence,
)
from validation.condition_occurrence_validation import validate_condition_candidates
from validation.visit_detail_validation import ApprovedVisitDetailConcepts
from validation.visit_occurrence_validation import validate_visit_occurrence


LOGGER = logging.getLogger("orbis_omop.single_patient_omop_load")

COMPLETED_CASE_TYPE = 2
MAX_CASES_PER_PATIENT = 2_000
MAX_ATTENDANCES_PER_PATIENT = 1_000

STATE_ALREADY_IN_TARGET = "already_in_target"
STATE_LOAD_READY = "load_ready"
STATE_PENDING = "pending"
STATE_EXCLUDED = "excluded"
STATE_INVALID = "invalid"
BUCKET_STATES = (
    STATE_ALREADY_IN_TARGET,
    STATE_LOAD_READY,
    STATE_PENDING,
    STATE_EXCLUDED,
    STATE_INVALID,
)

_SCHEMA_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_single_person_id(person_id: object) -> int:
    """Accept exactly one positive ORBIS patient number that fits the OMOP id range."""
    try:
        parsed = int(str(person_id).strip())
    except (TypeError, ValueError):
        raise ValueError("exactly one numeric --person-id is required") from None
    if str(parsed) != str(person_id).strip() or parsed <= 0:
        raise ValueError("exactly one numeric --person-id is required")
    if not is_omop_integer(parsed):
        raise ValueError("person_id must fit the signed 32-bit integer range")
    return parsed


def _validate_schema(value: str) -> str:
    if not isinstance(value, str) or not _SCHEMA_IDENTIFIER.fullmatch(value):
        raise ValueError("schema must be a valid SQL identifier")
    return value


@dataclass
class TableReport:
    """Aggregate bucket counts for one OMOP table; carries no record values."""

    source_found: int = 0
    buckets: dict[str, int] = field(default_factory=lambda: {state: 0 for state in BUCKET_STATES})
    reasons: dict[str, int] = field(default_factory=dict)

    def add(self, state: str) -> None:
        self.buckets[state] = self.buckets.get(state, 0) + 1

    def as_line(self, table: str) -> str:
        parts = " ".join(f"{state}={self.buckets.get(state, 0)}" for state in BUCKET_STATES)
        line = f"SINGLE_PATIENT OMOP DQ table={table} found={self.source_found} {parts}"
        if self.reasons:
            top = ", ".join(f"{reason}:{count}" for reason, count in self.reasons.items())
            line += f" reasons[{top}]"
        return line


def _top_reasons(frame: pd.DataFrame, column: str, *, limit: int = 3) -> dict[str, int]:
    if frame.empty or column not in frame:
        return {}
    values = frame[column].dropna().astype(str)
    values = values[(values.str.len() > 0) & (values != "[]")]
    if values.empty:
        return {}
    return {str(reason): int(count) for reason, count in values.value_counts().head(limit).items()}


def _fetch_target_ids(
    engine: Engine,
    person_id: int,
    *,
    target_schema: str,
    batch_size: int,
) -> dict[str, set[int]]:
    """Read the patient's already-installed target ids; existing ids are reuse, never overwrite."""
    schema = _validate_schema(target_schema)
    probes = {
        "person": f"SELECT person_id FROM {schema}.person WHERE person_id = :person_id",
        "visit_occurrence": (
            f"SELECT visit_occurrence_id FROM {schema}.visit_occurrence "
            f"WHERE person_id = :person_id"
        ),
        "visit_detail": (
            f"SELECT visit_detail_id FROM {schema}.visit_detail WHERE person_id = :person_id"
        ),
        "condition_occurrence": (
            f"SELECT condition_occurrence_id FROM {schema}.condition_occurrence "
            f"WHERE person_id = :person_id"
        ),
    }
    collected: dict[str, set[int]] = {}
    with read_only_connection(engine) as connection:
        for name, statement in probes.items():
            frame = fetch_dataframe(
                connection,
                text(statement).bindparams(person_id=person_id),
                batch_size=batch_size,
            )
            collected[name] = {
                parsed
                for parsed in (parse_integer(value) for value in frame.iloc[:, 0].tolist())
                if parsed is not None
            }
    return collected


def _fetch_patient_cases(
    engine: Engine,
    person_id: int,
    *,
    source_schema: str,
    batch_size: int,
) -> pd.DataFrame:
    """One bounded, targeted read of every case row the patient carries."""
    schema = _validate_schema(source_schema)
    statement = text(
        f"SELECT fa.fallid AS case_id, fa.falltyp AS case_type "
        f"FROM {schema}.fall fa WHERE fa.persnr = :person_id ORDER BY fa.fallid"
    )
    with read_only_connection(engine) as connection:
        return fetch_dataframe(
            connection,
            statement.bindparams(person_id=person_id),
            batch_size=batch_size,
            row_limit=MAX_CASES_PER_PATIENT,
        )


def _person_report(
    engine: Engine,
    person_id: int,
    context: "RunContext",
    target_ids: dict[str, set[int]],
    report: dict[str, Any],
) -> bool:
    """Stage 1 (PERSON): reuse the shared pipeline.

    Returns True only when the parent PERSON row already exists in the target - that is the
    fact the child stages are gated on. A valid person that is merely load-ready in this same
    dry run is NOT a stored parent.
    """
    table = TableReport()
    frame, quality_records, metrics = _run_person_postgres_pipeline(
        engine,
        source_schema=context.source_schema,
        batch_size=context.batch_size,
        row_limit=1,
        target_schema=context.target_schema,
        selection_mode="all",
        person_ids=[person_id],
        exclude_cancelled=True,
    )
    table.source_found = int(metrics["source_records"])
    rejected = int(metrics["rejected_records"])
    valid = int(metrics["valid_records"])
    person_in_target = person_id in target_ids["person"]
    if valid > 0:
        if person_in_target:
            table.add(STATE_ALREADY_IN_TARGET)
        else:
            table.add(STATE_LOAD_READY)
    if rejected > 0:
        table.buckets[STATE_INVALID] += rejected
    excluded = table.source_found - valid - rejected
    if excluded > 0:
        table.buckets[STATE_EXCLUDED] += excluded
    report["person_quality"] = {
        key: value
        for key, value in metrics.items()
        if isinstance(value, int)
    }
    table.reasons = _top_reasons(quality_records, "quality_issues")
    report["tables"]["person"] = table
    return person_in_target


def _visit_occurrence_report(
    engine: Engine,
    context: "RunContext",
    case_ids: list[int],
    target_ids: dict[str, set[int]],
    person_ok: bool,
    report: dict[str, Any],
) -> ApprovedVisitConceptRules | None:
    """Stage 2: classify the patient's completed cases through the registry-approved rules."""
    table = TableReport()
    rules = context.visit_rules
    if rules is None:
        rules = resolve_approved_visit_concept_rules(
            engine, target_schema=context.target_schema
        ).rules
    report["visit_rules"] = {
        "approved_by": rules.approved_by,
        "approved_at": rules.approved_at.isoformat(),
    }
    resolution = resolve_visit_occurrence_care_site_units(
        engine,
        case_ids=case_ids,
        source_schema=context.source_schema,
        target_schema=context.target_schema,
        batch_size=context.batch_size,
    )
    falls, fall_statuses = extract_visit_occurrence_postgres(
        engine,
        source_schema=context.source_schema,
        batch_size=context.batch_size,
        row_limit=MAX_CASES_PER_PATIENT,
        selection_mode="completed",
        visit_ids=case_ids,
    )
    candidates, status_records = transform_visit_occurrence(
        falls,
        fall_statuses,
        rules=rules,
        care_site_assignments=resolution["assignments"],
    )
    visits, quality_records = validate_visit_occurrence(
        candidates, status_records, rules=rules
    )
    table.source_found = len(falls)
    for row in visits.to_dict(orient="records"):
        visit_id = parse_integer(row.get("visit_occurrence_id"))
        if visit_id is not None and visit_id in target_ids["visit_occurrence"]:
            table.add(STATE_ALREADY_IN_TARGET)
        elif not person_ok:
            table.add(STATE_PENDING)
        else:
            table.add(STATE_LOAD_READY)
    fall_quality = quality_records.loc[quality_records["record_type"] == "fall"]
    for row in fall_quality.to_dict(orient="records"):
        status = str(row.get("record_status"))
        if status == "excluded":
            table.add(STATE_EXCLUDED)
        elif status in {"invalid"}:
            table.add(STATE_INVALID)
        elif status in {"pending_review", "pending_classification"}:
            table.add(STATE_PENDING)
    table.reasons = _top_reasons(fall_quality, "quality_issues")
    log_visit_occurrence_quality_diagnostics(
        quality_records,
        LOGGER,
        visits=visits,
        mapping_status={
            "mapping_mode": "approved",
            "concepts_from": "local_mapping_registry",
            "approved_by": rules.approved_by,
            "approved_at": rules.approved_at.isoformat(),
            "care_site_rule": getattr(resolution["rule"], "rule_id", None),
            "scope": "single_patient",
        },
    )
    report["tables"]["visit_occurrence"] = table
    report["visit_care_site_states"] = dict(resolution["state_summary"])
    return rules


def _visit_detail_report(
    engine: Engine,
    context: "RunContext",
    case_ids: list[int],
    target_ids: dict[str, set[int]],
    person_ok: bool,
    visit_rules: ApprovedVisitConceptRules,
    report: dict[str, Any],
) -> None:
    """Stage 3: attendances inside the signed scope; parents must exist in the target."""
    table = TableReport()
    approved_concepts = context.approved_detail_concepts
    if approved_concepts is None:
        # The shared signed-registry gate; a refusal raises and applies no concept.
        approved_concepts = resolve_approved_visit_detail_concepts(
            engine, target_schema=context.target_schema
        ).approvals
        report["detail_gate"] = {
            "approved_by": getattr(approved_concepts, "approved_by", None),
        }
    _falls, attendance, load_ready, pending, quality_records = _run_visit_detail_pipeline(
        engine,
        source_schema=context.source_schema,
        target_schema=context.target_schema,
        batch_size=context.batch_size,
        row_limit=MAX_ATTENDANCES_PER_PATIENT,
        approved_concepts=approved_concepts,
        care_site_rule=context.care_site_rule,
        fall_ids=case_ids,
        visit_rules=visit_rules,
    )
    table.source_found = len(attendance)
    for row in load_ready.to_dict(orient="records"):
        detail_id = parse_integer(row.get("visit_detail_id"))
        parent_id = parse_integer(row.get("visit_occurrence_id"))
        if detail_id is not None and detail_id in target_ids["visit_detail"]:
            table.add(STATE_ALREADY_IN_TARGET)
        elif parent_id is None or parent_id not in target_ids["visit_occurrence"] or not person_ok:
            # A missing parent is never treated as stored: it stays pending on the parent chain.
            table.add(STATE_PENDING)
        else:
            table.add(STATE_LOAD_READY)
    for _ in pending.itertuples(index=False):
        table.add(STATE_PENDING)
    table.reasons = _top_reasons(quality_records, "quality_issues")
    log_visit_detail_quality_diagnostics(quality_records, LOGGER)
    report["tables"]["visit_detail"] = table


def _care_site_report(
    engine: Engine,
    context: "RunContext",
    case_ids: list[int],
    report: dict[str, Any],
) -> None:
    """Stage 4 (CARE_SITE): reference validation only - there is no CARE_SITE loader here."""
    resolution = resolve_visit_occurrence_care_site_units(
        engine,
        case_ids=case_ids,
        source_schema=context.source_schema,
        target_schema=context.target_schema,
        batch_size=context.batch_size,
    )
    attendance_units = extract_case_attendance_units(
        engine,
        source_schema=context.source_schema,
        case_ids=case_ids,
        batch_size=context.batch_size,
    )
    unit_column = getattr(resolution["rule"], "unit_column", None)
    candidates: set[int] = set()
    if unit_column and unit_column in attendance_units:
        candidates = {
            parsed
            for parsed in (
                parse_integer(value) for value in attendance_units[unit_column].dropna().tolist()
            )
            if parsed is not None and parsed > 0
        }
    found = fetch_care_site_reference_ids(
        engine,
        target_schema=context.target_schema,
        unit_ids=sorted(candidates),
        batch_size=context.batch_size,
    )
    report["care_site"] = {
        "units_referenced": len(candidates),
        "units_in_target": len(found),
        "units_missing_in_target": len(candidates - found),
        "rule": getattr(resolution["rule"], "rule_id", None),
        "states": {
            str(state): int(count)
            for state, count in (
                resolution["state_summary"] or {}
            ).items()
        },
    }


def _condition_report(
    engine: Engine,
    context: "RunContext",
    person_id: int,
    target_ids: dict[str, set[int]],
    report: dict[str, Any],
) -> None:
    """Stage 5: the full approved CONDITION path plus the signed CD-D13 deduplication."""
    table = TableReport()
    config = context.condition_config
    if config is None:
        config = load_condition_mapping_config()
    lookup = context.concept_lookup
    if lookup is None:
        lookup = ConceptLookup(VocabularyRepository(engine, schema=context.target_schema))
    concepts = resolve_approved_condition_concepts(
        engine,
        config=config,
        target_schema=context.target_schema,
        concept_lookup=lookup,
        as_of_date=context.as_of,
    )
    rules = ApprovedConditionRules.from_config(config, concepts)
    report["condition_gate"] = {
        "approved_by": concepts.approved_by,
        "approved_at": concepts.approved_at,
    }

    if context.condition_frames is not None:
        diagnoses, classifications, cases, windows = context.condition_frames
    else:
        diagnoses, classifications, cases, windows = _extract_person_frames(
            engine,
            person_id,
            source_schema=context.source_schema,
            target_schema=context.target_schema,
            batch_size=context.batch_size,
        )
    catalog_years = context.catalog_years
    if catalog_years is None and context.condition_frames is None:
        catalog_years = _resolve_catalog_years(
            engine, source_schema=context.source_schema, batch_size=context.batch_size
        )
    resolver = context.condition_resolver
    if resolver is None:
        repository = VocabularyRepository(engine, schema=context.target_schema)
        analyzer = ConditionConceptAnalyzer(
            ConceptMapper(repository, lookup=lookup), repository=repository, as_of=context.as_of
        )
        resolver = ConditionCodeResolver.from_config(analyzer, config, as_of=context.as_of)
    title_states = context.title_states
    if title_states is None and context.condition_frames is None:
        title_states = _title_states_for_rows(
            engine,
            diagnoses,
            rules,
            source_schema=context.source_schema,
            batch_size=context.batch_size,
        )

    candidates = transform_condition_occurrence(
        classifications,
        diagnoses,
        cases,
        windows,
        resolver,
        rules=rules,
        title_states=title_states or {},
        catalog_years=catalog_years,
        as_of=context.as_of,
    )
    table.source_found = len(classifications)
    dedup_summary: dict[str, int] = {}
    decision = deduplication_decision(config)
    if decision is not None and decision.enabled:
        candidates = apply_cd_d13_selection(
            candidates,
            decision=decision,
            already_loaded_keys=target_ids["condition_occurrence"],
        )
        states = candidates.get("_dedup_state", pd.Series(dtype=object)).dropna()
        dedup_summary = {
            "selected": int((states == DEDUP_STATE_SELECTED).sum()),
            "superseded": int((states == DEDUP_STATE_SUPERSEDED).sum()),
            "grandfathered": int((states == DEDUP_STATE_GRANDFATHERED).sum()),
            "conflicting": int((states == DEDUP_STATE_CONFLICTING).sum()),
        }
    report["deduplication"] = dedup_summary

    outcome = validate_condition_candidates(
        candidates, approved_concepts=concepts, concept_lookup=lookup
    )
    for row in outcome.load_ready.to_dict(orient="records"):
        candidate_id = parse_integer(row.get("condition_occurrence_id"))
        if candidate_id is not None and candidate_id in target_ids["condition_occurrence"]:
            table.add(STATE_ALREADY_IN_TARGET)
        else:
            table.add(STATE_LOAD_READY)
    for _ in outcome.pending.itertuples(index=False):
        table.add(STATE_PENDING)
    for _ in outcome.excluded.itertuples(index=False):
        table.add(STATE_EXCLUDED)
    for _ in outcome.rejected.itertuples(index=False):
        table.add(STATE_INVALID)
    if not outcome.pending.empty and "_dq_reason" in outcome.pending:
        table.reasons = _top_reasons(outcome.pending, "_dq_reason")
    elif not outcome.excluded.empty and "_dq_reason" in outcome.excluded:
        table.reasons = _top_reasons(outcome.excluded, "_dq_reason")
    log_condition_quality_diagnostics(
        outcome,
        candidates,
        LOGGER,
        load_result=None,
        resolver_report=resolver.as_report(),
    )
    report["tables"]["condition_occurrence"] = table


@dataclass(frozen=True)
class RunContext:
    """Run parameters plus the synthetic-test injection points (production leaves them None)."""

    source_schema: str
    target_schema: str
    batch_size: int
    care_site_rule: str
    as_of: date | None = None
    visit_rules: ApprovedVisitConceptRules | None = None
    approved_detail_concepts: ApprovedVisitDetailConcepts | None = None
    condition_config: dict[str, Any] | None = None
    concept_lookup: Any | None = None
    condition_resolver: ConditionCodeResolver | None = None
    condition_frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame] | None = None
    catalog_years: dict[int, int] | None = None
    title_states: dict[tuple[str, int], str] | None = None
    target_ids: dict[str, set[int]] | None = None


def run_single_patient_omop_dry_run(
    engine: Engine,
    person_id: object,
    *,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    as_of: date | None = None,
    visit_rules: ApprovedVisitConceptRules | None = None,
    approved_detail_concepts: ApprovedVisitDetailConcepts | None = None,
    condition_config: dict[str, Any] | None = None,
    concept_lookup: Any | None = None,
    condition_resolver: ConditionCodeResolver | None = None,
    condition_frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame] | None = None,
    catalog_years: dict[int, int] | None = None,
    title_states: dict[tuple[str, int], str] | None = None,
    target_ids: dict[str, set[int]] | None = None,
) -> dict[str, Any]:
    """Prepare every dependent record of ONE patient for all five tables; never write."""
    pid = validate_single_person_id(person_id)
    care_site_rule = resolve_care_site_rule(care_site_rule)
    context = RunContext(
        source_schema=source_schema,
        target_schema=target_schema,
        batch_size=batch_size,
        care_site_rule=care_site_rule,
        as_of=as_of,
        visit_rules=visit_rules,
        approved_detail_concepts=approved_detail_concepts,
        condition_config=condition_config,
        concept_lookup=concept_lookup,
        condition_resolver=condition_resolver,
        condition_frames=condition_frames,
        catalog_years=catalog_years,
        title_states=title_states,
        target_ids=target_ids,
    )
    report: dict[str, Any] = {"tables": {}, "stages": {}}

    if context.target_ids is not None:
        target_ids_resolved = context.target_ids
    else:
        target_ids_resolved = _fetch_target_ids(
            engine, pid, target_schema=target_schema, batch_size=batch_size
        )

    stage_errors: dict[str, str] = {}

    def _stage(name: str, action: Any) -> Any:
        try:
            outcome = action()
        except (ValueError, SQLAlchemyError, OSError) as exc:
            LOGGER.error(
                "single-patient stage %s refused/failed (%s): no concepts applied where relevant",
                name,
                type(exc).__name__,
            )
            LOGGER.debug("stage %s traceback", name, exc_info=True)
            stage_errors[name] = type(exc).__name__
            report["stages"][name] = "failed"
            return None
        report["stages"][name] = "ok"
        return outcome

    person_ok = bool(
        _stage(
            "person",
            lambda: _person_report(engine, pid, context, target_ids_resolved, report),
        )
    )

    cases = _stage("scope", lambda: _fetch_patient_cases(
        engine, pid, source_schema=source_schema, batch_size=batch_size
    ))
    case_frame = cases if cases is not None else pd.DataFrame(columns=["case_id", "case_type"])
    case_ids = [
        parsed
        for parsed in (parse_integer(value) for value in case_frame.get("case_id", pd.Series(dtype=object)))
        if parsed is not None
    ]
    completed_case_ids = [
        parsed
        for parsed in (
            parse_integer(value)
            for value in case_frame.loc[
                case_frame["case_type"] == COMPLETED_CASE_TYPE, "case_id"
            ].tolist()
        )
        if parsed is not None
    ] if "case_type" in case_frame else []

    visit_rules = _stage(
        "visit_occurrence",
        lambda: _visit_occurrence_report(
            engine, context, case_ids, target_ids_resolved, person_ok, report
        ),
    )
    if visit_rules is None and "visit_occurrence" not in stage_errors:
        stage_errors["visit_occurrence"] = "no_rules_resolved"
        report["stages"]["visit_occurrence"] = "failed"
    if visit_rules is not None:
        _stage(
            "visit_detail",
            lambda: _visit_detail_report(
                engine, context, completed_case_ids, target_ids_resolved, person_ok,
                visit_rules, report,
            ),
        )
    _stage("care_site", lambda: _care_site_report(engine, context, case_ids, report))
    _stage(
        "condition_occurrence",
        lambda: _condition_report(engine, context, pid, target_ids_resolved, report),
    )

    report["scope"] = {
        "person_found": int(report["tables"].get("person", TableReport()).source_found),
        "cases_found": len(case_ids),
        "cases_completed": len(completed_case_ids),
        "attendances_found": int(report["tables"].get("visit_detail", TableReport()).source_found),
        "classifications_found": int(
            report["tables"].get("condition_occurrence", TableReport()).source_found
        ),
    }
    report["stage_errors"] = stage_errors
    _log_summary(report)
    return report


def _log_summary(report: dict[str, Any]) -> None:
    scope = report["scope"]
    LOGGER.info(
        "SINGLE_PATIENT OMOP scope: person_found=%d cases_found=%d cases_completed=%d "
        "attendances_found=%d classifications_found=%d",
        scope["person_found"],
        scope["cases_found"],
        scope["cases_completed"],
        scope["attendances_found"],
        scope["classifications_found"],
    )
    order = ("person", "visit_occurrence", "visit_detail", "condition_occurrence")
    for table in order:
        table_report = report["tables"].get(table)
        if table_report is not None:
            LOGGER.info(table_report.as_line(table))
    care_site = report.get("care_site")
    if care_site is not None:
        LOGGER.info(
            "SINGLE_PATIENT OMOP DQ table=care_site units_referenced=%d units_in_target=%d "
            "units_missing_in_target=%d rule=%s (identity mapping; no loader exists by design)",
            care_site["units_referenced"],
            care_site["units_in_target"],
            care_site["units_missing_in_target"],
            care_site["rule"],
        )
    dedup = report.get("deduplication")
    if dedup:
        LOGGER.info(
            "SINGLE_PATIENT OMOP DQ cd_d13 selected=%d superseded=%d grandfathered=%d "
            "conflicting=%d (grandfathered groups are already in the target and never re-inserted)",
            dedup["selected"],
            dedup["superseded"],
            dedup["grandfathered"],
            dedup["conflicting"],
        )
    failures = ", ".join(f"{stage}={error}" for stage, error in report["stage_errors"].items()) or "none"
    LOGGER.info(
        "SINGLE_PATIENT OMOP dry-run conclusion: stages=%s failed_stages=%s writes=0 - "
        "this runner has no execute path; every load_ready row still needs its own named "
        "single-record authorization through the guarded loaders",
        report["stages"],
        failures,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--person-id",
        type=int,
        required=True,
        help="One ORBIS patient number (persnr); the scope of the whole run.",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--care-site-rule",
        default=CARE_SITE_RULE_DEFAULT,
        help=(
            "Organization level for the VISIT_DETAIL care_site_id: station_then_department "
            "(default, decision CS-D2), none, station, or department."
        ),
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    try:
        care_site_rule = resolve_care_site_rule(args.care_site_rule)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            report = run_single_patient_omop_dry_run(
                engine,
                args.person_id,
                source_schema=settings.source_schema,
                target_schema=settings.target_schema,
                batch_size=args.batch_size,
                care_site_rule=care_site_rule,
            )
    except (OSError, ValueError, SQLAlchemyError) as exc:
        LOGGER.error("single-patient OMOP dry run failed (%s)", type(exc).__name__)
        return 1
    return 1 if report["stage_errors"] else 0


if __name__ == "__main__":
    sys.exit(main())

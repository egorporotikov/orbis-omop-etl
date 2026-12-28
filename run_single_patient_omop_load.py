"""Single-patient OMOP load: one ORBIS patient, all five OMOP tables.

Decision of 2026-12-23 (Option B): exactly one ``--person-id`` selects a patient and this runner
prepares every dependent record for PERSON, VISIT_OCCURRENCE, VISIT_DETAIL, CARE_SITE (reference
validation only) and CONDITION_OCCURRENCE, in strict parent-first order. The DEFAULT is and
stays a read-only dry-run. The only write path is the guarded single-patient write mode
(``--execute`` AND ``--authorize-single-patient-omop-load``, plan
``docs/single_patient_omop_load_write_plan.md``): one PostgreSQL transaction per patient, inserts
only through the existing guarded loaders, rollback on any mandatory error, no bulk, never an
update of an existing row. Every execution needs the owner's own named per-patient authorization.

Reuse is the rule (AGENTS.md mapping discipline): the runner contains no extraction, mapping,
transformation or validation logic of its own. Every stage delegates to the existing shared
components - the PERSON pipeline, the VISIT_OCCURRENCE aggregate pipeline (registry-approved
rules), the VISIT_DETAIL pipeline (signed concept pair from the shared registry), the CS-D9
care-site resolution, and the CONDITION approved path with its mandatory title gate and the
signed CD-D13 deduplication including grandfathering.

Safety properties, each asserted by ``tests/test_single_patient_omop_load.py`` and
``tests/test_single_patient_omop_write.py``:

* dry-run by construction (default): every database access of the read phase goes through
  ``read_only_connection``; the write mode only inserts through the four guarded loaders
  (``load/``), never with raw SQL and never with UPDATE/DELETE/MERGE;
* one transaction per patient: any conflict, missing reference or constraint violation rolls
  back the WHOLE patient (no partial success); a transaction-scoped advisory lock serializes
  parallel writes of the same patient chain;
* every candidate row is classified into exactly one of ``already_in_target``, ``load_ready``,
  ``pending``, ``excluded``, ``invalid`` - a missing parent is ``pending`` and is NEVER treated
  as already stored; excluded/invalid rows never reach a loader; inside the write transaction
  only PARENT EXISTENCE is re-judged against the same transaction's fresh view (a parent this
  run inserted earlier satisfies it, parent-first), while every other gate - approval, title
  gate, CD-D5, dates, CD-D13 - re-runs unchanged and keeps blocking anything it blocks;
* the write work set is re-derived on FRESH target ids inside the transaction, including the
  CD-D13 grandfathering - a stale dry-run view is never authoritative;
* mapping refusals (unsigned/revoked approval) fail the stage and apply no concept; a failed
  stage refuses the whole write; pending mappings are never auto-approved;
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
from sqlalchemy.engine import Connection, Engine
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
from load.condition_occurrence_load import load_condition_occurrence
from load.person_load import load_person
from load.visit_detail_load import load_visit_detail
from load.visit_occurrence_load import load_visit_occurrence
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
from shared.person_identifier import normalize_person_integer
from shared.visit_care_site_resolution import resolve_visit_occurrence_care_site_units
from shared.visit_detail_mapping import resolve_approved_visit_detail_concepts
from shared.visit_occurrence_mapping import resolve_approved_visit_concept_rules
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository
from transform.condition_occurrence_transform import (
    OMOP_CONDITION_OCCURRENCE_COLUMNS,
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
    connection: Connection | None = None,
) -> dict[str, set[int]]:
    """Read the patient's already-installed target ids; existing ids are reuse, never overwrite.

    With ``connection`` the ids are read on that (write) transaction - the fresh in-transaction
    view the write work set is re-derived from.
    """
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

    def _collect(target_connection: Connection) -> dict[str, set[int]]:
        # Deliberately NOT fetch_dataframe: that streams through a server-side cursor
        # (stream_results), and on PostgreSQL such an option on the WRITE transaction's
        # connection would poison every later INSERT on the same connection (DECLARE CURSOR
        # FOR INSERT). These probes are patient-scoped and small, so a plain execute is both
        # cheaper and safe inside the write transaction.
        collected: dict[str, set[int]] = {}
        for name, statement in probes.items():
            result = target_connection.execute(text(statement).bindparams(person_id=person_id))
            collected[name] = {
                parsed
                for parsed in (parse_integer(row[0]) for row in result)
                if parsed is not None
            }
        return collected

    if connection is not None:
        return _collect(connection)
    with read_only_connection(engine) as read_connection:
        return _collect(read_connection)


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
    collect: dict[str, Any] | None = None,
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
    if collect is not None:
        collect["person_frame"] = frame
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
    collect: dict[str, Any] | None = None,
    run_state: dict[str, Any] | None = None,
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
    if run_state is not None:
        # Phase 2B: one dry-run invocation resolves CS-D9 once. The care-site stage sees the
        # identical inputs (same engine/case ids/schemas, READ ONLY throughout) and would
        # recompute the identical result; its output is reference reporting only.
        run_state["visit_care_site_resolution"] = resolution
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
    if collect is not None:
        collect["visit_frame"] = visits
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
    collect: dict[str, Any] | None = None,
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
    if collect is not None:
        collect["detail_frame"] = load_ready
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
    cached_resolution: dict[str, Any] | None = None,
) -> None:
    """Stage 4 (CARE_SITE): reference validation only - there is no CARE_SITE loader here."""
    resolution = cached_resolution or resolve_visit_occurrence_care_site_units(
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
    collect: dict[str, Any] | None = None,
) -> None:
    """Stage 5: the full approved CONDITION path plus the signed CD-D13 deduplication."""
    table = TableReport()
    config = context.condition_config
    if config is None:
        config = load_condition_mapping_config()
    lookup = context.concept_lookup
    if lookup is None:
        lookup = ConceptLookup(VocabularyRepository(engine, schema=context.target_schema))
    concepts = context.condition_concepts
    if concepts is None:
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
    if collect is not None:
        collect["condition_candidates"] = candidates
        collect["condition_concepts"] = concepts
        collect["condition_lookup"] = lookup
        collect["condition_config"] = config
        # the exact transform inputs, so the write phase can re-derive candidates against the
        # fresh in-transaction target view instead of trusting the read-phase snapshot
        collect["condition_transform_inputs"] = {
            "classifications": classifications,
            "diagnoses": diagnoses,
            "cases": cases,
            "windows": windows,
            "resolver": resolver,
            "title_states": title_states or {},
            "catalog_years": catalog_years,
            "as_of": context.as_of,
        }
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
    in_target = target_ids["condition_occurrence"]
    for row in outcome.load_ready.to_dict(orient="records"):
        candidate_id = parse_integer(row.get("condition_occurrence_id"))
        if candidate_id is not None and candidate_id in in_target:
            table.add(STATE_ALREADY_IN_TARGET)
        else:
            table.add(STATE_LOAD_READY)
    for _ in outcome.pending.itertuples(index=False):
        table.add(STATE_PENDING)
    # A CD-D13 grandfathered group is in the target BECAUSE one of its own candidate rows was
    # loaded before. That row is honestly already_in_target, not a missing candidate; the
    # grandfathering view stays visible in the CD-D13 DQ line (excluded_reason counts).
    excluded_frame = outcome.excluded
    if len(excluded_frame):
        if "condition_occurrence_id" in excluded_frame:
            already_mask = excluded_frame["condition_occurrence_id"].map(
                lambda value: (parse_integer(value) or -1) in in_target
            )
        else:
            already_mask = pd.Series(False, index=excluded_frame.index)
        table.buckets[STATE_ALREADY_IN_TARGET] += int(already_mask.sum())
        excluded_frame = excluded_frame.loc[~already_mask]
    table.buckets[STATE_EXCLUDED] += int(len(excluded_frame))
    for _ in outcome.rejected.itertuples(index=False):
        table.add(STATE_INVALID)
    if not outcome.pending.empty and "_dq_reason" in outcome.pending:
        table.reasons = _top_reasons(outcome.pending, "_dq_reason")
    elif not excluded_frame.empty and "_dq_reason" in excluded_frame:
        table.reasons = _top_reasons(excluded_frame, "_dq_reason")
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
    condition_concepts: Any | None = None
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
    condition_concepts: Any | None = None,
    condition_frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame] | None = None,
    catalog_years: dict[int, int] | None = None,
    title_states: dict[tuple[str, int], str] | None = None,
    target_ids: dict[str, set[int]] | None = None,
    collect: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Prepare every dependent record of ONE patient for all five tables; never write.

    ``collect`` (write mode internal) receives the validated work frames of each stage; the
    read-only path never passes it and writes nothing in either case.
    """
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
        condition_concepts=condition_concepts,
        condition_frames=condition_frames,
        catalog_years=catalog_years,
        title_states=title_states,
        target_ids=target_ids,
    )
    report: dict[str, Any] = {"tables": {}, "stages": {}}
    run_state: dict[str, Any] = {}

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
            lambda: _person_report(engine, pid, context, target_ids_resolved, report, collect),
        )
    )
    if collect is not None:
        collect["person_ok"] = person_ok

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
            engine, context, case_ids, target_ids_resolved, person_ok, report, collect, run_state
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
                visit_rules, report, collect,
            ),
        )
    _stage(
        "care_site",
        lambda: _care_site_report(
            engine, context, case_ids, report,
            cached_resolution=run_state.get("visit_care_site_resolution"),
        ),
    )
    _stage(
        "condition_occurrence",
        lambda: _condition_report(engine, context, pid, target_ids_resolved, report, collect),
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
        "SINGLE_PATIENT OMOP dry-run conclusion: stages=%s failed_stages=%s writes=0 - the "
        "dry-run is the default; writing needs --execute AND --authorize-single-patient-omop-load "
        "plus the owner's named per-patient authorization through the guarded loaders",
        report["stages"],
        failures,
    )


PATIENT_WRITE_LOCK_NAMESPACE = 202612230
WRITE_STAGE_ORDER = ("person", "visit_occurrence", "visit_detail", "condition_occurrence")


def validate_write_request(execute: bool, authorized: bool) -> None:
    """The double-flag watch of the single-patient write mode; refusals never reach a database."""
    if execute and not authorized:
        raise ValueError(
            "--execute requires --authorize-single-patient-omop-load: every single-patient "
            "write needs its own named authorization (plan single_patient_omop_load_write_plan)"
        )
    if authorized and not execute:
        raise ValueError(
            "--authorize-single-patient-omop-load only takes effect together with --execute; "
            "the dry-run stays the default"
        )


def _acquire_patient_xact_lock(connection: Connection, person_id: int) -> None:
    """Serialize parallel single-patient writes on PostgreSQL.

    A transaction-scoped advisory lock on (namespace, person_id): a second concurrent writer of
    the same patient blocks until this transaction ends and then re-derives its work set from
    the fresh target state (idempotent skip). Non-PostgreSQL dialects (synthetic tests) no-op.
    """
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, :patient_id)"),
            {"namespace": PATIENT_WRITE_LOCK_NAMESPACE, "patient_id": int(person_id)},
        )


def _existing_conflict_count(result: Any) -> int:
    value = getattr(result, "existing_id_conflicts", None)
    if value is None:
        value = getattr(result, "existing_rows", 0)
    return int(value)


def _new_ids_only(frame: pd.DataFrame | None, id_column: str, known: set[int]) -> pd.DataFrame:
    if frame is None or len(frame) == 0 or id_column not in frame:
        return pd.DataFrame(columns=[] if frame is None else list(frame.columns))
    identifiers = frame[id_column].map(parse_integer)
    return frame.loc[~identifiers.isin(known)]


def _default_load_hooks(
    condition_concepts: Any, concept_lookup: Any
) -> dict[str, Any]:
    """The real write seams: only the four existing guarded loaders, on the shared connection."""

    def person_hook(engine: Engine, frame: pd.DataFrame, *, connection: Connection,
                    target_schema: str):
        return load_person(
            engine, frame, target_schema=target_schema, execute=True, connection=connection
        )

    def visits_hook(engine: Engine, frame: pd.DataFrame, *, connection: Connection,
                    target_schema: str):
        return load_visit_occurrence(
            engine, frame, target_schema=target_schema, execute=True, connection=connection
        )

    def details_hook(engine: Engine, frame: pd.DataFrame, *, connection: Connection,
                     target_schema: str):
        return load_visit_detail(
            engine, frame, target_schema=target_schema, execute=True, connection=connection
        )

    def conditions_hook(engine: Engine, frame: pd.DataFrame, *, connection: Connection,
                        target_schema: str):
        return load_condition_occurrence(
            engine, frame, approved_concepts=condition_concepts, target_schema=target_schema,
            execute=True, concept_lookup=concept_lookup, connection=connection,
        )

    return {
        "person": person_hook,
        "visit_occurrence": visits_hook,
        "visit_detail": details_hook,
        "condition_occurrence": conditions_hook,
    }


def _rebase_case_target_flags(
    cases: pd.DataFrame | None, fresh_person: set[int], fresh_visits: set[int]
) -> pd.DataFrame | None:
    """Re-derive the frozen target-existence flags of the cases frame from a fresh target view.

    The extractor froze ``person_in_target``/``visit_in_target`` at read time. Inside the write
    transaction a person or parent visit inserted by this very run is visible on the same
    connection (PostgreSQL and SQLite alike), so the flags must follow the same view before the
    condition transform is re-derived. Existence only - never a concept, never a mapping.
    """
    if cases is None or len(cases) == 0:
        return cases
    frame = cases.copy()

    def _flags(source_column: str, allowed: set[int]) -> list[bool]:
        if source_column not in frame:
            return [False] * len(frame)

        def _present(value: object) -> bool:
            try:
                normalized = normalize_person_integer(value, "target_existence_flag")
            except ValueError:
                return False
            return normalized is not None and normalized in allowed

        return [_present(value) for value in frame[source_column].tolist()]

    frame["person_in_target"] = _flags("person_source_id", fresh_person)
    frame["visit_in_target"] = _flags("case_id", fresh_visits)
    return frame


def _build_write_work(
    person_id: int,
    collect: dict[str, Any],
    fresh: dict[str, set[int]],
) -> dict[str, pd.DataFrame]:
    """Re-derive the load_ready work set on the FRESH in-transaction target view.

    Only rows the read phase classified load_ready may ever be written - validator-pending,
    excluded and invalid rows never reach a loader, in this run or any other. Nothing from the
    read phase is trusted for existence: own ids already present are skipped (resume), CD-D13
    grandfathering is re-measured with fresh condition ids, and every child row keeps its parent
    requirement. A parent that the fresh view does see - including one this very transaction
    inserted moments earlier (own uncommitted inserts are visible on the same connection) -
    legitimately satisfies that requirement, so parents are promoted by their own inserts here;
    a parent that stays absent keeps the child pending for the next run.
    """
    work: dict[str, pd.DataFrame] = {}

    person_frame = collect.get("person_frame")
    if person_frame is None or person_id in fresh["person"]:
        person_work = pd.DataFrame(columns=list(person_frame.columns) if person_frame is not None else [])
    else:
        person_work = _new_ids_only(person_frame, "person_id", fresh["person"])
    work["person"] = person_work

    # Children were only classified load_ready with their parent requirement still enforced here;
    # the fresh view decides - a person inserted by this transaction satisfies VISIT_OCCURRENCE.
    person_ok = person_id in fresh["person"]
    visit_work = _new_ids_only(
        collect.get("visit_frame"), "visit_occurrence_id", fresh["visit_occurrence"]
    ) if person_ok else pd.DataFrame(columns=[])
    work["visit_occurrence"] = visit_work

    allowed_parents = set(fresh["visit_occurrence"])

    detail_work = _new_ids_only(
        collect.get("detail_frame"), "visit_detail_id", fresh["visit_detail"]
    )
    if len(detail_work) and "visit_occurrence_id" in detail_work:
        parents = detail_work["visit_occurrence_id"].map(parse_integer)
        detail_work = detail_work.loc[parents.isin(allowed_parents)]
    work["visit_detail"] = detail_work

    work["condition_occurrence"] = _condition_work(collect, fresh)
    return work


def _condition_work(collect: dict[str, Any], fresh: dict[str, set[int]]) -> pd.DataFrame:
    candidates = collect.get("condition_candidates")
    if candidates is None or len(candidates) == 0:
        return pd.DataFrame(columns=[])
    inputs = collect.get("condition_transform_inputs")
    if inputs is not None:
        # re-derive against the fresh view: a person/parent visit this transaction inserted
        # satisfies _person_state/_visit_state; every other gate re-runs unchanged
        cases = _rebase_case_target_flags(
            inputs["cases"], fresh["person"], fresh["visit_occurrence"]
        )
        rules = ApprovedConditionRules.from_config(
            collect["condition_config"], collect["condition_concepts"]
        )
        candidates = transform_condition_occurrence(
            inputs["classifications"],
            inputs["diagnoses"],
            cases,
            inputs["windows"],
            inputs["resolver"],
            rules=rules,
            title_states=inputs["title_states"],
            catalog_years=inputs["catalog_years"],
            as_of=inputs["as_of"],
        )
    decision = deduplication_decision(collect["condition_config"])
    if decision is not None and decision.enabled:
        candidates = apply_cd_d13_selection(
            candidates, decision=decision, already_loaded_keys=fresh["condition_occurrence"]
        )
    outcome = validate_condition_candidates(
        candidates,
        approved_concepts=collect["condition_concepts"],
        concept_lookup=collect["condition_lookup"],
    )
    work = _new_ids_only(
        outcome.load_ready, "condition_occurrence_id", fresh["condition_occurrence"]
    )
    if len(work) and "visit_occurrence_id" in work:
        parents = work["visit_occurrence_id"].map(parse_integer)
        work = work.loc[parents.isin(set(fresh["visit_occurrence"]))]
    if len(work):
        # the loader takes exactly the installed 16-column contract (single-load precedent)
        work = work.loc[:, list(OMOP_CONDITION_OCCURRENCE_COLUMNS)]
    return work


def run_single_patient_omop_write(
    engine: Engine,
    person_id: object,
    *,
    authorized: bool,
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
    patient_lock=_acquire_patient_xact_lock,
    fresh_target_ids=None,
    load_hooks=None,
) -> dict[str, Any]:
    """ONE patient, ONE transaction, parent-first; inserts only via the guarded loaders.

    Phase 1 is the unchanged read-only classification (plus frame collection). Phase 2 opens a
    single transaction: advisory patient lock, fresh target ids, re-derived work set, then
    PERSON -> VISIT_OCCURRENCE -> VISIT_DETAIL -> CONDITION_OCCURRENCE. Any conflict, missing
    reference, constraint violation or loader guard rolls the whole patient back - no partial
    success, never an update of an existing row. A failed read-phase stage refuses the write.
    """
    validate_write_request(True, authorized)
    collect: dict[str, Any] = {}
    report = run_single_patient_omop_dry_run(
        engine,
        person_id,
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
        collect=collect,
    )
    pid = validate_single_person_id(person_id)
    write: dict[str, Any] = {"status": "noop", "loaded": {}, "error": None}
    report["write"] = write

    if report["stage_errors"]:
        write["status"] = "refused"
        LOGGER.error(
            "SINGLE_PATIENT OMOP write REFUSED: read-phase stages failed (%s); "
            "no transaction opened, writes=0",
            ", ".join(sorted(report["stage_errors"])),
        )
        return report

    try:
        with engine.begin() as connection:
            patient_lock(connection, pid)

            def _fresh_view() -> dict[str, set[int]]:
                if fresh_target_ids is not None:
                    return fresh_target_ids(
                        engine, pid, connection=connection,
                        target_schema=target_schema, batch_size=batch_size,
                    )
                return _fetch_target_ids(
                    engine, pid, target_schema=target_schema,
                    batch_size=batch_size, connection=connection,
                )

            fresh = _fresh_view()
            work = _build_write_work(pid, collect, fresh)
            hooks = load_hooks or _default_load_hooks(
                collect.get("condition_concepts"), collect.get("condition_lookup")
            )
            for stage in WRITE_STAGE_ORDER:
                frame = work[stage]
                if frame is None or len(frame) == 0:
                    continue
                result = hooks[stage](
                    engine, frame, connection=connection, target_schema=target_schema
                )
                conflicts = _existing_conflict_count(result)
                if conflicts:
                    raise ValueError(
                        f"single-patient write id conflict on {stage}: an existing target id "
                        "appeared after the fresh read - never an update, whole patient rolled back"
                    )
                write["loaded"][stage] = int(result.loaded_rows)
                if stage in {"person", "visit_occurrence"}:
                    # parent-first promotion inside the same transaction: a stage's own inserts
                    # are visible on this connection (PostgreSQL and SQLite alike), so children
                    # that only waited on exactly these parent rows become writable now. The
                    # work set is re-derived from the refreshed view - classification, concept
                    # gates and CD-D13 re-run unchanged, nothing else changes state.
                    fresh = _fresh_view()
                    rebuilt = _build_write_work(pid, collect, fresh)
                    for later in WRITE_STAGE_ORDER[WRITE_STAGE_ORDER.index(stage) + 1:]:
                        work[later] = rebuilt[later]
    except Exception as exc:
        write["status"] = "rolled_back"
        write["error"] = type(exc).__name__
        LOGGER.error(
            "SINGLE_PATIENT OMOP write ROLLED BACK: whole patient transaction undone (%s); "
            "existing rows were never modified",
            type(exc).__name__,
        )
        LOGGER.debug("write rollback traceback", exc_info=True)
        write["loaded"] = {stage: 0 for stage in write["loaded"]}
        _log_write_summary(report)
        return report

    if not any(write["loaded"].values()):
        write["status"] = "noop"
    else:
        write["status"] = "committed"
    _log_write_summary(report)
    return report


def _log_write_summary(report: dict[str, Any]) -> None:
    write = report["write"]
    parts = " ".join(
        f"{stage}_loaded={write['loaded'].get(stage, 0)}" for stage in WRITE_STAGE_ORDER
    )
    error = f" error={write['error']}" if write["error"] else ""
    LOGGER.info(
        "SINGLE_PATIENT OMOP write conclusion: status=%s %s%s - one transaction per patient, "
        "existing rows are never modified, every execution needs its own named authorization",
        write["status"],
        parts,
        error,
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
    parser.add_argument(
        "--execute",
        action="store_true",
        help=(
            "Write mode for this ONE patient: one transaction, parent-first, inserts only "
            "through the guarded loaders. Requires --authorize-single-patient-omop-load; "
            "without both flags the run stays a read-only dry-run."
        ),
    )
    parser.add_argument(
        "--authorize-single-patient-omop-load",
        action="store_true",
        help=(
            "The owner's named authorization for this one patient's write (one documented "
            "decision per patient; never a bulk switch)."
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
        validate_write_request(args.execute, args.authorize_single_patient_omop_load)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        care_site_rule = resolve_care_site_rule(args.care_site_rule)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            if args.execute:
                report = run_single_patient_omop_write(
                    engine,
                    args.person_id,
                    authorized=True,
                    source_schema=settings.source_schema,
                    target_schema=settings.target_schema,
                    batch_size=args.batch_size,
                    care_site_rule=care_site_rule,
                )
            else:
                report = run_single_patient_omop_dry_run(
                    engine,
                    args.person_id,
                    source_schema=settings.source_schema,
                    target_schema=settings.target_schema,
                    batch_size=args.batch_size,
                    care_site_rule=care_site_rule,
                )
    except (OSError, ValueError, SQLAlchemyError) as exc:
        LOGGER.error("single-patient OMOP run failed (%s)", type(exc).__name__)
        return 1
    write_status = report.get("write", {}).get("status")
    if report["stage_errors"] or write_status in {"refused", "rolled_back"}:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Controlled single-patient end-to-end integration workflow, read-only by construction.

The stages walk the full dependency chain for exactly one ORBIS patient:

    ORBIS PERSON -> OMOP PERSON -> OMOP VISIT_OCCURRENCE -> OMOP VISIT_DETAIL -> OMOP CARE_SITE

Every stage reuses the existing runners, loaders, column contracts and the shared vocabulary
mapping engine; this module adds no transformation, no mapping and no write path of its own.
It exposes no ``--execute``, no authorization flag and no record-id flag, so it cannot write:
the guarded single-record loads stay in ``run_person_postgres_etl.py``,
``run_visit_occurrence_postgres_etl.py`` and ``run_visit_detail_postgres_etl.py`` with their
existing guards, including the reviewer-supplied VISIT_DETAIL concept pair.

Output is aggregate-only. Candidate selection reports counts and booleans, never patient
identifiers, source codes or row values. The selected identifiers are only ever stored, never
printed, and then only in a file inside ``data/output`` when the operator asks for one.

Because no stage writes, a candidate whose PERSON row is not in the target yet stops the chain
by design: the later stages report ``blocked`` with the missing parent reference instead of
claiming a foreign key was verified.
"""

import argparse
import json
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import MetaData, Table, exists, func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import PROJECT_ROOT, load_settings
from extract.care_site_postgres_extract import extract_target_care_sites
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    read_only_connection,
    validate_extraction_limits,
)
from run_person_postgres_etl import run_person_postgres_single_patient_load
from run_visit_detail_postgres_etl import (
    approval_flag_values,
    build_approved_concepts,
    run_visit_detail_end_to_end_dry_run,
)
from run_visit_occurrence_postgres_etl import run_visit_occurrence_end_to_end_dry_run
from shared.db_engine import database_engine
from shared.person_constants import EARLIEST_VALID_PERSON_BIRTH_DATE
from shared.person_identifier import normalize_person_identifier
from shared.visit_detail_mapping import (
    MAPPING_MODE_APPROVED,
    MAPPING_MODE_SHADOW,
    create_visit_detail_catalog_resolver,
    describe_adapter_blockers,
    load_visit_detail_mapping_config,
    resolve_approved_visit_detail_concepts,
    resolve_mapping_mode,
    summarize_visit_detail_mapping_shadow,
)
from shared.visit_occurrence_mapping import (
    VISIT_CONCEPT_ROLE,
    VISIT_TYPE_CONCEPT_ROLE,
    describe_visit_adapter_blockers,
    load_visit_mapping_config,
    resolve_approved_visit_concept_rules,
)
from shared.vocabulary import ConceptLookup, VocabularyRepository
from transform.person_transform import OMOP_PERSON_COLUMNS
from transform.visit_detail_transform import (
    CARE_SITE_RULE_DEFAULT,
    CARE_SITE_RULE_NONE,
    OMOP_VISIT_DETAIL_COLUMNS,
    care_site_level_rules,
    resolve_care_site_rule,
)
from transform.visit_occurrence_transform import (
    OMOP_VISIT_OCCURRENCE_COLUMNS,
    ApprovedVisitConceptRules,
)
from validation.care_site_validation import OMOP_CARE_SITE_COLUMNS


LOGGER = logging.getLogger("orbis_omop.single_patient_end_to_end")

# Mirrors the fixed prototype selection in extract/visit_detail_postgres_extract.py.
ATTENDANCE_MOVEMENTTYPE_CODE = 157114
INPATIENT_STAYTYPE_CODE = 11
COMPLETED_FALLTYP = 2

DEFAULT_CANDIDATE_SCAN_LIMIT = 25
SHADOW_LANGUAGE = "de"

CANDIDATE_STAGE = "candidate"
FOREIGN_KEY_STAGE = "foreign_keys"
PERSON_STAGE = "person"
VISIT_OCCURRENCE_STAGE = "visit_occurrence"
VISIT_DETAIL_STAGE = "visit_detail"
CARE_SITE_STAGE = "care_site"
REQUIRED_COLUMN_STAGE = "required_columns"
CONCEPT_MAPPING_STAGE = "concept_mapping"
APPROVAL_BLOCKER_STAGE = "approval_blockers"
STAGE_ORDER = (
    CANDIDATE_STAGE,
    FOREIGN_KEY_STAGE,
    PERSON_STAGE,
    VISIT_OCCURRENCE_STAGE,
    VISIT_DETAIL_STAGE,
    CARE_SITE_STAGE,
    REQUIRED_COLUMN_STAGE,
    CONCEPT_MAPPING_STAGE,
    APPROVAL_BLOCKER_STAGE,
)

STATUS_OK = "ok"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUS_BLOCKED = "blocked"

CANDIDATE_MODE_AUTO = "auto"
CANDIDATE_MODE_REUSE_PARENT = "reuse-existing-parent"
CANDIDATE_MODE_NEW_CHAIN = "chain-ready"
CANDIDATE_MODES = (CANDIDATE_MODE_AUTO, CANDIDATE_MODE_REUSE_PARENT, CANDIDATE_MODE_NEW_CHAIN)

SELECTION_FILE_ROOT = PROJECT_ROOT / "data" / "output"

COLUMN_CONTRACTS: dict[str, tuple[str, ...]] = {
    "person": OMOP_PERSON_COLUMNS,
    "visit_occurrence": OMOP_VISIT_OCCURRENCE_COLUMNS,
    "visit_detail": OMOP_VISIT_DETAIL_COLUMNS,
    "care_site": OMOP_CARE_SITE_COLUMNS,
}

RULE_WITHOUT_CARE_SITE = CARE_SITE_RULE_NONE


@dataclass(frozen=True)
class CandidateSelection:
    """Selected chain identifiers; never rendered into a stage detail string."""

    person_id: int
    visit_occurrence_id: int
    visit_detail_id: int
    care_site_id: int | None
    person_in_target: bool
    parent_visit_in_target: bool
    care_site_in_target: bool
    mode: str


@dataclass(frozen=True)
class StageOutcome:
    """Aggregate stage result; never contains record values or identifiers."""

    stage: str
    status: str
    detail: str


@dataclass
class ChainContext:
    """Run parameters plus the artifacts each stage hands to the next one."""

    source_schema: str
    target_schema: str
    batch_size: int
    care_site_rule: str
    candidate_mode: str
    scan_limit: int
    approved_concepts: Any | None = None
    mapping_mode: str = MAPPING_MODE_SHADOW
    selection: CandidateSelection | None = None
    scanned_candidates: int = 0
    eligible_candidates: int = 0
    concept_states: dict[str, dict[str, Any]] = field(default_factory=dict)
    adapter_blockers: dict[str, Any] = field(default_factory=dict)
    mapping_records: list[dict[str, Any]] = field(default_factory=list)
    visit_rules: ApprovedVisitConceptRules | None = None


@dataclass(frozen=True)
class _CandidateRow:
    person_id: int
    visit_occurrence_id: int
    visit_detail_id: int
    care_site_id: int | None
    person_in_target: bool
    parent_visit_in_target: bool
    care_site_in_target: bool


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


def resolve_candidate_mode(mode: str) -> str:
    if mode not in CANDIDATE_MODES:
        raise ValueError(
            "unknown candidate mode: "
            + mode
            + "; available modes: "
            + ", ".join(CANDIDATE_MODES)
        )
    return mode


def unit_source_column(care_site_rule: str) -> str:
    """Organization level whose reference must resolve in target CARE_SITE."""
    levels = care_site_level_rules().levels_for(care_site_rule)
    if len(levels) == 1:
        return care_site_level_rules().source_column(levels[0])
    return "coalesce"


def _unit_expression(attendance: Table, care_site_rule: str):
    column = unit_source_column(care_site_rule)
    if column == "coalesce":
        columns = [
            attendance.c[care_site_level_rules().source_column(level)]
            for level in care_site_level_rules().candidate_unit_levels
        ]
        return func.coalesce(*columns)
    return attendance.c[column]


def _candidate_rows(
    connection: Connection,
    context: ChainContext,
    *,
    require_parent: bool | None,
    require_person: bool | None = None,
) -> list[_CandidateRow]:
    """Read eligible chain candidates inside one read-only transaction."""
    metadata = MetaData()
    source = context.source_schema
    target = context.target_schema
    patient = Table("patient", metadata, schema=source, autoload_with=connection)
    natperson = Table("natperson", metadata, schema=source, autoload_with=connection)
    fall = Table("fall", metadata, schema=source, autoload_with=connection)
    fall_status = Table("fall_status", metadata, schema=source, autoload_with=connection)
    attendance = Table("fall_aufenthalt", metadata, schema=source, autoload_with=connection)
    target_person = Table("person", metadata, schema=target, autoload_with=connection)
    target_visit = Table("visit_occurrence", metadata, schema=target, autoload_with=connection)
    target_care_site = Table("care_site", metadata, schema=target, autoload_with=connection)

    unit = _unit_expression(attendance, context.care_site_rule)
    birth_date = func.date(natperson.c.gebdat)
    has_inpatient_status = exists(
        select(fall_status.c.fallid).where(
            fall_status.c.fallid == fall.c.fallid,
            fall_status.c.fallstatus == INPATIENT_STAYTYPE_CODE,
        )
    )
    mode_conditions: list[Any] = []
    if require_parent is True:
        mode_conditions.append(target_visit.c.visit_occurrence_id.is_not(None))
    elif require_parent is False:
        mode_conditions.append(target_visit.c.visit_occurrence_id.is_(None))
    if require_person is True:
        mode_conditions.append(target_person.c.person_id.is_not(None))
    elif require_person is False:
        mode_conditions.append(target_person.c.person_id.is_(None))

    statement = (
        select(
            patient.c.persnr.label("persnr"),
            fall.c.fallid.label("fallid"),
            attendance.c.fallaufenthaltid.label("fallaufenthaltid"),
            unit.label("unit_id"),
            target_person.c.person_id.label("target_person_id"),
            target_visit.c.visit_occurrence_id.label("target_visit_id"),
            target_care_site.c.care_site_id.label("target_care_site_id"),
        )
        .select_from(
            patient.join(natperson, natperson.c.persnr == patient.c.persnr)
            .join(fall, fall.c.persnr == patient.c.persnr)
            .join(attendance, attendance.c.fallid == fall.c.fallid)
            .outerjoin(target_person, target_person.c.person_id == patient.c.persnr)
            .outerjoin(target_visit, target_visit.c.visit_occurrence_id == fall.c.fallid)
            .outerjoin(target_care_site, target_care_site.c.care_site_id == unit)
        )
        .where(
            attendance.c.movementtype == ATTENDANCE_MOVEMENTTYPE_CODE,
            attendance.c.staytypeid == INPATIENT_STAYTYPE_CODE,
            fall.c.falltyp == COMPLETED_FALLTYP,
            attendance.c.beginn.is_not(None),
            attendance.c.ende.is_not(None),
            fall.c.entldat.is_not(None),
            has_inpatient_status,
            natperson.c.storno_datum.is_(None),
            birth_date >= EARLIEST_VALID_PERSON_BIRTH_DATE,
            birth_date <= date.today(),
            unit.is_not(None),
            *mode_conditions,
        )
        .order_by(
            fall.c.fallid,
            attendance.c.beginn,
            attendance.c.fallaufenthaltid,
        )
        .limit(context.scan_limit)
    )

    rows: list[_CandidateRow] = []
    for record in connection.execute(statement).mappings():
        person_id = normalize_person_identifier(record["persnr"])
        visit_id = normalize_person_identifier(record["fallid"])
        detail_id = normalize_person_identifier(record["fallaufenthaltid"])
        if person_id is None or visit_id is None or detail_id is None:
            continue
        rows.append(
            _CandidateRow(
                person_id=person_id,
                visit_occurrence_id=visit_id,
                visit_detail_id=detail_id,
                care_site_id=None if record["unit_id"] is None else int(record["unit_id"]),
                person_in_target=record["target_person_id"] is not None,
                parent_visit_in_target=record["target_visit_id"] is not None,
                care_site_in_target=record["target_care_site_id"] is not None,
            )
        )
    return rows


def choose_candidate(
    rows: list[_CandidateRow], mode: str
) -> CandidateSelection | None:
    """Pick one candidate, preferring a chain whose parent references already exist."""
    eligible = [row for row in rows if row.care_site_in_target]

    if mode in (CANDIDATE_MODE_AUTO, CANDIDATE_MODE_REUSE_PARENT):
        for row in eligible:
            if row.parent_visit_in_target and row.person_in_target:
                return _as_selection(row, CANDIDATE_MODE_REUSE_PARENT)

    if mode in (CANDIDATE_MODE_AUTO, CANDIDATE_MODE_NEW_CHAIN):
        for row in eligible:
            if not row.parent_visit_in_target and not row.person_in_target:
                return _as_selection(row, CANDIDATE_MODE_NEW_CHAIN)
        for row in eligible:
            if not row.parent_visit_in_target:
                return _as_selection(row, CANDIDATE_MODE_NEW_CHAIN)

    if mode == CANDIDATE_MODE_AUTO:
        for row in eligible:
            if row.person_in_target:
                return _as_selection(row, CANDIDATE_MODE_REUSE_PARENT)
    return None


def _as_selection(row: _CandidateRow, mode: str) -> CandidateSelection:
    return CandidateSelection(
        person_id=row.person_id,
        visit_occurrence_id=row.visit_occurrence_id,
        visit_detail_id=row.visit_detail_id,
        care_site_id=row.care_site_id,
        person_in_target=row.person_in_target,
        parent_visit_in_target=row.parent_visit_in_target,
        care_site_in_target=row.care_site_in_target,
        mode=mode,
    )


def _count_target_rows(
    connection: Connection, table: Table, column: str, value: int
) -> int:
    statement = select(func.count()).select_from(table).where(table.c[column] == value)
    return int(connection.execute(statement).scalar_one())


def _candidate_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    validate_extraction_limits(context.batch_size, context.scan_limit)
    scanned = 0
    eligible = 0
    selection: CandidateSelection | None = None
    attempts: list[tuple[str, bool, bool | None]] = []
    if context.candidate_mode in (CANDIDATE_MODE_AUTO, CANDIDATE_MODE_REUSE_PARENT):
        attempts.append((CANDIDATE_MODE_REUSE_PARENT, True, None))
    if context.candidate_mode in (CANDIDATE_MODE_AUTO, CANDIDATE_MODE_NEW_CHAIN):
        attempts.append((CANDIDATE_MODE_NEW_CHAIN, False, False))
        attempts.append((CANDIDATE_MODE_NEW_CHAIN, False, None))

    for attempted_mode, require_parent, require_person in attempts:
        with read_only_connection(engine) as connection:
            rows = _candidate_rows(
                connection,
                context,
                require_parent=require_parent,
                require_person=require_person,
            )
        scanned += len(rows)
        eligible += sum(1 for row in rows if row.care_site_in_target)
        selection = choose_candidate(rows, attempted_mode)
        if selection is not None:
            break

    context.scanned_candidates = scanned
    context.eligible_candidates = eligible
    if selection is None:
        return StageOutcome(
            CANDIDATE_STAGE,
            STATUS_BLOCKED,
            f"scanned={scanned} eligible_with_care_site={eligible} "
            f"requested_mode={context.candidate_mode} selected=0",
        )
    context.selection = selection
    return StageOutcome(
        CANDIDATE_STAGE,
        STATUS_OK,
        f"scanned={scanned} eligible_with_care_site={eligible} "
        f"mode_used={selection.mode} selected=1",
    )


def _foreign_key_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    if context.selection is None:
        return StageOutcome(FOREIGN_KEY_STAGE, STATUS_SKIPPED, "no candidate selected")
    selection = context.selection
    metadata = MetaData()
    with read_only_connection(engine) as connection:
        person_rows = _count_target_rows(
            connection,
            Table("person", metadata, schema=context.target_schema, autoload_with=connection),
            "person_id",
            selection.person_id,
        )
        visit_rows = _count_target_rows(
            connection,
            Table(
                "visit_occurrence",
                metadata,
                schema=context.target_schema,
                autoload_with=connection,
            ),
            "visit_occurrence_id",
            selection.visit_occurrence_id,
        )
        care_site_rows = 0
        if selection.care_site_id is not None:
            care_site_rows = _count_target_rows(
                connection,
                Table(
                    "care_site",
                    metadata,
                    schema=context.target_schema,
                    autoload_with=connection,
                ),
                "care_site_id",
                selection.care_site_id,
            )
    context.selection = CandidateSelection(
        person_id=selection.person_id,
        visit_occurrence_id=selection.visit_occurrence_id,
        visit_detail_id=selection.visit_detail_id,
        care_site_id=selection.care_site_id,
        person_in_target=bool(person_rows),
        parent_visit_in_target=bool(visit_rows),
        care_site_in_target=bool(care_site_rows),
        mode=selection.mode,
    )
    references = 2 + int(selection.care_site_id is not None)
    found = int(bool(person_rows)) + int(bool(visit_rows)) + int(bool(care_site_rows))
    return StageOutcome(
        FOREIGN_KEY_STAGE,
        STATUS_OK,
        f"target_person_rows={person_rows} target_parent_visit_rows={visit_rows} "
        f"target_care_site_rows={care_site_rows} references_checked={references} "
        f"references_present={found}",
    )


def _person_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    if context.selection is None:
        return StageOutcome(PERSON_STAGE, STATUS_SKIPPED, "no candidate selected")
    result = run_person_postgres_single_patient_load(
        engine,
        context.selection.person_id,
        source_schema=context.source_schema,
        batch_size=context.batch_size,
        target_schema=context.target_schema,
        selection_mode="missing-in-omop",
    )
    load_result = result.load_result
    if not load_result.dry_run or load_result.loaded_rows:
        raise ValueError("PERSON single-patient dry-run unexpectedly attempted a write")
    state = "already_in_target" if context.selection.person_in_target else "missing_in_target"
    return StageOutcome(
        PERSON_STAGE,
        STATUS_OK,
        f"candidate_state={state} source_records={result.source_records} "
        f"valid_records={result.valid_records} rejected_records={result.rejected_records} "
        f"valid_records_with_warnings={result.valid_records_with_warnings} "
        f"existing_id_conflicts={load_result.existing_rows} "
        f"loaded_rows={load_result.loaded_rows} dry_run={load_result.dry_run}",
    )


def _visit_occurrence_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    if context.selection is None:
        return StageOutcome(VISIT_OCCURRENCE_STAGE, STATUS_SKIPPED, "no candidate selected")
    if not context.selection.person_in_target:
        return StageOutcome(
            VISIT_OCCURRENCE_STAGE,
            STATUS_BLOCKED,
            "parent_person_in_target=0; the loader refuses a person_id absent from target "
            "PERSON, load PERSON first",
        )
    rules, rules_note = _resolve_visit_rules(engine, context)
    if rules is None:
        return StageOutcome(
            VISIT_OCCURRENCE_STAGE,
            STATUS_BLOCKED,
            rules_note + "; pending mappings are never auto-approved",
        )
    result = run_visit_occurrence_end_to_end_dry_run(
        engine,
        context.selection.visit_occurrence_id,
        source_schema=context.source_schema,
        batch_size=context.batch_size,
        target_schema=context.target_schema,
        rules=rules,
    )
    load_result = result.load_result
    return StageOutcome(
        VISIT_OCCURRENCE_STAGE,
        STATUS_OK,
        f"source_fall_records={result.source_fall_records} valid_visits={result.valid_visits} "
        f"rejected_falls={result.rejected_falls} input_rows={load_result.input_rows} "
        f"existing_id_conflicts={load_result.existing_id_conflicts} "
        f"loaded_rows={load_result.loaded_rows} dry_run={load_result.dry_run} "
        f"care_site_rule={result.care_site_rule_id} "
        f"care_site_states={result.care_site_states} {rules_note}",
    )


def _visit_detail_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    if context.selection is None:
        return StageOutcome(VISIT_DETAIL_STAGE, STATUS_SKIPPED, "no candidate selected")
    missing = [
        name
        for name, present in (
            ("person", context.selection.person_in_target),
            ("parent_visit", context.selection.parent_visit_in_target),
        )
        if not present
    ]
    if missing:
        return StageOutcome(
            VISIT_DETAIL_STAGE,
            STATUS_BLOCKED,
            "missing_target_reference=" + ",".join(missing) + "; load the parent chain first",
        )
    rules, rules_note = _resolve_visit_rules(engine, context)
    if rules is None:
        return StageOutcome(
            VISIT_DETAIL_STAGE,
            STATUS_BLOCKED,
            rules_note + "; the parent visit cannot be classified without approved rules",
        )
    result = run_visit_detail_end_to_end_dry_run(
        engine,
        context.selection.visit_detail_id,
        source_schema=context.source_schema,
        target_schema=context.target_schema,
        batch_size=context.batch_size,
        approved_concepts=context.approved_concepts,
        care_site_rule=context.care_site_rule,
        visit_rules=rules,
    )
    load_result = result.load_result
    if not load_result.dry_run or load_result.loaded_rows:
        raise ValueError("VISIT_DETAIL single-record dry-run unexpectedly attempted a write")
    approval_state = (
        "approval_pending" if context.approved_concepts is None else "approval_supplied"
    )
    return StageOutcome(
        VISIT_DETAIL_STAGE,
        STATUS_OK,
        f"source_attendance_records={result.source_attendance_records} "
        f"parent_fall_records={result.parent_fall_records} valid_details={result.valid_details} "
        f"pending_details={result.pending_details} input_rows={load_result.input_rows} "
        f"existing_id_conflicts={load_result.existing_id_conflicts} "
        f"loaded_rows={load_result.loaded_rows} dry_run={load_result.dry_run} {approval_state}",
    )


def _care_site_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    if context.selection is None:
        return StageOutcome(CARE_SITE_STAGE, STATUS_SKIPPED, "no candidate selected")
    fills_target = int(context.care_site_rule != RULE_WITHOUT_CARE_SITE)
    if context.selection.care_site_id is None:
        return StageOutcome(
            CARE_SITE_STAGE,
            STATUS_SKIPPED,
            f"care_site_rule={context.care_site_rule} pipeline_fills_care_site_id={fills_target} "
            "no organization unit reference available",
        )
    found = extract_target_care_sites(
        engine,
        [context.selection.care_site_id],
        target_schema=context.target_schema,
        batch_size=context.batch_size,
        row_limit=1,
    )
    status = STATUS_OK if len(found) == 1 else STATUS_FAILED
    return StageOutcome(
        CARE_SITE_STAGE,
        status,
        f"care_site_rule={context.care_site_rule} pipeline_fills_care_site_id={fills_target} "
        f"unit_referenced=1 target_care_site_rows={len(found)}",
    )


def _required_columns_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    metadata = MetaData()
    with read_only_connection(engine) as connection:
        installed = {
            table_name: set(
                Table(
                    table_name,
                    metadata,
                    schema=context.target_schema,
                    autoload_with=connection,
                ).columns.keys()
            )
            for table_name in COLUMN_CONTRACTS
        }
    missing_total = 0
    extra_total = 0
    parts: list[str] = []
    for table_name, contract in COLUMN_CONTRACTS.items():
        columns = installed[table_name]
        missing_total += len(set(contract) - columns)
        extra_total += len(columns - set(contract))
        parts.append(f"{table_name}:{len(contract)}/{len(columns)}")
    summary = " ".join(parts)
    if missing_total:
        return StageOutcome(
            REQUIRED_COLUMN_STAGE,
            STATUS_FAILED,
            summary + f" missing_columns={missing_total} extra_columns={extra_total}",
        )
    return StageOutcome(
        REQUIRED_COLUMN_STAGE,
        STATUS_OK,
        summary + f" missing_columns=0 extra_columns={extra_total}",
    )


def referenced_visit_concepts(config: dict[str, Any]) -> dict[str, tuple[int, str]]:
    """Concept ids and required domains the VISIT mapping config asks the chain to carry.

    Read from the config's concept roles only; the transformer holds no concept id of its own.
    """
    roles = config["concept_roles"]
    status_role = roles[VISIT_CONCEPT_ROLE]
    referenced: dict[str, tuple[int, str]] = {}
    for entry in config.get("mappings", []):
        concept_id = entry.get("target_concept_id")
        source_system = entry.get("source_system")
        if not isinstance(concept_id, int):
            continue
        if source_system == status_role["source_system"]:
            label = f"{VISIT_CONCEPT_ROLE}[{entry.get('source_code')}]"
            domain = str(status_role["required_domain"])
        elif source_system == roles[VISIT_TYPE_CONCEPT_ROLE]["source_system"]:
            label = VISIT_TYPE_CONCEPT_ROLE
            domain = str(roles[VISIT_TYPE_CONCEPT_ROLE]["required_domain"])
        else:
            label = f"mapping_{source_system}_{entry.get('source_code')}"
            domain = "Visit"
        referenced[label] = (concept_id, domain)
    return referenced


def _resolve_visit_rules(engine: Engine, context: ChainContext) -> tuple[Any | None, str]:
    """Resolve approved VISIT concept rules once per run and describe the outcome for reporting."""
    if context.visit_rules is not None:
        return context.visit_rules, "rules_resolved"
    try:
        resolved = resolve_approved_visit_concept_rules(
            engine, target_schema=context.target_schema
        )
    except ValueError as exc:
        return None, f"rules_unresolved={exc}"
    context.visit_rules = resolved.rules
    return resolved.rules, " ".join(
        [
            f"approved_by={resolved.rules.approved_by}",
            f"approved_at={resolved.rules.approved_at.isoformat()}",
            "rules_source=local_mapping_registry",
        ]
    )


def _concept_mapping_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    detail_config = load_visit_detail_mapping_config()
    visit_config = load_visit_mapping_config()
    context.mapping_records = [
        {
            "source_field": visit_config.get("source_field"),
            "source_code": entry.get("source_code"),
            "target_concept_id": entry.get("target_concept_id"),
            "approval_status": entry.get("approval_status"),
        }
        for entry in visit_config.get("mappings", [])
    ]
    concepts = referenced_visit_concepts(visit_config)
    lookup = ConceptLookup(VocabularyRepository(engine, schema=context.target_schema))
    installed = lookup.lookup_by_ids(sorted({concept_id for concept_id, _ in concepts.values()}))
    today = date.today()
    unusable: list[str] = []
    for label, (concept_id, required_domain) in sorted(concepts.items()):
        concept = installed.get(concept_id)
        reasons: list[str] = []
        if concept is None:
            reasons.append("not_installed")
        else:
            if concept.invalid_reason is not None:
                reasons.append("invalid_reason")
            if concept.standard_concept != "S":
                reasons.append("not_standard")
            if concept.domain_id != required_domain:
                reasons.append("wrong_domain")
            if concept.valid_start_date is None or concept.valid_end_date is None:
                reasons.append("no_validity")
            elif concept.valid_start_date > today or concept.valid_end_date < today:
                reasons.append("out_of_validity")
        context.concept_states[label] = {
            "concept_id": concept_id,
            "usable": not reasons,
            "reasons": reasons,
        }
        if reasons:
            unusable.append(f"{label}:{'/'.join(reasons)}")

    pending_visit_mappings = sum(
        1 for entry in context.mapping_records if entry.get("approval_status") != "approved"
    )
    bindings = detail_config["binding_by_source_field"]
    pending_bindings = sum(1 for binding in bindings.values() if binding.binding_status != "verified")
    configured_targets = sum(
        1
        for entry in detail_config.get("pending_target_candidates", [])
        if entry.get("target_concept_id") is not None
    )
    detail = (
        f"visit_mapping_records={len(context.mapping_records)} "
        f"visit_mapping_pending={pending_visit_mappings} concepts_checked={len(concepts)} "
        f"concepts_unusable={len(unusable)} detail_field_bindings={len(bindings)} "
        f"detail_bindings_pending={pending_bindings} detail_target_concepts_configured="
        f"{configured_targets}"
    )
    if unusable:
        return StageOutcome(
            CONCEPT_MAPPING_STAGE, STATUS_FAILED, detail + " unusable=" + "; ".join(unusable)
        )
    return StageOutcome(CONCEPT_MAPPING_STAGE, STATUS_OK, detail)


def _approval_blocker_stage(engine: Engine, context: ChainContext) -> StageOutcome:
    config = load_visit_detail_mapping_config()
    blockers = describe_adapter_blockers(config)
    context.adapter_blockers = dict(blockers)
    summary = f"mapping_mode={context.mapping_mode} " + " ".join(
        f"activatable={blockers['activatable']}" if key == "activatable" else f"{key}={len(value)}"
        for key, value in blockers.items()
    )
    summary += " blocker_list=" + ",".join(blockers["blockers"])

    if context.selection is not None:
        resolver = create_visit_detail_catalog_resolver(
            engine,
            config=config,
            source_schema=context.source_schema,
            target_schema=context.target_schema,
        )
        shadow = summarize_visit_detail_mapping_shadow(
            _observed_detail_candidates(engine, context),
            resolver,
            config=config,
            language=SHADOW_LANGUAGE,
        )
        context.adapter_blockers["shadow"] = shadow
        mapped_total = sum(
            int(counts.get("mapped", 0)) for counts in shadow["status_counts"].values()
        )
        summary += (
            f" shadow_records={shadow['records']} "
            f"shadow_mapped={mapped_total} shadow_current_concepts="
            + ",".join(f"{key}:{value}" for key, value in shadow["current_concept_state"].items())
            + " shadow_reasons="
            + (
                ",".join(f"{key}:{value}" for key, value in shadow["reasons"].items())
                or "none"
            )
        )
    return StageOutcome(APPROVAL_BLOCKER_STAGE, STATUS_OK, summary)


def _observed_detail_candidates(engine: Engine, context: ChainContext) -> pd.DataFrame:
    """One row in the transformed-candidate shape, carrying the selected row's own codes."""
    metadata = MetaData()
    selection = context.selection
    if selection is None:
        return _empty_detail_frame()
    with read_only_connection(engine) as connection:
        attendance = Table(
            "fall_aufenthalt",
            metadata,
            schema=context.source_schema,
            autoload_with=connection,
        )
        record = (
            connection.execute(
                select(attendance.c.movementtype, attendance.c.staytypeid).where(
                    attendance.c.fallaufenthaltid == selection.visit_detail_id
                )
            )
            .mappings()
            .first()
        )
    if record is None:
        return _empty_detail_frame()
    return pd.DataFrame(
        [
            {
                "visit_detail_concept_id": None,
                "visit_detail_type_concept_id": None,
                "_movementtype_integer": record["movementtype"],
                "_staytypeid_integer": record["staytypeid"],
            }
        ]
    )


def _empty_detail_frame() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "visit_detail_concept_id",
            "visit_detail_type_concept_id",
            "_movementtype_integer",
            "_staytypeid_integer",
        ]
    )


DEFAULT_STAGES: dict[str, Callable[[Engine, ChainContext], StageOutcome]] = {
    CANDIDATE_STAGE: _candidate_stage,
    FOREIGN_KEY_STAGE: _foreign_key_stage,
    PERSON_STAGE: _person_stage,
    VISIT_OCCURRENCE_STAGE: _visit_occurrence_stage,
    VISIT_DETAIL_STAGE: _visit_detail_stage,
    CARE_SITE_STAGE: _care_site_stage,
    REQUIRED_COLUMN_STAGE: _required_columns_stage,
    CONCEPT_MAPPING_STAGE: _concept_mapping_stage,
    APPROVAL_BLOCKER_STAGE: _approval_blocker_stage,
}


def run_chain_stages(
    engine: Engine,
    context: ChainContext,
    *,
    stages: tuple[str, ...] = STAGE_ORDER,
    registry: dict[str, Callable[[Engine, ChainContext], StageOutcome]] | None = None,
) -> tuple[StageOutcome, ...]:
    """Run the selected read-only stages in dependency order; a blocked stage never writes."""
    active_registry = DEFAULT_STAGES if registry is None else registry
    outcomes: list[StageOutcome] = []
    for stage in STAGE_ORDER:
        if stage not in stages:
            outcomes.append(StageOutcome(stage, STATUS_SKIPPED, "not selected"))
            continue
        try:
            outcome = active_registry[stage](engine, context)
        except (OSError, ValueError, SQLAlchemyError) as exc:
            LOGGER.error("%s stage failed (%s)", stage, type(exc).__name__)
            LOGGER.debug("%s stage traceback", stage, exc_info=True)
            outcomes.append(StageOutcome(stage, STATUS_FAILED, f"{type(exc).__name__}"))
            continue
        LOGGER.info("%s stage %s: %s", stage, outcome.status, outcome.detail)
        outcomes.append(outcome)
    return tuple(outcomes)


def next_steps(
    outcomes: tuple[StageOutcome, ...], mapping_mode: str = MAPPING_MODE_SHADOW
) -> tuple[str, ...]:
    """Guarded command lines an operator needs before an authorized load can happen."""
    statuses = {outcome.stage: outcome.status for outcome in outcomes}
    steps = [
        "review the aggregate report; this module has no write path, so nothing here was loaded "
        + (
            "and shadow mode supplied no concepts"
            if mapping_mode == MAPPING_MODE_SHADOW
            else "even though approved mode supplied the reviewed concept pair"
        ),
        "the VISIT_DETAIL concept pair is approved in the mapping registry (see "
        "docs/visit_detail_concept_approval_record.md); --mapping-mode approved resolves it "
        "from the registry, so the five --approved-* flags (--approved-detail-concept-id, "
        "--approved-detail-type-concept-id, --approved-by, --approved-at, "
        "--approved-provenance) are only the separate manual path and are never merged with it",
    ]
    if statuses.get(PERSON_STAGE) == STATUS_OK:
        steps.append(
            "python run_person_postgres_etl.py --person-id <person-id> --selection-mode "
            "missing-in-omop --row-limit 1 --execute --authorize-single-patient-load"
        )
    if statuses.get(VISIT_OCCURRENCE_STAGE) in {STATUS_OK, STATUS_BLOCKED}:
        steps.append(
            "python run_visit_occurrence_postgres_etl.py --visit-id <visit-id> --row-limit 1 "
            "--execute --authorize-single-visit-load"
        )
    if statuses.get(VISIT_DETAIL_STAGE) in {STATUS_OK, STATUS_BLOCKED}:
        steps.append(
            "python run_visit_detail_postgres_etl.py --visit-detail-id <attendance-id> "
            "--row-limit 1 --care-site-rule station_then_department --mapping-mode approved "
            "--end-to-end-dry-run"
        )
        steps.append(
            "python run_visit_detail_postgres_etl.py --visit-detail-id <attendance-id> "
            "--row-limit 1 --care-site-rule station_then_department --mapping-mode approved "
            "--execute --authorize-single-visit-detail-load"
        )
    steps.append(
        "re-run this command afterwards: every stage must still report dry_run=True here, and "
        "the chain must then find its parent references in the target instead of blocking"
    )
    return tuple(steps)


def selection_file_path(raw_path: str | None) -> Path | None:
    """Accept a selection file only inside the gitignored data/output directory."""
    if raw_path is None:
        return None
    resolved = Path(raw_path).resolve()
    root = SELECTION_FILE_ROOT.resolve()
    if root not in resolved.parents:
        raise ValueError(
            "selection file must live inside data/output, which is gitignored; chain "
            "identifiers are never printed or committed"
        )
    return resolved


def write_selection_file(path: Path, selection: CandidateSelection) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "candidate_mode": selection.mode,
                "care_site_id": selection.care_site_id,
                "parent_visit_in_target": selection.parent_visit_in_target,
                "person_id": selection.person_id,
                "person_in_target": selection.person_in_target,
                "visit_detail_id": selection.visit_detail_id,
                "visit_occurrence_id": selection.visit_occurrence_id,
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--candidate-scan-limit",
        type=int,
        default=DEFAULT_CANDIDATE_SCAN_LIMIT,
        help="Cap on candidate rows read while selecting the single patient (default: 25).",
    )
    parser.add_argument(
        "--candidate-mode",
        default=CANDIDATE_MODE_AUTO,
        help=(
            "auto (default) reuses a candidate whose parent visit is already in the target and "
            "otherwise falls back to a fresh chain; reuse-existing-parent and chain-ready "
            "force one path.",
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
    parser.add_argument("--approved-by", help="Reviewer identity for the concept pair.")
    parser.add_argument("--approved-at", help="ISO date of the review.")
    parser.add_argument("--approved-provenance", help="Provenance reference for the review.")
    parser.add_argument(
        "--mapping-mode",
        choices=[MAPPING_MODE_SHADOW, MAPPING_MODE_APPROVED],
        default=MAPPING_MODE_SHADOW,
        help=(
            "shadow (default) reads the mapping engine for reporting only and supplies no "
            "concepts; approved resolves the reviewed concept pair from the mapping registry. "
            "This module has no write path either way."
        ),
    )
    parser.add_argument(
        "--selection-file",
        help=(
            "Optional path inside data/output for the selected chain identifiers, so the "
            "authorized runners can use them without printing them."
        ),
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.candidate_scan_limit < 1:
        parser.error("--candidate-scan-limit must be at least 1")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    try:
        stages = resolve_stages(args.stages)
        care_site_rule = resolve_care_site_rule(args.care_site_rule)
        candidate_mode = resolve_candidate_mode(args.candidate_mode)
        selection_path = selection_file_path(args.selection_file)
    except ValueError as exc:
        parser.error(str(exc))
        return 2
    try:
        mapping_mode = resolve_mapping_mode(args.mapping_mode)
    except ValueError as exc:
        parser.error(str(exc))
        return 2
    if mapping_mode == MAPPING_MODE_APPROVED and any(
        value is not None for value in approval_flag_values(args)
    ):
        parser.error(
            "--mapping-mode approved reads the approval from the mapping registry only; "
            "the --approved-* flags are the separate manual path and are never merged into it"
        )
    approved_concepts = build_approved_concepts(args, parser)

    try:
        settings = load_settings()
    except ValueError as exc:
        LOGGER.error("configuration failed (%s)", type(exc).__name__)
        return 1

    context = ChainContext(
        source_schema=settings.source_schema,
        target_schema=settings.target_schema,
        batch_size=args.batch_size,
        care_site_rule=care_site_rule,
        candidate_mode=candidate_mode,
        scan_limit=args.candidate_scan_limit,
        approved_concepts=approved_concepts,
        mapping_mode=mapping_mode,
    )
    try:
        with database_engine(settings) as engine:
            if mapping_mode == MAPPING_MODE_APPROVED:
                try:
                    resolved = resolve_approved_visit_detail_concepts(
                        engine,
                        target_schema=settings.target_schema,
                    )
                except ValueError as exc:
                    LOGGER.error("VISIT_DETAIL approved mapping mode refused: %s", exc)
                    return 1
                context.approved_concepts = resolved.approvals
                LOGGER.info(
                    "VISIT_DETAIL approved mapping resolved: %s",
                    json.dumps(resolved.as_report(), sort_keys=True, default=str),
                )
            outcomes = run_chain_stages(engine, context, stages=stages)
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("run failed before staging completed (%s)", type(exc).__name__)
        return 1

    if selection_path is not None and context.selection is not None:
        write_selection_file(selection_path, context.selection)
        LOGGER.info("selection file written inside data/output: %s", selection_path.name)

    status_by_stage = ", ".join(f"{outcome.stage}={outcome.status}" for outcome in outcomes)
    failures = sum(1 for outcome in outcomes if outcome.status == STATUS_FAILED)
    blocked = sum(1 for outcome in outcomes if outcome.status == STATUS_BLOCKED)
    LOGGER.info("single-patient chain stages: %s | writes=0", status_by_stage)
    if context.adapter_blockers.get("blockers"):
        LOGGER.info(
            "approval blockers: activatable=%s missing=%s",
            context.adapter_blockers.get("activatable"),
            ", ".join(context.adapter_blockers["blockers"]),
        )
    for step in next_steps(outcomes, mapping_mode):
        LOGGER.info("next step: %s", step)
    LOGGER.info(
        "single-patient chain result: stages=%d failed=%d blocked=%d",
        sum(1 for outcome in outcomes if outcome.status != STATUS_SKIPPED),
        failures,
        blocked,
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

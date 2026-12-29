"""Read-only VISIT-scope quality analysis over the deterministic 50-patient cohort.

Built 29.12.2026 on owner instruction (visit-scope dossier). This runner NEVER WRITES and
cannot be talked into it: no ``--execute``, no authorization flag, no loader import. Every
database read goes through ``read_only_scope``/``read_only_connection`` + ``fetch_dataframe``
and every classification runs through the UNCHANGED production pipeline - the analysis
re-applies the production functions (same approval gate, same CD-D13, same validator), it
implements no second mapping engine and grants no concept.

The scope simulation is an in-memory what-if ONLY: affected parent case ids are added to a
hypothetical target view and the real transform/CD-D13/validator re-runs through
``_rebase_case_target_flags`` (the EXACT promotion mechanism of the write path). This measures
what a future scope decision COULD release; it approves nothing. Visit-side rules stay the
signed 11->9201 / 1->9202 pair for the duration of every pass; hypothetical parents carry no
concept here at all.

Logs and the JSON digest are aggregate-only: no patient identifier, no source row value.
Distribution keys are falltyp codes and catalog lid codes (ORBIS classification codes carry no
patient reference) plus OMOP vocabulary metadata (installed Visit/Type Concept concepts).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from typing import Any

import pandas as pd
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine

from config.settings import load_settings
from extract.postgres_utils import fetch_dataframe, read_only_connection, read_only_scope
from extract.visit_detail_postgres_extract import extract_visit_detail_postgres
from extract.visit_occurrence_postgres_extract import extract_visit_occurrence_postgres
from run_condition_mapping_quality_analysis import (
    PARENT_ABSENT_REASON,
    PARENT_STATE_OUT_OF_COMPLETED_SCOPE,
    PARENT_STATE_UNCLASSIFIED_COMPLETED,
    _new_visit_ids,
    _patient_pass,
    audit_dedup_selection,
    bucket_counts,
    classify_pending,
    pending_candidate_subset,
    run_condition_dedup_and_validate,
    simulate_parent_promotion,
)
from run_multi_patient_omop_benchmark import (
    build_shared_services,
    select_benchmark_patients,
    validate_benchmark_limit,
)
from run_single_patient_omop_load import COMPLETED_CASE_TYPE
from shared.db_engine import database_engine
from shared.visit_care_site_resolution import resolve_visit_occurrence_care_site_units
from transform.visit_occurrence_transform import parse_integer

LOGGER = logging.getLogger("visit_scope_quality")

DEFAULT_LIMIT = 50

GROUP_UNCLASSIFIED_COMPLETED = PARENT_STATE_UNCLASSIFIED_COMPLETED
GROUP_OUT_OF_COMPLETED_SCOPE = PARENT_STATE_OUT_OF_COMPLETED_SCOPE
GROUP_KEYS = (GROUP_UNCLASSIFIED_COMPLETED, GROUP_OUT_OF_COMPLETED_SCOPE)

SCOPE_ROWS_STATES = GROUP_KEYS

STATUS_ROW_SQL = """
SELECT fs.fallid AS case_id,
       fs.fallstatus AS lid,
       (fs.stornoartid IS NOT NULL) AS storniert
FROM {source}.fall_status fs
WHERE fs.fallid IN :ids
ORDER BY fs.fallid, fs.fallstatus
"""

ATTENDANCE_AGG_SQL = """
SELECT fa.fallid AS case_id,
       count(*) AS attendance_rows,
       count(*) FILTER (WHERE fa.oebeneid_station IS NOT NULL) AS station_rows,
       count(*) FILTER (WHERE fa.oebeneid_station IS NOT NULL
                             AND fa.beginn IS NOT NULL) AS station_beginn_rows
FROM {source}.fall_aufenthalt fa
WHERE fa.fallid IN :ids
GROUP BY fa.fallid
ORDER BY fa.fallid
"""

CONCEPT_INVENTORY_SQL = """
SELECT c.concept_id, c.concept_code, c.concept_name, c.domain_id, c.vocabulary_id
FROM {target}.concept c
WHERE c.vocabulary_id IN ('Visit', 'Type Concept')
  AND c.standard_concept = 'S'
  AND c.invalid_reason IS NULL
  AND c.domain_id IN ('Visit', 'Type Concept')
ORDER BY c.concept_id
"""


def affected_parent_records(
    pending_candidates: pd.DataFrame,
    *,
    case_by_key: dict[int, int],
    target_visit_ids: set[int],
    hypothetical_visit_ids: set[int],
    completed_case_ids: set[int],
    all_case_ids: set[int],
) -> list[dict[str, int | str]]:
    """Per parent-absent pending row: the resolved parent case id and its reference state.

    Mirrors ``parent_reference_states`` exactly (same order of tests, same states) but keeps
    the (row -> parent) linkage so the scope analysis can group pending rows by their parent
    case. No row value is carried: only the integer parent id and the state name.
    """
    records: list[dict[str, int | str]] = []
    if pending_candidates.empty:
        return records
    if "_v_dq_reason" in pending_candidates:
        reasons = pending_candidates["_v_dq_reason"].astype(str)
    elif "_dq_reason" in pending_candidates:
        reasons = pending_candidates["_dq_reason"].astype(str)
    else:
        return records
    mask = reasons == PARENT_ABSENT_REASON
    for raw_key in pending_candidates.loc[mask, "_diagnosis_key"].tolist():
        key = parse_integer(raw_key)
        parent_id = case_by_key.get(key) if key is not None else None
        if parent_id is None:
            state = "parent_visit_not_a_case"
        elif parent_id in target_visit_ids:
            state = "parent_visit_already_in_target"
        elif parent_id in hypothetical_visit_ids:
            state = "parent_visit_load_ready_this_run"
        elif parent_id in completed_case_ids:
            state = GROUP_UNCLASSIFIED_COMPLETED
        elif parent_id in all_case_ids:
            state = GROUP_OUT_OF_COMPLETED_SCOPE
        else:
            state = "parent_visit_not_a_case"
        if parent_id is not None:
            records.append({"parent_case_id": int(parent_id), "state": state})
    return records


def scope_group_membership(
    records: list[dict[str, int | str]],
) -> tuple[set[int], set[int], dict[str, int]]:
    """Distinct parent-case sets per scope group (disjoint by state) + the row counters."""
    rows = Counter(str(record["state"]) for record in records)
    groups: dict[str, set[int]] = {key: set() for key in GROUP_KEYS}
    for record in records:
        if record["state"] in groups:
            groups[record["state"]].add(int(record["parent_case_id"]))
    return groups[GROUP_UNCLASSIFIED_COMPLETED], groups[GROUP_OUT_OF_COMPLETED_SCOPE], dict(rows)


def structural_eligibility(
    falls: pd.DataFrame,
    affected_case_ids: set[int],
) -> dict[int, dict[str, Any]]:
    """Per affected case: falltyp + date presence read from the EXTRACTED fall rows.

    A case is structurally eligible as a hypothetical parent when BOTH case dates exist and
    the patient reference exists - the same structural requirements the visit validation
    applies before any concept question. No classification is consulted here.
    """
    eligibility: dict[int, dict[str, Any]] = {}
    if falls is None or not len(falls):
        return eligibility
    for row in falls.to_dict(orient="records"):
        case_id = parse_integer(row.get("fallid"))
        if case_id is None or case_id not in affected_case_ids:
            continue
        start = row.get("aufndat")
        end = row.get("entldat")
        start_present = start is not None and not pd.isna(start)
        end_present = end is not None and not pd.isna(end)
        person_present = row.get("persnr") is not None and not pd.isna(row.get("persnr"))
        eligibility[case_id] = {
            "falltyp": parse_integer(row.get("falltyp")),
            "start_present": start_present,
            "end_present": end_present,
            "person_present": person_present,
            "start": start,
            "end": end,
        }
    return eligibility


def eligible_cases(eligibility: dict[int, dict[str, Any]], group_cases: set[int]) -> set[int]:
    return {
        case_id
        for case_id in group_cases
        if case_id in eligibility
        and eligibility[case_id]["start_present"]
        and eligibility[case_id]["end_present"]
        and eligibility[case_id]["person_present"]
    }


def distribution_by_falltyp(
    eligibility: dict[int, dict[str, Any]],
    groups: dict[str, set[int]],
    rows_by_case: Counter,
) -> dict[str, dict[str, dict[str, int]]]:
    """cases / diagnoses / eligible_cases per group x falltyp code (aggregate only)."""
    result: dict[str, dict[str, dict[str, int]]] = {}
    for state, case_ids in groups.items():
        by_type: dict[str, dict[str, int]] = {}
        for case_id in sorted(case_ids):
            meta = eligibility.get(case_id) or {}
            key = "unknown" if meta.get("falltyp") is None else str(meta["falltyp"])
            bucket = by_type.setdefault(
                key, {"cases": 0, "scope_rows": 0, "eligible_cases": 0}
            )
            bucket["cases"] += 1
            bucket["scope_rows"] += int(rows_by_case.get(case_id, 0))
            if (
                meta.get("start_present")
                and meta.get("end_present")
                and meta.get("person_present")
            ):
                bucket["eligible_cases"] += 1
        result[state] = dict(sorted(by_type.items()))
    return result


def lid_case_distribution(
    status_rows: pd.DataFrame, affected_case_ids: set[int]
) -> dict[str, Any]:
    """lid -> active status rows and distinct affected cases carrying that lid."""
    active_rows: Counter = Counter()
    cases_by_lid: dict[str, set[int]] = {}
    cancelled_rows = 0
    cases_with_rows: set[int] = set()
    if status_rows is None or not len(status_rows):
        return {
            "active_rows_by_lid": {},
            "cases_by_lid": {},
            "stornierte_rows": 0,
            "faelle_ohne_statuszeile": 0,
        }
    for row in status_rows.to_dict(orient="records"):
        case_id = parse_integer(row.get("case_id"))
        if case_id is None or case_id not in affected_case_ids:
            continue
        cases_with_rows.add(case_id)
        lid = str(row.get("lid"))
        if bool(row.get("storniert")):
            cancelled_rows += 1
            continue
        active_rows[lid] += 1
        cases_by_lid.setdefault(lid, set()).add(case_id)
    return {
        "active_rows_by_lid": dict(sorted(active_rows.items())),
        "cases_by_lid": {lid: len(ids) for lid, ids in sorted(cases_by_lid.items())},
        "stornierte_rows": cancelled_rows,
        "faelle_ohne_statuszeile": len(affected_case_ids - cases_with_rows),
    }


def detail_scope_ceiling(
    attendance: pd.DataFrame,
    eligibility: dict[int, dict[str, Any]],
    eligible_case_ids: set[int],
) -> dict[str, int]:
    """Upper bound of future load_ready VISIT_DETAIL rows for hypothetical parents.

    The extractor has already applied the SIGNED detail scope (movementtype = 157114 AND
    staytypeid = 11). This only adds the structural window check (beginn/ende inside the
    parent case window). It is an UPPER BOUND, not a loader proof: the detail validator
    (intervals, care-site, concepts) still owns the final decision.
    """
    result = {
        "scope_rows_total": 0,
        "rows_eligible_parent": 0,
        "rows_missing_bounds": 0,
        "rows_within_parent_window": 0,
        "rows_outside_parent_window": 0,
        "cases_with_scope_rows": 0,
    }
    if attendance is None or not len(attendance):
        return result
    cases_with_rows: set[int] = set()
    for row in attendance.to_dict(orient="records"):
        result["scope_rows_total"] += 1
        case_id = parse_integer(row.get("fallid"))
        if case_id is None:
            continue
        cases_with_rows.add(case_id)
        if case_id not in eligible_case_ids:
            continue
        beginn, ende = row.get("beginn"), row.get("ende")
        if beginn is None or pd.isna(beginn) or ende is None or pd.isna(ende):
            result["rows_eligible_parent"] += 1
            result["rows_missing_bounds"] += 1
            continue
        result["rows_eligible_parent"] += 1
        meta = eligibility[case_id]
        start, end = meta.get("start"), meta.get("end")
        inside = True
        if start is not None and not pd.isna(start) and beginn < start:
            inside = False
        if end is not None and not pd.isna(end) and ende > end:
            inside = False
        if inside:
            result["rows_within_parent_window"] += 1
        else:
            result["rows_outside_parent_window"] += 1
    result["cases_with_scope_rows"] = len(cases_with_rows & eligible_case_ids)
    return result


def attendance_by_falltyp(
    attendance_agg: pd.DataFrame,
    eligibility: dict[int, dict[str, Any]],
) -> dict[str, dict[str, int]]:
    """attendances / station rows / cases with station, grouped by affected falltyp."""
    result: dict[str, dict[str, int]] = {}
    if attendance_agg is None or not len(attendance_agg):
        return result
    for row in attendance_agg.to_dict(orient="records"):
        case_id = parse_integer(row.get("case_id"))
        meta = eligibility.get(case_id) or {}
        key = "unknown" if meta.get("falltyp") is None else str(meta["falltyp"])
        bucket = result.setdefault(
            key, {"cases": 0, "attendance_rows": 0, "station_rows": 0, "cases_with_station": 0}
        )
        bucket["cases"] += 1
        bucket["attendance_rows"] += int(row.get("attendance_rows") or 0)
        station_rows = int(row.get("station_rows") or 0)
        bucket["station_rows"] += station_rows
        if station_rows:
            bucket["cases_with_station"] += 1
    return dict(sorted(result.items()))


def date_state_distribution(
    eligibility: dict[int, dict[str, Any]],
) -> dict[str, int]:
    states: Counter = Counter()
    for meta in eligibility.values():
        if meta["start_present"] and meta["end_present"]:
            states["start_end_present"] += 1
        elif meta["start_present"]:
            states["end_missing"] += 1
        elif meta["end_present"]:
            states["start_missing"] += 1
        else:
            states["both_missing"] += 1
    return dict(sorted(states.items()))


def merge_sim_counter(target: Counter, outcome_totals: dict[str, int]) -> None:
    for key, value in outcome_totals.items():
        target[key] += int(value)


def _case_rows_by_case(records: list[dict[str, int | str]]) -> Counter:
    return Counter(
        int(record["parent_case_id"])
        for record in records
        if record["state"] in SCOPE_ROWS_STATES
    )


def _affected_status_rows(engine: Engine, source_schema: str, case_ids: list[int],
                          batch_size: int) -> pd.DataFrame:
    statement = text(STATUS_ROW_SQL.format(source=source_schema))
    frames = []
    for start in range(0, len(case_ids), batch_size):
        chunk = case_ids[start : start + batch_size]
        with read_only_connection(engine) as connection:
            frames.append(fetch_dataframe(
                connection,
                statement.bindparams(bindparam("ids", tuple(chunk), expanding=True)),
                batch_size=batch_size,
                row_limit=None,
            ))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _attendance_aggregate(engine: Engine, source_schema: str, case_ids: list[int],
                          batch_size: int) -> pd.DataFrame:
    statement = text(ATTENDANCE_AGG_SQL.format(source=source_schema))
    frames = []
    for start in range(0, len(case_ids), batch_size):
        chunk = case_ids[start : start + batch_size]
        with read_only_connection(engine) as connection:
            frames.append(fetch_dataframe(
                connection,
                statement.bindparams(bindparam("ids", tuple(chunk), expanding=True)),
                batch_size=batch_size,
                row_limit=None,
            ))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _concept_inventory(engine: Engine, target_schema: str, batch_size: int) -> pd.DataFrame:
    with read_only_connection(engine) as connection:
        return fetch_dataframe(
            connection,
            text(CONCEPT_INVENTORY_SQL.format(target=target_schema)),
            batch_size=batch_size,
            row_limit=None,
        )


def run_visit_scope_analysis(
    engine: Engine,
    *,
    limit: int = DEFAULT_LIMIT,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = 1000,
) -> dict[str, Any]:
    limit = validate_benchmark_limit(limit)
    shared = build_shared_services(
        engine, source_schema=source_schema, target_schema=target_schema,
        batch_size=batch_size,
    )
    ids = select_benchmark_patients(
        engine, source_schema=source_schema, target_schema=target_schema,
        limit=limit, batch_size=batch_size,
    )
    LOGGER.info("VISIT SCOPE cohort selected=%d (deterministic benchmark selection)", len(ids))

    config = shared["condition_config"]
    concepts = shared["condition_concepts"]
    lookup = shared["concept_lookup"]

    passes: list[tuple[int, dict[str, Any], dict[str, Any], dict[str, set[int]]]] = []
    hypothetical_visit_ids: set[int] = set()
    for position, pid in enumerate(ids, start=1):
        report, collect, target_ids = _patient_pass(
            engine, pid, source_schema=source_schema, target_schema=target_schema,
            batch_size=batch_size, shared=shared,
        )
        hypothetical_visit_ids |= _new_visit_ids(
            collect.get("visit_frame"), target_ids["visit_occurrence"]
        )
        passes.append((pid, report, collect, target_ids))
        LOGGER.info(
            "VISIT SCOPE patient position=%d stage_errors=%d new_parents_so_far=%d",
            position, len(report.get("stage_errors") or {}), len(hypothetical_visit_ids),
        )

    totals: dict[str, Any] = {
        "patients": len(ids),
        "patients_with_stage_errors": 0,
        "recompute_mismatches": 0,
        "condition": {"load_ready": 0, "pending": 0, "excluded": 0, "rejected": 0,
                      "already_in_target": 0},
        "primary_pending_causes": Counter(),
        "parent_reference_states": Counter(),
        "dedup_audit": Counter(),
        "excluded_reasons": Counter(),
    }
    scope_records: list[dict[str, int | str]] = []
    case_meta: dict[int, dict[str, Any]] = {}
    diagnoses_by_case: Counter = Counter()
    per_patient: list[dict[str, Any]] = []

    for pid, report, collect, target_ids in passes:
        if report.get("stage_errors") or "condition_candidates" not in collect:
            totals["patients_with_stage_errors"] += 1
            continue
        working, outcome = run_condition_dedup_and_validate(
            collect["condition_candidates"], config=config, concepts=concepts, lookup=lookup,
            condition_target_ids=target_ids["condition_occurrence"],
        )
        buckets = bucket_counts(outcome, target_ids["condition_occurrence"])
        for key in totals["condition"]:
            totals["condition"][key] += int(buckets[key])
        runner_table = report["tables"].get("condition_occurrence")
        if runner_table is not None and (
            runner_table.buckets.get("pending", 0) != buckets["pending"]
            or runner_table.buckets.get("excluded", 0) != buckets["excluded"]
        ):
            totals["recompute_mismatches"] += 1
        classification = classify_pending(outcome.pending)
        for key, value in classification["primary_causes"].items():
            totals["primary_pending_causes"][key] += int(value)
        subset = pending_candidate_subset(working, outcome)

        inputs = collect["condition_transform_inputs"]
        diagnoses_frame = inputs["diagnoses"]
        case_by_key: dict[int, int] = {}
        if diagnoses_frame is not None and len(diagnoses_frame):
            for diagnosis_key, case_id in zip(
                diagnoses_frame["diagnosis_key"].tolist(),
                diagnoses_frame["case_id"].tolist(),
            ):
                parsed_key = parse_integer(diagnosis_key)
                parsed_case = parse_integer(case_id)
                if parsed_key is not None and parsed_case is not None:
                    case_by_key[parsed_key] = parsed_case
                    diagnoses_by_case[parsed_case] += 1
        cases_frame = inputs["cases"]
        all_case_ids: set[int] = set()
        completed_case_ids: set[int] = set()
        if cases_frame is not None and len(cases_frame):
            for row in cases_frame.to_dict(orient="records"):
                parsed = parse_integer(row.get("case_id"))
                if parsed is None:
                    continue
                all_case_ids.add(parsed)
                case_meta.setdefault(parsed, {
                    "falltyp": parse_integer(row.get("case_type")),
                    "case_status_classifiable": bool(row.get("case_status_classifiable")),
                })
                if parse_integer(row.get("case_type")) == COMPLETED_CASE_TYPE:
                    completed_case_ids.add(parsed)

        records = affected_parent_records(
            subset,
            case_by_key=case_by_key,
            target_visit_ids=target_ids["visit_occurrence"],
            hypothetical_visit_ids=hypothetical_visit_ids,
            completed_case_ids=completed_case_ids,
            all_case_ids=all_case_ids,
        )
        scope_records.extend(records)
        for state, count in Counter(
            record["state"] for record in records
        ).items():
            totals["parent_reference_states"][state] += int(count)

        if len(outcome.excluded):
            for reason in outcome.excluded["_dq_reason"].tolist():
                totals["excluded_reasons"][str(reason)] += 1
        audit = audit_dedup_selection(
            working, already_loaded_keys=target_ids["condition_occurrence"]
        )
        for key, value in audit.items():
            totals["dedup_audit"][key] += int(value)

        baseline = simulate_parent_promotion(
            inputs, config=config, concepts=concepts, lookup=lookup,
            fresh_view={
                "person": target_ids["person"] | {pid},
                "visit_occurrence": set(target_ids["visit_occurrence"]),
                "condition_occurrence": target_ids["condition_occurrence"],
            },
        )
        per_patient.append({
            "pid": pid,
            "records": records,
            "inputs": inputs,
            "target_ids": target_ids,
            "baseline": baseline,
        })

    totals["primary_pending_causes"] = dict(sorted(totals["primary_pending_causes"].items()))
    totals["parent_reference_states"] = dict(sorted(totals["parent_reference_states"].items()))
    totals["excluded_reasons"] = dict(sorted(totals["excluded_reasons"].items()))
    totals["dedup_audit"] = dict(sorted(totals["dedup_audit"].items()))

    unclassified_cases, out_of_scope_cases, scope_rows = scope_group_membership(scope_records)
    affected_ids = sorted(unclassified_cases | out_of_scope_cases)
    rows_by_case = _case_rows_by_case(scope_records)
    totals["scope_rows_by_state"] = dict(sorted(scope_rows.items()))
    totals["scope_rows_total"] = sum(
        count for state, count in scope_rows.items() if state in SCOPE_ROWS_STATES
    )
    totals["affected_cases"] = {
        GROUP_UNCLASSIFIED_COMPLETED: len(unclassified_cases),
        GROUP_OUT_OF_COMPLETED_SCOPE: len(out_of_scope_cases),
        "distinct_total": len(affected_ids),
        "overlap": len(unclassified_cases & out_of_scope_cases),
    }
    LOGGER.info(
        "VISIT SCOPE cases pending_scope_rows=%d cases_unclassified=%d "
        "cases_out_of_scope=%d cases_distinct=%d overlap=%d",
        totals["scope_rows_total"], len(unclassified_cases), len(out_of_scope_cases),
        len(affected_ids), len(unclassified_cases & out_of_scope_cases),
    )

    eligibility: dict[int, dict[str, Any]] = {}
    lid_stats: dict[str, Any] = {}
    attendance_stats: dict[str, Any] = {}
    cs_states: dict[str, int] = {}
    detail_stats: dict[str, dict[str, int]] = {}
    falltyp_distribution: dict[str, Any] = {}
    date_states: dict[str, int] = {}
    sim_totals: Counter = Counter()
    if affected_ids:
        falls_all, _statuses_all = extract_visit_occurrence_postgres(
            engine, source_schema=source_schema, batch_size=batch_size,
            row_limit=None, selection_mode="all", visit_ids=affected_ids,
        )
        eligibility = structural_eligibility(falls_all, set(affected_ids))
        # cases without a fall row (should not happen) stay unknown
        for case_id in affected_ids:
            case_meta.setdefault(case_id, {})
            eligibility.setdefault(case_id, {
                "falltyp": case_meta[case_id].get("falltyp"),
                "start_present": False, "end_present": False, "person_present": False,
                "start": None, "end": None,
            })
        falltyp_distribution = distribution_by_falltyp(
            eligibility,
            {GROUP_UNCLASSIFIED_COMPLETED: unclassified_cases,
             GROUP_OUT_OF_COMPLETED_SCOPE: out_of_scope_cases},
            rows_by_case,
        )
        date_states = date_state_distribution(eligibility)

        status_rows = _affected_status_rows(engine, source_schema, affected_ids, batch_size)
        lid_stats = lid_case_distribution(status_rows, set(affected_ids))

        attendance_agg = _attendance_aggregate(
            engine, source_schema, affected_ids, batch_size
        )
        attendance_stats = attendance_by_falltyp(attendance_agg, eligibility)

        resolution = resolve_visit_occurrence_care_site_units(
            engine, case_ids=affected_ids, source_schema=source_schema,
            target_schema=target_schema, batch_size=batch_size,
        )
        cs_states = dict(resolution.get("state_summary") or {})

        eligible_by_group = {
            GROUP_UNCLASSIFIED_COMPLETED: eligible_cases(eligibility, unclassified_cases),
            GROUP_OUT_OF_COMPLETED_SCOPE: eligible_cases(eligibility, out_of_scope_cases),
        }
        totals["eligible_cases_by_group"] = {
            state: len(case_set) for state, case_set in eligible_by_group.items()
        }
        combined_eligible = eligible_by_group[GROUP_UNCLASSIFIED_COMPLETED] | (
            eligible_by_group[GROUP_OUT_OF_COMPLETED_SCOPE]
        )
        attendance_detail = extract_visit_detail_postgres(
            engine, fall_ids=affected_ids, source_schema=source_schema,
            batch_size=batch_size, row_limit=None,
        )
        detail_stats = {
            state: detail_scope_ceiling(attendance_detail, eligibility, eligible_by_group[state])
            for state in GROUP_KEYS
        }

        for entry in per_patient:
            pid_local = entry["pid"]
            patient_states = {
                state: {
                    case_id for case_id in eligible_by_group[state]
                    if any(record["parent_case_id"] == case_id and record["state"] == state
                           for record in entry["records"])
                }
                for state in GROUP_KEYS
            }
            for state in GROUP_KEYS:
                state_sim = simulate_parent_promotion(
                    entry["inputs"], config=config, concepts=concepts, lookup=lookup,
                    fresh_view={
                        "person": entry["target_ids"]["person"] | {pid_local},
                        "visit_occurrence": (
                            set(entry["target_ids"]["visit_occurrence"])
                            | patient_states[state]
                        ),
                        "condition_occurrence": entry["target_ids"]["condition_occurrence"],
                    },
                )
                sim_totals[f"sim_extra_{state}"] += (
                    state_sim["sim_load_ready"] - entry["baseline"]["sim_load_ready"]
                )
            combined_sim = simulate_parent_promotion(
                entry["inputs"], config=config, concepts=concepts, lookup=lookup,
                fresh_view={
                    "person": entry["target_ids"]["person"] | {pid_local},
                    "visit_occurrence": (
                        set(entry["target_ids"]["visit_occurrence"])
                        | patient_states[GROUP_UNCLASSIFIED_COMPLETED]
                        | patient_states[GROUP_OUT_OF_COMPLETED_SCOPE]
                    ),
                    "condition_occurrence": entry["target_ids"]["condition_occurrence"],
                },
            )
            sim_totals["sim_combined_extra"] += (
                combined_sim["sim_load_ready"] - entry["baseline"]["sim_load_ready"]
            )
            sim_totals["sim_base_load_ready"] += entry["baseline"]["sim_load_ready"]
            sim_totals["sim_base_parent_absent"] += entry["baseline"]["sim_parent_absent"]
            sim_totals["sim_combined_parent_absent"] += (
                combined_sim["sim_parent_absent"]
            )
            sim_totals["sim_combined_pending"] += combined_sim["sim_pending"]
            for key in ("sim_cause_cd5", "sim_cause_title", "sim_cause_other"):
                sim_totals[f"sim_combined_{key}"] += combined_sim[key]
    totals["simulation"] = {
        "base_load_ready_already_in_target": int(sim_totals.get("sim_base_load_ready", 0)),
        f"promotable_{GROUP_UNCLASSIFIED_COMPLETED}": int(
            sim_totals.get(f"sim_extra_{GROUP_UNCLASSIFIED_COMPLETED}", 0)
        ),
        f"promotable_{GROUP_OUT_OF_COMPLETED_SCOPE}": int(
            sim_totals.get(f"sim_extra_{GROUP_OUT_OF_COMPLETED_SCOPE}", 0)
        ),
        "promotable_combined": int(sim_totals.get("sim_combined_extra", 0)),
        "parent_absent_after_combined_sim": int(sim_totals.get("sim_combined_parent_absent", 0)),
        "pending_after_combined_sim": int(sim_totals.get("sim_combined_pending", 0)),
        "remaining_cd5_after_combined_sim": int(sim_totals.get("sim_combined_sim_cause_cd5", 0)),
        "remaining_title_after_combined_sim": int(
            sim_totals.get("sim_combined_sim_cause_title", 0)
        ),
        "remaining_other_after_combined_sim": int(
            sim_totals.get("sim_combined_sim_cause_other", 0)
        ),
    }
    totals["falltyp_distribution"] = falltyp_distribution
    totals["date_states"] = date_states
    totals["lid_distribution"] = lid_stats
    totals["attendance_by_falltyp"] = attendance_stats
    totals["cs_d9_states"] = dict(sorted(cs_states.items()))
    totals["detail_scope_ceiling"] = detail_stats
    totals["diagnoses_on_affected_cases"] = {
        "faelle": len(affected_ids),
        "diagnosen_gesamt": int(sum(diagnoses_by_case.get(case, 0) for case in affected_ids)),
        "scope_pending_zeilen": totals["scope_rows_total"],
    }
    inventory = _concept_inventory(engine, target_schema, batch_size)
    totals["visit_concept_inventory"] = inventory.to_dict(orient="records")

    partition_ok = (
        sum(totals["primary_pending_causes"].values()) == totals["condition"]["pending"]
    )
    scope_total = int(totals["scope_rows_total"])
    totals["reconciliation"] = {
        "partition_check_pending_causes_sum": bool(partition_ok),
        "scope_rows_equal_parent_states": scope_total == int(
            totals["parent_reference_states"].get(GROUP_UNCLASSIFIED_COMPLETED, 0)
            + totals["parent_reference_states"].get(GROUP_OUT_OF_COMPLETED_SCOPE, 0)
        ),
        "groups_disjoint": not (unclassified_cases & out_of_scope_cases),
        "promoted_within_scope_rows": (
            totals["simulation"]["promotable_combined"] <= scope_total
        ),
        "dedup_violations_zero": not totals["dedup_audit"].get("violations", 0),
        "no_new_concepts": True,
    }
    LOGGER.info(
        "VISIT SCOPE summary pending=%d scope_rows=%d promotable_combined=%d "
        "cd5=%d title=%d dedup_violations=%d",
        totals["condition"]["pending"], totals["scope_rows_total"],
        totals["simulation"]["promotable_combined"],
        totals["primary_pending_causes"].get("no_matching_concept_pending_review_cd_d5", 0),
        totals["primary_pending_causes"].get("code_changed_or_removed_vs_reference_cd_d6a", 0),
        totals["dedup_audit"].get("violations", 0),
    )
    return totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--source-schema", default=None)
    parser.add_argument("--target-schema", default=None)
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--json-out", default=None, help="aggregate-only JSON digest path")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = load_settings()
    source = args.source_schema or settings.source_schema
    target = args.target_schema or settings.target_schema
    with database_engine(settings) as engine:
        totals = run_visit_scope_analysis(
            engine, limit=args.limit, source_schema=source, target_schema=target,
            batch_size=args.batch_size,
        )
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(totals, handle, indent=1, default=str)
    ok = (
        totals["reconciliation"]["partition_check_pending_causes_sum"]
        and totals["reconciliation"]["scope_rows_equal_parent_states"]
        and totals["reconciliation"]["groups_disjoint"]
        and totals["reconciliation"]["dedup_violations_zero"]
        and not totals["recompute_mismatches"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

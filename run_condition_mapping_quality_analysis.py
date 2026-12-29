"""Read-only CONDITION mapping-quality analysis over the benchmark cohort (up to 1000 patients).

Built 28.12.2026 on owner instruction (mapping-quality dossier). This runner NEVER WRITES and
cannot be talked into it: no ``--execute``, no authorization flag, no loader import. Every
database read goes through ``read_only_scope``/``read_only_connection`` and every classification
runs through the UNCHANGED production pipeline (same approval gate, same resolver/title gate,
same CD-D13, same validator) - this module re-applies the production functions, it implements
no second mapping engine.

Parent-first simulation is an in-memory what-if ONLY: the run's ``load_ready`` visit ids are
added to a hypothetical target view and the real transform/CD-D13/validator re-run through
``_rebase_case_target_flags`` - the EXACT mechanism the write path uses for same-transaction
parent promotion. Nothing is inserted anywhere; real write readiness stays with the loader guards.

Data-flow note: the validator's outcome frames carry only the quality columns, so diagnostic
states (parent state, code/compatibility states, code+version) are read from the post-dedup
CANDIDATE subset whose ids are pending - the primary partition itself always comes from the
validator's single ``_dq_reason`` (the first gate that stopped the row) and stays disjoint.

Logs and the JSON digest are aggregate-only: no patient identifier, no row value. ICD code and
catalog-version pairs appear only as aggregated frequency rows, on explicit owner instruction
for this dossier; they carry no patient reference.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from typing import Any

import pandas as pd
import numpy as np
from sqlalchemy.engine import Engine

from config.settings import load_settings
from extract.postgres_utils import read_only_scope
from run_multi_patient_omop_benchmark import (
    build_shared_services,
    select_benchmark_patients,
    validate_benchmark_limit,
)
from run_single_patient_omop_load import (
    COMPLETED_CASE_TYPE,
    _fetch_target_ids,
    _rebase_case_target_flags,
    run_single_patient_omop_dry_run,
)
from shared.condition_deduplication import (
    DEDUP_REASON_CONFLICTING,
    DEDUP_STATE_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SELECTED,
    DEDUP_STATE_SUPERSEDED,
    apply_cd_d13_selection,
    deduplication_decision,
)
from shared.db_engine import database_engine
from transform.condition_occurrence_transform import (
    ApprovedConditionRules,
    transform_condition_occurrence,
)
from transform.visit_occurrence_transform import parse_integer
from validation.condition_occurrence_validation import validate_condition_candidates


LOGGER = logging.getLogger("condition_mapping_quality")

DEFAULT_LIMIT = 50

PARENT_ABSENT_REASON = "parent_visit_absent_cd_d8"
CD_D5_REASON = "no_matching_concept_pending_review_cd_d5"
TITLE_GATE_REASON = "code_changed_or_removed_vs_reference_cd_d6a"
VISIT_STATE_IN_TARGET = "parent_visit_in_target"

MAPPING_CAUSE_KEYS = frozenset({
    CD_D5_REASON, TITLE_GATE_REASON, "concept_not_verifiable",
})

PARENT_STATE_TARGET = "parent_visit_already_in_target"
PARENT_STATE_HYPOTHETICAL = "parent_visit_load_ready_this_run"
PARENT_STATE_UNCLASSIFIED_COMPLETED = "parent_visit_completed_but_unclassified"
PARENT_STATE_OUT_OF_COMPLETED_SCOPE = "parent_visit_outside_completed_case_scope"
PARENT_STATE_NOT_A_CASE = "parent_visit_not_a_case"

# Disjoint primary causes: every pending row carries exactly one validator reason (the FIRST
# gate that stopped it). These buckets are a partition; the sum is asserted, never padded.
PENDING_CAUSE_LABELS = (
    PARENT_ABSENT_REASON,
    CD_D5_REASON,
    TITLE_GATE_REASON,
    "dedup_conflicting_cd_d13",
    "concept_not_verifiable",
    "person_identifier_unresolved",
    "person_missing_in_target",
    "catalog_date_plausibility_guard",
    "approval_gate_closed_no_concept_may_be_written",
    "other_documented_reason",
)


def pending_cause_key(reason: str) -> str:
    if reason == DEDUP_REASON_CONFLICTING:
        return "dedup_conflicting_cd_d13"
    if reason in (PARENT_ABSENT_REASON, CD_D5_REASON, TITLE_GATE_REASON):
        return reason
    if reason.startswith("condition_concept_not_verifiable"):
        return "concept_not_verifiable"
    if reason == "person_identifier_unresolved":
        return "person_identifier_unresolved"
    if reason == "person_missing_in_target":
        return "person_missing_in_target"
    if reason.startswith("diagnosed_date_outside_catalog_horizon"):
        return "catalog_date_plausibility_guard"
    if reason.startswith("approval_gate_closed"):
        return "approval_gate_closed_no_concept_may_be_written"
    return "other_documented_reason"


def classify_pending(pending: pd.DataFrame) -> dict[str, Any]:
    """Partition the pending outcome frame by its single validator reason (disjoint)."""
    total = int(len(pending))
    primary: Counter[str] = Counter()
    concept_states: Counter[str] = Counter()
    code_states: Counter[str] = Counter()
    if total:
        for reason in pending["_dq_reason"].tolist():
            primary[pending_cause_key(str(reason))] += 1
        for state in pending.get("_concept_state", pd.Series(dtype=object)).dropna().tolist():
            concept_states[str(state)] += 1
        for state in pending.get("_code_state", pd.Series(dtype=object)).dropna().tolist():
            code_states[str(state)] += 1
    assert sum(primary.values()) == total, "pending cause partition must equal the bucket"
    return {
        "pending_total": total,
        "primary_causes": {label: int(primary.get(label, 0)) for label in PENDING_CAUSE_LABELS},
        "outcome_concept_states": dict(sorted(concept_states.items())),
        "outcome_code_states": dict(sorted(code_states.items())),
    }


def parent_reference_states(
    pending_candidates: pd.DataFrame,
    *,
    case_by_key: dict[int, int],
    target_visit_ids: set[int],
    hypothetical_visit_ids: set[int],
    completed_case_ids: set[int],
    all_case_ids: set[int],
) -> Counter[str]:
    """Where the parent of each parent-absent pending actually is (disjoint by parent id).

    A parent-absent candidate carries NO ``visit_occurrence_id`` (the transform only fills it
    when the parent is already in the target), so the parent is resolved through the source
    linkage ``_diagnosis_key -> diagnoses.case_id`` - case id IS the visit id in this model.
    """
    states: Counter[str] = Counter()
    if pending_candidates.empty or not {"_v_dq_reason", "_dq_reason"} & set(pending_candidates):
        return states
    mask = _reason_column(pending_candidates) == PARENT_ABSENT_REASON
    for raw_key in pending_candidates.loc[mask, "_diagnosis_key"].tolist():
        key = parse_integer(raw_key)
        parent_id = case_by_key.get(key) if key is not None else None
        if parent_id is None:
            states[PARENT_STATE_NOT_A_CASE] += 1
        elif parent_id in target_visit_ids:
            states[PARENT_STATE_TARGET] += 1
        elif parent_id in hypothetical_visit_ids:
            states[PARENT_STATE_HYPOTHETICAL] += 1
        elif parent_id in completed_case_ids:
            states[PARENT_STATE_UNCLASSIFIED_COMPLETED] += 1
        elif parent_id in all_case_ids:
            states[PARENT_STATE_OUT_OF_COMPLETED_SCOPE] += 1
        else:
            states[PARENT_STATE_NOT_A_CASE] += 1
    return states


def pending_diagnostics(pending_candidates: pd.DataFrame) -> dict[str, Any]:
    """Diagnostic states of pending rows from the post-dedup candidate subset (NOT summed
    against the primary partition - they overlap with it by design)."""
    diagnostics: dict[str, Any] = {
        "compatibility_states": {},
        "visit_states": {},
        "additional_parent_absence_also_applies": 0,
    }
    if pending_candidates.empty:
        return diagnostics
    for column, key in (("_compatibility_state", "compatibility_states"), ("_visit_state", "visit_states")):
        if column in pending_candidates:
            diagnostics[key] = dict(sorted(Counter(
                str(v) for v in pending_candidates[column].dropna().tolist()
            ).items()))
    if "_dq_reason" in pending_candidates or "_v_dq_reason" in pending_candidates:
        reasons = _reason_column(pending_candidates)
        blocked_elsewhere = reasons != PARENT_ABSENT_REASON
        also_parent_missing = pending_candidates["_visit_state"] != VISIT_STATE_IN_TARGET
        diagnostics["additional_parent_absence_also_applies"] = int(
            (blocked_elsewhere & also_parent_missing).sum()
        )
    return diagnostics


def code_gap_records(pending_candidates: pd.DataFrame) -> list[dict[str, Any]]:
    """Aggregated (code, version, cause, state) rows for pending rows with a REAL mapping gap.

    Parent-only pendings are not gaps (their concept is resolved and verified). Records carry
    no patient and no row value - only code, catalog version and pipeline state names.
    """
    records: list[dict[str, Any]] = []
    if pending_candidates.empty or not {"_v_dq_reason", "_dq_reason"} & set(pending_candidates):
        return records
    reasons = _reason_column(pending_candidates)
    for row, reason in zip(pending_candidates.to_dict("records"), reasons.tolist()):
        cause = pending_cause_key(str(reason))
        if cause not in MAPPING_CAUSE_KEYS:
            continue
        code = row.get("_diagnosis_code")
        version = row.get("_catalog_version_id")
        records.append({
            "code": None if code is None else str(code),
            "version": None if version is None or pd.isna(version) else int(version),
            "cause": cause,
            "code_state": None if row.get("_code_state") is None else str(row["_code_state"]),
            "compatibility": (
                None if row.get("_compatibility_state") is None
                else str(row["_compatibility_state"])
            ),
        })
    return records


def audit_dedup_selection(
    candidates: pd.DataFrame, *, already_loaded_keys: set[int]
) -> dict[str, int]:
    """Consistency audit of the REAL CD-D13 outcome against its group semantics (no second
    selection is performed): a normal group has exactly one selected active row, a conflicting
    group only conflicting rows, a grandfathered group only grandfathered rows AND at least one
    member id in the target; inactive rows carry no decision."""
    result = {
        "candidate_rows": int(len(candidates)),
        "conflicting_rows": 0,
        "groups_multi_selection": 0,
        "groups_no_selection": 0,
        "groups_mixed_selection": 0,
        "grandfathered_group_not_in_target": 0,
        "groups_skipped_no_active_rows": 0,
        "violations": 0,
    }
    if candidates.empty or "_dedup_state" not in candidates:
        return result
    states = candidates["_dedup_state"].fillna("")
    result["conflicting_rows"] = int((states == DEDUP_STATE_CONFLICTING).sum())
    if "_row_state" in candidates:
        active_mask = candidates["_row_state"].astype(str) == "active"
    else:
        active_mask = pd.Series(True, index=candidates.index)
    group_column = "_diagnosis_key" if "_diagnosis_key" in candidates else None
    keys = (
        candidates[group_column].to_numpy() if group_column is not None
        else np.zeros(len(candidates))
    )
    work = candidates.assign(_s=states, _a=active_mask.to_numpy(), _g=keys)
    for _key, group in work.groupby("_g", sort=False):
        group_active = group["_a"].astype(bool)
        if not bool(group_active.any()):
            # a fully cancelled group carries no decision by production design
            result["groups_skipped_no_active_rows"] += 1
            continue
        group_states = group["_s"]
        active_states = group_states[group_active]
        selected = int((active_states == DEDUP_STATE_SELECTED).sum())
        has_grand = bool((active_states == DEDUP_STATE_GRANDFATHERED).any())
        has_conf = bool((active_states == DEDUP_STATE_CONFLICTING).any())
        distinct_active = set(active_states.tolist())
        if has_grand:
            if distinct_active != {DEDUP_STATE_GRANDFATHERED}:
                result["groups_mixed_selection"] += 1
        elif has_conf:
            if distinct_active != {DEDUP_STATE_CONFLICTING}:
                result["groups_mixed_selection"] += 1
        elif selected > 1:
            result["groups_multi_selection"] += 1
        elif selected == 0:
            result["groups_no_selection"] += 1
        elif distinct_active - {DEDUP_STATE_SELECTED, DEDUP_STATE_SUPERSEDED}:
            result["groups_mixed_selection"] += 1
        if has_grand:
            member_ids = {
                parsed for parsed in (
                    parse_integer(v) for v in group["condition_occurrence_id"].tolist()
                )
                if parsed is not None
            }
            if not member_ids & already_loaded_keys:
                result["grandfathered_group_not_in_target"] += 1
    result["violations"] = (
        result["groups_multi_selection"]
        + result["groups_no_selection"]
        + result["groups_mixed_selection"]
        + result["grandfathered_group_not_in_target"]
    )
    return result


def run_condition_dedup_and_validate(
    candidates: pd.DataFrame, *, config: dict[str, Any], concepts: Any, lookup: Any,
    condition_target_ids: set[int],
):
    """The production tail (CD-D13 + validator) re-applied on candidate frames."""
    working = candidates.copy()
    decision = deduplication_decision(config)
    if decision is not None and decision.enabled:
        working = apply_cd_d13_selection(
            working, decision=decision, already_loaded_keys=set(condition_target_ids)
        )
    outcome = validate_condition_candidates(
        working, approved_concepts=concepts, concept_lookup=lookup
    )
    return working, outcome


def bucket_counts(outcome, condition_target_ids: set[int]) -> dict[str, int]:
    """Reproduce the runner's EXACT condition buckets (grandfathering view), so the analysis
    totals reconcile with the benchmark counters 1:1."""
    already = 0
    for raw in outcome.load_ready.get("condition_occurrence_id", pd.Series(dtype=object)).tolist():
        parsed = parse_integer(raw)
        if parsed is not None and parsed in condition_target_ids:
            already += 1
    excluded_already = 0
    for raw in outcome.excluded.get("condition_occurrence_id", pd.Series(dtype=object)).tolist():
        parsed = parse_integer(raw)
        if parsed is not None and parsed in condition_target_ids:
            excluded_already += 1
    return {
        "load_ready": int(len(outcome.load_ready)) - already,
        "pending": int(len(outcome.pending)),
        "excluded": int(len(outcome.excluded)) - excluded_already,
        "rejected": int(len(outcome.rejected)),
        "already_in_target": already + excluded_already,
    }


def pending_candidate_subset(working: pd.DataFrame, outcome) -> pd.DataFrame:
    """Post-dedup candidate rows whose ids landed in the validator's pending bucket, carrying
    the VALIDATOR reason as ``_v_dq_reason`` (the candidate frame has no final reason column)."""
    if outcome.pending.empty or "condition_occurrence_id" not in working:
        return working.iloc[0:0]
    reason_by_id = {
        parse_integer(row["condition_occurrence_id"]): str(row.get("_dq_reason") or "")
        for row in outcome.pending.to_dict("records")
        if parse_integer(row["condition_occurrence_id"]) is not None
    }
    ids = working["condition_occurrence_id"].map(parse_integer)
    subset = working.loc[ids.isin(set(reason_by_id))].copy()
    subset["_v_dq_reason"] = ids.loc[subset.index].map(reason_by_id).fillna("")
    return subset


def _reason_column(subset: pd.DataFrame):
    column = "_v_dq_reason" if "_v_dq_reason" in subset else "_dq_reason"
    return subset[column].astype(str)


def simulate_parent_promotion(
    inputs: dict[str, Any],
    *,
    config: dict[str, Any],
    concepts: Any,
    lookup: Any,
    fresh_view: dict[str, set[int]],
) -> dict[str, int]:
    """In-memory what-if: hypothetical parents present, ALL other gates unchanged.

    Uses ``_rebase_case_target_flags`` + the real transform/CD-D13/validator - the exact
    promotion mechanism of the write path, applied without any transaction.
    """
    cases = _rebase_case_target_flags(
        inputs["cases"], fresh_view["person"], fresh_view["visit_occurrence"]
    )
    rules = ApprovedConditionRules.from_config(config, concepts)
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
    _working, outcome = run_condition_dedup_and_validate(
        candidates, config=config, concepts=concepts, lookup=lookup,
        condition_target_ids=fresh_view["condition_occurrence"],
    )
    sim_parent_absent = 0
    if len(outcome.pending) and "_dq_reason" in outcome.pending:
        sim_parent_absent = int((outcome.pending["_dq_reason"] == PARENT_ABSENT_REASON).sum())
    sim_causes: Counter[str] = Counter(
        pending_cause_key(str(r)) for r in outcome.pending.get("_dq_reason", pd.Series(dtype=object)).tolist()
    ) if len(outcome.pending) else Counter()
    return {
        "sim_load_ready": int(len(outcome.load_ready)),
        "sim_pending": int(len(outcome.pending)),
        "sim_excluded": int(len(outcome.excluded)),
        "sim_rejected": int(len(outcome.rejected)),
        "sim_parent_absent": sim_parent_absent,
        "sim_cause_" + "cd5": int(sim_causes.get(CD_D5_REASON, 0)),
        "sim_cause_" + "title": int(sim_causes.get(TITLE_GATE_REASON, 0)),
        "sim_cause_" + "other": int(sum(
            count for cause, count in sim_causes.items()
            if cause not in (CD_D5_REASON, TITLE_GATE_REASON, PARENT_ABSENT_REASON)
        )),
    }


def _patient_pass(engine: Engine, pid: int, *, source_schema: str, target_schema: str,
                  batch_size: int, shared: dict[str, Any]):
    collect: dict[str, Any] = {}
    with read_only_scope(engine):
        report = run_single_patient_omop_dry_run(
            engine, pid,
            source_schema=source_schema, target_schema=target_schema,
            batch_size=batch_size,
            visit_rules=shared["visit_rules"],
            approved_detail_concepts=shared["approved_detail_concepts"],
            condition_config=shared["condition_config"],
            condition_concepts=shared["condition_concepts"],
            concept_lookup=shared["concept_lookup"],
            condition_resolver=shared["condition_resolver"],
            catalog_years=shared["catalog_years"],
            collect=collect,
        )
    target_ids = _fetch_target_ids(
        engine, pid, target_schema=target_schema, batch_size=batch_size
    )
    return report, collect, target_ids


def _new_visit_ids(visit_frame, target_visit_ids: set[int]) -> set[int]:
    ids: set[int] = set()
    if visit_frame is not None and len(visit_frame):
        for raw in visit_frame["visit_occurrence_id"].tolist():
            parsed = parse_integer(raw)
            if parsed is not None and parsed not in target_visit_ids:
                ids.add(parsed)
    return ids


def run_analysis(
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
    LOGGER.info("CONDITION QUALITY cohort selected=%d (deterministic benchmark selection)", len(ids))

    # The hypothetical parent set must be complete BEFORE any simulation runs, so pass A
    # collects the read-phase frames + visit ids, pass B classifies and simulates.
    passes: list[tuple[int, dict[str, Any], dict[str, Any], dict[str, set[int]]]] = []
    hypothetical_visit_ids: set[int] = set()
    for position, pid in enumerate(ids, start=1):
        report, collect, target_ids = _patient_pass(
            engine, pid, source_schema=source_schema, target_schema=target_schema,
            batch_size=batch_size, shared=shared,
        )
        hypothetical_visit_ids |= _new_visit_ids(collect.get("visit_frame"), target_ids["visit_occurrence"])
        passes.append((pid, report, collect, target_ids))
        LOGGER.info(
            "CONDITION QUALITY patient position=%d stage_errors=%d new_parents_so_far=%d",
            position, len(report.get("stage_errors") or {}), len(hypothetical_visit_ids),
        )

    totals: dict[str, Any] = {
        "patients": len(ids),
        "patients_with_stage_errors": 0,
        "condition": {"load_ready": 0, "pending": 0, "excluded": 0, "rejected": 0,
                      "already_in_target": 0},
        "visit": {"load_ready_hypothetical": len(hypothetical_visit_ids), "in_target_total": 0},
        "person_already_in_target": 0,
        "recompute_mismatches": 0,
        "primary_pending_causes": Counter(),
        "outcome_concept_states": Counter(),
        "outcome_code_states": Counter(),
        "compatibility_states": Counter(),
        "visit_states_pending": Counter(),
        "parent_reference_states": Counter(),
        "additional_parent_absence_also_applies": 0,
        "excluded_reasons": Counter(),
        "dedup_audit": Counter(),
        "simulation": Counter(),
        "code_gap_rows": 0,
        "patients_with_mapping_gaps": 0,
        "gap_pairs": Counter(),
        "gap_pair_causes": {},
    }
    config = shared["condition_config"]
    concepts = shared["condition_concepts"]
    lookup = shared["concept_lookup"]
    for pid, report, collect, target_ids in passes:
        totals["visit"]["in_target_total"] += len(target_ids["visit_occurrence"])
        if report.get("stage_errors"):
            totals["patients_with_stage_errors"] += 1
            continue
        totals["person_already_in_target"] += int(
            report["tables"]["person"].buckets.get("already_in_target", 0)
        )
        if "condition_candidates" not in collect:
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
        _merge(totals["primary_pending_causes"], classification["primary_causes"])
        _merge(totals["outcome_concept_states"], classification["outcome_concept_states"])
        _merge(totals["outcome_code_states"], classification["outcome_code_states"])

        subset = pending_candidate_subset(working, outcome)
        diagnostics = pending_diagnostics(subset)
        _merge(totals["compatibility_states"], diagnostics["compatibility_states"])
        _merge(totals["visit_states_pending"], diagnostics["visit_states"])
        totals["additional_parent_absence_also_applies"] += diagnostics[
            "additional_parent_absence_also_applies"
        ]
        cases = collect["condition_transform_inputs"]["cases"]
        case_by_key: dict[int, int] = {}
        diagnoses_frame = collect["condition_transform_inputs"]["diagnoses"]
        if diagnoses_frame is not None and len(diagnoses_frame):
            for diagnosis_key, case_id in zip(
                diagnoses_frame["diagnosis_key"].tolist(),
                diagnoses_frame["case_id"].tolist(),
            ):
                parsed_key = parse_integer(diagnosis_key)
                parsed_case = parse_integer(case_id)
                if parsed_key is not None and parsed_case is not None:
                    case_by_key[parsed_key] = parsed_case
        all_case_ids: set[int] = set()
        completed_case_ids: set[int] = set()
        if cases is not None and len(cases):
            for case_id, case_type in zip(
                cases["case_id"].tolist(), cases["case_type"].tolist()
            ):
                parsed = parse_integer(case_id)
                if parsed is not None:
                    all_case_ids.add(parsed)
                    if parse_integer(case_type) == COMPLETED_CASE_TYPE:
                        completed_case_ids.add(parsed)
        _merge(totals["parent_reference_states"], parent_reference_states(
            subset,
            case_by_key=case_by_key,
            target_visit_ids=target_ids["visit_occurrence"],
            hypothetical_visit_ids=hypothetical_visit_ids,
            completed_case_ids=completed_case_ids,
            all_case_ids=all_case_ids,
        ))
        gaps = code_gap_records(subset)
        totals["code_gap_rows"] += len(gaps)
        if gaps:
            totals["patients_with_mapping_gaps"] += 1
        for record in gaps:
            totals["gap_pairs"][(record["code"], record["version"])] += 1
            totals["gap_pair_causes"].setdefault(
                f"{record['code']}|{record['version']}", Counter()
            )[record["cause"]] += 1
        if len(outcome.excluded):
            _merge(totals["excluded_reasons"], dict(Counter(
                str(r) for r in outcome.excluded["_dq_reason"].tolist()
            )))
        _merge(totals["dedup_audit"], audit_dedup_selection(
            working, already_loaded_keys=target_ids["condition_occurrence"]
        ))
        _merge(totals["simulation"], simulate_parent_promotion(
            collect["condition_transform_inputs"],
            config=config, concepts=concepts, lookup=lookup,
            fresh_view={
                "person": target_ids["person"] | {pid},
                "visit_occurrence": target_ids["visit_occurrence"] | hypothetical_visit_ids,
                "condition_occurrence": target_ids["condition_occurrence"],
            },
        ))

    totals["primary_pending_causes"] = dict(sorted(totals["primary_pending_causes"].items()))
    totals["outcome_concept_states"] = dict(sorted(totals["outcome_concept_states"].items()))
    totals["outcome_code_states"] = dict(sorted(totals["outcome_code_states"].items()))
    totals["compatibility_states"] = dict(sorted(totals["compatibility_states"].items()))
    totals["visit_states_pending"] = dict(sorted(totals["visit_states_pending"].items()))
    totals["parent_reference_states"] = dict(sorted(totals["parent_reference_states"].items()))
    totals["excluded_reasons"] = dict(sorted(totals["excluded_reasons"].items()))
    totals["simulation"] = dict(sorted(totals["simulation"].items()))
    totals["dedup_audit"] = dict(sorted(totals["dedup_audit"].items()))
    totals["gap_pairs_top"] = [
        {"code": code, "version": version, "count": count,
         "causes": dict(sorted(totals["gap_pair_causes"][f"{code}|{version}"].items()))}
        for (code, version), count in totals["gap_pairs"].most_common(25)
    ]
    totals["gap_pair_count"] = len(totals["gap_pairs"])
    totals["gap_codes_distinct"] = len({code for code, _v in totals["gap_pairs"]})
    del totals["gap_pairs"]
    del totals["gap_pair_causes"]
    totals["partition_check_pending_causes_sum"] = (
        sum(totals["primary_pending_causes"].values()) == totals["condition"]["pending"]
    )
    totals["promoted_by_simulation"] = (
        totals["simulation"].get("sim_load_ready", 0) - totals["condition"]["load_ready"]
    )
    LOGGER.info(
        "CONDITION QUALITY summary patients=%d pending=%d excluded=%d load_ready=%d "
        "rejected=%d partition_ok=%s sim_load_ready=%d promoted=%d dedup_violations=%d",
        totals["patients"], totals["condition"]["pending"], totals["condition"]["excluded"],
        totals["condition"]["load_ready"], totals["condition"]["rejected"],
        totals["partition_check_pending_causes_sum"],
        totals["simulation"].get("sim_load_ready", 0), totals["promoted_by_simulation"],
        totals["dedup_audit"].get("violations", 0),
    )
    return totals


def _merge(target: Counter, source: dict[str, int]) -> None:
    for key, value in source.items():
        target[key] += int(value)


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
        totals = run_analysis(
            engine, limit=args.limit, source_schema=source, target_schema=target,
            batch_size=args.batch_size,
        )
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(totals, handle, indent=1, default=str)
    ok = (
        totals["partition_check_pending_causes_sum"]
        and not totals["dedup_audit"].get("violations", 0)
        and not totals["recompute_mismatches"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

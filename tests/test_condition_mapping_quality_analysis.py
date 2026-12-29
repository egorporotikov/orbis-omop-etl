"""Offline tests for the read-only CONDITION mapping-quality analysis runner.

Everything runs on synthetic frames and stub analyzers; no test calls ``load_settings()``, no
test connects to any database, and the shipped ``mappings/*.json`` is never edited - approved
behaviour is exercised through the synthetic configuration of ``single_patient_harness``.
"""

import ast
import json
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from single_patient_harness import stub_resolver, synthetic_approved_config
from shared.condition_deduplication import (
    DEDUP_REASON_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SELECTED,
    DEDUP_STATE_SUPERSEDED,
)
from shared.condition_occurrence_mapping import (
    ApprovedConditionConcepts,
    load_condition_mapping_config,
)
from transform.condition_occurrence_transform import (
    ApprovedConditionRules,
    transform_condition_occurrence,
)
from run_condition_mapping_quality_analysis import (
    CD_D5_REASON,
    PARENT_ABSENT_REASON,
    PARENT_STATE_HYPOTHETICAL,
    PARENT_STATE_NOT_A_CASE,
    PARENT_STATE_OUT_OF_COMPLETED_SCOPE,
    PARENT_STATE_TARGET,
    PARENT_STATE_UNCLASSIFIED_COMPLETED,
    TITLE_GATE_REASON,
    audit_dedup_selection,
    bucket_counts,
    classify_pending,
    code_gap_records,
    parent_reference_states,
    pending_candidate_subset,
    pending_cause_key,
    pending_diagnostics,
    run_condition_dedup_and_validate,
    simulate_parent_promotion,
)
from validation.condition_occurrence_validation import CONDITION_QUALITY_COLUMNS


AS_OF = date(2026, 12, 22)
RUNNER_SOURCE = Path("run_condition_mapping_quality_analysis.py").read_text(encoding="utf-8")


def synthetic_concepts() -> ApprovedConditionConcepts:
    return ApprovedConditionConcepts(
        condition_type_concept_id=32020,
        approved_by="synthetic-reviewer",
        approved_at="2026-12-22",
        provenance="synthetic test decision, no clinical meaning",
        vocabulary_pin="Condition Type unversioned (measured 2026-12-22)",
    )


def condition_lookup_stub():
    standard = types.SimpleNamespace(
        domain_id="Condition", invalid_reason=None, standard_concept="S"
    )
    return types.SimpleNamespace(lookup_by_id=lambda concept_id: standard)


def pending_frame(reasons):
    rows = []
    for index, reason in enumerate(reasons, start=1):
        rows.append({
            **{column: None for column in CONDITION_QUALITY_COLUMNS},
            "condition_occurrence_id": index,
            "visit_occurrence_id": 7000 + index,
            "_record_state": "pending_review",
            "_concept_state": "pending_review",
            "_code_state": "mapped_unique_standard_target",
            "_dq_reason": DEDUP_REASON_CONFLICTING if reason == "CONFLICTING" else reason,
        })
    return pd.DataFrame(rows, columns=list(CONDITION_QUALITY_COLUMNS))


def candidates_frame(rows):
    base = {
        "condition_occurrence_id": 101,
        "_diagnosis_key": 1,
        "_diagnosis_code": "A01.0",
        "_catalog_version_id": 43,
        "_dedup_state": DEDUP_STATE_SELECTED,
        "_row_state": "active",
        "_dq_reason": PARENT_ABSENT_REASON,
        "_visit_state": "parent_visit_absent_cd_d8",
        "_compatibility_state": "catalog_version_confirmed",
        "visit_occurrence_id": 7001,
    }
    merged = []
    for overrides in rows:
        record = dict(base)
        record.update(overrides)
        merged.append(record)
    return pd.DataFrame(merged)


def frames(*, visit_in_target=False):
    diagnoses = pd.DataFrame([{
        "diagnosis_key": 1, "case_id": 7001, "diagnosis_master_id": 10,
        "diagnosis_code": "A01.0", "catalog_version_id": 43,
    }])
    classifications = pd.DataFrame([{
        "classification_key": 101, "diagnosis_key": 1, "diagnosis_kind_id": 1,
        "main_or_secondary": "H", "determined_at": "2024-05-10",
        "cancellation_type_id": None,
    }])
    cases = pd.DataFrame([{
        "case_id": 7001, "person_source_id": "000123", "case_type": 2,
        "person_in_target": True, "visit_in_target": visit_in_target,
    }])
    windows = pd.DataFrame([{
        "case_id": 7001, "case_start_at": "2024-05-01", "case_end_at": "2024-05-20",
    }])
    return {
        "classifications": classifications,
        "diagnoses": diagnoses,
        "cases": cases,
        "windows": windows,
        "resolver": stub_resolver(confirmed=(43,)),
        "title_states": {},
        "catalog_years": {43: 2024},
        "as_of": AS_OF,
    }


def pipeline_services():
    payload = synthetic_approved_config()
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary, "condition_occurrence_mapping.json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        config = load_condition_mapping_config(path)
    return config, synthetic_concepts(), condition_lookup_stub()


class CauseClassificationTests(unittest.TestCase):
    def test_partition_is_disjoint_and_labeled(self):
        pending = pending_frame([
            PARENT_ABSENT_REASON, PARENT_ABSENT_REASON,
            CD_D5_REASON, TITLE_GATE_REASON,
            "CONFLICTING",
            "condition_concept_not_verifiable_no_registry",
            "person_missing_in_target",
            "diagnosed_date_outside_catalog_horizon_cd_d3",
        ])
        result = classify_pending(pending)
        self.assertEqual(result["pending_total"], 8)
        causes = result["primary_causes"]
        self.assertEqual(causes[PARENT_ABSENT_REASON], 2)
        self.assertEqual(causes[CD_D5_REASON], 1)
        self.assertEqual(causes[TITLE_GATE_REASON], 1)
        self.assertEqual(causes["dedup_conflicting_cd_d13"], 1)
        self.assertEqual(causes["concept_not_verifiable"], 1)
        self.assertEqual(causes["person_missing_in_target"], 1)
        self.assertEqual(causes["catalog_date_plausibility_guard"], 1)
        self.assertEqual(sum(causes.values()), result["pending_total"])

    def test_unknown_reason_lands_in_other_never_dropped(self):
        pending = pending_frame(["some_future_validator_reason"])
        result = classify_pending(pending)
        self.assertEqual(result["primary_causes"]["other_documented_reason"], 1)
        self.assertEqual(sum(result["primary_causes"].values()), 1)

    def test_empty_partition(self):
        result = classify_pending(pending_frame([]))
        self.assertEqual(result["pending_total"], 0)
        self.assertEqual(sum(result["primary_causes"].values()), 0)

    def test_pending_cause_key_is_total(self):
        for reason in ("", "x", None if False else "y"):
            self.assertIn(pending_cause_key(str(reason)), (
                "other_documented_reason",
            ))


class DiagnosticStateTests(unittest.TestCase):
    def test_parent_reference_states_are_disjoint_by_parent(self):
        subset = candidates_frame([
            {"condition_occurrence_id": 1, "_diagnosis_key": 1},   # parent in target
            {"condition_occurrence_id": 2, "_diagnosis_key": 2},   # parent hypothetical
            {"condition_occurrence_id": 3, "_diagnosis_key": 3},   # completed, unclassified
            {"condition_occurrence_id": 4, "_diagnosis_key": 4},   # incomplete case
            {"condition_occurrence_id": 5, "_diagnosis_key": 5},   # no case linkage
        ])
        states = parent_reference_states(
            subset,
            case_by_key={1: 500, 2: 600, 3: 700, 4: 800},
            target_visit_ids={500},
            hypothetical_visit_ids={600},
            completed_case_ids={700},
            all_case_ids={700, 800},
        )
        self.assertEqual(states[PARENT_STATE_TARGET], 1)
        self.assertEqual(states[PARENT_STATE_HYPOTHETICAL], 1)
        self.assertEqual(states[PARENT_STATE_UNCLASSIFIED_COMPLETED], 1)
        self.assertEqual(states[PARENT_STATE_OUT_OF_COMPLETED_SCOPE], 1)
        self.assertEqual(states[PARENT_STATE_NOT_A_CASE], 1)
        self.assertEqual(sum(states.values()), 5)

    def test_multi_cause_parent_absence_counted_separately(self):
        subset = candidates_frame([
            {"condition_occurrence_id": 1, "_dq_reason": CD_D5_REASON,
             "_visit_state": "parent_visit_absent_cd_d8"},
            {"condition_occurrence_id": 2, "_dq_reason": CD_D5_REASON,
             "_visit_state": "parent_visit_in_target"},
            {"condition_occurrence_id": 3, "_dq_reason": PARENT_ABSENT_REASON,
             "_visit_state": "parent_visit_absent_cd_d8"},
        ])
        diagnostics = pending_diagnostics(subset)
        self.assertEqual(diagnostics["additional_parent_absence_also_applies"], 1)
        self.assertEqual(diagnostics["visit_states"]["parent_visit_absent_cd_d8"], 2)

    def test_code_gap_records_exclude_parent_only_pendings(self):
        subset = candidates_frame([
            {"condition_occurrence_id": 1, "_dq_reason": PARENT_ABSENT_REASON},
            {"condition_occurrence_id": 2, "_dq_reason": CD_D5_REASON,
             "_code_state": "code_absent_or_invalid"},
            {"condition_occurrence_id": 3, "_dq_reason": TITLE_GATE_REASON},
        ])
        records = code_gap_records(subset)
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertEqual(
                set(record), {"code", "version", "cause", "code_state", "compatibility"}
            )
        self.assertEqual({r["cause"] for r in records}, {CD_D5_REASON, TITLE_GATE_REASON})

    def test_pending_candidate_subset_maps_validator_reason(self):
        working = candidates_frame([
            {"condition_occurrence_id": 1}, {"condition_occurrence_id": 2},
        ])
        outcome = types.SimpleNamespace(pending=pending_frame([PARENT_ABSENT_REASON]).iloc[:1])
        subset = pending_candidate_subset(working, outcome)
        self.assertEqual(len(subset), 1)
        self.assertEqual(subset.iloc[0]["_v_dq_reason"], PARENT_ABSENT_REASON)


class DedupAuditTests(unittest.TestCase):
    def test_clean_cd_d13_outcome_has_zero_violations(self):
        candidates = candidates_frame([
            # group 1: one superseded, one selected; group 2: fully grandfathered, loaded before
            {"condition_occurrence_id": 1, "_dedup_state": DEDUP_STATE_SUPERSEDED,
             "_diagnosis_key": 1},
            {"condition_occurrence_id": 2, "_dedup_state": DEDUP_STATE_SELECTED,
             "_diagnosis_key": 1},
            {"condition_occurrence_id": 3, "_dedup_state": DEDUP_STATE_GRANDFATHERED,
             "_diagnosis_key": 2},
        ])
        audit = audit_dedup_selection(candidates, already_loaded_keys={3})
        self.assertEqual(audit["violations"], 0)
        self.assertEqual(audit["conflicting_rows"], 0)

    def test_grandfathered_group_needs_no_fresh_selection(self):
        candidates = candidates_frame([
            {"condition_occurrence_id": 1, "_dedup_state": DEDUP_STATE_GRANDFATHERED,
             "_diagnosis_key": 1},
            {"condition_occurrence_id": 2, "_dedup_state": DEDUP_STATE_GRANDFATHERED,
             "_diagnosis_key": 1},
        ])
        audit = audit_dedup_selection(candidates, already_loaded_keys={2})
        self.assertEqual(audit["grandfathered_group_not_in_target"], 0)
        self.assertEqual(audit["violations"], 0)
        orphan = audit_dedup_selection(candidates, already_loaded_keys=set())
        self.assertEqual(orphan["grandfathered_group_not_in_target"], 1)
        self.assertEqual(orphan["violations"], 1)

    def test_planted_inconsistencies_are_flagged(self):
        candidates = candidates_frame([
            {"condition_occurrence_id": 1, "_dedup_state": DEDUP_STATE_SELECTED,
             "_diagnosis_key": 1},
            {"condition_occurrence_id": 2, "_dedup_state": DEDUP_STATE_SELECTED,
             "_diagnosis_key": 1},
            {"condition_occurrence_id": 3, "_dedup_state": DEDUP_STATE_SUPERSEDED,
             "_diagnosis_key": 2},
            {"condition_occurrence_id": 4, "_dedup_state": DEDUP_STATE_GRANDFATHERED,
             "_diagnosis_key": 2},
            {"condition_occurrence_id": 5, "_dedup_state": DEDUP_STATE_SUPERSEDED,
             "_diagnosis_key": 3},
        ])
        audit = audit_dedup_selection(candidates, already_loaded_keys=set())
        self.assertEqual(audit["groups_multi_selection"], 1)
        self.assertEqual(audit["groups_no_selection"], 1)
        self.assertEqual(audit["groups_mixed_selection"], 1)
        self.assertEqual(audit["grandfathered_group_not_in_target"], 1)
        self.assertEqual(audit["violations"], 4)


class ProductionMechanismTests(unittest.TestCase):
    def test_parent_absent_candidate_is_pending_with_d8_reason(self):
        inputs = frames(visit_in_target=False)
        config, concepts, lookup = pipeline_services()
        working, outcome = run_condition_dedup_and_validate(
            transform_condition_occurrence(
                inputs["classifications"], inputs["diagnoses"], inputs["cases"],
                inputs["windows"], inputs["resolver"],
                rules=ApprovedConditionRules.from_config(config, concepts),
                title_states={}, catalog_years={43: 2024}, as_of=AS_OF,
            ),
            config=config, concepts=concepts, lookup=lookup,
            condition_target_ids=set(),
        )
        self.assertEqual(len(outcome.pending), 1)
        self.assertEqual(outcome.pending.iloc[0]["_dq_reason"], PARENT_ABSENT_REASON)
        self.assertEqual(len(outcome.load_ready), 0)
        self.assertEqual(len(working), 1)

    def test_simulation_promotes_only_via_hypothetical_parent(self):
        inputs = frames(visit_in_target=False)
        config, concepts, lookup = pipeline_services()
        base = simulate_parent_promotion(
            inputs, config=config, concepts=concepts, lookup=lookup,
            fresh_view={"person": {123}, "visit_occurrence": set(),
                        "condition_occurrence": set()},
        )
        self.assertEqual(base["sim_load_ready"], 0)
        self.assertEqual(base["sim_parent_absent"], 1)
        promoted = simulate_parent_promotion(
            inputs, config=config, concepts=concepts, lookup=lookup,
            fresh_view={"person": {123}, "visit_occurrence": {7001},
                        "condition_occurrence": set()},
        )
        self.assertEqual(promoted["sim_load_ready"], 1)
        self.assertEqual(promoted["sim_parent_absent"], 0)
        self.assertEqual(promoted["sim_pending"], 0)

    def test_simulation_keeps_mapping_gates_closed(self):
        inputs = frames(visit_in_target=False)
        inputs["diagnoses"].loc[0, "diagnosis_code"] = "B02.1"  # ambiguous under the stub
        config, concepts, lookup = pipeline_services()
        promoted = simulate_parent_promotion(
            inputs, config=config, concepts=concepts, lookup=lookup,
            fresh_view={"person": {123}, "visit_occurrence": {7001},
                        "condition_occurrence": set()},
        )
        self.assertEqual(promoted["sim_load_ready"], 0)
        self.assertEqual(promoted["sim_cause_cd5"], 1)

    def test_bucket_counts_mirror_runner_semantics(self):
        outcome = types.SimpleNamespace(
            load_ready=pd.DataFrame({"condition_occurrence_id": [1, 2]}),
            excluded=pd.DataFrame({"condition_occurrence_id": [3, 4]}),
            pending=pending_frame([PARENT_ABSENT_REASON]),
            rejected=pd.DataFrame(columns=["condition_occurrence_id"]),
        )
        counts = bucket_counts(outcome, {2, 3})
        self.assertEqual(counts["load_ready"], 1)
        self.assertEqual(counts["excluded"], 1)
        self.assertEqual(counts["already_in_target"], 2)
        self.assertEqual(counts["pending"], 1)


def source_without_docstrings(source: str) -> str:
    tree = ast.parse(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(
                body[0].value, ast.Constant
            ) and isinstance(body[0].value.value, str):
                for number in range(body[0].lineno, body[0].end_lineno + 1):
                    lines[number - 1] = ""
    return "\n".join(lines)


class SourceDisciplineTests(unittest.TestCase):
    def test_runner_has_no_write_surface(self):
        tree = ast.parse(RUNNER_SOURCE)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
        self.assertFalse([m for m in imported if m.startswith("load")], sorted(imported))
        code = source_without_docstrings(RUNNER_SOURCE)
        for forbidden in ("--execute", "authorize", "INSERT", "UPDATE", "DELETE", "MERGE",
                          ".execute(", "connection.begin", "commit("):
            self.assertNotIn(forbidden, code, forbidden)
        self.assertIn("read_only_scope", code)
        self.assertIn("_rebase_case_target_flags", code)

    def test_runner_references_no_shipped_mapping_file(self):
        code = source_without_docstrings(RUNNER_SOURCE)
        self.assertNotIn("mappings/", code)
        self.assertNotIn("load_condition_mapping_config", code)


if __name__ == "__main__":
    unittest.main()

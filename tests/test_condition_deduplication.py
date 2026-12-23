"""CD-D13 deduplication (dossier §24, signed by Egor Porotikov on 2026-12-23).

This file carries two things: (1) the test-only reference selector, which documents the decided
rule and must never move into production, and (2) the shipped-state guards that pin the signed
reality - the registry block, the single production home (shared/condition_deduplication.py plus
the two runners) and the fact that the transformer and the loader stay dedup-free.
"""

import json
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from shared.condition_deduplication import (
    DEDUP_REASON_CONFLICTING,
    DEDUP_REASON_GRANDFATHERED,
    DEDUP_REASON_SUPERSEDED,
    DEDUP_STATE_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SELECTED,
    DEDUP_STATE_SUPERSEDED,
    DeduplicationConfigError,
    SIGNED_SELECTION_PRIORITY,
    apply_cd_d13_selection,
    deduplication_decision,
)
from shared.condition_occurrence_mapping import (
    ApprovedConditionConcepts,
    load_condition_mapping_config,
)
from validation.condition_occurrence_validation import validate_condition_candidates

REPO_ROOT = Path(__file__).resolve().parents[1]
SHIPPED_MAPPING_PATH = REPO_ROOT / "mappings" / "condition_occurrence_mapping.json"

DIAGARTID_PRIORITY = {5: 0, 4: 1, 2: 2}
FALLBACK_PRIORITY = len(DIAGARTID_PRIORITY)

GRANDFATHERED = "grandfathered_group_already_loaded"
CONFLICTING = "dedup_conflicting_group_no_selection"
SELECTED = "dedup_selection_cd_d13"


def cd_d13_reference_select(rows, *, already_loaded_keys=()):
    """Return {diagnosis_key: {"state", "classification_key"?}} for one person's candidate rows.

    Each row needs: classification_key, diagnosis_key, active, diagartid, determined_at,
    diagnosis_code, catalog_version_id, concept_id. No concept is ever chosen over another.
    """
    loaded = set(already_loaded_keys)
    groups: dict[object, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["diagnosis_key"], []).append(row)

    decisions = {}
    for diagnosis_key, group in groups.items():
        if any(row["classification_key"] in loaded for row in group):
            decisions[diagnosis_key] = {"state": GRANDFATHERED, "classification_key": None}
            continue
        active = [row for row in group if row["active"]]
        if not active:
            decisions[diagnosis_key] = {"state": "no_active_classification", "classification_key": None}
            continue
        if (
            len({row["diagnosis_code"] for row in active}) > 1
            or len({row["catalog_version_id"] for row in active}) > 1
            or len({row["concept_id"] for row in active}) > 1
        ):
            decisions[diagnosis_key] = {"state": CONFLICTING, "classification_key": None}
            continue

        def rank(row):
            priority = DIAGARTID_PRIORITY.get(row["diagartid"], FALLBACK_PRIORITY)
            moment = row["determined_at"]
            latest = moment is None, -moment.toordinal() if moment is not None else 0
            return (priority, latest, row["classification_key"])

        winner = min(active, key=rank)
        decisions[diagnosis_key] = {"state": SELECTED, "classification_key": winner["classification_key"]}
    return decisions


def _row(key, diagnosis, *, active=True, diagartid=5, determined_at=None,
         code="I80.1", version=23, concept=439314):
    return {
        "classification_key": key,
        "diagnosis_key": diagnosis,
        "active": active,
        "diagartid": diagartid,
        "determined_at": determined_at,
        "diagnosis_code": code,
        "catalog_version_id": version,
        "concept_id": concept,
    }


class CdD13ReferenceTests(unittest.TestCase):
    def test_discharge_diagnosis_wins_over_admission_and_department(self) -> None:
        rows = [
            _row(28028, 13342, diagartid=2, determined_at=date(2014, 1, 3)),
            _row(28029, 13342, diagartid=4, determined_at=date(2014, 1, 4)),
            _row(15132, 13342, diagartid=4, determined_at=date(2014, 1, 5)),
            _row(15133, 13342, diagartid=5, determined_at=date(2014, 1, 5)),
        ]
        decision = cd_d13_reference_select(rows)
        self.assertEqual(decision[13342]["classification_key"], 15133)
        self.assertEqual(decision[13342]["state"], SELECTED)

    def test_department_beats_admission_when_no_discharge_exists(self) -> None:
        rows = [
            _row(10, 1, diagartid=2),
            _row(11, 1, diagartid=4),
        ]
        self.assertEqual(cd_d13_reference_select(rows)[1]["classification_key"], 11)

    def test_unknown_diagartid_ranks_below_known_stages(self) -> None:
        rows = [
            _row(20, 1, diagartid=9),
            _row(21, 1, diagartid=2),
        ]
        self.assertEqual(cd_d13_reference_select(rows)[1]["classification_key"], 21)

    def test_latest_feststdatum_then_smallest_key_breaks_ties(self) -> None:
        rows = [
            _row(31, 1, diagartid=5, determined_at=date(2014, 1, 1)),
            _row(32, 1, diagartid=5, determined_at=date(2014, 1, 9)),
            _row(33, 1, diagartid=5, determined_at=date(2014, 1, 9)),
        ]
        self.assertEqual(cd_d13_reference_select(rows)[1]["classification_key"], 32)
        undated = cd_d13_reference_select([
            _row(40, 2, diagartid=5, determined_at=None),
            _row(41, 2, diagartid=5, determined_at=date(2014, 1, 1)),
        ])
        self.assertEqual(undated[2]["classification_key"], 41)

    def test_cancelled_rows_are_never_selected(self) -> None:
        rows = [
            _row(50, 1, diagartid=5, active=False),
            _row(51, 1, diagartid=2, active=True),
        ]
        self.assertEqual(cd_d13_reference_select(rows)[1]["classification_key"], 51)
        all_dead = cd_d13_reference_select([_row(52, 1, active=False)])
        self.assertEqual(all_dead[1]["state"], "no_active_classification")
        self.assertIsNone(all_dead[1]["classification_key"])

    def test_grandfathering_overrides_the_priority_chain(self) -> None:
        rows = [
            _row(15132, 13342, diagartid=4),
            _row(15133, 13342, diagartid=5),
        ]
        decision = cd_d13_reference_select(rows, already_loaded_keys={15132})
        self.assertEqual(decision[13342]["state"], GRANDFATHERED)
        self.assertIsNone(decision[13342]["classification_key"])

    def test_conflicting_group_selects_nothing(self) -> None:
        rows = [
            _row(60, 1, diagartid=5, code="I80.1"),
            _row(61, 1, diagartid=4, code="I80.0"),
        ]
        decision = cd_d13_reference_select(rows)
        self.assertEqual(decision[1]["state"], CONFLICTING)
        self.assertIsNone(decision[1]["classification_key"])
        for mix in (
            [_row(62, 2, diagartid=5, version=23), _row(63, 2, diagartid=5, version=43)],
            [_row(64, 3, diagartid=5, concept=439314), _row(65, 3, diagartid=5, concept=198082)],
        ):
            decision = cd_d13_reference_select(mix)
            self.assertEqual(list(decision.values())[0]["state"], CONFLICTING)

    def test_selection_keeps_the_cd_d10_id_rule(self) -> None:
        rows = [_row(70, 1, diagartid=2), _row(71, 1, diagartid=5)]
        winner = cd_d13_reference_select(rows)[1]["classification_key"]
        self.assertEqual(winner, 71)
        self.assertTrue(all(row["classification_key"] != winner or row["diagartid"] == 5 for row in rows))

    def test_groups_are_decided_independently(self) -> None:
        rows = [
            _row(80, 1, diagartid=5),
            _row(81, 2, diagartid=2),
            _row(82, 2, diagartid=4),
        ]
        decision = cd_d13_reference_select(rows, already_loaded_keys={80})
        self.assertEqual(decision[1]["state"], GRANDFATHERED)
        self.assertEqual(decision[2]["classification_key"], 82)


class CdD13ShippedStateTests(unittest.TestCase):
    """The signed reality of 2026-12-23, machine-checked."""

    def test_shipped_registry_block_is_the_signed_decision(self) -> None:
        config = load_condition_mapping_config()
        block = config["deduplication"]
        self.assertEqual(block["rule"], "CD-D13")
        self.assertEqual(block["approval_status"], "approved")
        self.assertEqual(block["approved_by"], "Egor Porotikov")
        self.assertEqual(block["approved_at"], "2026-12-23")
        self.assertEqual(block["grandfathering"], "mandatory")
        self.assertEqual(block["conflicting_group_action"], "pending_review")
        self.assertEqual(tuple(block["selection_priority"]), SIGNED_SELECTION_PRIORITY)
        decision = deduplication_decision(config)
        self.assertIsNotNone(decision)
        self.assertTrue(decision.enabled)
        self.assertEqual(decision.approved_by, "Egor Porotikov")

    def test_dedup_home_is_shared_module_and_runners_not_transform_or_loader(self) -> None:
        for relative in (
            "shared/condition_deduplication.py",
            "run_condition_occurrence_single_load.py",
            "run_condition_occurrence_chain.py",
        ):
            text = (REPO_ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("cd_d13", text.lower(), relative)
        for relative in (
            "transform/condition_occurrence_transform.py",
            "load/condition_occurrence_load.py",
        ):
            text = (REPO_ROOT / relative).read_text(encoding="utf-8").lower()
            for token in ("cd_d13", "cd-d13", "dedup", "grandfather", "canonical"):
                self.assertNotIn(token, text, f"{relative} must stay a dedup-free layer")

    def test_approved_block_without_signer_or_chain_is_refused_at_load(self) -> None:
        payload = json.loads(SHIPPED_MAPPING_PATH.read_text(encoding="utf-8"))
        mutations = {
            "unsigned": lambda block: block.pop("approved_by"),
            "wrong_chain": lambda block: block.__setitem__("selection_priority", ["diagartid_2_first"]),
            "optional_grandfathering": lambda block: block.__setitem__("grandfathering", "optional"),
            "silent_conflict": lambda block: block.__setitem__("conflicting_group_action", "auto_pick"),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                mutated = json.loads(json.dumps(payload))
                mutate(mutated["deduplication"])
                with tempfile.TemporaryDirectory() as temporary:
                    path = Path(temporary, "condition_occurrence_mapping.json")
                    path.write_text(json.dumps(mutated), encoding="utf-8")
                    with self.assertRaises((ValueError, DeduplicationConfigError)):
                        load_condition_mapping_config(path)

    def test_absent_block_keeps_the_rule_inert(self) -> None:
        self.assertIsNone(deduplication_decision({}))
        frame = _frame([
            _candidate(1, 10, diagartid=4),
            _candidate(2, 10, diagartid=5),
        ])
        untouched = apply_cd_d13_selection(frame, decision=None, already_loaded_keys=())
        self.assertTrue(untouched["_dedup_state"].isna().all())
        pending = _decision(approval_status="pending")
        inert = apply_cd_d13_selection(frame, decision=pending, already_loaded_keys=(1,))
        self.assertTrue(inert["_dedup_state"].isna().all())

    def test_loader_write_guards_stay_single_record_only(self) -> None:
        loader_text = (REPO_ROOT / "load" / "condition_occurrence_load.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("dry_run", loader_text)
        self.assertEqual(loader_text.count("connection.execute(condition_table.insert()"), 1)


def _decision(*, approval_status="approved"):
    from shared.condition_deduplication import DeduplicationDecision

    return DeduplicationDecision(
        enabled=approval_status == "approved",
        policy="one_omop_row_per_diagnosis_row",
        approval_status=approval_status,
        approved_by="Egor Porotikov" if approval_status == "approved" else None,
        approved_at="2026-12-23" if approval_status == "approved" else None,
    )


def _candidate(identifier, diagnosis_key, *, diagartid=5, determined_at=None,
               code="I80.1", version=23, concept=439314, active=True):
    return {
        "condition_occurrence_id": identifier,
        "_diagnosis_key": diagnosis_key,
        "_diagnosis_kind_id": diagartid,
        "_determined_at": determined_at,
        "_row_state": "active" if active else "cancelled_cd_d1_excluded",
        "condition_concept_id": concept,
        "_diagnosis_code": code,
        "_catalog_version_id": version,
    }


def _frame(rows):
    return pd.DataFrame(rows)


class CdD13ProductionSelectionTests(unittest.TestCase):
    """The production pass mirrors the decided semantics on real DataFrames."""

    def test_priority_and_tie_breaks(self) -> None:
        frame = _frame([
            _candidate(28028, 10, diagartid=2, determined_at=date(2014, 1, 3)),
            _candidate(28029, 10, diagartid=4, determined_at=date(2014, 1, 4)),
            _candidate(15132, 10, diagartid=4, determined_at=date(2014, 1, 5)),
            _candidate(15133, 10, diagartid=5, determined_at=date(2014, 1, 5)),
        ])
        result = apply_cd_d13_selection(frame, decision=_decision())
        states = dict(zip(result["condition_occurrence_id"], result["_dedup_state"]))
        self.assertEqual(states[15133], DEDUP_STATE_SELECTED)
        self.assertEqual(states[28028], DEDUP_STATE_SUPERSEDED)
        self.assertEqual(states[15132], DEDUP_STATE_SUPERSEDED)

        tie = _frame([
            _candidate(31, 11, diagartid=5, determined_at=date(2014, 1, 1)),
            _candidate(32, 11, diagartid=5, determined_at=date(2014, 1, 9)),
            _candidate(33, 11, diagartid=5, determined_at=date(2014, 1, 9)),
        ])
        states = dict(
            zip(
                apply_cd_d13_selection(tie, decision=_decision())["condition_occurrence_id"],
                apply_cd_d13_selection(tie, decision=_decision())["_dedup_state"],
            )
        )
        self.assertEqual(states[32], DEDUP_STATE_SELECTED)
        self.assertEqual(states[33], DEDUP_STATE_SUPERSEDED)

    def test_cancelled_rows_never_win_and_stay_untagged(self) -> None:
        frame = _frame([
            _candidate(50, 12, diagartid=5, active=False),
            _candidate(51, 12, diagartid=2, active=True),
        ])
        result = apply_cd_d13_selection(frame, decision=_decision())
        states = dict(zip(result["condition_occurrence_id"], result["_dedup_state"]))
        self.assertEqual(states[51], DEDUP_STATE_SELECTED)
        self.assertIsNone(states[50])

    def test_grandfathering_covers_the_whole_group(self) -> None:
        frame = _frame([
            _candidate(15132, 13342, diagartid=4),
            _candidate(15133, 13342, diagartid=5),
            _candidate(999, 13343, diagartid=5),
        ])
        result = apply_cd_d13_selection(frame, decision=_decision(), already_loaded_keys={15132})
        states = dict(zip(result["condition_occurrence_id"], result["_dedup_state"]))
        self.assertEqual(states[15132], DEDUP_STATE_GRANDFATHERED)
        self.assertEqual(states[15133], DEDUP_STATE_GRANDFATHERED)
        self.assertEqual(states[999], DEDUP_STATE_SELECTED)

    def test_conflicting_group_never_selects(self) -> None:
        for rival in (
            _candidate(61, 14, diagartid=4, code="I80.0"),
            _candidate(61, 14, diagartid=4, version=43),
            _candidate(61, 14, diagartid=4, concept=198082),
        ):
            frame = _frame([_candidate(60, 14, diagartid=5), rival])
            result = apply_cd_d13_selection(frame, decision=_decision())
            states = set(result["_dedup_state"].dropna())
            self.assertEqual(states, {DEDUP_STATE_CONFLICTING})

    def test_input_frame_is_never_mutated(self) -> None:
        frame = _frame([_candidate(70, 15, diagartid=2), _candidate(71, 15, diagartid=5)])
        apply_cd_d13_selection(frame, decision=_decision())
        self.assertNotIn("_dedup_state", frame.columns)

    def test_validator_routes_each_dedup_state(self) -> None:
        concepts = ApprovedConditionConcepts(
            condition_type_concept_id=32020,
            approved_by="synthetic-reviewer",
            approved_at="2026-12-23",
            provenance="synthetic test decision, no clinical meaning",
            vocabulary_pin="synthetic",
        )
        standard = types.SimpleNamespace(
            domain_id="Condition", invalid_reason=None, standard_concept="S"
        )
        lookup = types.SimpleNamespace(lookup_by_id=lambda concept_id: standard)
        base_states = (None, DEDUP_STATE_SELECTED, DEDUP_STATE_SUPERSEDED,
                       DEDUP_STATE_GRANDFATHERED, DEDUP_STATE_CONFLICTING)
        records = []
        for offset, state in enumerate(base_states):
            records.append({
                **_candidate(80 + offset, 16, diagartid=5),
                "person_id": 123,
                "condition_type_concept_id": 32020,
                "condition_start_date": date(2014, 1, 5),
                "condition_start_datetime": None,
                "condition_end_date": None,
                "condition_end_datetime": None,
                "stop_reason": None,
                "provider_id": None,
                "visit_detail_id": None,
                "condition_source_value": "I80.1 [23]",
                "condition_source_concept_id": None,
                "condition_status_source_value": None,
                "_start_state": "ok_inside_case_window",
                "_person_state": "person_in_target",
                "_visit_state": "parent_visit_in_target",
                "visit_occurrence_id": 6350,
                "condition_status_concept_id": None,
                "_concept_state": "unique_standard_condition_target_applied",
                "_compatibility_state": "catalog_version_pair_confirmed_by_code",
                "_title_gate_state": "unchanged",
                "_catalog_date_state": "ok_within_catalog_horizon",
                "_record_state": "load_eligible_candidate",
                "_id_conflict": False,
                "_dedup_state": state,
            })
        frame = pd.DataFrame(records)
        outcome = validate_condition_candidates(
            frame, approved_concepts=concepts, concept_lookup=lookup
        )
        self.assertEqual(
            sorted(outcome.load_ready["condition_occurrence_id"]), [80, 81]
        )
        excluded_reasons = set(outcome.excluded["_dq_reason"])
        self.assertIn(DEDUP_REASON_SUPERSEDED, excluded_reasons)
        self.assertIn(DEDUP_REASON_GRANDFATHERED, excluded_reasons)
        self.assertIn(DEDUP_REASON_CONFLICTING, set(outcome.pending["_dq_reason"]))


if __name__ == "__main__":
    unittest.main()

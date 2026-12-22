"""Synthetic tests for the section 17.5 historical code confirmations (ICD-10-GM 2006 close-out).

Offline only: injected synthetic configurations and the phase-3 stub analyzer. The shipped
``mappings/condition_occurrence_mapping.json`` is never edited - its four prepared entries are
asserted to be PENDING and inert. Reviewer identities are test data, not persons.
"""

import json
from pathlib import Path
import tempfile
import unittest

from test_condition_occurrence_phase3 import (
    AS_OF,
    StubAnalyzer,
    approved_config_payload,
    condition_lookup_stub,
    frames,
    make_row,
    synthetic_concepts,
)

from shared.condition_occurrence_mapping import (
    COMPATIBILITY_PAIR_CONFIRMED,
    COMPATIBILITY_PAIR_TARGET_DRIFT,
    COMPATIBILITY_PENDING,
    ConditionCodeResolver,
    active_historical_pair_confirmations,
    condition_mapping_overview,
    historical_confirmation_problems,
    historical_confirmation_summary,
    load_condition_mapping_config,
)
from transform.condition_occurrence_transform import (
    ApprovedConditionRules,
    transform_condition_occurrence,
)
from validation.condition_occurrence_validation import validate_condition_candidates

SHIPPED_MAPPING_PATH = Path("mappings", "condition_occurrence_mapping.json")


def make_entry(code="A01.0", version=23, target=2001, status="approved", **overrides):
    entry = {
        "diagnosis_code": code,
        "catalog_version_id": version,
        "target_concept_id": target,
        "reference_catalog_version_id": 43,
        "title_state_vs_reference": "unchanged",
        "title_state_measured_at": "2026-12-22",
        "title_state_report": "data/output/synthetic_pruefpaket.json",
        "approval_status": status,
        "reviewed_by": "synthetic-reviewer" if status == "approved" else None,
        "reviewed_at": "2026-12-22" if status == "approved" else None,
        "decision_scope": "exactly this pair",
        "scope_limitation": "no version confirmation, no extension",
    }
    entry.update(overrides)
    return entry


def load_block_config(entries, *, confirmed=(43,)):
    payload = approved_config_payload(confirmed_ids=confirmed)
    payload["historical_code_confirmations"] = {
        "status": "synthetic",
        "reference_catalog_version_id": 43,
        "entries": entries,
    }
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary, "condition_occurrence_mapping.json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        return load_condition_mapping_config(path)


class ShippedBlockGuardTests(unittest.TestCase):
    """The 2006 block is signed per pair: four approved entries (Egor Porotikov, 2026-12-22),
    version 23 otherwise pending, every other 2006 code still releases nothing."""

    SIGNED_PAIRS = {
        ("C54.1", 23): 4247238,
        ("C54.8", 23): 198082,
        ("I80.1", 23): 439314,
        ("I89.8", 23): 435835,
    }

    def setUp(self) -> None:
        self.config = load_condition_mapping_config()

    def test_shipped_block_carries_four_signed_entries_and_no_pending_left(self) -> None:
        summary = historical_confirmation_summary(self.config)
        self.assertTrue(summary["present"])
        self.assertEqual(summary["entries"], 4)
        self.assertEqual(summary["approved"], 4)
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["reference_catalog_version_id"], 43)
        active = active_historical_pair_confirmations(self.config)
        self.assertEqual(
            {(c.diagnosis_code, c.catalog_version_id): c.target_concept_id
             for c in active.values()},
            self.SIGNED_PAIRS,
        )
        for confirmation in active.values():
            self.assertEqual(confirmation.reviewed_by, "Egor Porotikov")
            self.assertEqual(confirmation.reviewed_at, "2026-12-22")
        overview = condition_mapping_overview(self.config)
        self.assertEqual(
            overview["version_compatibility"]["historical_code_confirmations"], summary
        )

    def test_shipped_pairs_are_active_and_every_other_2006_code_releases_nothing(self) -> None:
        resolver = ConditionCodeResolver.from_config(StubAnalyzer(), self.config)
        neighbour = resolver.resolve("A01.0", 23)
        self.assertEqual(neighbour.compatibility, COMPATIBILITY_PENDING)
        self.assertFalse(neighbour.assigns_concept)
        c_pair = resolver.resolve("C77.2", 23)
        self.assertEqual(c_pair.compatibility, COMPATIBILITY_PENDING)
        rules = ApprovedConditionRules.from_config(self.config, synthetic_concepts())
        self.assertEqual(rules.pair_confirmed_pairs, frozenset(self.SIGNED_PAIRS))
        self.assertTrue(rules.pair_confirmed("C54.1", 23))
        self.assertFalse(rules.pair_confirmed("A01.0", 23))
        self.assertFalse(rules.pair_confirmed("C77.2", 23))

    def test_shipped_version_23_stays_pending_and_versions_unchanged(self) -> None:
        block = self.config["version_compatibility"]
        self.assertIn(23, block["pending_catalog_version_ids"])
        self.assertNotIn(23, block["confirmed_catalog_version_ids"])
        self.assertEqual(
            sorted(int(v) for v in block["confirmed_catalog_version_ids"]),
            [21, 22, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38,
             39, 40, 41, 42, 43],
        )


class HistoricalBlockContractTests(unittest.TestCase):
    def test_approved_entry_without_reviewer_refuses_to_load(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            load_block_config([make_entry(reviewed_by=None)])
        self.assertIn("approved_without_reviewer_identity", str(ctx.exception))

    def test_approved_entry_without_date_or_with_bad_date_refuses_to_load(self) -> None:
        with self.assertRaises(ValueError):
            load_block_config([make_entry(reviewed_at=None)])
        with self.assertRaises(ValueError) as ctx:
            load_block_config([make_entry(reviewed_at="22.12.2026")])
        self.assertIn("reviewed_at_not_iso", str(ctx.exception))

    def test_duplicate_pairs_refuse_to_load(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            load_block_config([make_entry(), make_entry()])
        self.assertIn("duplicate_pair", str(ctx.exception))

    def test_entry_on_a_globally_confirmed_version_refuses_to_load(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            load_block_config([make_entry(version=43, reviewed_at="2026-12-22")])
        self.assertIn("covers_globally_confirmed_version_43", str(ctx.exception))

    def test_missing_evidence_and_scope_fields_refuse_to_load(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            load_block_config([make_entry(title_state_report="")])
        self.assertIn("title_state_report_missing", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            load_block_config([make_entry(scope_limitation="")])
        self.assertIn("scope_limitation_missing", str(ctx.exception))

    def test_invalid_approval_status_refuses_to_load(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            load_block_config([make_entry(status="auto_approved")])
        self.assertIn("approval_status_invalid", str(ctx.exception))

    def test_pending_entries_load_but_stay_inert(self) -> None:
        config = load_block_config([make_entry(status="pending")])
        self.assertEqual(active_historical_pair_confirmations(config), {})
        self.assertEqual(historical_confirmation_summary(config)["pending"], 1)

    def test_absent_block_stays_valid(self) -> None:
        payload = approved_config_payload()
        self.assertEqual(historical_confirmation_problems(payload), [])


class PairConfirmationResolverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_block_config([make_entry()])

    def test_signed_pair_releases_an_unconfirmed_version_for_that_pair_only(self) -> None:
        resolver = ConditionCodeResolver.from_config(StubAnalyzer(), self.config)
        released = resolver.resolve("A01.0", 23)
        self.assertEqual(released.compatibility, COMPATIBILITY_PAIR_CONFIRMED)
        self.assertTrue(released.assigns_concept)
        neighbour = resolver.resolve("E11", 23)
        self.assertEqual(neighbour.compatibility, COMPATIBILITY_PENDING)
        self.assertEqual(resolver.as_report()["historical_pair_confirmations_active"], 1)

    def test_target_drift_fails_closed(self) -> None:
        config = load_block_config([make_entry(target=9999)])
        resolver = ConditionCodeResolver.from_config(StubAnalyzer(), config)
        resolution = resolver.resolve("A01.0", 23)
        self.assertEqual(resolution.compatibility, COMPATIBILITY_PAIR_TARGET_DRIFT)
        self.assertFalse(resolution.assigns_concept)
        self.assertEqual(resolution.target_concept_id, 0)

    def test_rules_reject_a_pair_crossing_a_confirmed_version(self) -> None:
        payload = approved_config_payload()
        payload["historical_code_confirmations"] = {
            "reference_catalog_version_id": 43,
            "entries": [make_entry(version=43)],
        }
        self.assertIn(
            "covers_globally_confirmed_version_43",
            "; ".join(historical_confirmation_problems(payload)),
        )


class PairConfirmationTransformerTests(unittest.TestCase):
    """A signed pair entry applies its concept only under a re-measured unchanged title."""

    def setUp(self) -> None:
        self.config = load_block_config([make_entry()])
        self.rules = ApprovedConditionRules.from_config(self.config, synthetic_concepts())
        self.assertIn(("A01.0", 23), self.rules.pair_confirmed_pairs)

    def _row_2006(self, **overrides):
        base = {
            "version": 23,
            "feststdatum": "2006-05-10",
            "start": "2006-05-01",
            "end": "2006-05-20",
        }
        base.update(overrides)
        return make_row(**base)

    def _transform(self, rows, *, title_states, rules=None):
        diagnoses, classifications, cases, windows = frames(rows=rows)
        return transform_condition_occurrence(
            classifications,
            diagnoses,
            cases,
            windows,
            ConditionCodeResolver.from_config(StubAnalyzer(), self.config),
            rules=self.rules if rules is None else rules,
            title_states=title_states,
            catalog_years={43: 2026, 23: 2006},
            as_of=AS_OF,
        )

    def _validate(self, candidates):
        return validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )

    def test_signed_pair_with_unchanged_title_applies_the_confirmed_concept(self) -> None:
        candidates = self._transform([self._row_2006()], title_states={("A01.0", 23): "unchanged"})
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 2001)
        self.assertEqual(row["_compatibility_state"], COMPATIBILITY_PAIR_CONFIRMED)
        self.assertEqual(row["_title_gate_state"], "unchanged")
        self.assertEqual(len(self._validate(candidates).load_ready), 1)

    def test_changed_title_holds_the_pair_even_signed(self) -> None:
        candidates = self._transform([self._row_2006()], title_states={("A01.0", 23): "changed"})
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 0)
        self.assertEqual(row["_concept_state"], "held_by_title_gate_cd_d6a")
        outcome = self._validate(candidates)
        self.assertEqual(len(outcome.load_ready), 0)
        self.assertEqual(
            outcome.pending.iloc[0]["_dq_reason"],
            "code_changed_or_removed_vs_reference_cd_d6a",
        )

    def test_unmeasured_title_fails_closed_for_a_signed_pair(self) -> None:
        candidates = self._transform([self._row_2006()], title_states={})
        self.assertEqual(candidates.iloc[0]["_title_gate_state"], "unknown")
        self.assertEqual(candidates.iloc[0]["condition_concept_id"], 0)

    def test_pending_entry_applies_nothing(self) -> None:
        config = load_block_config([make_entry(status="pending")])
        rules = ApprovedConditionRules.from_config(config, synthetic_concepts())
        self.config = config
        candidates = self._transform(
            [self._row_2006()], title_states={("A01.0", 23): "unchanged"}, rules=rules
        )
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 0)
        self.assertEqual(row["_compatibility_state"], COMPATIBILITY_PENDING)


if __name__ == "__main__":
    unittest.main()

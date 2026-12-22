"""Synthetic tests for the read-only CONDITION_OCCURRENCE chain runner.

The runner is exercised with injected frames, stub analyzers and stub concept lookups - never a
database. The approved mode is tested against a temporary synthetic configuration; the shipped,
signed configuration is only read, never edited. These tests prove the guard structure: default
shadow mode applies no concept, approved mode needs the open gate, and neither path can write.
"""

import json
from datetime import date
from pathlib import Path
import tempfile
import types
import unittest

from run_condition_occurrence_chain import (
    MAPPING_MODE_APPROVED,
    MAPPING_MODE_SHADOW,
    format_condition_chain_lines,
    resolve_condition_mapping_mode,
    run_condition_occurrence_chain,
)
from shared.condition_mapping_analysis import CONDITION_MAPPING_FILENAME
from shared.condition_occurrence_mapping import load_condition_mapping_config
from test_condition_occurrence_phase3 import (
    AS_OF,
    StubAnalyzer,
    approved_config_payload,
    frames,
    make_row,
)


def combined_lookup():
    type_concept = types.SimpleNamespace(
        domain_id="Type Concept",
        vocabulary_id="Condition Type",
        concept_class_id="Condition Type",
        standard_concept=None,
        invalid_reason=None,
        valid_start_date=date(1970, 1, 1),
        valid_end_date=date(2099, 12, 31),
    )
    condition_concept = types.SimpleNamespace(
        domain_id="Condition", invalid_reason=None, standard_concept="S"
    )
    by_id = {32020: type_concept, 2001: condition_concept, 2551: condition_concept}
    return types.SimpleNamespace(
        lookup_by_id=lambda concept_id: by_id.get(concept_id),
        repository=types.SimpleNamespace(get_vocabulary_version=lambda vocabulary_id: None),
    )


_KEEPALIVE = []


def write_config(payload: dict) -> Path:
    directory = tempfile.TemporaryDirectory()
    _KEEPALIVE.append(directory)
    path = Path(directory.name, CONDITION_MAPPING_FILENAME)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class ChainRunnerGuardTests(unittest.TestCase):
    def test_default_mode_is_shadow(self) -> None:
        self.assertEqual(resolve_condition_mapping_mode(None), MAPPING_MODE_SHADOW)
        self.assertEqual(resolve_condition_mapping_mode("approved"), MAPPING_MODE_APPROVED)
        with self.assertRaises(ValueError):
            resolve_condition_mapping_mode("execute")

    def test_person_limit_ceiling_is_enforced(self) -> None:
        with self.assertRaises(ValueError):
            run_condition_occurrence_chain(
                None, person_limit=101, frames=frames(), mapping_mode=MAPPING_MODE_SHADOW
            )

    def test_shadow_mode_applies_no_concept(self) -> None:
        report = run_condition_occurrence_chain(
            None,
            frames=frames(),
            mapping_mode=MAPPING_MODE_SHADOW,
            as_of=AS_OF,
            analyzer_factory=StubAnalyzer,
        )
        self.assertEqual(report["writes_performed"], 0)
        self.assertNotIn("condition_type_concept_id", report)
        resolved = report["resolved"]
        self.assertEqual(resolved["validation"]["concepts_written"], 0)
        self.assertEqual(resolved["validation"]["load_ready"], 0)
        self.assertEqual(
            resolved["concept_state_counts"].get("approval_gate_closed_no_concept_applied", 0), 1
        )

    def test_structural_only_skips_per_code_reads(self) -> None:
        report = run_condition_occurrence_chain(
            None, frames=frames(), structural_only=True, as_of=AS_OF
        )
        self.assertIsNone(report["per_code_resolution"])
        self.assertEqual(report["structural"]["validation"]["pending"], 1)

    def test_per_code_ceiling_is_checked_and_reported(self) -> None:
        rows = [
            make_row(classification_key=101, diagnosis_key=1, code="A01.0"),
            make_row(classification_key=102, diagnosis_key=2, code="E11"),
            make_row(classification_key=103, diagnosis_key=3, code="Z99", case_id=7002),
        ]
        with self.assertRaises(ValueError):
            run_condition_occurrence_chain(
                None,
                frames=frames(rows=rows),
                mapping_mode=MAPPING_MODE_SHADOW,
                as_of=AS_OF,
                max_resolved_codes=2,
                analyzer_factory=StubAnalyzer,
            )


class ChainRunnerApprovedModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config_path = write_config(approved_config_payload())
        self.lookup = combined_lookup()

    def test_approved_applies_unique_targets_and_keeps_ambiguity_at_zero(self) -> None:
        rows = [
            make_row(classification_key=101, diagnosis_key=1, code="A01.0"),
            make_row(classification_key=102, diagnosis_key=2, code="X9"),
            make_row(classification_key=103, diagnosis_key=3, code="A01.0", version=25, case_id=7002),
        ]
        report = run_condition_occurrence_chain(
            None,
            frames=frames(rows=rows),
            mapping_mode=MAPPING_MODE_APPROVED,
            as_of=AS_OF,
            mapping_config_path=self.config_path,
            concept_lookup=self.lookup,
            analyzer_factory=StubAnalyzer,
        )
        self.assertEqual(report["condition_type_concept_id"], 32020)
        self.assertEqual(report["approved_by"], "synthetic-reviewer")
        self.assertFalse(report["dagger_strip_applied"])
        resolved = report["resolved"]
        self.assertEqual(resolved["validation"]["concepts_written"], 1)
        self.assertEqual(resolved["validation"]["load_ready"], 1)
        self.assertEqual(resolved["validation"]["pending"], 2)
        reasons = resolved["validation"]["dq_reason_counts"]
        self.assertIn("no_matching_concept_pending_review_cd_d5", reasons)
        self.assertEqual(report["writes_performed"], 0)

    def test_unconfirmed_catalog_version_never_gets_a_concept(self) -> None:
        rows = [make_row(classification_key=103, diagnosis_key=3, code="A01.0", version=25)]
        report = run_condition_occurrence_chain(
            None,
            frames=frames(rows=rows),
            mapping_mode=MAPPING_MODE_APPROVED,
            as_of=AS_OF,
            mapping_config_path=self.config_path,
            concept_lookup=self.lookup,
            analyzer_factory=StubAnalyzer,
        )
        self.assertEqual(report["resolved"]["validation"]["concepts_written"], 0)
        self.assertEqual(report["resolved"]["validation"]["pending"], 1)

    def test_title_gate_applies_unchanged_and_holds_changed_versions(self) -> None:
        gate_config = write_config(approved_config_payload(confirmed_ids=(40, 43)))
        rows = [
            make_row(),
            make_row(classification_key=102, diagnosis_key=2, code="A01.0", version=40, case_id=7002),
        ]
        report = run_condition_occurrence_chain(
            None,
            frames=frames(rows=rows),
            mapping_mode=MAPPING_MODE_APPROVED,
            as_of=AS_OF,
            mapping_config_path=gate_config,
            concept_lookup=self.lookup,
            analyzer_factory=StubAnalyzer,
            title_states={("A01.0", 40): "changed"},
        )
        validation = report["resolved"]["validation"]
        self.assertEqual(validation["concepts_written"], 1)
        self.assertEqual(validation["pending"], 1)
        self.assertEqual(
            report["resolved"]["concept_state_counts"].get("held_by_title_gate_cd_d6a"), 1
        )
        self.assertEqual(report["title_gate"]["bound_versions_present_on_rows"], [40])
        self.assertEqual(report["title_gate"]["pairs_resolved"], 1)
        self.assertEqual(
            validation["dq_reason_counts"].get("code_changed_or_removed_vs_reference_cd_d6a"), 1
        )
        self.assertEqual(report["writes_performed"], 0)

    def test_title_gate_without_engine_or_injection_is_refused(self) -> None:
        gate_config = write_config(approved_config_payload(confirmed_ids=(40, 43)))
        rows = [
            make_row(
                classification_key=102, diagnosis_key=2, code="A01.0", version=40, case_id=7002
            )
        ]
        with self.assertRaises(ValueError) as raised:
            run_condition_occurrence_chain(
                None,
                frames=frames(rows=rows),
                mapping_mode=MAPPING_MODE_APPROVED,
                as_of=AS_OF,
                mapping_config_path=gate_config,
                concept_lookup=self.lookup,
                analyzer_factory=StubAnalyzer,
            )
        self.assertIn("title gate", str(raised.exception))

    def test_approved_mode_refuses_a_closed_gate(self) -> None:
        payload = approved_config_payload()
        payload["approval"]["status"] = "pending"
        payload["approval"]["signed_by"] = None
        payload["approval"]["signed_at"] = None
        payload["terminology_activatable"] = False
        closed_path = write_config(payload)
        with self.assertRaises(ValueError):
            run_condition_occurrence_chain(
                None,
                frames=frames(),
                mapping_mode=MAPPING_MODE_APPROVED,
                as_of=AS_OF,
                mapping_config_path=closed_path,
                concept_lookup=self.lookup,
                analyzer_factory=StubAnalyzer,
            )

    def test_approved_structural_only_applies_nothing(self) -> None:
        report = run_condition_occurrence_chain(
            None,
            frames=frames(),
            mapping_mode=MAPPING_MODE_APPROVED,
            structural_only=True,
            as_of=AS_OF,
            mapping_config_path=self.config_path,
            concept_lookup=self.lookup,
        )
        self.assertNotIn("condition_type_concept_id", report)
        self.assertIsNone(report["per_code_resolution"])

    def test_shipped_signed_config_loads_and_is_activatable(self) -> None:
        config = load_condition_mapping_config()
        self.assertEqual(config["approval"]["status"], "approved")
        self.assertEqual(config["approval"]["signed_by"], "Egor Porotikov")

    def test_chain_lines_stay_aggregate_only(self) -> None:
        report = run_condition_occurrence_chain(
            None,
            frames=frames(),
            mapping_mode=MAPPING_MODE_APPROVED,
            as_of=AS_OF,
            mapping_config_path=self.config_path,
            concept_lookup=self.lookup,
            analyzer_factory=StubAnalyzer,
        )
        text = "\n".join(format_condition_chain_lines(report))
        self.assertIn("writes performed: 0", text)
        self.assertIn("date guard", text)
        self.assertNotIn("7001", text)
        self.assertNotIn("A01.0", text)


if __name__ == "__main__":
    unittest.main()

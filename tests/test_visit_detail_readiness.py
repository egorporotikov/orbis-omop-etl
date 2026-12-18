"""Offline tests for the VISIT_DETAIL technical-readiness record.

These tests read only the shipped mapping configuration and the approval record document. They pin
that the proposed concept pair 9201 / 32817 is documented as a proposal only: no approval, no
reviewer identity, no pinned vocabulary version, and nothing that the shared engine could resolve.
No database, no network, no patient data.
"""

from datetime import date
import json
from pathlib import Path
import unittest

from shared.visit_detail_mapping import (
    build_approved_visit_detail_concepts,
    describe_adapter_blockers,
    load_visit_detail_mapping_config,
    mapping_overview,
)
from shared.vocabulary.visit_detail_contract import (
    DETAIL_CONCEPT_TARGET_FIELD,
    TYPE_CONCEPT_TARGET_FIELD,
)

MAPPING_DIR = Path(__file__).resolve().parents[1] / "mappings"
DOCS_DIR = Path(__file__).resolve().parents[1] / "docs"
APPROVAL_DOC = DOCS_DIR / "visit_detail_concept_approval_record.md"
RECORD_ID = "VD-APPR-2026-12-18"
EXPECTED_BLOCKERS = [
    "visit_detail_concept_id:local_mapping_missing",
    "visit_detail_type_concept_id:mapping_not_approved",
    "visit_detail_type_concept_id:reviewer_identity_missing",
    "visit_detail_type_concept_id:vocabulary_version_unverified",
]
PROPOSED = {
    DETAIL_CONCEPT_TARGET_FIELD: {
        "concept_id": 9201,
        "concept_name": "Inpatient Visit",
        "domain_id": "Visit",
        "vocabulary_id": "Visit",
        "installed_vocabulary_version": "Visit 20211216",
    },
    TYPE_CONCEPT_TARGET_FIELD: {
        "concept_id": 32817,
        "concept_name": "EHR",
        "domain_id": "Type Concept",
        "vocabulary_id": "Type Concept",
        "installed_vocabulary_version": "Type Concept 20260202",
    },
}


class ApprovalProposalStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_visit_detail_mapping_config()
        self.raw = json.loads(
            (MAPPING_DIR / "visit_detail_mapping.json").read_text(encoding="utf-8")
        )
        self.proposal = self.raw["approval_proposal"]

    def test_proposal_is_documented_but_signed_by_nobody(self) -> None:
        self.assertEqual(self.proposal["record_id"], RECORD_ID)
        self.assertEqual(self.proposal["status"], "pending_clinical_approval")
        self.assertFalse(self.proposal["applied_to_transformation"])
        self.assertFalse(self.proposal["consumed_by_resolver"])
        self.assertIsNone(self.proposal["decided_by"])
        self.assertIsNone(self.proposal["decided_at"])
        self.assertIsNone(self.proposal["decision"])
        date.fromisoformat(self.proposal["measured_on"])

    def test_proposal_names_exactly_the_two_technical_candidates(self) -> None:
        by_field = {
            item["target_field"]: item for item in self.proposal["proposed_concepts"]
        }
        self.assertEqual(set(by_field), set(PROPOSED))
        for target_field, expected in PROPOSED.items():
            item = by_field[target_field]
            self.assertEqual(item["proposed_concept_id"], expected["concept_id"])
            self.assertEqual(item["concept_name"], expected["concept_name"])
            self.assertEqual(item["domain_id"], expected["domain_id"])
            self.assertEqual(item["vocabulary_id"], expected["vocabulary_id"])
            self.assertEqual(
                item["installed_vocabulary_version_measured"],
                expected["installed_vocabulary_version"],
            )
            self.assertEqual(item["config_vocabulary_version"], "UNVERIFIED")
            self.assertEqual(item["clinical_verdict"], "pending_clinical_approval")
            self.assertIn("reviewer", item["config_vocabulary_version_note"].casefold())

    def test_scope_is_the_measured_prototype_selection(self) -> None:
        scope = self.proposal["source_scope"]
        self.assertEqual(scope["ORBIS.fall_aufenthalt.movementtype"], "157114")
        self.assertEqual(scope["ORBIS.fall_aufenthalt.staytypeid"], "11")

    def test_proposal_cannot_reach_the_mapping_engine(self) -> None:
        overview = mapping_overview(self.config)
        self.assertEqual(overview["configured_mappings"], 1)
        self.assertEqual(overview["approved_mappings"], 0)
        self.assertEqual(
            [target["concept_id"] for target in overview["target_concepts"]], [32817]
        )
        self.assertEqual(overview["pending_target_candidates"], 2)
        for candidate in self.raw["pending_target_candidates"]:
            self.assertIsNone(candidate["target_concept_id"])
            self.assertEqual(candidate["approval_status"], "pending")
        for mapping in self.config["mapping_registry"].mappings:
            self.assertEqual(mapping.approval_status, "pending")
            self.assertIsNone(mapping.reviewed_by)
            self.assertIsNone(mapping.reviewed_at)
        self.assertEqual(
            describe_adapter_blockers(self.config)["blockers"], EXPECTED_BLOCKERS
        )

    def test_adapter_still_refuses_while_the_proposal_exists(self) -> None:
        with self.assertRaisesRegex(ValueError, "not activatable") as context:
            build_approved_visit_detail_concepts(
                self.config,
                object(),
                reviewer="project-user",
                reviewed_at=self.proposal["measured_on"],
                provenance=f"approval proposal {RECORD_ID}",
            )
        for blocker in EXPECTED_BLOCKERS:
            self.assertIn(blocker, str(context.exception))

    def test_evidence_block_separates_technical_from_clinical_state(self) -> None:
        evidence = self.proposal["source_semantics_measured"]
        self.assertTrue(evidence["transaction_read_only"])
        self.assertEqual(
            evidence["sample_1_in_5000"]["interval_outside_parent_fall"], 0
        )
        self.assertEqual(evidence["sample_1_in_2000"]["falls_with_overlapping_attendances"], 0)
        self.assertLess(
            evidence["sample_1_in_2000"]["consecutive_pairs_overlapping"],
            evidence["sample_1_in_2000"]["consecutive_pairs_contiguous_to_the_previous_row"],
        )
        self.assertEqual(self.proposal["not_applied_because"], EXPECTED_BLOCKERS)
        self.assertTrue(self.proposal["reviewer_action_required"])


class ApprovalRecordDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        if not APPROVAL_DOC.exists():
            self.fail(f"approval record is missing: {APPROVAL_DOC}")
        self.text = APPROVAL_DOC.read_text(encoding="utf-8")

    def test_document_declares_itself_unapproved(self) -> None:
        self.assertIn("PENDING CLINICAL APPROVAL", self.text)
        self.assertIn("DO NOT LOAD", self.text)
        self.assertIn(RECORD_ID, self.text)
        self.assertIn("## 9. Signature block — currently empty and not signed", self.text)
        for label in ("Reviewed by", "Reviewed at", "Decision (A/B/C/D)"):
            self.assertIn(label, self.text)

    def test_document_carries_the_proposed_pair_and_the_alternatives(self) -> None:
        for token in ("9201", "32817", "32828", "32827", "Visit 20211216", "Type Concept 20260202"):
            self.assertIn(token, self.text)
        self.assertIn("Isolation in inpatient setting", self.text)
        self.assertIn("Intensive Care", self.text)

    def test_document_states_the_exact_controlled_load_guards(self) -> None:
        for flag in (
            "--approved-detail-concept-id",
            "--approved-detail-type-concept-id",
            "--approved-by",
            "--approved-at",
            "--approved-provenance",
            "--authorize-single-visit-detail-load",
            "--row-limit 1",
            "--visit-detail-id",
            "--end-to-end-dry-run",
        ):
            self.assertIn(flag, self.text)
        self.assertIn("--mapping-shadow", self.text)
        self.assertIn("target `VISIT_OCCURRENCE`", self.text)

    def test_document_keeps_the_rejected_alternatives_on_record(self) -> None:
        self.assertIn("no ordinary ward", self.text.lower())
        self.assertIn("32760", self.text)
        self.assertIn("581384", self.text)


if __name__ == "__main__":
    unittest.main()

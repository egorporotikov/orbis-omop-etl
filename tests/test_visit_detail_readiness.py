"""Offline tests for the VISIT_DETAIL technical-readiness record.

These tests read only the shipped mapping configuration and the approval record document. They pin
that the proposed concept pair 9201 / 32817 is recorded as pending registry entries only: no
approval, no reviewer identity, no pinned vocabulary version, and nothing the approval gate would
accept. The approval_proposal block itself must stay inert documentation that the shared engine
never consumes. No database, no network, no patient data.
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
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.visit_detail_contract import (
    DETAIL_CONCEPT_TARGET_FIELD,
    REQUIRED_CONFIG_KEYS,
    STAYTYPEID_SOURCE_FIELD,
    TYPE_CONCEPT_TARGET_FIELD,
    is_unverified_version,
)

MAPPING_DIR = Path(__file__).resolve().parents[1] / "mappings"
DOCS_DIR = Path(__file__).resolve().parents[1] / "docs"
APPROVAL_DOC = DOCS_DIR / "visit_detail_concept_approval_record.md"
RECORD_ID = "VD-APPR-2026-12-18"
# The engine only ever reads these top-level keys; anything else in the file is documentation.
CONSUMED_CONFIG_KEYS = frozenset(
    set(REQUIRED_CONFIG_KEYS) - {"version", "pipeline", "language"}
) | {"mapping_registry", "binding_by_source_field"}
REVIEWER = "Egor Porotikov"
REVIEW_DATE = "2026-12-21"
DECISION = "A"
EXPECTED_BLOCKERS: list[str] = []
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
# Pinned on 2026-12-21 on explicit project-user instruction, before and independently of the
# reviewer signature. The pin equals the measured installed version, so a pin cannot drift.
PINNED_VERSIONS = {
    9201: "Visit 20211216",
    32817: "Type Concept 20260202",
}


class ApprovalProposalStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_visit_detail_mapping_config()
        self.raw = json.loads(
            (MAPPING_DIR / "visit_detail_mapping.json").read_text(encoding="utf-8")
        )
        self.proposal = self.raw["approval_proposal"]

    def test_proposal_is_decided_by_a_named_reviewer_but_stays_inert(self) -> None:
        self.assertEqual(self.proposal["record_id"], RECORD_ID)
        self.assertEqual(self.proposal["status"], "approved_decision_a")
        self.assertEqual(self.proposal["decided_by"], REVIEWER)
        self.assertEqual(self.proposal["decided_at"], REVIEW_DATE)
        self.assertEqual(self.proposal["decision"], DECISION)
        date.fromisoformat(self.proposal["decided_at"])
        self.assertIn("9201", self.proposal["decision_text"])
        self.assertIn("movementtype = 157114 and staytypeid = 11", self.proposal["decision_text"])
        self.assertIn("section 9", self.proposal["decided_on_document"])
        # The decision is recorded here, but this block is never read by the engine, and deciding
        # it is still not a write authorization.
        self.assertFalse(self.proposal["applied_to_transformation"])
        self.assertFalse(self.proposal["consumed_by_resolver"])
        self.assertIn("mapping discipline forbids", self.proposal["applied_to_transformation_note"])
        self.assertIn("does not authorize any write", self.proposal["not_a_write_authorization"])
        self.assertIn("authority to approve", self.proposal["reviewer_stated_authority"])
        self.assertIn("CARE_SITE", self.proposal["approved_limitation"])
        self.assertIn("do not infer ICU or isolation", self.proposal["approved_limitation"])
        date.fromisoformat(self.proposal["measured_on"])

    def test_proposal_names_exactly_the_two_approved_concepts(self) -> None:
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
            self.assertEqual(
                item["config_vocabulary_version"],
                expected["installed_vocabulary_version"],
            )
            self.assertEqual(
                item["clinical_verdict"],
                "approved_by_Egor_Porotikov_2026-12-21_decision_A",
            )
            self.assertIn(
                "not a clinical approval", item["config_vocabulary_version_note"]
            )
        self.assertEqual(
            {item["proposed_concept_id"] for item in self.proposal["proposed_concepts"]},
            {9201, 32817},
            "decision A approved exactly this pair; no other concept was approved",
        )

    def test_scope_is_the_measured_prototype_selection(self) -> None:
        scope = self.proposal["source_scope"]
        self.assertEqual(scope["ORBIS.fall_aufenthalt.movementtype"], "157114")
        self.assertEqual(scope["ORBIS.fall_aufenthalt.staytypeid"], "11")

    def test_proposal_block_stays_inert_while_the_records_are_approved(self) -> None:
        overview = mapping_overview(self.config)
        self.assertEqual(overview["configured_mappings"], 2)
        self.assertEqual(overview["approved_mappings"], 2)
        self.assertEqual(
            sorted(target["concept_id"] for target in overview["target_concepts"]),
            [9201, 32817],
        )
        self.assertEqual(
            sorted(target["vocabulary_version"] for target in overview["target_concepts"]),
            ["Type Concept 20260202", "Visit 20211216"],
        )
        self.assertEqual(overview["pending_target_candidates"], 1)
        self.assertEqual(
            [entry["source_field"] for entry in self.raw["pending_target_candidates"]],
            [STAYTYPEID_SOURCE_FIELD],
        )
        for candidate in self.raw["pending_target_candidates"]:
            self.assertIsNone(candidate["target_concept_id"])
            self.assertEqual(candidate["approval_status"], "pending")
        for mapping in self.config["mapping_registry"].mappings:
            self.assertEqual(mapping.approval_status, "approved")
            self.assertEqual(mapping.reviewed_by, REVIEWER)
            self.assertEqual(mapping.reviewed_at, REVIEW_DATE)
            self.assertFalse(is_unverified_version(mapping.vocabulary_version))
            self.assertEqual(
                mapping.vocabulary_version,
                PINNED_VERSIONS[mapping.target_concept_id],
            )
        self.assertEqual(
            describe_adapter_blockers(self.config)["blockers"], EXPECTED_BLOCKERS
        )
        self.assertTrue(describe_adapter_blockers(self.config)["activatable"])

    def test_engine_consumes_mapping_records_not_the_proposal_block(self) -> None:
        self.assertNotIn("approval_proposal", CONSUMED_CONFIG_KEYS)
        keys = set(self.config)
        self.assertTrue(CONSUMED_CONFIG_KEYS <= keys)
        registry: LocalMappingRegistry = self.config["mapping_registry"]
        by_code = {mapping.source_code: mapping for mapping in registry.mappings}
        self.assertEqual(set(by_code), {"attendance", "157114"})
        self.assertEqual(by_code["157114"].target_concept_id, 9201)
        self.assertEqual(by_code["157114"].source_catalog_id, 12511)
        self.assertEqual(by_code["attendance"].target_concept_id, 32817)
        self.assertEqual(
            self.proposal["proposed_concepts"][0]["proposed_concept_id"],
            by_code["157114"].target_concept_id,
        )
        self.assertFalse(self.proposal["consumed_by_resolver"])

    def test_adapter_still_demands_an_explicit_caller_and_never_infers_one(self) -> None:
        with self.assertRaisesRegex(ValueError, "explicit reviewer identity"):
            build_approved_visit_detail_concepts(
                self.config,
                object(),
                reviewer="",
                reviewed_at=REVIEW_DATE,
                provenance=f"decision {DECISION} of {RECORD_ID}",
            )
        with self.assertRaisesRegex(ValueError, "explicit provenance reference"):
            build_approved_visit_detail_concepts(
                self.config,
                object(),
                reviewer=REVIEWER,
                reviewed_at=REVIEW_DATE,
                provenance="  ",
            )
        with self.assertRaisesRegex(ValueError, "ISO review date"):
            build_approved_visit_detail_concepts(
                self.config,
                object(),
                reviewer=REVIEWER,
                reviewed_at="21.12.2026",
                provenance=f"decision {DECISION} of {RECORD_ID}",
            )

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
        self.assertEqual(self.proposal["applied_on"], REVIEW_DATE)
        self.assertEqual(self.proposal["adapter_state_after_decision"], "activatable true, blocker list empty; measured with shared/visit_detail_mapping.describe_adapter_blockers")
        self.assertTrue(self.proposal["still_open_after_decision"])
        self.assertTrue(
            any("staytypeid" in item for item in self.proposal["still_open_after_decision"]),
            "the catalog binding question must survive the concept approval, not be swept aside",
        )
        self.assertTrue(self.proposal["reviewer_action_required"])


class ApprovalRecordDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        if not APPROVAL_DOC.exists():
            self.fail(f"approval record is missing: {APPROVAL_DOC}")
        self.text = APPROVAL_DOC.read_text(encoding="utf-8")

    def test_document_declares_the_signed_decision_and_still_forbids_bulk_load(self) -> None:
        self.assertIn("STATUS: APPROVED — DECISION A, SIGNED 2026-12-21", self.text)
        self.assertIn("DO NOT BULK LOAD", self.text)
        self.assertIn("This approves a concept pair, not a write", self.text)
        self.assertIn(RECORD_ID, self.text)
        self.assertIn("## 9. Signature block — signed by the project user on 2026-12-21", self.text)
        for label in ("Reviewed by", "Reviewed at", "Decision (A/B/C/D)"):
            self.assertIn(label, self.text)
        self.assertIn(f"| Reviewed by | **{REVIEWER}** |", self.text)
        self.assertIn(f"| Reviewed at | {REVIEW_DATE} |", self.text)
        self.assertIn("**A — approve 9201 + 32817**", self.text)
        self.assertIn("hold the authority to approve these mappings", self.text)

    def test_document_records_the_limitation_the_reviewer_accepted(self) -> None:
        self.assertIn(
            "9201 is a general inpatient concept. The actual ward is represented through CARE_SITE. "
            "Do not infer ICU or isolation.",
            self.text,
        )
        for forbidden in ("32760", "32037", "8971", "581384"):
            self.assertIn(forbidden, self.text)
        self.assertIn(
            "Normal inpatient attendance intervals only",
            self.text,
        )
        self.assertIn("no additional source code, catalog value or stay type was approved", self.text)

    def test_document_keeps_the_staytypeid_binding_open_after_the_decision(self) -> None:
        self.assertIn("must not be \"promoted\" by attaching 9201 to it", self.text)
        self.assertIn("catalog_field_binding_pending_review", self.text)
        self.assertIn("activatable: true", self.text)
        self.assertIn("No VISIT_DETAIL row has been written", self.text)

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

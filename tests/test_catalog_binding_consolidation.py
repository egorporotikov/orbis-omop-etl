"""Offline consistency tests for the consolidated ORBIS catalog binding configuration.

These tests read only the shipped configuration files. They assert the agreed evidence classes per
source field, that no clinical approval or reviewer identity was invented, and that the three
pipelines describe catalog bindings consistently. No database, no network, no patient data.
"""

from datetime import datetime
from copy import deepcopy
import json
from pathlib import Path
import unittest

from shared.person_gender_mapping import PersonGenderMapper
from shared.visit_detail_mapping import describe_adapter_blockers, load_visit_detail_mapping_config
from shared.visit_occurrence_mapping import (
    describe_visit_adapter_blockers,
    load_visit_mapping_config,
)
from shared.vocabulary.orbis_catalog import KNOWN_ORBIS_CATALOGS
from shared.vocabulary.visit_detail_contract import (
    MOVEMENTTYPE_SOURCE_FIELD,
    STAYTYPEID_SOURCE_FIELD,
    is_unverified_version,
    normalize_visit_detail_mapping_config,
)


MAPPING_DIR = Path(__file__).resolve().parents[1] / "mappings"
FEMALE_CATALOG_CODE = "13061"
MALE_CATALOG_CODE = "13062"
# The only reviewer identities this repository is allowed to carry. A value outside this set means
# an identity was invented somewhere, which the mapping discipline forbids.
ALLOWED_REVIEWERS = {"user-provided", "Egor Porotikov"}
REVIEWER = "Egor Porotikov"
REVIEW_DATE = "2026-12-21"
RECORD_ID = "VD-APPR-2026-12-18"


def load_raw(name: str) -> dict:
    return json.loads((MAPPING_DIR / name).read_text(encoding="utf-8"))


class PersonBindingConsolidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = load_raw("person_gender_mapping.json")
        self.mapper = PersonGenderMapper.from_json(
            MAPPING_DIR / "person_gender_mapping.json"
        )

    def test_approved_gender_mappings_keep_their_reviewer_metadata(self) -> None:
        records = {
            (record["source_system"], record["source_code"]): record
            for record in self.raw["mappings"]
        }
        self.assertEqual(records[("ORBIS.natperson.sex", FEMALE_CATALOG_CODE)]["target_concept_id"], 8532)
        self.assertEqual(records[("ORBIS.natperson.sex", MALE_CATALOG_CODE)]["target_concept_id"], 8507)
        for record in self.raw["mappings"]:
            self.assertEqual(record["approval_status"], "approved")
            self.assertTrue(record["reviewed_by"])
            datetime.fromisoformat(record["reviewed_at"])
            self.assertTrue(record["provenance"])
        approved = sum(
            1 for mapping in self.mapper.registry.mappings if mapping.approval_status == "approved"
        )
        self.assertEqual(approved, len(self.raw["mappings"]))

    def test_person_catalog_binding_is_documented_but_not_resolver_active(self) -> None:
        self.assertNotIn("catalog_binding", self.raw)
        provenance = " ".join(record["provenance"] for record in self.raw["mappings"])
        self.assertIn("catalog 13060", provenance)
        self.assertEqual(
            sorted(self.raw["known_unmapped_codes"]["ORBIS.natperson.sex"]),
            ["13063", "157275", "334501", "420580", "D", "U", "X"],
        )


class VisitOccurrenceBindingConsolidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = load_raw("visit_occurrence_mapping.json")
        self.visit = load_visit_mapping_config()

    def test_confirmed_lid_binding_and_signed_clinical_mappings(self) -> None:
        binding = self.raw["catalog_binding"]
        self.assertEqual(self.raw["source_field"], "ORBIS.fall_status.fallstatus")
        self.assertEqual(self.raw["source_catalog_id"], 85656)
        self.assertEqual(binding["status"], "verified")
        self.assertEqual(binding["input_code_field"], "lid")
        self.assertEqual(binding["mapping_code_field"], "lid")
        self.assertIn("project user", binding["provenance"])
        self.assertEqual(
            {
                (record["source_code"], record["source_system"]): record["target_concept_id"]
                for record in self.raw["mappings"]
            },
            {
                ("1", "ORBIS.fall_status.fallstatus"): 9202,
                ("11", "ORBIS.fall_status.fallstatus"): 9201,
                ("fall_status", "ORBIS.visit_occurrence.visit_type_concept"): 32817,
            },
        )
        for record in self.raw["mappings"]:
            self.assertEqual(record["approval_status"], "approved")
            self.assertEqual(record["reviewed_by"], REVIEWER)
            self.assertEqual(record["reviewed_at"], REVIEW_DATE)
            self.assertTrue(record["approved_scope"])
            self.assertTrue(record["approved_limitation"])
            self.assertIn("reviewer instruction of 2026-12-21", record["decision_reference"])
            self.assertFalse(is_unverified_version(record["vocabulary_version"]))
            self.assertIn("not a clinical approval", record["version_pinning_basis"])
        status = [
            record
            for record in self.raw["mappings"]
            if record["source_system"] == self.raw["source_field"]
        ]
        for record in status:
            self.assertEqual(record["source_catalog_id"], 85656)
        self.assertNotIn(
            "source_catalog_id",
            next(
                record
                for record in self.raw["mappings"]
                if record["source_system"] != self.raw["source_field"]
            ),
            "the provenance type concept has no source catalog; it is not a catalog classification",
        )

    def test_visit_concept_roles_carry_the_reviewed_precedence(self) -> None:
        roles = self.raw["concept_roles"]
        self.assertEqual(
            set(roles), {"visit_concept_id", "visit_type_concept_id"}
        )
        status_role = roles["visit_concept_id"]
        self.assertEqual(status_role["match"], "approved_status_codes")
        self.assertEqual(status_role["source_system"], self.raw["source_field"])
        self.assertEqual(status_role["precedence"], ["11", "1"])
        self.assertEqual(status_role["required_domain"], "Visit")
        self.assertTrue(status_role["requires_standard"])
        self.assertNotIn("source_code", status_role)
        type_role = roles["visit_type_concept_id"]
        self.assertEqual(type_role["match"], "single_code")
        self.assertEqual(type_role["required_domain"], "Type Concept")
        self.assertNotEqual(type_role["source_system"], self.raw["source_field"])
        self.assertEqual(describe_visit_adapter_blockers(self.visit)["activatable"], True)


class VisitDetailBindingConsolidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_visit_detail_mapping_config()
        self.raw = load_raw("visit_detail_mapping.json")
        self.bindings = {
            field["source_field"]: field["catalog_binding"] for field in self.raw["source_fields"]
        }

    def test_movementtype_binding_is_confirmed_with_dbuid_as_both_keys(self) -> None:
        binding = self.bindings[MOVEMENTTYPE_SOURCE_FIELD]
        self.assertEqual(binding["status"], "verified")
        self.assertEqual(binding["input_code_field"], "dbuid")
        self.assertEqual(binding["mapping_code_field"], "dbuid")
        self.assertIn("project user", binding["provenance"])
        self.assertIn("not clinical approval", binding["provenance"])
        resolved = self.config["binding_by_source_field"][MOVEMENTTYPE_SOURCE_FIELD]
        self.assertEqual((resolved.catalog_id, resolved.binding_status), (12511, "verified"))

    def test_staytypeid_binding_stays_pending_with_technical_evidence(self) -> None:
        binding = self.bindings[STAYTYPEID_SOURCE_FIELD]
        self.assertEqual(binding["status"], "pending")
        self.assertEqual(binding["input_code_field"], "lid")
        self.assertIsNone(binding["mapping_code_field"])
        classification = binding["evidence"]["binding_status_classification"]
        self.assertEqual(classification["technical_validation"], "technically_validated")
        self.assertEqual(classification["source_owner_confirmation"], "pending")
        self.assertEqual(classification["binding_status"], "pending")
        self.assertIsNone(self.config["binding_by_source_field"][STAYTYPEID_SOURCE_FIELD].mapping_code_field)

    def test_detail_concept_targets_are_approved_exactly_within_the_signed_scope(self) -> None:
        records = self.raw["mappings"]
        keys = {(record["source_system"], record["source_code"]) for record in records}
        self.assertEqual(
            keys,
            {
                ("ORBIS.visit_detail.visit_detail_type_concept", "attendance"),
                (MOVEMENTTYPE_SOURCE_FIELD, "157114"),
            },
        )
        self.assertEqual(
            len(records), 2, "decision A approved exactly two records; no scope expansion allowed"
        )
        expected_versions = {
            "ORBIS.visit_detail.visit_detail_type_concept": "Type Concept 20260202",
            MOVEMENTTYPE_SOURCE_FIELD: "Visit 20211216",
        }
        expected_targets = {
            "ORBIS.visit_detail.visit_detail_type_concept": 32817,
            MOVEMENTTYPE_SOURCE_FIELD: 9201,
        }
        target_versions = {
            target["concept_id"]: target["vocabulary_version"]
            for target in self.raw["target_concepts"]
        }
        for record in records:
            self.assertEqual(record["approval_status"], "approved")
            self.assertEqual(record["reviewed_by"], REVIEWER)
            self.assertEqual(record["reviewed_at"], REVIEW_DATE)
            self.assertEqual(record["target_concept_id"], expected_targets[record["source_system"]])
            self.assertIn(RECORD_ID, record["decision_reference"])
            self.assertIn("option A", record["decision_reference"])
            self.assertIn("visit_detail_concept_approval_record.md", record["decision_reference"])
            self.assertEqual(
                record["approved_scope"],
                "normal inpatient attendance intervals only: ORBIS.fall_aufenthalt rows with "
                "movementtype = 157114 AND staytypeid = 11",
            )
            self.assertIn("general inpatient concept", record["approved_limitation"])
            self.assertIn("CARE_SITE", record["approved_limitation"])
            self.assertIn("do not infer ICU or isolation", record["approved_limitation"])
            self.assertEqual(
                record["vocabulary_version"], expected_versions[record["source_system"]]
            )
            self.assertFalse(is_unverified_version(record["vocabulary_version"]))
            self.assertEqual(
                record["vocabulary_version"],
                record["installed_vocabulary_version_measured"],
            )
            self.assertEqual(
                record["vocabulary_version"], target_versions[record["target_concept_id"]]
            )
            self.assertIn("APPROVED 2026-12-21", record["provenance"])
        movementtype = next(
            record
            for record in self.raw["mappings"]
            if record["source_code"] == "157114"
        )
        self.assertEqual(movementtype["target_concept_id"], 9201)
        self.assertEqual(movementtype["source_catalog_id"], 12511)
        self.assertIn("not clinical approval", movementtype["provenance"])
        for candidate in self.raw["pending_target_candidates"]:
            self.assertEqual(candidate["approval_status"], "pending")
            self.assertIsNone(candidate["target_concept_id"])

    def test_adapter_is_activatable_only_after_the_recorded_signature(self) -> None:
        adapter = describe_adapter_blockers(self.config)
        self.assertTrue(adapter["activatable"])
        self.assertEqual(adapter["blockers"], [])
        unsigned = deepcopy(self.raw)
        for record in unsigned["mappings"]:
            record["approval_status"] = "pending"
        self.assertFalse(
            describe_adapter_blockers(
                normalize_visit_detail_mapping_config(unsigned)
            )["activatable"],
            "removing the signature must re-block: activatable rests on the reviewer fields alone",
        )
        unsigned_reviewer = deepcopy(self.raw)
        for record in unsigned_reviewer["mappings"]:
            del record["reviewed_by"]
        with self.assertRaises(ValueError):
            normalize_visit_detail_mapping_config(unsigned_reviewer)


class CrossPipelineConsistencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gender = load_raw("person_gender_mapping.json")
        self.visit = load_visit_mapping_config()
        self.detail = load_visit_detail_mapping_config()
        self.detail_raw = load_raw("visit_detail_mapping.json")

    def test_catalog_ids_match_the_supported_set_and_the_role_expectations(self) -> None:
        self.assertEqual(set(KNOWN_ORBIS_CATALOGS), {13060, 85656, 12511})
        self.assertEqual(self.visit["source_catalog_id"], 85656)
        catalogs = {
            field["source_field"]: field["candidate_catalog_id"]
            for field in self.detail["source_fields"]
        }
        self.assertEqual(catalogs[MOVEMENTTYPE_SOURCE_FIELD], 12511)
        self.assertEqual(catalogs[STAYTYPEID_SOURCE_FIELD], 85656)
        role = self.detail["concept_roles"]["visit_detail_concept_id"]
        binding = self.detail["binding_by_source_field"][role["required_source_field"]]
        self.assertEqual(binding.catalog_id, role["required_catalog_id"])

    def test_source_field_names_are_exact(self) -> None:
        self.assertEqual(
            {field["source_field"] for field in self.detail["source_fields"]},
            {MOVEMENTTYPE_SOURCE_FIELD, STAYTYPEID_SOURCE_FIELD},
        )
        self.assertEqual(self.visit["source_field"], "ORBIS.fall_status.fallstatus")
        self.assertEqual(
            set(self.gender["source_fields"].values()),
            {"ORBIS.natperson.geschlecht", "ORBIS.natperson.sex"},
        )

    def test_no_reviewer_identity_exists_beyond_the_documented_providers(self) -> None:
        recorded = [
            record.get("reviewed_by")
            for record in self.gender["mappings"]
            + self.visit["mappings"]
            + self.detail_raw["mappings"]
            if record.get("reviewed_by") is not None
        ]
        self.assertTrue({value for value in recorded} <= ALLOWED_REVIEWERS)
        self.assertTrue(all(record.get("reviewed_by") for record in self.gender["mappings"]))
        self.assertEqual(
            [record["reviewed_by"] for record in self.gender["mappings"]],
            ["user-provided"] * len(self.gender["mappings"]),
        )
        # Both VISIT pipelines are signed by the same reviewer on the same date; the two decisions
        # stay separate records, so equality here is not a shared approval.
        for records in (self.visit["mappings"], self.detail_raw["mappings"]):
            self.assertEqual({record["reviewed_by"] for record in records}, {REVIEWER})
            self.assertEqual({record["reviewed_at"] for record in records}, {REVIEW_DATE})

        self.assertEqual(len(self.visit["mappings"]), 3)
        self.assertEqual(len(self.detail_raw["mappings"]), 2)

    def test_both_visit_pipelines_are_pinned_to_measured_versions(self) -> None:
        occurrence = {
            target["concept_id"]: target["vocabulary_version"]
            for target in self.visit["target_concepts"]
        }
        self.assertEqual(
            occurrence,
            {
                9201: "Visit 20211216",
                9202: "Visit 20211216",
                32817: "Type Concept 20260202",
            },
        )
        self.assertFalse(
            any(is_unverified_version(version) for version in occurrence.values())
        )
        for record in self.visit["mappings"]:
            self.assertIn("version_pinned_on", record)
            self.assertEqual(record["version_pinned_on"], REVIEW_DATE)
            self.assertIn("not a clinical approval", record["version_pinning_basis"])
        detail = {
            target["concept_id"]: target["vocabulary_version"]
            for target in self.detail["target_concepts"]
        }
        self.assertEqual(
            detail,
            {32817: "Type Concept 20260202", 9201: "Visit 20211216"},
        )
        self.assertFalse(
            any(is_unverified_version(version) for version in detail.values())
        )

    def test_the_signature_is_the_only_thing_that_made_the_adapter_activatable(self) -> None:
        approved = [
            record["source_system"]
            for record in self.detail_raw["mappings"]
            if record["approval_status"] == "approved"
        ]
        self.assertEqual(len(approved), 2)
        self.assertTrue(describe_adapter_blockers(self.detail)["activatable"])
        for record in self.detail_raw["mappings"]:
            self.assertEqual(record["reviewed_by"], REVIEWER)
            self.assertEqual(record["reviewed_at"], REVIEW_DATE)
            self.assertIn("version_pinned_on", record)
            self.assertIn("not a clinical approval", record["version_pinning_basis"])
        self.assertTrue(self.detail_raw["approval_proposal"]["still_open_after_decision"])
        self.assertEqual(
            self.detail_raw["approval_proposal"]["not_applied_because"], []
        )
        self.assertEqual(
            self.detail_raw["approval_proposal"]["applied_to_transformation"], False
        )


if __name__ == "__main__":
    unittest.main()

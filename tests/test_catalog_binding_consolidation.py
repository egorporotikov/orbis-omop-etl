"""Offline consistency tests for the consolidated ORBIS catalog binding configuration.

These tests read only the shipped configuration files. They assert the agreed evidence classes per
source field, that no clinical approval or reviewer identity was invented, and that the three
pipelines describe catalog bindings consistently. No database, no network, no patient data.
"""

from datetime import datetime
import json
from pathlib import Path
import unittest

from shared.person_gender_mapping import PersonGenderMapper
from shared.visit_detail_mapping import describe_adapter_blockers, load_visit_detail_mapping_config
from shared.visit_occurrence_mapping import load_visit_mapping_config
from shared.vocabulary.orbis_catalog import KNOWN_ORBIS_CATALOGS
from shared.vocabulary.visit_detail_contract import (
    MOVEMENTTYPE_SOURCE_FIELD,
    STAYTYPEID_SOURCE_FIELD,
)


MAPPING_DIR = Path(__file__).resolve().parents[1] / "mappings"
FEMALE_CATALOG_CODE = "13061"
MALE_CATALOG_CODE = "13062"
ALLOWED_REVIEWERS = {"user-provided"}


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

    def test_confirmed_lid_binding_and_pending_clinical_mappings(self) -> None:
        binding = self.raw["catalog_binding"]
        self.assertEqual(self.raw["source_field"], "ORBIS.fall_status.fallstatus")
        self.assertEqual(self.raw["source_catalog_id"], 85656)
        self.assertEqual(binding["status"], "verified")
        self.assertEqual(binding["input_code_field"], "lid")
        self.assertEqual(binding["mapping_code_field"], "lid")
        self.assertIn("project user", binding["provenance"])
        self.assertEqual(
            {record["source_code"]: record["target_concept_id"] for record in self.raw["mappings"]},
            {"1": 9202, "11": 9201},
        )
        for record in self.raw["mappings"]:
            self.assertEqual(record["approval_status"], "pending")
            self.assertEqual(record["source_catalog_id"], 85656)
            self.assertNotIn("reviewed_by", record)
            self.assertNotIn("reviewed_at", record)
            self.assertEqual(record["vocabulary_version"], "UNVERIFIED")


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

    def test_detail_concept_targets_stay_unapproved(self) -> None:
        self.assertEqual(self.raw["mappings"][0]["approval_status"], "pending")
        self.assertNotIn("reviewed_by", self.raw["mappings"][0])
        self.assertNotIn("reviewed_at", self.raw["mappings"][0])
        for candidate in self.raw["pending_target_candidates"]:
            self.assertEqual(candidate["approval_status"], "pending")
            self.assertIsNone(candidate["target_concept_id"])

    def test_adapter_remains_inactive_after_the_binding_consolidation(self) -> None:
        adapter = describe_adapter_blockers(self.config)
        self.assertFalse(adapter["activatable"])
        self.assertEqual(
            adapter["blockers"],
            [
                "visit_detail_concept_id:local_mapping_missing",
                "visit_detail_type_concept_id:mapping_not_approved",
                "visit_detail_type_concept_id:reviewer_identity_missing",
                "visit_detail_type_concept_id:vocabulary_version_unverified",
            ],
        )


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
        self.assertTrue(
            all(
                record.get("reviewed_by") is None and record.get("reviewed_at") is None
                for record in self.visit["mappings"] + self.detail_raw["mappings"]
            )
        )

    def test_vocabulary_versions_stay_unverified_in_every_pipeline(self) -> None:
        versions = {
            target["vocabulary_version"] for target in self.visit["target_concepts"]
        } | {target["vocabulary_version"] for target in self.detail["target_concepts"]}
        self.assertEqual(versions, {"UNVERIFIED"})


if __name__ == "__main__":
    unittest.main()

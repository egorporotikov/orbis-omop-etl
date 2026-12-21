"""Offline regression tests for the central CARE_SITE mapping configuration and adapter."""

import copy
import unittest
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from shared.care_site_mapping import (
    build_care_site_level_rules,
    describe_care_site_mapping_blockers,
    load_care_site_mapping_config,
    resolve_care_site_mapping,
    validate_care_site_target_concepts,
)
from shared.vocabulary.care_site_contract import normalize_care_site_mapping_config
from shared.vocabulary.models import Concept
from transform.visit_detail_transform import (
    CARE_SITE_RULE_DEFAULT,
    CARE_SITE_RULES,
    _resolve_care_site_id,
    care_site_level_rules,
    resolve_care_site_rule,
)

ORGATYPE_FIELD = "ORBIS.orgaebene.orgatype"
CONCEPT_ID = 38000242
NOT_MAPPED_CONCEPT_ID = 0
SENTINEL_VERSION = "v5.0 29-AUG-26"
PLACE_OF_SERVICE_VERSION = "Place of Service 20260101"
REVIEWER = "Egor Porotikov"
REVIEWED_AT = "2026-12-21"
TODAY = date(2026, 12, 21)


class _StubLookup:
    """Concept lookup that answers per concept id, like the real repository does."""

    def __init__(self, concept: Concept | None) -> None:
        self._by_id = {concept.concept_id: concept} if concept is not None else {}

    def add(self, concept: Concept | None) -> None:
        if concept is not None:
            self._by_id[concept.concept_id] = concept

    def lookup_by_id(self, concept_id: int, vocabulary_id: str | None = None) -> Concept | None:
        return self._by_id.get(concept_id)


class _StubRepository:
    def __init__(self, version: str | None) -> None:
        self._versions = {} if version is None else {"Place of Service": version}

    def install(self, vocabulary_id: str, version: str | None) -> None:
        self._versions[vocabulary_id] = version

    def get_vocabulary_version(self, vocabulary_id: str) -> str | None:
        return self._versions.get(vocabulary_id)


def _sentinel_concept(**overrides) -> Concept:
    """The installed concept 0, measured read-only on 2026-12-21: the CDM not-mapped sentinel."""
    values = {
        "concept_id": NOT_MAPPED_CONCEPT_ID,
        "concept_name": "No matching concept",
        "vocabulary_id": "None",
        "concept_code": "No matching concept",
        "domain_id": "Metadata",
        "standard_concept": None,
        "valid_start_date": TODAY - timedelta(days=365),
        "valid_end_date": TODAY + timedelta(days=365),
        "invalid_reason": None,
    }
    values.update(overrides)
    return Concept(**values)


def _sentinel_stub() -> tuple[_StubLookup, _StubRepository]:
    lookup = _StubLookup(None)
    lookup.add(_sentinel_concept())
    repository = _StubRepository(None)
    repository.install("None", SENTINEL_VERSION)
    return lookup, repository


def _place_of_service_concept(**overrides) -> Concept:
    values = {
        "concept_id": CONCEPT_ID,
        "concept_name": "Inpatient, Hospital",
        "vocabulary_id": "Place of Service",
        "concept_code": "11",
        "domain_id": "Type Concept",
        "standard_concept": "S",
        "valid_start_date": TODAY - timedelta(days=365),
        "valid_end_date": TODAY + timedelta(days=365),
        "invalid_reason": None,
    }
    values.update(overrides)
    return Concept(**values)


def _approved_config() -> dict:
    """Shipped configuration with the CARE_SITE decision applied in memory only."""
    config = copy.deepcopy(load_care_site_mapping_config())
    config["approval"] = {
        "decision_reference": "CS-APPR-TEST",
        "dossier": "tests",
        "status": "approved",
        "reviewer": "synthetic-reviewer",
        "reviewed_at": "2026-12-21",
        "note": "in-memory test approval",
    }
    config["source_fields"][0]["catalog_binding"] = {
        "status": "verified",
        "input_code_field": "dbuid",
        "mapping_code_field": "dbuid",
        "provenance": "synthetic test binding",
    }
    config["target_concepts"] = [
        *config["target_concepts"],
        {
            "concept_id": CONCEPT_ID,
            "concept_name": "Inpatient, Hospital",
            "vocabulary_id": "Place of Service",
            "domain_id": "Type Concept",
            "standard_concept": "S",
            "vocabulary_version": PLACE_OF_SERVICE_VERSION,
        },
    ]
    config["mappings"] = [
        {
            "source_system": ORGATYPE_FIELD,
            "source_code": "44150",
            "source_catalog_id": 44133,
            "target_concept_id": CONCEPT_ID,
            "approval_status": "approved",
            "reviewed_by": "synthetic-reviewer",
            "reviewed_at": "2026-12-21",
            "provenance": "synthetic test decision",
            "vocabulary_version": PLACE_OF_SERVICE_VERSION,
        }
    ]
    config["pending_target_candidates"] = []
    return config


class ShippedCareSiteConfigurationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_care_site_mapping_config()

    def test_identity_mapping_covers_the_installed_columns_and_no_concept(self) -> None:
        pairs = {
            pair["target_column"]: pair.get("source_column")
            for pair in self.config["identity_mapping"]["column_pairs"]
        }
        self.assertEqual(
            pairs["care_site_id"],
            "oebeneid",
            "CARE_SITE ids are an identity mapping and must never be renumbered",
        )
        self.assertEqual(pairs["care_site_name"], "oebenename")
        self.assertEqual(pairs["care_site_source_value"], "oebenekurz")
        self.assertIsNone(pairs["place_of_service_concept_id"])
        self.assertIsNone(pairs["place_of_service_source_value"])
        self.assertIsNone(pairs["location_id"])

    def test_shipped_configuration_keeps_every_concept_unapplied(self) -> None:
        blockers = describe_care_site_mapping_blockers(self.config)
        self.assertFalse(blockers["terminology_activatable"])
        self.assertEqual(blockers["configured_mappings"], 0)
        self.assertEqual(blockers["approved_mappings"], 0)
        self.assertIn("approval_pending", blockers["blockers"])
        self.assertIn(f"catalog_binding_not_verified:{ORGATYPE_FIELD}", blockers["blockers"])
        self.assertIn(
            "place_of_service_vocabulary_not_installed:place_of_service_concept_id",
            blockers["blockers"],
        )

        resolved = resolve_care_site_mapping()
        report = resolved.as_report()
        self.assertEqual(report["place_of_service_concept_id_by_orgatype"], {})
        self.assertFalse(report["concepts_applied"])
        self.assertFalse(report["identity_applied_by_pipeline"])
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertEqual(resolved.place_of_service_concept_id, None)
        self.assertEqual(
            report["identity_columns"],
            {
                "care_site_id": "oebeneid",
                "care_site_name": "oebenename",
                "care_site_source_value": "oebenekurz",
            },
        )

    def test_orgatype_binding_is_pending_and_carries_no_mapping_key(self) -> None:
        binding = self.config["binding_by_source_field"][ORGATYPE_FIELD]
        self.assertEqual(binding["status"], "pending")
        self.assertIsNone(binding["mapping_code_field"])
        self.assertIn("shorttext_is_null_for_all_20_entries", binding["blocking_findings"])

    def test_pending_candidates_have_no_target_and_no_reviewer(self) -> None:
        for candidate in self.config["pending_target_candidates"]:
            self.assertIsNone(candidate["target_concept_id"])
            self.assertEqual(candidate["approval_status"], "pending")
        self.assertIsNone(self.config["approval"]["reviewer"])
        self.assertIsNone(self.config["approval"]["reviewed_at"])

    def test_there_is_deliberately_no_care_site_loader(self) -> None:
        self.assertFalse(
            (Path("load") / "care_site_load.py").exists(),
            "a CARE_SITE insert path needs a target-content decision first",
        )

    def test_cs_d2_records_the_level_default_that_the_code_implements(self) -> None:
        block = self.config["care_site_level_rules"]
        decision = block["decision"]
        self.assertEqual(decision["id"], "CS-D2")
        self.assertEqual(decision["decision"], CARE_SITE_RULE_DEFAULT)
        self.assertEqual(block["default_rule"], decision["decision"])
        self.assertEqual(decision["previous_default"], "none")
        self.assertEqual(decision["reviewed_by"], REVIEWER)
        self.assertEqual(decision["reviewed_at"], REVIEWED_AT)
        self.assertEqual(decision["record_kind"], "electronic_record_of_reviewer_decision")
        self.assertIn("care_site_id", decision["decision_scope"])
        self.assertIn("--care-site-rule", decision["decision_scope"])
        self.assertIn("does not approve any orgatype-to-concept mapping", decision["scope_limitation"])
        self.assertEqual(resolve_care_site_rule(None), CARE_SITE_RULE_DEFAULT)

    def test_cs_d1_defaults_the_concept_column_to_the_not_mapped_sentinel(self) -> None:
        default = self.config["column_default_by_target_column"]["place_of_service_concept_id"]
        self.assertEqual(default["default_concept_id"], NOT_MAPPED_CONCEPT_ID)
        self.assertIs(default["clinical_meaning"], False)
        self.assertEqual(default["decision_reference"], "CS-D1")
        self.assertEqual(default["reviewed_by"], REVIEWER)
        self.assertEqual(default["reviewed_at"], REVIEWED_AT)
        self.assertIn("place_of_service_concept_id", default["decision_scope"])
        self.assertIn("changes no other approval status", default["scope_limitation"])

        sentinel = next(
            entry
            for entry in self.config["target_concepts"]
            if entry["concept_id"] == NOT_MAPPED_CONCEPT_ID
        )
        self.assertIs(sentinel["requires_standard"], False)
        self.assertEqual(sentinel["vocabulary_id"], "None")
        self.assertEqual(sentinel["domain_id"], "Metadata")

        blockers = describe_care_site_mapping_blockers(self.config)
        self.assertEqual(
            blockers["decided_column_defaults"],
            ["place_of_service_concept_id=0 (CS-D1)"],
        )
        self.assertEqual(blockers["level_rule_decision"], "CS-D2:station_then_department")
        self.assertEqual(
            blockers["decided_questions"],
            [
                "CS-D1:decided_2026-12-21",
                "CS-D2:decided_2026-12-21",
                "CS-D3:decided_2026-12-21",
                "CS-D4:decided_2026-12-21",
                "CS-D5:decided_2026-12-21",
                "CS-D6:decided_2026-12-21",
                "CS-D7:decided_2026-12-21",
                "CS-D8:decided_2026-12-21",
                "CS-D9:decided_2026-12-21",
            ],
        )
        # every CARE_SITE question is answered; the terminology is not a CARE_SITE decision
        self.assertEqual(blockers["open_decisions"], [])
        # CS-D1 decided "not mapped", so no clinical concept may be applied and the approval stays open
        self.assertEqual(blockers["configured_mappings"], 0)
        self.assertEqual(blockers["orgatype_concept_mappings_approved"], 0)
        self.assertFalse(blockers["terminology_activatable"])

    def test_the_recorded_decisions_grant_nothing_else(self) -> None:
        # Every CARE_SITE decision is recorded with the reviewer. None of them may move the
        # terminological approval: that is a separate gate the reviewer has not opened.
        register = {entry["id"]: entry for entry in self.config["decision_register"]}
        self.assertEqual(
            set(register),
            {
                "CS-D1",
                "CS-D2",
                "CS-D3",
                "CS-D4",
                "CS-D5",
                "CS-D6",
                "CS-D7",
                "CS-D8",
                "CS-D9",
            },
        )
        for entry in register.values():
            self.assertEqual(entry["reviewed_by"], REVIEWER)
            self.assertEqual(entry["reviewed_at"], REVIEWED_AT)
            self.assertIs(entry["changes_approval_status"], False)
            self.assertIn("20 codes of catalog 44133 stay unapproved", entry["scope_limitation"])
            self.assertTrue(entry["decision_scope"].strip())
            self.assertTrue(entry["technical_validation"].strip())

        self.assertEqual(self.config["approval"]["status"], "pending")
        self.assertIsNone(self.config["approval"]["reviewer"])
        self.assertIsNone(self.config["approval"]["reviewed_at"])
        self.assertEqual(self.config["mappings"], [])
        binding = self.config["binding_by_source_field"][ORGATYPE_FIELD]
        self.assertEqual(binding["status"], "pending")
        self.assertIsNone(binding["mapping_code_field"])

        report = resolve_care_site_mapping(
            *_sentinel_stub(), config=self.config, as_of_date=TODAY
        ).as_report()
        self.assertEqual(report["place_of_service_concept_id_by_orgatype"], {})
        self.assertFalse(report["concepts_applied"])
        self.assertEqual(report["orgatype_concept_mappings_approved"], 0)
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertFalse(report["terminology_activatable"])
        self.assertIn("approval_pending", report["blockers"])
        self.assertEqual(
            [entry["id"] for entry in report["decision_register"]],
            [
                "CS-D1",
                "CS-D2",
                "CS-D3",
                "CS-D4",
                "CS-D5",
                "CS-D6",
                "CS-D7",
                "CS-D8",
                "CS-D9",
            ],
        )

    def test_closure_is_recorded_without_closing_the_terminology(self) -> None:
        closure = self.config["closure"]
        self.assertEqual(closure["status"], "technically_closed_for_identity_mapping")
        self.assertEqual(closure["decided_by"], REVIEWER)
        self.assertEqual(closure["no_loader_by_decision"], "CS-D7")
        self.assertTrue(
            any("care_site_reconciliation" in check for check in closure["required_checks"])
        )
        still_open = " ".join(closure["explicitly_still_open"])
        self.assertIn("orgatype", still_open)
        self.assertIn("CS-D8", still_open)
        # the closure must not make the report look approved
        report = resolve_care_site_mapping(config=self.config).as_report()
        self.assertEqual(report["closure"]["status"], "technically_closed_for_identity_mapping")
        self.assertFalse(report["terminology_activatable"])
        self.assertIn("target_concepts_unverified_without_database", report["blockers"])

    def test_cs_d4_policy_keeps_identity_verification_mandatory(self) -> None:
        policy = self.config["unit_reference_policy"]
        self.assertEqual(policy["id"], "CS-D4")
        self.assertIs(policy["allows_expired_units"], True)
        self.assertIs(policy["allows_inactive_named_units"], True)
        self.assertIs(policy["requires_identity_verification"], True)

        self.config["unit_reference_policy"]["requires_identity_verification"] = False
        with self.assertRaisesRegex(ValueError, "must require identity verification"):
            normalize_care_site_mapping_config(self.config)

    def test_cs_d8_change_is_prepared_but_never_authorized_here(self) -> None:
        change = self.config["prepared_change_by_id"]["CS-D8"]
        self.assertIs(change["execution_authorised"], False)
        self.assertEqual(
            change["measured_state_2026_12_21"]["planned_rows_to_change"],
            change["measured_state_2026_12_21"]["place_of_service_null"],
        )
        self.assertIn("place_of_service_concept_id", change["statement"])
        self.assertEqual(change["approved_scope"], "the place_of_service_concept_id column only")

        self.config["prepared_changes"][0]["execution_authorised"] = True
        with self.assertRaisesRegex(ValueError, "must not carry execution authority"):
            normalize_care_site_mapping_config(self.config)

    def test_no_care_site_write_path_exists_anywhere(self) -> None:
        # CS-D7 plus CS-D8: the prepared statement is a plan in the configuration; no source file may
        # carry an UPDATE against care_site.
        import re

        self.assertFalse((Path("load") / "care_site_load.py").exists())
        update_care_site = re.compile(r"update\s+[\"'`]?\S*care_site", re.IGNORECASE)
        offenders: list[str] = []
        for directory in (Path("load"), Path("shared"), Path("validation"), Path(".")):
            for path in sorted(directory.glob("*.py")):
                if update_care_site.search(path.read_text(encoding="utf-8")):
                    offenders.append(str(path))
        self.assertEqual(offenders, [])

    def test_cs_d1_sentinel_is_confirmed_against_the_installed_vocabulary(self) -> None:
        lookup, repository = _sentinel_stub()
        report = resolve_care_site_mapping(
            lookup, repository, config=self.config, as_of_date=TODAY
        ).as_report()
        self.assertEqual(
            report["place_of_service_column_default"]["concept_id"], NOT_MAPPED_CONCEPT_ID
        )
        self.assertTrue(
            report["place_of_service_column_default"]["confirmed_against_installed_vocabulary"]
        )
        self.assertFalse(report["concepts_applied"])
        self.assertEqual(report["place_of_service_concept_id_by_orgatype"], {})
        self.assertIn("approval_pending", report["blockers"])

    def test_the_sentinel_cannot_be_confirmed_without_a_database(self) -> None:
        report = resolve_care_site_mapping(config=self.config).as_report()
        self.assertIsNone(report["place_of_service_column_default"]["concept_id"])
        self.assertFalse(
            report["place_of_service_column_default"]["confirmed_against_installed_vocabulary"]
        )
        self.assertIn("target_concepts_unverified_without_database", report["blockers"])
        self.assertNotIn("target_concept_validation_failed", report["blockers"])


class CareSiteDecisionGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_care_site_mapping_config()

    def test_a_clinical_concept_cannot_hide_in_a_column_default(self) -> None:
        entry = self.config["column_default_by_target_column"]["place_of_service_concept_id"]
        entry["default_concept_id"] = CONCEPT_ID
        with self.assertRaisesRegex(ValueError, "only the not-mapped sentinel"):
            normalize_care_site_mapping_config(self.config)

    def test_a_column_default_must_say_it_carries_no_clinical_meaning(self) -> None:
        entry = self.config["column_default_by_target_column"]["place_of_service_concept_id"]
        entry["clinical_meaning"] = True
        with self.assertRaisesRegex(ValueError, "clinical_meaning"):
            normalize_care_site_mapping_config(self.config)

    def test_a_column_default_must_be_listed_for_vocabulary_validation(self) -> None:
        self.config["target_concepts"] = []
        with self.assertRaisesRegex(ValueError, "must list concept"):
            normalize_care_site_mapping_config(self.config)

    def test_a_column_default_may_not_name_a_descriptive_column(self) -> None:
        self.config["column_defaults"].append(
            {
                "target_column": "care_site_name",
                "default_concept_id": NOT_MAPPED_CONCEPT_ID,
                "decision_reference": "CS-D9",
                "decided_on": "2026-12-21",
                "decision_channel": "test",
                "clinical_meaning": False,
            }
        )
        with self.assertRaisesRegex(ValueError, "only cover a concept column"):
            normalize_care_site_mapping_config(self.config)

    def test_a_level_decision_cannot_grant_a_clinical_approval(self) -> None:
        self.config["care_site_level_rules"]["decision"]["approval_status"] = "approved"
        with self.assertRaisesRegex(ValueError, "not an approval"):
            normalize_care_site_mapping_config(self.config)

    def test_a_level_decision_cannot_carry_a_concept(self) -> None:
        self.config["care_site_level_rules"]["decision"]["target_concept_id"] = CONCEPT_ID
        with self.assertRaisesRegex(ValueError, "not an approval"):
            normalize_care_site_mapping_config(self.config)

    def test_a_decision_reviewer_must_come_with_a_date(self) -> None:
        self.config["care_site_level_rules"]["decision"].pop("reviewed_at")
        with self.assertRaisesRegex(ValueError, "together, or neither"):
            normalize_care_site_mapping_config(self.config)

        config = load_care_site_mapping_config()
        config["column_defaults"][0].pop("reviewed_by")
        with self.assertRaisesRegex(ValueError, "together, or neither"):
            normalize_care_site_mapping_config(config)

    def test_a_decision_must_state_its_own_scope(self) -> None:
        self.config["care_site_level_rules"]["decision"].pop("scope_limitation")
        with self.assertRaisesRegex(ValueError, "needs a scope_limitation"):
            normalize_care_site_mapping_config(self.config)

        config = load_care_site_mapping_config()
        config["column_defaults"][0]["decision_scope"] = "  "
        with self.assertRaisesRegex(ValueError, "needs a decision_scope"):
            normalize_care_site_mapping_config(config)

    def test_stripping_the_reviewer_keeps_the_decisions_but_deletes_the_record(self) -> None:
        # A decision without a reviewer is still a configuration state, not an approval; the guard
        # that matters is that no concept and no approval status follows from either form.
        config = load_care_site_mapping_config()
        for key in ("reviewed_by", "reviewed_at"):
            config["care_site_level_rules"]["decision"].pop(key)
            config["column_defaults"][0].pop(key)
        normalized = normalize_care_site_mapping_config(config)
        self.assertEqual(normalized["approval"]["status"], "pending")
        self.assertEqual(normalized["mappings"], [])
        self.assertEqual(
            describe_care_site_mapping_blockers(normalized)["orgatype_concept_mappings_approved"], 0
        )

    def test_a_level_decision_must_name_the_default_it_replaced(self) -> None:
        self.config["care_site_level_rules"]["decision"].pop("previous_default")
        with self.assertRaisesRegex(ValueError, "must name the default"):
            normalize_care_site_mapping_config(self.config)

    def test_pending_place_of_service_mapping_stays_pending_after_cs_d1(self) -> None:
        candidates = {
            candidate["target_column"]: candidate
            for candidate in self.config["pending_target_candidates"]
        }
        self.assertEqual(
            set(candidates), {"place_of_service_source_value", "place_of_service_concept_id"}
        )
        for candidate in candidates.values():
            self.assertIsNone(candidate["target_concept_id"])
            self.assertEqual(candidate["approval_status"], "pending")
        self.assertIn(
            "place_of_service_vocabulary_not_installed",
            candidates["place_of_service_concept_id"]["blockers"],
        )


class CareSiteContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_care_site_mapping_config()

    def test_pending_candidate_may_not_carry_a_target_concept(self) -> None:
        self.config["pending_target_candidates"][0]["target_concept_id"] = CONCEPT_ID
        with self.assertRaisesRegex(ValueError, "carries a target_concept_id"):
            normalize_care_site_mapping_config(self.config)

    def test_pending_configuration_may_not_name_a_reviewer(self) -> None:
        self.config["approval"]["reviewer"] = "some reviewer"
        with self.assertRaisesRegex(ValueError, "must not carry a reviewer identity"):
            normalize_care_site_mapping_config(self.config)

    def test_approved_mappings_require_an_approved_decision(self) -> None:
        self.config["mappings"] = [
            {
                "source_system": ORGATYPE_FIELD,
                "source_code": "44150",
                "source_catalog_id": 44133,
                "target_concept_id": CONCEPT_ID,
                "approval_status": "approved",
                "reviewed_by": "someone",
                "reviewed_at": "2026-12-21",
                "provenance": "test",
                "vocabulary_version": "Place of Service 20260101",
            }
        ]
        self.config["target_concepts"] = [
            {
                "concept_id": CONCEPT_ID,
                "concept_name": "x",
                "vocabulary_id": "Place of Service",
                "domain_id": "Type Concept",
                "vocabulary_version": "Place of Service 20260101",
            }
        ]
        with self.assertRaisesRegex(ValueError, "approval block is pending"):
            normalize_care_site_mapping_config(self.config)

    def test_usability_guard_cannot_be_loosened_by_configuration(self) -> None:
        self.config["care_site_level_rules"]["usability"]["reject_negative_ids"] = False
        with self.assertRaisesRegex(ValueError, "must stay true"):
            normalize_care_site_mapping_config(self.config)

    def test_concept_column_must_not_be_identity_mapped(self) -> None:
        self.config["identity_mapping"]["column_pairs"][3]["source_column"] = "orgatype"
        with self.assertRaisesRegex(ValueError, "must not be mapped by the identity mapping"):
            normalize_care_site_mapping_config(self.config)

    def test_verified_identity_mapping_needs_measured_evidence(self) -> None:
        self.config["identity_mapping"]["status"] = "verified_by_source_owner"
        self.config["identity_mapping"].pop("evidence")
        with self.assertRaisesRegex(ValueError, "requires evidence"):
            normalize_care_site_mapping_config(self.config)

    def test_identity_status_cannot_claim_a_source_owner_confirmation(self) -> None:
        self.assertEqual(
            self.config["identity_mapping"]["status"], "verified_by_read_only_measurement"
        )
        self.assertIsNone(self.config["identity_mapping"]["confirmed_by_source_owner"])
        self.assertIsNone(self.config["identity_mapping"]["reviewed_by"])

    def test_rules_and_candidate_levels_are_validated(self) -> None:
        rules = self.config["care_site_level_rules"]
        rules["rules"]["department"] = ["ward"]
        with self.assertRaisesRegex(ValueError, "unknown levels"):
            normalize_care_site_mapping_config(self.config)

        rules = load_care_site_mapping_config()
        rules["care_site_level_rules"]["default_rule"] = "department_then_station"
        with self.assertRaisesRegex(ValueError, "default_rule must be one of"):
            normalize_care_site_mapping_config(rules)

        rules = load_care_site_mapping_config()
        rules["care_site_level_rules"]["candidate_unit_levels"] = ["room"]
        with self.assertRaisesRegex(ValueError, "in-scope levels"):
            normalize_care_site_mapping_config(rules)

    def test_mappings_must_come_from_the_orgatype_field(self) -> None:
        config = _approved_config()
        config["mappings"][0]["source_system"] = "ORBIS.orgaebene.oebenename"
        with self.assertRaisesRegex(ValueError, "must come from"):
            normalize_care_site_mapping_config(config)

    def test_verified_binding_requires_a_mapping_key(self) -> None:
        config = _approved_config()
        config["source_fields"][0]["catalog_binding"]["mapping_code_field"] = None
        with self.assertRaisesRegex(ValueError, "verified without a code field"):
            normalize_care_site_mapping_config(config)


class CareSiteApprovedPathTests(unittest.TestCase):
    def _approved_stubs(self) -> tuple[_StubLookup, _StubRepository]:
        lookup, repository = _sentinel_stub()
        lookup.add(_place_of_service_concept())
        repository.install("Place of Service", PLACE_OF_SERVICE_VERSION)
        return lookup, repository

    def test_approved_config_resolves_only_the_reviewed_orgatype_codes(self) -> None:
        lookup, repository = self._approved_stubs()
        resolved = resolve_care_site_mapping(
            lookup,
            repository,
            config=_approved_config(),
            as_of_date=TODAY,
        )
        report = resolved.as_report()
        self.assertEqual(
            report["place_of_service_concept_id_by_orgatype"], {44150: CONCEPT_ID}
        )
        self.assertTrue(report["concepts_applied"])
        self.assertEqual(report["blockers"], [])
        self.assertEqual(resolved.place_of_service_concept_id, None)
        self.assertEqual(
            report["place_of_service_column_default"]["concept_id"], NOT_MAPPED_CONCEPT_ID
        )
        self.assertTrue(report["vocabulary_verification"]["place_of_service_vocabulary_installed"])

    def test_version_drift_blocks_the_concept(self) -> None:
        config = _approved_config()
        entry = next(
            entry
            for entry in config["target_concepts"]
            if entry["concept_id"] == CONCEPT_ID
        )
        entry["vocabulary_version"] = "Place of Service 20200101"
        lookup, repository = self._approved_stubs()
        drifted = resolve_care_site_mapping(
            lookup,
            repository,
            config=config,
            as_of_date=TODAY,
        )
        self.assertEqual(
            drifted.as_report()["vocabulary_verification"]["issues"][CONCEPT_ID],
            ["vocabulary_version_mismatch"],
        )
        self.assertIn("target_concept_validation_failed", drifted.as_report()["blockers"])
        self.assertEqual(
            drifted.as_report()["place_of_service_concept_id_by_orgatype"], {}
        )

    def test_missing_vocabulary_blocks_the_concept_even_when_approved(self) -> None:
        resolved = resolve_care_site_mapping(
            _StubLookup(None),
            _StubRepository(None),
            config=_approved_config(),
            as_of_date=TODAY,
        )
        report = resolved.as_report()
        self.assertIn("target_concept_validation_failed", report["blockers"])
        self.assertIn("place_of_service_vocabulary_not_installed", report["blockers"])
        self.assertEqual(report["place_of_service_concept_id_by_orgatype"], {})
        self.assertIsNone(report["place_of_service_column_default"]["concept_id"])
        self.assertIn(
            "column_default_not_confirmed:place_of_service_concept_id", report["blockers"]
        )

    def test_offline_validation_reports_the_measured_vocabulary_state(self) -> None:
        lookup, repository = _sentinel_stub()
        lookup.add(_place_of_service_concept())
        report = validate_care_site_target_concepts(
            _approved_config(),
            lookup,
            repository,
            as_of_date=TODAY,
        )
        self.assertEqual(report["checked"], 2)
        self.assertEqual(report["found"], 2)
        # the sentinel only needs the installed "None" vocabulary; the clinical concept is the one the
        # missing Place of Service vocabulary blocks
        self.assertEqual(report["invalid"], 1)
        self.assertEqual(report["issues"], {CONCEPT_ID: ["vocabulary_not_installed"]})
        self.assertFalse(report["place_of_service_vocabulary_installed"])
        self.assertEqual(
            report["installed_vocabulary_versions"], {"Place of Service": None}
        )


class CareSiteLevelRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = care_site_level_rules()

    def test_configured_rules_match_the_module_constants(self) -> None:
        self.assertEqual(set(self.rules.rule_names), set(CARE_SITE_RULES))
        self.assertEqual(self.rules.default_rule, CARE_SITE_RULE_DEFAULT)
        self.assertEqual(
            self.rules.source_columns["station"], "oebeneid_station"
        )
        self.assertEqual(
            self.rules.source_columns["department"], "oebeneid_department"
        )
        self.assertEqual(self.rules.source_table, "ORBIS.fall_aufenthalt")

    def test_station_then_department_order_comes_from_the_configuration(self) -> None:
        self.assertEqual(
            self.rules.levels_for("station_then_department"), ("station", "department")
        )
        self.assertEqual(self.rules.levels_for("none"), ())

    def test_unknown_rule_is_rejected_without_guessing(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown care_site rule: ward"):
            self.rules.levels_for("ward")

    def test_negative_and_oversized_units_stay_unusable(self) -> None:
        # CS-D3: a negative placeholder and an out-of-range id are separate data-quality causes.
        placeholder_id, placeholder_reason = _resolve_care_site_id(-400, 20, "station", self.rules)
        self.assertTrue(placeholder_id is pd.NA)
        self.assertEqual(placeholder_reason, "negative_unit_placeholder")
        self.assertEqual(
            _resolve_care_site_id(10, -3, "station_then_department", self.rules)[:2],
            (10, "station"),
        )
        self.assertEqual(
            _resolve_care_site_id(None, -3, "station_then_department", self.rules)[1],
            "negative_unit_placeholder",
        )
        self.assertEqual(
            _resolve_care_site_id(2**31, 20, "station", self.rules)[1], "unit_out_of_range"
        )
        self.assertEqual(
            _resolve_care_site_id(None, None, "station", self.rules)[1], "unit_absent"
        )
        self.assertEqual(
            _resolve_care_site_id(-400, 20, "department", self.rules)[:2], (20, "department")
        )

    def test_rule_off_short_circuits_before_any_level(self) -> None:
        self.assertEqual(
            _resolve_care_site_id(10, 20, "none", self.rules)[1], "rule_off"
        )


class CareSiteDriftGuardTests(unittest.TestCase):
    def tearDown(self) -> None:
        import transform.visit_detail_transform as module

        module._CARE_SITE_LEVEL_RULES = None

    def test_removed_rule_in_configuration_is_reported_as_drift(self) -> None:
        import transform.visit_detail_transform as module

        module._CARE_SITE_LEVEL_RULES = None
        original = module.CARE_SITE_RULES
        module._CARE_SITE_LEVEL_RULES = None
        module.CARE_SITE_RULES = original + ("department_then_station",)
        try:
            with self.assertRaisesRegex(ValueError, "drifted"):
                module.care_site_level_rules()
        finally:
            module.CARE_SITE_RULES = original
            module._CARE_SITE_LEVEL_RULES = None

    def test_changing_the_default_rule_without_a_decision_is_refused(self) -> None:
        import shared.care_site_mapping as engine
        import transform.visit_detail_transform as module

        # Layer one: the contract refuses a default rule the recorded decision does not cover.
        config = load_care_site_mapping_config()
        config["care_site_level_rules"]["default_rule"] = "station"
        with self.assertRaisesRegex(ValueError, "disagree"):
            normalize_care_site_mapping_config(config)

        # Layer two: even a config that changed its decision record still meets the code guard.
        config = load_care_site_mapping_config()
        config["care_site_level_rules"]["default_rule"] = "station"
        config["care_site_level_rules"]["decision"]["decision"] = "station"
        original = engine.load_care_site_mapping_config
        module._CARE_SITE_LEVEL_RULES = None
        engine.load_care_site_mapping_config = lambda: config
        try:
            with self.assertRaisesRegex(ValueError, "default rule drifted"):
                module.care_site_level_rules()
        finally:
            engine.load_care_site_mapping_config = original
            module._CARE_SITE_LEVEL_RULES = None

    def test_level_rules_refuse_a_loosened_usability_object(self) -> None:
        config = load_care_site_mapping_config()
        rules = build_care_site_level_rules(config)
        with self.assertRaisesRegex(ValueError, "must reject negative ids"):
            type(rules)(
                default_rule=rules.default_rule,
                rules=rules.rules,
                source_columns=rules.source_columns,
                in_scope_levels=rules.in_scope_levels,
                candidate_unit_levels=rules.candidate_unit_levels,
                reject_negative_ids=False,
                require_signed_32_bit_integer=True,
                source_table=rules.source_table,
            )


if __name__ == "__main__":
    unittest.main()

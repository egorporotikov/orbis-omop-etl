"""Synthetic tests for centralized VISIT mapping and shadow comparison."""

from datetime import date
import unittest

import pandas as pd
from sqlalchemy import create_engine

from shared.visit_occurrence_mapping import (
    compare_visit_mapping_shadow,
    create_visit_catalog_resolver,
    load_visit_mapping_config,
    validate_visit_target_concepts,
)
from shared.vocabulary.models import Concept, MappingStatus
from shared.vocabulary.orbis_catalog import OrbisCatalogResolution


class VisitOccurrenceMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_visit_mapping_config()
        self.candidates = pd.DataFrame(
            {
                "visit_concept_id": [9202, 9201, 9201, pd.NA, pd.NA],
                "_status_ids": [(1,), (11,), (1, 11), (9,), ()],
            }
        )

    def test_config_preserves_existing_codes_and_marks_source_binding_pending(self) -> None:
        mappings = {
            mapping["source_code"]: mapping["target_concept_id"]
            for mapping in self.config["mappings"]
        }
        self.assertEqual(mappings, {"1": 9202, "11": 9201})
        self.assertEqual(self.config["catalog_binding"]["status"], "pending")
        self.assertIsNone(self.config["catalog_binding"]["input_code_field"])
        self.assertTrue(all(mapping["approval_status"] == "pending" for mapping in self.config["mappings"]))

    def test_pending_binding_keeps_all_central_results_unresolved(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        try:
            resolver = create_visit_catalog_resolver(
                engine,
                config=self.config,
                source_schema="main",
                target_schema="main",
            )
            summary = compare_visit_mapping_shadow(self.candidates, resolver)
        finally:
            engine.dispose()

        self.assertEqual(summary["records"], 5)
        self.assertEqual(summary["matching"], 0)
        self.assertEqual(summary["differing"], 0)
        self.assertEqual(summary["unresolved"], 5)
        self.assertEqual(summary["unresolved_reasons"]["catalog_field_binding_pending_review"], 3)
        self.assertEqual(summary["unresolved_reasons"]["unknown_status"], 1)
        self.assertEqual(summary["unresolved_reasons"]["missing_status"], 1)

    def test_shadow_comparison_handles_matches_differences_and_resolution_failures(self) -> None:
        resolver = _SyntheticResolver(
            {
                "1": _resolution(MappingStatus.MAPPED, 9202),
                "11": _resolution(MappingStatus.MAPPED, 9201),
                "9": _resolution(MappingStatus.AMBIGUOUS, issue="multiple_local_mappings"),
            }
        )
        candidates = pd.DataFrame(
            {
                "visit_concept_id": [9202, 9202, 9201, pd.NA, pd.NA],
                "_status_ids": [(1,), (11,), (1, 11), (9,), ()],
            }
        )

        summary = compare_visit_mapping_shadow(candidates, resolver)

        self.assertEqual(summary["matching"], 2)
        self.assertEqual(summary["differing"], 1)
        self.assertEqual(summary["unresolved"], 2)
        self.assertEqual(summary["unresolved_reasons"]["unknown_status"], 1)
        ambiguous_summary = compare_visit_mapping_shadow(
            pd.DataFrame({"visit_concept_id": [9202], "_status_ids": [(1,)]}),
            _SyntheticResolver(
                {"1": _resolution(MappingStatus.AMBIGUOUS, issue="multiple_local_mappings")}
            ),
        )
        self.assertEqual(
            ambiguous_summary["unresolved_reasons"]["multiple_local_mappings"], 1
        )

    def test_unapproved_invalid_target_and_version_mismatch_remain_unresolved(self) -> None:
        resolver = _SyntheticResolver(
            {
                "1": _resolution(MappingStatus.PENDING_REVIEW, issue="local_mapping_pending_review"),
                "11": _resolution(MappingStatus.INVALID, issue="target_concept_invalid"),
            }
        )
        candidates = pd.DataFrame(
            {"visit_concept_id": [9202, 9201], "_status_ids": [(1,), (11,)]}
        )

        summary = compare_visit_mapping_shadow(candidates, resolver)

        self.assertEqual(summary["unresolved"], 2)
        self.assertEqual(summary["unresolved_reasons"]["local_mapping_pending_review"], 1)
        self.assertEqual(summary["unresolved_reasons"]["target_concept_invalid"], 1)
        mismatch = _resolution(MappingStatus.INVALID, issue="vocabulary_version_mismatch")
        self.assertEqual(mismatch.issues, ("vocabulary_version_mismatch",))

    def test_target_validation_checks_existence_domain_standard_validity_and_version(self) -> None:
        lookup = _SyntheticLookup(
            {
                9201: _concept(9201, "Inpatient Visit", "Visit", "Visit"),
                9202: _concept(9202, "Outpatient Visit", "Visit", "Visit"),
                32817: _concept(32817, "EHR", "Type Concept", "Type Concept"),
            },
            {"Visit": "synthetic-v1", "Type Concept": "synthetic-v1"},
        )
        config = {
            "target_concepts": [
                {"concept_id": 9201, "concept_name": "Inpatient Visit", "vocabulary_id": "Visit", "domain_id": "Visit", "standard_concept": "S", "vocabulary_version": "synthetic-v1"},
                {"concept_id": 9202, "concept_name": "Outpatient Visit", "vocabulary_id": "Visit", "domain_id": "Visit", "standard_concept": "S", "vocabulary_version": "wrong-version"},
                {"concept_id": 32817, "concept_name": "EHR", "vocabulary_id": "Type Concept", "domain_id": "Type Concept", "standard_concept": "S", "vocabulary_version": "synthetic-v1"},
            ]
        }

        results = validate_visit_target_concepts(config, lookup, as_of_date=date(2026, 12, 16))

        self.assertEqual(results[0]["status"], "valid")
        self.assertIn("vocabulary_version_mismatch", results[1]["issues"])
        self.assertEqual(results[2]["status"], "valid")


def _resolution(status: MappingStatus, concept_id: int | None = None, issue: str | None = None):
    return OrbisCatalogResolution(
        status=status,
        source_field="ORBIS.fall_status.fallstatus",
        source_code=None,
        language="de",
        catalog_id=85656,
        target_concept=(
            _concept(concept_id, "unused", "Visit", "Visit")
            if concept_id is not None
            else None
        ),
        issues=(issue,) if issue else (),
    )


def _concept(concept_id: int, name: str, vocabulary: str, domain: str) -> Concept:
    return Concept(
        concept_id=concept_id,
        concept_name=name,
        vocabulary_id=vocabulary,
        concept_code=str(concept_id),
        domain_id=domain,
        standard_concept="S",
        valid_start_date=date(2000, 1, 1),
        valid_end_date=date(2099, 12, 31),
        invalid_reason=None,
    )


class _SyntheticResolver:
    def __init__(self, results):
        self.results = results

    def resolve(self, source_field, source_code, *, language="de"):
        return self.results[str(source_code)]


class _SyntheticLookup:
    def __init__(self, concepts, versions):
        self.concepts = concepts
        self.repository = _SyntheticRepository(versions)

    def lookup_by_id(self, concept_id):
        return self.concepts.get(concept_id)


class _SyntheticRepository:
    def __init__(self, versions):
        self.versions = versions

    def get_vocabulary_version(self, vocabulary_id):
        return self.versions.get(vocabulary_id)


if __name__ == "__main__":
    unittest.main()
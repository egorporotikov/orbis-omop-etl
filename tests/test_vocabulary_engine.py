"""Synthetic tests for the reusable, read-only vocabulary engine."""

from datetime import date
import json
from pathlib import Path
import tempfile
import unittest

from sqlalchemy import (
    Column,
    Date,
    Integer,
    Index,
    MetaData,
    String,
    Table,
    create_engine,
    event,
)

from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.concept_mapper import ConceptMapper
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.mapping_validation import summarize_mapping_quality
from shared.vocabulary.models import LocalMappingStatus, MappingStatus
from shared.vocabulary.vocabulary_repository import VocabularyRepository


class VocabularyEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.concept = Table(
            "concept",
            metadata,
            Column("concept_id", Integer, primary_key=True),
            Column("concept_name", String, nullable=False),
            Column("domain_id", String, nullable=False),
            Column("vocabulary_id", String, nullable=False),
            Column("concept_class_id", String, nullable=False),
            Column("standard_concept", String),
            Column("concept_code", String, nullable=False),
            Column("valid_start_date", Date, nullable=False),
            Column("valid_end_date", Date, nullable=False),
            Column("invalid_reason", String),
            schema="main",
        )
        Index("ix_synthetic_concept_code", self.concept.c.concept_code, unique=True)
        self.relationship = Table(
            "concept_relationship",
            metadata,
            Column("concept_id_1", Integer, primary_key=True),
            Column("concept_id_2", Integer, primary_key=True),
            Column("relationship_id", String, primary_key=True),
            Column("valid_start_date", Date, nullable=False),
            Column("valid_end_date", Date, nullable=False),
            Column("invalid_reason", String),
            schema="main",
        )
        self.ancestor = Table(
            "concept_ancestor",
            metadata,
            Column("ancestor_concept_id", Integer, primary_key=True),
            Column("descendant_concept_id", Integer, primary_key=True),
            Column("min_levels_of_separation", Integer),
            Column("max_levels_of_separation", Integer),
            schema="main",
        )
        self.synonym = Table(
            "concept_synonym",
            metadata,
            Column("concept_id", Integer, primary_key=True),
            Column("concept_synonym_name", String),
            Column("language_concept_id", Integer),
            schema="main",
        )
        self.vocabulary = Table(
            "vocabulary",
            metadata,
            Column("vocabulary_id", String, primary_key=True),
            Column("vocabulary_name", String, nullable=False),
            Column("vocabulary_reference", String),
            Column("vocabulary_version", String),
            Column("vocabulary_concept_id", Integer),
            schema="main",
        )
        metadata.create_all(self.engine)
        self.repository = VocabularyRepository(self.engine, schema="main", batch_size=2)
        self.lookup = ConceptLookup(self.repository, batch_size=2)
        self.mapper = ConceptMapper(self.repository, self.lookup)
        self.as_of = date(2026, 12, 10)
        self._insert_concepts(
            [
                self._concept_row(100, "Local source one", "Condition", "ICD10GM", "A.01"),
                self._concept_row(101, "Local source two", "Condition", "ICD10GM", "A.02"),
                self._concept_row(102, "Expired source", "Condition", "ICD10GM", "A.03", end=date(2020, 1, 1)),
                self._concept_row(103, "Invalid source", "Condition", "ICD10GM", "A.04", invalid="D"),
                self._concept_row(105, "Expired relationship source", "Condition", "ICD10GM", "A.06"),
                self._concept_row(200, "Standard target one", "Condition", "SNOMED", "S1", standard="S"),
                self._concept_row(201, "Standard target two", "Condition", "SNOMED", "S2", standard="S"),
                self._concept_row(202, "Wrong domain", "Measurement", "LOINC", "L1", standard="S"),
                self._concept_row(203, "Invalid target", "Condition", "SNOMED", "S3", standard="S", invalid="D"),
                self._concept_row(204, "Expired target", "Condition", "SNOMED", "S4", standard="S", end=date(2020, 1, 1)),
                self._concept_row(205, "Non-standard target", "Condition", "SNOMED", "S5", standard=None),
            ]
        )
        self._insert_relationships(
            [
                self._relationship_row(100, 200),
                self._relationship_row(101, 200),
                self._relationship_row(101, 201),
                self._relationship_row(102, 200),
                self._relationship_row(103, 200),
                self._relationship_row(100, 202, relationship="Maps to"),
                self._relationship_row(100, 203, relationship="Maps to"),
                self._relationship_row(100, 204, relationship="Maps to"),
                self._relationship_row(100, 205, relationship="Maps to"),
            ]
        )
        with self.engine.begin() as connection:
            connection.execute(
                self.vocabulary.insert(),
                [
                    {
                        "vocabulary_id": "ICD10GM",
                        "vocabulary_name": "ICD10 German",
                        "vocabulary_reference": "synthetic",
                        "vocabulary_version": "test-version",
                        "vocabulary_concept_id": 1,
                    },
                    {
                        "vocabulary_id": "SNOMED",
                        "vocabulary_name": "Synthetic SNOMED",
                        "vocabulary_reference": "synthetic",
                        "vocabulary_version": "test-version",
                        "vocabulary_concept_id": 2,
                    },
                    {
                        "vocabulary_id": "EMPTY",
                        "vocabulary_name": "Empty vocabulary",
                        "vocabulary_reference": "synthetic",
                        "vocabulary_version": None,
                        "vocabulary_concept_id": 3,
                    },
                ],
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _concept_row(
        concept_id: int,
        name: str,
        domain: str,
        vocabulary: str,
        code: str,
        *,
        standard: str | None = None,
        end: date = date(2099, 12, 31),
        invalid: str | None = None,
    ) -> dict[str, object]:
        return {
            "concept_id": concept_id,
            "concept_name": name,
            "domain_id": domain,
            "vocabulary_id": vocabulary,
            "concept_class_id": "Synthetic",
            "standard_concept": standard,
            "concept_code": code,
            "valid_start_date": date(2000, 1, 1),
            "valid_end_date": end,
            "invalid_reason": invalid,
        }

    @staticmethod
    def _relationship_row(
        source_id: int,
        target_id: int,
        *,
        relationship: str = "Maps to",
        end: date = date(2099, 12, 31),
        invalid: str | None = None,
    ) -> dict[str, object]:
        return {
            "concept_id_1": source_id,
            "concept_id_2": target_id,
            "relationship_id": relationship,
            "valid_start_date": date(2000, 1, 1),
            "valid_end_date": end,
            "invalid_reason": invalid,
        }

    def _insert_concepts(self, rows: list[dict[str, object]]) -> None:
        with self.engine.begin() as connection:
            connection.execute(self.concept.insert(), rows)

    def _insert_relationships(self, rows: list[dict[str, object]]) -> None:
        with self.engine.begin() as connection:
            connection.execute(self.relationship.insert(), rows)

    def test_exact_lookup_by_code_and_id_and_missing_concepts(self) -> None:
        by_code = self.lookup.lookup_by_code("ICD10GM", "A.01")
        self.assertEqual(len(by_code), 1)
        self.assertEqual(by_code[0].concept_id, 100)
        self.assertEqual(by_code[0].concept_name, "Local source one")
        self.assertEqual(self.lookup.lookup_by_code("ICD10GM", "a.01"), ())
        self.assertEqual(self.lookup.lookup_by_id(100).concept_code, "A.01")
        self.assertIsNone(self.lookup.lookup_by_id(9999))
        self.assertIsNone(self.lookup.lookup_by_id(100, vocabulary_id="SNOMED"))

    def test_batch_lookups_and_cache_avoid_requerying_cached_codes(self) -> None:
        concept_selects: list[str] = []

        def count_concept_select(*args: object) -> None:
            statement = str(args[2])
            lowered = statement.lower()
            if lowered.startswith("select") and "from main.concept" in lowered:
                concept_selects.append(statement)

        event.listen(self.engine, "before_cursor_execute", count_concept_select)
        try:
            results = self.lookup.lookup_by_codes("ICD10GM", ["A.01", "A.02", "missing"])
            first_query_count = len(concept_selects)
            repeated = self.lookup.lookup_by_codes("ICD10GM", ["A.01", "A.02", "missing"])
        finally:
            event.remove(self.engine, "before_cursor_execute", count_concept_select)
        self.assertEqual(first_query_count, 2)
        self.assertEqual(len(concept_selects), 2)
        self.assertEqual(results, repeated)
        self.assertEqual(len(results["A.01"]), 1)
        self.assertEqual(results["missing"], ())

    def test_mapper_resolves_one_valid_standard_target(self) -> None:
        result = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.01",
            target_domain="Condition",
            as_of_date=self.as_of,
        )
        self.assertEqual(result.status, MappingStatus.MAPPED)
        self.assertEqual(result.source_concept_id, 100)
        self.assertEqual(result.source_concept_code, "A.01")
        self.assertEqual([item.target_concept_id for item in result.valid_targets], [200])

    def test_one_to_many_targets_are_returned_as_ambiguous_without_selection(self) -> None:
        result = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.02",
            target_domain="Condition",
            as_of_date=self.as_of,
        )
        self.assertEqual(result.status, MappingStatus.AMBIGUOUS)
        self.assertEqual({item.target_concept_id for item in result.valid_targets}, {200, 201})

    def test_wrong_domain_and_invalid_targets_are_not_accepted(self) -> None:
        self._insert_concepts(
            [self._concept_row(104, "Wrong-domain source", "Condition", "ICD10GM", "A.05")]
        )
        self._insert_relationships([self._relationship_row(104, 202)])
        result = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.01",
            target_domain="Condition",
            as_of_date=self.as_of,
        )
        rejected = {candidate.target_concept_id: candidate for candidate in result.candidates}
        self.assertIn("wrong_domain", rejected[202].issues)
        self.assertIn("invalid_concept", rejected[203].issues)
        self.assertIn("outside_validity_dates", rejected[204].issues)
        self.assertIn("target_not_standard", rejected[205].issues)
        wrong_domain_only = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.05",
            target_domain="Condition",
            as_of_date=self.as_of,
        )
        self.assertEqual(wrong_domain_only.status, MappingStatus.INVALID)

    def test_invalid_source_and_expired_relationships_are_invalid(self) -> None:
        expired_source = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.03",
            as_of_date=self.as_of,
        )
        invalid_source = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.04",
            as_of_date=self.as_of,
        )
        self.assertEqual(expired_source.status, MappingStatus.INVALID)
        self.assertEqual(invalid_source.status, MappingStatus.INVALID)
        self._insert_relationships(
            [self._relationship_row(105, 200, end=date(2020, 1, 1))]
        )
        expired_relationship = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.06",
            as_of_date=self.as_of,
        )
        self.assertEqual(expired_relationship.status, MappingStatus.INVALID)

    def test_unmapped_source_and_unusable_relationship_statuses(self) -> None:
        no_mapping = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.03",
            as_of_date=self.as_of,
        )
        self.assertEqual(no_mapping.status, MappingStatus.INVALID)

        self._insert_concepts(
            [self._concept_row(104, "Unmapped source", "Condition", "ICD10GM", "A.05")]
        )
        unmapped = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.05",
            as_of_date=self.as_of,
        )
        self.assertEqual(unmapped.status, MappingStatus.UNMAPPED)

    def test_discovery_includes_versions_populated_counts_relationships_and_indexes(self) -> None:
        report = self.repository.discover()
        by_id = {item.vocabulary_id: item for item in report.vocabularies}
        self.assertEqual(by_id["ICD10GM"].vocabulary_version, "test-version")
        self.assertEqual(by_id["ICD10GM"].concept_count, 5)
        self.assertEqual(by_id["EMPTY"].concept_count, 0)
        self.assertTrue(any(item.relationship_id == "Maps to" for item in report.relationships))
        concept_info = next(item for item in report.tables if item.table_name == "concept")
        self.assertIn("concept_code", concept_info.columns)
        self.assertTrue(any(index.unique for index in concept_info.indexes))

    def test_local_mapping_approval_provenance_and_ambiguity(self) -> None:
        approved = {
            "source_system": "ORBIS",
            "source_code": "LOCAL-A",
            "target_concept_id": 200,
            "approval_status": "approved",
            "provenance": "review-ticket-1",
            "vocabulary_version": "test-version",
            "reviewed_by": "reviewer",
            "reviewed_at": "2026-12-01T10:00:00",
        }
        pending = {
            "source_system": "ORBIS",
            "source_code": "LOCAL-B",
            "target_vocabulary_id": "SNOMED",
            "target_concept_code": "S1",
            "approval_status": "pending",
            "provenance": "review-ticket-2",
            "vocabulary_version": "test-version",
        }
        single_approved = dict(approved, source_code="LOCAL-C")
        duplicate = dict(approved, target_concept_id=201)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "local-mappings.json"
            path.write_text(
                json.dumps(
                    {"mappings": [approved, pending, single_approved, approved, duplicate]}
                ),
                encoding="utf-8",
            )
            registry = LocalMappingRegistry.from_json(path)

        approved_result = registry.resolve("ORBIS", "LOCAL-A")
        single_approved_result = registry.resolve("ORBIS", "LOCAL-C")
        pending_result = registry.resolve("ORBIS", "LOCAL-B")
        missing_result = registry.resolve("ORBIS", "unknown")
        self.assertEqual(approved_result.status, LocalMappingStatus.AMBIGUOUS)
        self.assertIsNone(approved_result.applicable_mapping)
        self.assertEqual(single_approved_result.status, LocalMappingStatus.APPROVED)
        self.assertIsNotNone(single_approved_result.applicable_mapping)
        self.assertEqual(pending_result.status, LocalMappingStatus.UNAPPROVED)
        self.assertEqual(missing_result.status, LocalMappingStatus.NOT_FOUND)
        self.assertEqual(pending_result.candidates[0].provenance, "review-ticket-2")
        self.assertEqual(pending_result.candidates[0].vocabulary_version, "test-version")
        quality = summarize_mapping_quality([], [pending_result])
        self.assertEqual(quality["unapproved_local_mappings"], 1)

    def test_mapping_quality_reports_aggregate_counts_only(self) -> None:
        mapped = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.01",
            target_domain="Condition",
            as_of_date=self.as_of,
        )
        ambiguous = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="A.02",
            target_domain="Condition",
            as_of_date=self.as_of,
        )
        unmapped = self.mapper.resolve(
            vocabulary_id="ICD10GM",
            concept_code="unknown",
            as_of_date=self.as_of,
        )
        metrics = summarize_mapping_quality([mapped, ambiguous, unmapped])
        self.assertEqual(metrics["total_codes_processed"], 3)
        self.assertEqual(metrics["successfully_mapped_codes"], 1)
        self.assertEqual(metrics["ambiguous_mappings"], 1)
        self.assertEqual(metrics["unmapped_codes"], 1)
        self.assertEqual(metrics["wrong_domain_mappings"], 1)
        self.assertNotIn("A.01", repr(metrics))


if __name__ == "__main__":
    unittest.main()

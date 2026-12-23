"""Synthetic tests for metadata-based ORBIS catalog binding discovery."""

from datetime import date
import json
import unittest
from unittest.mock import MagicMock

from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, text

from extract.postgres_utils import read_only_connection
from shared.vocabulary.catalog_discovery import (
    CatalogKeyProfile,
    CatalogMetadataProfile,
    SourceColumnMetadata,
    _catalog_key_coverage_query,
    _source_catalog_key_coverage_report,
    discover_catalog_binding,
    validate_configured_concepts,
)
from shared.vocabulary.models import Concept, MappingStatus
from shared.vocabulary.orbis_catalog import (
    CatalogFieldBinding,
    OrbisCatalogRepository,
    OrbisCatalogResolver,
)
from shared.vocabulary.local_mapping import LocalMappingRegistry


class CatalogBindingDiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = CatalogMetadataProfile(
            catalog_id=13060,
            entry_count=2,
            keys=(
                CatalogKeyProfile("dbuid", 2, 2, 2),
                CatalogKeyProfile("lid", 2, 2, 2),
                CatalogKeyProfile("cc", 2, 0, 0),
            ),
            languages=("de", "en"),
        )
        self.source = SourceColumnMetadata(
            table_name="natperson",
            column_name="sex",
            data_type="integer",
            udt_name="int4",
            is_nullable=True,
        )

    def test_explicit_metadata_binding_is_verified_with_provenance(self) -> None:
        source = SourceColumnMetadata(
            table_name="natperson",
            column_name="sex",
            data_type="integer",
            udt_name="int4",
            is_nullable=True,
            comment=json.dumps(
                {
                    "orbis_catalog_binding": {
                        "catalog_id": 13060,
                        "input_code_field": "dbuid",
                        "mapping_code_field": "lid",
                        "provenance": "approved ORBIS data dictionary entry",
                    }
                }
            ),
        )

        result = discover_catalog_binding(source, [13060], [self.catalog])
        binding = result.as_field_binding()

        self.assertEqual(result.binding_status, "verified")
        self.assertEqual(result.confidence_classification, "high")
        self.assertEqual(result.ambiguity_status, "resolved_by_metadata")
        self.assertEqual(result.input_code_field, "dbuid")
        self.assertEqual(result.mapping_code_field, "lid")
        self.assertEqual(binding.binding_status, "verified")
        self.assertEqual(binding.binding_provenance, "approved ORBIS data dictionary entry")

    def test_missing_metadata_keeps_binding_pending(self) -> None:
        result = discover_catalog_binding(self.source, [13060], [self.catalog])

        self.assertEqual(result.binding_status, "pending_review")
        self.assertIsNone(result.input_code_field)
        self.assertIsNone(result.mapping_code_field)
        self.assertEqual(result.ambiguity_status, "ambiguous")
        self.assertEqual(result.candidate_input_keys, ("dbuid", "lid"))

    def test_multiple_candidate_catalogs_are_not_guessed(self) -> None:
        another_catalog = CatalogMetadataProfile(
            catalog_id=85656,
            entry_count=1,
            keys=(CatalogKeyProfile("dbuid", 1, 1, 1),),
            languages=("de",),
        )

        result = discover_catalog_binding(
            self.source,
            [13060, 85656],
            [self.catalog, another_catalog],
        )

        self.assertEqual(result.binding_status, "pending_review")
        self.assertEqual(result.ambiguity_status, "ambiguous")
        self.assertIsNone(result.input_code_field)

    def test_catalog_key_ambiguity_is_not_resolved_by_key_name(self) -> None:
        result = discover_catalog_binding(self.source, [13060], [self.catalog])

        self.assertEqual(result.binding_status, "pending_review")
        self.assertEqual(result.candidate_input_keys, ("dbuid", "lid"))
        self.assertIn(
            "Disambiguate the candidate catalog key fields with source metadata.",
            result.remaining_verification_requirements,
        )


class CatalogKeyCoverageTests(unittest.TestCase):
    def test_aggregate_coverage_and_ambiguous_key_interpretations(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS orbis")
                connection.exec_driver_sql(
                    "CREATE TABLE orbis.natperson (sex INTEGER)"
                )
                connection.exec_driver_sql(
                    """
                    CREATE TABLE orbis.catalogdef (
                        catalogid INTEGER,
                        dbuid TEXT,
                        lid TEXT
                    )
                    """
                )
                connection.execute(
                    text("INSERT INTO orbis.natperson (sex) VALUES (:code)"),
                    [
                        {"code": 100},
                        {"code": 100},
                        {"code": 200},
                        {"code": 300},
                        {"code": 400},
                        {"code": 500},
                        {"code": 777},
                        {"code": 777},
                        {"code": 700},
                        {"code": 701},
                    ],
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO orbis.catalogdef (catalogid, dbuid, lid)
                        VALUES
                            (13060, '100', '10'),
                            (13060, '200', '200'),
                            (13060, '300', '30'),
                            (13060, '900', '400'),
                            (13060, '500', '50'),
                            (13060, '901', '500'),
                            (13060, '700', '70'),
                            (13060, '700', '71'),
                            (13060, '72', '701'),
                            (13060, '73', '701')
                        """
                    )
                )
                preparer = connection.dialect.identifier_preparer
                query = _catalog_key_coverage_query(
                    preparer.quote_schema("orbis"),
                    preparer.quote("natperson"),
                    preparer.quote("sex"),
                    preparer.quote("catalogdef"),
                    preparer.quote("catalogid"),
                    preparer.quote("dbuid"),
                    preparer.quote("lid"),
                )
                metrics = connection.execute(
                    text(query),
                    {"catalog_id": 13060},
                ).mappings().one()
        finally:
            engine.dispose()

        report = _source_catalog_key_coverage_report(
            "ORBIS.natperson.sex",
            13060,
            source_column_available=True,
            metrics=metrics,
        )

        self.assertEqual(report["non_null_source_value_count"], 10)
        self.assertEqual(report["distinct_source_code_count"], 8)
        self.assertEqual(report["dbuid"]["matched_source_value_count"], 6)
        self.assertEqual(report["dbuid"]["matched_distinct_code_count"], 5)
        self.assertEqual(report["dbuid"]["ambiguous_distinct_code_count"], 1)
        self.assertEqual(report["lid"]["matched_source_value_count"], 4)
        self.assertEqual(report["lid"]["matched_distinct_code_count"], 4)
        self.assertEqual(report["lid"]["ambiguous_distinct_code_count"], 1)
        self.assertEqual(
            report["unmatched_by_either_key"]["source_value_count"],
            2,
        )
        self.assertEqual(
            report["key_interpretation_ambiguity"][
                "matches_both_keys_distinct_code_count"
            ],
            2,
        )
        self.assertEqual(
            report["key_interpretation_ambiguity"][
                "both_keys_match_same_entry_distinct_code_count"
            ],
            1,
        )
        self.assertEqual(
            report["key_interpretation_ambiguity"][
                "both_keys_match_different_entries_distinct_code_count"
            ],
            1,
        )
        self.assertEqual(
            report["stronger_coverage"]["by_source_value_count"],
            "dbuid",
        )
        self.assertEqual(report["binding_status"], "pending_review")
        self.assertEqual(
            report["evidence_classification"],
            "aggregate_value_correspondence_only",
        )

    def test_empty_source_returns_null_percentages_without_guessing(self) -> None:
        report = _source_catalog_key_coverage_report(
            "ORBIS.natperson.sex",
            13060,
            source_column_available=True,
            metrics={
                "distinct_source_codes": 0,
                "non_null_source_rows": 0,
                "dbuid_matched_distinct_codes": 0,
                "dbuid_matched_rows": 0,
                "lid_matched_distinct_codes": 0,
                "lid_matched_rows": 0,
                "unmatched_distinct_codes": 0,
                "unmatched_source_rows": 0,
                "both_key_distinct_codes": 0,
                "both_key_source_rows": 0,
                "dbuid_ambiguous_distinct_codes": 0,
                "lid_ambiguous_distinct_codes": 0,
                "same_entry_overlap_distinct_codes": 0,
                "different_entry_overlap_distinct_codes": 0,
            },
        )

        self.assertIsNone(report["dbuid"]["source_value_match_percent"])
        self.assertIsNone(report["lid"]["distinct_code_match_percent"])
        self.assertEqual(
            report["stronger_coverage"]["by_source_value_count"],
            "tie",
        )
        self.assertEqual(report["binding_status"], "pending_review")


class CatalogResolutionDiscoveryTests(unittest.TestCase):
    def test_live_catalog_repository_supports_language_column_name(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        catalog = Table(
            "v_catalog_lang",
            metadata,
            Column("catalogid", Integer, nullable=False),
            Column("dbuid", String, nullable=False),
            Column("lid", String),
            Column("cc", String),
            Column("shorttext", String),
            Column("longtext", String),
            Column("language", String, nullable=False),
        )
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(
                catalog.insert().values(
                    catalogid=13060,
                    dbuid="13061",
                    lid="1",
                    cc=None,
                    shorttext="Weiblich",
                    longtext="synthetic catalog label",
                    language="de",
                )
            )

        try:
            result = OrbisCatalogRepository(engine, schema="main").lookup(
                catalog_id=13060,
                dbuid="13061",
                language="de",
            )
        finally:
            engine.dispose()

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].language, "de")
        self.assertIsNone(result[0].cc)

    def test_unknown_local_mapping_preserves_catalog_entry(self) -> None:
        resolver = _make_resolver(
            [
                _mapping("F", 8532),
            ]
        )
        self.addCleanup(resolver.repository.engine.dispose)

        result = resolver.resolve("ORBIS.natperson.sex", "13062")

        self.assertEqual(result.status, MappingStatus.UNMAPPED)
        self.assertIn("reviewed_local_mapping_not_found", result.issues)
        self.assertIsNotNone(result.catalog_entry)

    def test_missing_catalog_entry_is_unmapped(self) -> None:
        resolver = _make_resolver([_mapping("F", 8532)])
        self.addCleanup(resolver.repository.engine.dispose)

        result = resolver.resolve("ORBIS.natperson.sex", "not-a-catalog-code")

        self.assertEqual(result.status, MappingStatus.UNMAPPED)
        self.assertIn("catalog_code_not_found", result.issues)
        self.assertIsNone(result.catalog_entry)

    def test_missing_mapping_key_is_not_converted_to_string_none(self) -> None:
        resolver = _make_resolver([_mapping("F", 8532)], mapping_key="cc")
        self.addCleanup(resolver.repository.engine.dispose)

        result = resolver.resolve("ORBIS.natperson.sex", "13061")

        self.assertEqual(result.status, MappingStatus.UNMAPPED)
        self.assertIn("catalog_mapping_key_missing", result.issues)

    def test_unverified_vocabulary_version_is_not_reported_as_valid(self) -> None:
        lookup = _SyntheticConceptLookup(
            {
                9201: _concept(9201, "Inpatient Visit", "Visit", "Visit"),
            },
            {"Visit": "2026-12"},
        )
        results = validate_configured_concepts(
            lookup,
            [
                {
                    "concept_id": 9201,
                    "configured_by": ["VISIT_OCCURRENCE"],
                    "expectations": [
                        {
                            "concept_name": "Inpatient Visit",
                            "domain_id": "Visit",
                            "standard_concept": "S",
                            "vocabulary_version": "UNVERIFIED",
                        }
                    ],
                }
            ],
            as_of_date=date(2026, 12, 17),
        )

        self.assertEqual(results[0]["status"], "unverified")
        self.assertTrue(results[0]["concept_exists"])
        self.assertEqual(
            results[0]["actual"]["installed_vocabulary_version"],
            "2026-12",
        )
        self.assertIn(
            "expected_vocabulary_version_not_configured",
            results[0]["unverified_requirements"],
        )
        self.assertIn(
            "expected_vocabulary_id_not_configured",
            results[0]["unverified_requirements"],
        )

    def test_read_only_transaction_sets_postgresql_read_only_mode(self) -> None:
        engine = MagicMock()
        connection = MagicMock()
        connection.dialect.name = "postgresql"
        engine.connect.return_value.__enter__.return_value = connection

        with read_only_connection(engine) as opened:
            self.assertIs(opened, connection)

        self.assertEqual(
            [call.args[0] for call in connection.exec_driver_sql.call_args_list],
            ["SET TRANSACTION READ ONLY", "SET LOCAL cursor_tuple_fraction = 1.0"],
        )


def _make_resolver(mappings, *, mapping_key="cc"):
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    catalog = Table(
        "v_catalog_lang",
        metadata,
        Column("catalogid", Integer, nullable=False),
        Column("dbuid", String, nullable=False),
        Column("lid", String, nullable=False),
        Column("cc", String),
        Column("shorttext", String),
        Column("longtext", String),
        Column("lang", String, nullable=False),
    )
    concept = Table(
        "concept",
        metadata,
        Column("concept_id", Integer, primary_key=True),
        Column("concept_name", String, nullable=False),
        Column("domain_id", String, nullable=False),
        Column("vocabulary_id", String, nullable=False),
        Column("concept_code", String, nullable=False),
        Column("standard_concept", String),
        Column("valid_start_date", String, nullable=False),
        Column("valid_end_date", String, nullable=False),
        Column("invalid_reason", String),
        schema="main",
    )
    vocabulary = Table(
        "vocabulary",
        metadata,
        Column("vocabulary_id", String, primary_key=True),
        Column("vocabulary_name", String, nullable=False),
        Column("vocabulary_version", String),
        schema="main",
    )
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            catalog.insert(),
            [
                {
                    "catalogid": 13060,
                    "dbuid": "13061",
                    "lid": "1",
                    "cc": None,
                    "shorttext": "Weiblich",
                    "longtext": "synthetic label",
                    "lang": "de",
                },
                {
                    "catalogid": 13060,
                    "dbuid": "13062",
                    "lid": "2",
                    "cc": "M",
                    "shorttext": "Männlich",
                    "longtext": "synthetic label",
                    "lang": "de",
                },
            ],
        )
        connection.execute(
            concept.insert(),
            [
                {
                    "concept_id": 8532,
                    "concept_name": "FEMALE",
                    "domain_id": "Gender",
                    "vocabulary_id": "Gender",
                    "concept_code": "F",
                    "standard_concept": "S",
                    "valid_start_date": "2000-01-01",
                    "valid_end_date": "2099-12-31",
                    "invalid_reason": None,
                }
            ],
        )
        connection.execute(
            vocabulary.insert().values(
                vocabulary_id="Gender",
                vocabulary_name="Synthetic Gender",
                vocabulary_version="synthetic-v1",
            )
        )
    field_binding = CatalogFieldBinding(
        source_field="ORBIS.natperson.sex",
        catalog_id=13060,
        input_code_field="dbuid",
        mapping_code_field=mapping_key,
        target_domain="Gender",
        binding_status="verified",
        binding_provenance="synthetic metadata",
    )
    return OrbisCatalogResolver(
        engine,
        LocalMappingRegistry.from_records(mappings),
        [field_binding],
        source_schema="main",
        target_schema="main",
    )


def _mapping(source_code, target_concept_id):
    return {
        "source_system": "ORBIS.natperson.sex",
        "source_code": source_code,
        "source_catalog_id": 13060,
        "target_concept_id": target_concept_id,
        "approval_status": "approved",
        "provenance": "synthetic mapping",
        "vocabulary_version": "synthetic-v1",
        "reviewed_by": "synthetic reviewer",
        "reviewed_at": "2026-12-01T10:00:00",
    }


def _concept(concept_id, name, vocabulary_id, domain_id):
    return Concept(
        concept_id=concept_id,
        concept_name=name,
        vocabulary_id=vocabulary_id,
        concept_code=str(concept_id),
        domain_id=domain_id,
        standard_concept="S",
        valid_start_date=date(2000, 1, 1),
        valid_end_date=date(2099, 12, 31),
        invalid_reason=None,
    )


class _SyntheticConceptLookup:
    def __init__(self, concepts, versions):
        self.concepts = concepts
        self.repository = _SyntheticConceptRepository(versions)

    def lookup_by_ids(self, concept_ids):
        return {concept_id: self.concepts.get(concept_id) for concept_id in concept_ids}


class _SyntheticConceptRepository:
    def __init__(self, versions):
        self.versions = versions

    def get_vocabulary_version(self, vocabulary_id):
        return self.versions.get(vocabulary_id)

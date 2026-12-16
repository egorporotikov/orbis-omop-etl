"""Synthetic tests for ORBIS catalog and reviewed mapping resolution."""

from datetime import date
import unittest

from sqlalchemy import Column, Date, Integer, MetaData, String, Table, create_engine

from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.models import MappingStatus
from shared.vocabulary.orbis_catalog import (
    CatalogFieldBinding,
    CatalogLookupRequest,
    OrbisCatalogRepository,
    OrbisCatalogResolver,
)


class OrbisCatalogResolverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.catalog = Table(
            "v_catalog_lang",
            metadata,
            Column("catalogid", Integer, nullable=False),
            Column("dbuid", String, nullable=False),
            Column("lid", String, nullable=False),
            Column("cc", String, nullable=False),
            Column("shorttext", String),
            Column("longtext", String),
            Column("lang", String, nullable=False),
        )
        self.concept = Table(
            "concept",
            metadata,
            Column("concept_id", Integer, primary_key=True),
            Column("concept_name", String, nullable=False),
            Column("domain_id", String, nullable=False),
            Column("vocabulary_id", String, nullable=False),
            Column("concept_code", String, nullable=False),
            Column("standard_concept", String),
            Column("valid_start_date", Date, nullable=False),
            Column("valid_end_date", Date, nullable=False),
            Column("invalid_reason", String),
            schema="main",
        )
        self.vocabulary = Table(
            "vocabulary",
            metadata,
            Column("vocabulary_id", String, primary_key=True),
            Column("vocabulary_name", String, nullable=False),
            Column("vocabulary_version", String),
            schema="main",
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                self.catalog.insert(),
                [
                    self._catalog_row(13060, "13061", "1", "F", "Weiblich", "weiblicher Katalogtext", "de"),
                    self._catalog_row(13060, "13062", "2", "M", "Männlich", "männlicher Katalogtext", "de"),
                    self._catalog_row(13060, "13061", "1", "F", "Female", "English female", "en"),
                    self._catalog_row(85656, "8565611", "11", "11", "Stationär", "synthetic status", "de"),
                    self._catalog_row(12511, "12516", "1", "ADMISSION", "Aufnahme", "synthetic movement", "de"),
                ],
            )
            connection.execute(
                self.concept.insert(),
                [
                    self._concept_row(8507, "MALE", "M"),
                    self._concept_row(8532, "FEMALE", "F"),
                    self._concept_row(999, "Invalid target", "X", invalid="D"),
                ],
            )
            connection.execute(
                self.vocabulary.insert().values(
                    vocabulary_id="Gender",
                    vocabulary_name="Synthetic Gender",
                    vocabulary_version="synthetic-v1",
                )
            )
        self.bindings = (
            CatalogFieldBinding(
                "ORBIS.natperson.sex",
                13060,
                input_code_field="dbuid",
                mapping_code_field="cc",
                target_domain="Gender",
                binding_status="verified",
                binding_provenance="synthetic-schema-review",
            ),
            CatalogFieldBinding(
                "ORBIS.natperson.geschlecht",
                13060,
                input_code_field="cc",
                mapping_code_field="cc",
                target_domain="Gender",
                binding_status="verified",
                binding_provenance="synthetic-schema-review",
            ),
            CatalogFieldBinding(
                "ORBIS.fall_status.fallstatusid",
                85656,
                input_code_field="lid",
                mapping_code_field="cc",
                binding_status="verified",
                binding_provenance="synthetic-schema-review",
            ),
            CatalogFieldBinding(
                "ORBIS.fall_aufenthalt.movementtype",
                12511,
                input_code_field="dbuid",
                mapping_code_field="cc",
                binding_status="verified",
                binding_provenance="synthetic-schema-review",
            ),
        )

    def tearDown(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _catalog_row(
        catalog_id: int,
        dbuid: str,
        lid: str,
        code: str,
        shorttext: str,
        longtext: str,
        language: str,
    ) -> dict[str, object]:
        return {
            "catalogid": catalog_id,
            "dbuid": dbuid,
            "lid": lid,
            "cc": code,
            "shorttext": shorttext,
            "longtext": longtext,
            "lang": language,
        }

    @staticmethod
    def _concept_row(
        concept_id: int,
        name: str,
        code: str,
        *,
        invalid: str | None = None,
    ) -> dict[str, object]:
        return {
            "concept_id": concept_id,
            "concept_name": name,
            "domain_id": "Gender",
            "vocabulary_id": "Gender",
            "concept_code": code,
            "standard_concept": "S",
            "valid_start_date": date(2000, 1, 1),
            "valid_end_date": date(2099, 12, 31),
            "invalid_reason": invalid,
        }

    @staticmethod
    def _mapping(
        source_field: str,
        source_code: str,
        target_concept_id: int,
        *,
        catalog_id: int = 13060,
        approval_status: str = "approved",
        vocabulary_version: str = "synthetic-v1",
    ) -> dict[str, object]:
        mapping: dict[str, object] = {
            "source_system": source_field,
            "source_code": source_code,
            "source_catalog_id": catalog_id,
            "target_concept_id": target_concept_id,
            "approval_status": approval_status,
            "provenance": "synthetic-reviewed-ticket",
            "vocabulary_version": vocabulary_version,
        }
        if approval_status == "approved":
            mapping["reviewed_by"] = "synthetic-reviewer"
            mapping["reviewed_at"] = "2026-12-01T10:00:00"
        return mapping

    def _resolver(self, mappings: list[dict[str, object]], *, cache_size: int = 8):
        return OrbisCatalogResolver(
            self.engine,
            LocalMappingRegistry.from_records(mappings),
            self.bindings,
            source_schema="main",
            target_schema="main",
            cache_size=cache_size,
        )

    def test_catalog_repository_lookup_by_dbuid_local_code_and_language(self) -> None:
        repository = OrbisCatalogRepository(self.engine, schema="main")
        by_dbuid = repository.lookup(catalog_id=13060, dbuid="13061", language="de")
        by_local_code = repository.lookup(
            catalog_id=13060,
            local_code="F",
            local_code_field="cc",
            language="de",
        )
        english = repository.lookup(catalog_id=13060, dbuid="13061", language="en")

        self.assertEqual(len(by_dbuid), 1)
        self.assertEqual(by_dbuid, by_local_code)
        self.assertEqual(by_dbuid[0].catalog_id, 13060)
        self.assertEqual(by_dbuid[0].dbuid, "13061")
        self.assertEqual(by_dbuid[0].lid, "1")
        self.assertEqual(by_dbuid[0].cc, "F")
        self.assertEqual(by_dbuid[0].shorttext, "Weiblich")
        self.assertEqual(by_dbuid[0].longtext, "weiblicher Katalogtext")
        self.assertEqual(english[0].shorttext, "Female")

    def test_supported_catalogs_are_queried_without_inferred_bindings(self) -> None:
        repository = OrbisCatalogRepository(self.engine, schema="main")
        status = repository.lookup(
            catalog_id=85656,
            local_code="11",
            local_code_field="lid",
            language="de",
        )
        movement = repository.lookup(catalog_id=12511, dbuid="12516", language="de")

        self.assertEqual(status[0].cc, "11")
        self.assertEqual(movement[0].cc, "ADMISSION")
        with self.assertRaisesRegex(ValueError, "supported ORBIS catalog"):
            CatalogFieldBinding("ORBIS.unknown", 1, "dbuid", "cc")

    def test_resolver_uses_field_specific_code_interpretation_and_provenance(self) -> None:
        resolver = self._resolver(
            [
                self._mapping("ORBIS.natperson.sex", "F", 8532),
                self._mapping("ORBIS.natperson.geschlecht", "F", 8532),
            ]
        )
        by_dbuid = resolver.resolve("ORBIS.natperson.sex", "13061")
        by_code = resolver.resolve("ORBIS.natperson.geschlecht", "F")

        self.assertEqual(by_dbuid.status, MappingStatus.MAPPED)
        self.assertEqual(by_dbuid.concept_id, 8532)
        self.assertEqual(by_dbuid.catalog_entry.dbuid, "13061")
        self.assertEqual(by_dbuid.local_code, "F")
        self.assertEqual(by_dbuid.local_mapping.provenance, "synthetic-reviewed-ticket")
        self.assertEqual(by_code.status, MappingStatus.MAPPED)
        self.assertEqual(by_code.source_code, "F")

    def test_missing_field_binding_returns_pending_review(self) -> None:
        result = self._resolver([]).resolve("ORBIS.unconfirmed.field", "value")

        self.assertEqual(result.status, MappingStatus.PENDING_REVIEW)
        self.assertIn("catalog_field_binding_missing", result.issues)

    def test_unverified_field_catalog_binding_stays_pending_review(self) -> None:
        resolver = OrbisCatalogResolver(
            self.engine,
            LocalMappingRegistry.from_records(
                [self._mapping("ORBIS.natperson.sex", "F", 8532)]
            ),
            [
                CatalogFieldBinding(
                    "ORBIS.natperson.sex",
                    13060,
                    input_code_field="dbuid",
                    mapping_code_field="cc",
                )
            ],
            source_schema="main",
            target_schema="main",
        )

        result = resolver.resolve("ORBIS.natperson.sex", "13061")

        self.assertEqual(result.status, MappingStatus.PENDING_REVIEW)
        self.assertIn("catalog_field_binding_pending_review", result.issues)

    def test_catalog_binding_mismatch_is_not_applied(self) -> None:
        resolver = self._resolver(
            [
                self._mapping(
                    "ORBIS.natperson.sex",
                    "F",
                    8532,
                    catalog_id=85656,
                )
            ]
        )
        result = resolver.resolve("ORBIS.natperson.sex", "13061")

        self.assertEqual(result.status, MappingStatus.PENDING_REVIEW)
        self.assertIn("local_mapping_catalog_binding_mismatch", result.issues)

    def test_pending_local_mapping_is_never_automatically_approved(self) -> None:
        resolver = self._resolver(
            [
                self._mapping(
                    "ORBIS.natperson.sex",
                    "F",
                    8532,
                    approval_status="pending",
                )
            ]
        )
        result = resolver.resolve("ORBIS.natperson.sex", "13061")

        self.assertEqual(result.status, MappingStatus.PENDING_REVIEW)
        self.assertIsNone(result.concept_id)

    def test_unmapped_ambiguous_and_invalid_outcomes_are_distinct(self) -> None:
        resolver = self._resolver(
            [
                self._mapping("ORBIS.natperson.sex", "F", 999),
                self._mapping("ORBIS.natperson.sex", "M", 8507),
                self._mapping("ORBIS.natperson.sex", "M", 8532),
            ]
        )
        unmapped = resolver.resolve("ORBIS.natperson.sex", "unknown")
        invalid = resolver.resolve("ORBIS.natperson.sex", "13061")
        ambiguous = resolver.resolve("ORBIS.natperson.sex", "13062")

        self.assertEqual(unmapped.status, MappingStatus.UNMAPPED)
        self.assertEqual(invalid.status, MappingStatus.INVALID)
        self.assertIn("target_concept_invalid", invalid.issues)
        self.assertEqual(ambiguous.status, MappingStatus.AMBIGUOUS)

    def test_vocabulary_version_mismatch_is_invalid(self) -> None:
        resolver = self._resolver(
            [
                self._mapping(
                    "ORBIS.natperson.sex",
                    "F",
                    8532,
                    vocabulary_version="stale-version",
                )
            ]
        )
        result = resolver.resolve("ORBIS.natperson.sex", "13061")

        self.assertEqual(result.status, MappingStatus.INVALID)
        self.assertIn("vocabulary_version_mismatch", result.issues)

    def test_wrong_domain_and_nonstandard_targets_are_invalid(self) -> None:
        wrong_domain = self._concept_row(996, "Wrong domain", "X")
        wrong_domain["domain_id"] = "Condition"
        nonstandard = self._concept_row(997, "Nonstandard", "Y")
        nonstandard["standard_concept"] = None
        with self.engine.begin() as connection:
            connection.execute(self.concept.insert(), [wrong_domain, nonstandard])
        resolver = self._resolver(
            [
                self._mapping("ORBIS.natperson.sex", "F", 996),
                self._mapping("ORBIS.natperson.sex", "M", 997),
            ]
        )

        wrong_domain_result = resolver.resolve("ORBIS.natperson.sex", "13061")
        nonstandard_result = resolver.resolve("ORBIS.natperson.sex", "13062")

        self.assertEqual(wrong_domain_result.status, MappingStatus.INVALID)
        self.assertIn("target_concept_wrong_domain", wrong_domain_result.issues)
        self.assertEqual(nonstandard_result.status, MappingStatus.INVALID)
        self.assertIn("target_concept_not_standard", nonstandard_result.issues)

    def test_batch_lookup_preserves_order_and_cache_is_bounded(self) -> None:
        resolver = self._resolver(
            [
                self._mapping("ORBIS.natperson.sex", "F", 8532),
                self._mapping("ORBIS.natperson.sex", "M", 8507),
            ],
            cache_size=1,
        )
        results = resolver.resolve_many(
            [
                ("ORBIS.natperson.sex", "13061", "de"),
                ("ORBIS.natperson.sex", "13062", "de"),
            ]
        )

        self.assertEqual([result.status for result in results], [MappingStatus.MAPPED] * 2)
        self.assertEqual([result.concept_id for result in results], [8532, 8507])
        self.assertLessEqual(len(resolver.repository._cache), 1)
        batch = resolver.repository.lookup_many(
            [
                CatalogLookupRequest(13060, "dbuid", "13061", "de"),
                CatalogLookupRequest(85656, "lid", "11", "de"),
            ]
        )
        self.assertEqual(len(batch), 2)

    def test_registry_rejects_malformed_catalog_id(self) -> None:
        mapping = self._mapping("ORBIS.natperson.sex", "F", 8532)
        mapping["source_catalog_id"] = "13060"

        with self.assertRaisesRegex(ValueError, "source_catalog_id"):
            LocalMappingRegistry.from_records([mapping])


if __name__ == "__main__":
    unittest.main()

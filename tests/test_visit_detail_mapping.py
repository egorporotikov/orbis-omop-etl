"""Synthetic tests for the read-only VISIT_DETAIL vocabulary mapping shadow path."""

from copy import deepcopy
from datetime import date
import sys
import unittest
from unittest.mock import patch

import pandas as pd
from sqlalchemy import Column, Date, Integer, MetaData, String, Table, create_engine

from run_visit_detail_postgres_etl import main, run_visit_detail_mapping_shadow
from shared.visit_detail_mapping import (
    build_approved_visit_detail_concepts,
    create_visit_detail_catalog_resolver,
    describe_adapter_blockers,
    load_visit_detail_mapping_config,
    mapping_overview,
    summarize_visit_detail_mapping_shadow,
)
from shared.vocabulary.models import Concept, MappingStatus
from shared.vocabulary.orbis_catalog import OrbisCatalogResolution
from shared.vocabulary.visit_detail_contract import (
    DETAIL_CONCEPT_TARGET_FIELD,
    MOVEMENTTYPE_SOURCE_FIELD,
    STAYTYPEID_SOURCE_FIELD,
    TYPE_CONCEPT_SOURCE_CODE,
    TYPE_CONCEPT_SOURCE_SYSTEM,
    TYPE_CONCEPT_TARGET_FIELD,
    normalize_visit_detail_mapping_config,
)


def raw_config() -> dict[str, object]:
    return {
        "version": "synthetic",
        "pipeline": "VISIT_DETAIL",
        "language": "de",
        "source_fields": [
            {
                "source_field": MOVEMENTTYPE_SOURCE_FIELD,
                "target_field": DETAIL_CONCEPT_TARGET_FIELD,
                "candidate_catalog_id": 12511,
                "catalog_binding": {
                    "status": "pending",
                    "input_code_field": "dbuid",
                    "mapping_code_field": None,
                    "target_domain": "Visit",
                    "provenance": "synthetic aggregate evidence",
                },
            },
            {
                "source_field": STAYTYPEID_SOURCE_FIELD,
                "target_field": DETAIL_CONCEPT_TARGET_FIELD,
                "candidate_catalog_id": None,
                "catalog_binding": {
                    "status": "pending",
                    "input_code_field": None,
                    "mapping_code_field": None,
                    "target_domain": "Visit",
                    "provenance": "synthetic aggregate evidence",
                },
            },
        ],
        "target_concepts": [
            {
                "concept_id": 32817,
                "vocabulary_id": "Type Concept",
                "domain_id": "Type Concept",
                "standard_concept": "S",
                "vocabulary_version": "UNVERIFIED",
            }
        ],
        "mappings": [],
        "pending_target_candidates": [
            {
                "source_field": MOVEMENTTYPE_SOURCE_FIELD,
                "source_code": "157114",
                "target_field": DETAIL_CONCEPT_TARGET_FIELD,
                "target_domain": "Visit",
                "candidate_catalog_id": 12511,
                "input_code_field": "dbuid",
                "mapping_key": None,
                "target_concept_id": None,
                "approval_status": "pending",
                "provenance": "synthetic observed code",
                "vocabulary_version": "UNVERIFIED",
            }
        ],
        "concept_roles": {
            DETAIL_CONCEPT_TARGET_FIELD: {
                "source_system": MOVEMENTTYPE_SOURCE_FIELD,
                "source_code": "157114",
                "required_domain": "Visit",
                "required_source_field": MOVEMENTTYPE_SOURCE_FIELD,
                "required_catalog_id": 12511,
            },
            TYPE_CONCEPT_TARGET_FIELD: {
                "source_system": TYPE_CONCEPT_SOURCE_SYSTEM,
                "source_code": TYPE_CONCEPT_SOURCE_CODE,
                "required_domain": "Type Concept",
                "required_source_field": None,
                "required_catalog_id": None,
            },
        },
    }


def verified_config() -> dict[str, object]:
    config = raw_config()
    config["source_fields"][0]["catalog_binding"] = {
        "status": "verified",
        "input_code_field": "dbuid",
        "mapping_code_field": "cc",
        "target_domain": "Visit",
        "provenance": "synthetic source-owner confirmation",
    }
    config["target_concepts"].append(
        {
            "concept_id": 1234,
            "vocabulary_id": "Synthetic Visit",
            "domain_id": "Visit",
            "standard_concept": "S",
            "vocabulary_version": "synthetic-v1",
        }
    )
    config["mappings"] = [
        {
            "source_system": MOVEMENTTYPE_SOURCE_FIELD,
            "source_code": "157114",
            "source_catalog_id": 12511,
            "target_concept_id": 1234,
            "approval_status": "approved",
            "provenance": "synthetic-reviewed-ticket",
            "vocabulary_version": "synthetic-v1",
            "reviewed_by": "synthetic-reviewer",
            "reviewed_at": "2026-12-01T10:00:00",
        },
        {
            "source_system": TYPE_CONCEPT_SOURCE_SYSTEM,
            "source_code": TYPE_CONCEPT_SOURCE_CODE,
            "target_concept_id": 32817,
            "approval_status": "approved",
            "provenance": "synthetic-reviewed-ticket",
            "vocabulary_version": "synthetic-v1",
            "reviewed_by": "synthetic-reviewer",
            "reviewed_at": "2026-12-01T10:00:00",
        },
    ]
    config["target_concepts"][0]["vocabulary_version"] = "synthetic-v1"
    config["pending_target_candidates"] = []
    return config


def concept_frame(rows: tuple[tuple[object, object], ...]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "visit_detail_concept_id": [pd.NA] * len(rows),
            "visit_detail_type_concept_id": [pd.NA] * len(rows),
            "_movementtype_integer": [row[0] for row in rows],
            "_staytypeid_integer": [row[1] for row in rows],
        },
        dtype=object,
    )


def visit_concept(**overrides: object) -> Concept:
    payload: dict[str, object] = {
        "concept_id": 1234,
        "concept_name": "Synthetic visit",
        "vocabulary_id": "Synthetic Visit",
        "concept_code": "SYNTH-VISIT",
        "domain_id": "Visit",
        "standard_concept": "S",
        "valid_start_date": date(2000, 1, 1),
        "valid_end_date": date(2099, 12, 31),
        "invalid_reason": None,
    }
    payload.update(overrides)
    return Concept(**payload)  # type: ignore[arg-type]


def type_concept(**overrides: object) -> Concept:
    payload: dict[str, object] = {
        "concept_id": 32817,
        "concept_name": "EHR",
        "vocabulary_id": "Type Concept",
        "concept_code": "OMOP4888224",
        "domain_id": "Type Concept",
        "standard_concept": "S",
        "valid_start_date": date(2000, 1, 1),
        "valid_end_date": date(2099, 12, 31),
        "invalid_reason": None,
    }
    payload.update(overrides)
    return Concept(**payload)  # type: ignore[arg-type]


class FakeConceptLookup:
    """Stands in for ConceptLookup plus its vocabulary repository."""

    def __init__(self, concepts: dict[int, Concept], versions: dict[str, str]) -> None:
        self.concepts = concepts
        self.repository = FakeVocabularyRepository(versions)

    def lookup_by_id(self, concept_id: int, vocabulary_id: str | None = None) -> Concept | None:
        return self.concepts.get(concept_id)


class FakeVocabularyRepository:
    def __init__(self, versions: dict[str, str]) -> None:
        self.versions = versions

    def get_vocabulary_version(self, vocabulary_id: str) -> str | None:
        return self.versions.get(vocabulary_id)


class FakeResolver:
    """Scripts resolver outcomes so shadow statuses are testable without a database."""

    def __init__(self, scripted: dict[tuple[str, str], tuple[MappingStatus, tuple[str, ...], Concept | None]]) -> None:
        self.scripted = scripted
        self.requested: list[tuple[str, object, str]] = []

    def resolve_many(
        self, requests, *, as_of_date: date | None = None
    ) -> tuple[OrbisCatalogResolution, ...]:
        resolutions = []
        for source_field, source_code, language in requests:
            self.requested.append((source_field, source_code, language))
            key = (source_field, None if source_code is None else str(source_code))
            status, issues, concept = self.scripted.get(
                key,
                (MappingStatus.PENDING_REVIEW, ("catalog_field_binding_pending_review",), None),
            )
            resolutions.append(
                OrbisCatalogResolution(
                    status=status,
                    source_field=source_field,
                    source_code=key[1],
                    language=language,
                    catalog_id=12511,
                    target_concept=concept,
                    issues=issues,
                )
            )
        return tuple(resolutions)


class VisitDetailMappingConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = raw_config()

    def test_repository_configuration_keeps_the_consolidated_binding_states(self) -> None:
        config = load_visit_detail_mapping_config()
        overview = mapping_overview(config)
        self.assertEqual(overview["pipeline"], "VISIT_DETAIL")
        self.assertEqual(overview["approved_mappings"], 0)
        self.assertEqual(overview["configured_mappings"], 1)
        self.assertEqual(overview["pending_target_candidates"], 2)
        self.assertEqual(
            [field["candidate_catalog_id"] for field in overview["source_fields"]],
            [12511, 85656],
        )
        self.assertEqual(
            [field["binding_status"] for field in overview["source_fields"]],
            ["verified", "pending"],
        )
        adapter = describe_adapter_blockers(config)
        self.assertFalse(adapter["activatable"])
        self.assertIn("visit_detail_concept_id:local_mapping_missing", adapter["blockers"])
        self.assertNotIn(
            "visit_detail_concept_id:catalog_binding_not_verified", adapter["blockers"]
        )
        self.assertIn("visit_detail_type_concept_id:mapping_not_approved", adapter["blockers"])
        self.assertNotIn(
            "visit_detail_type_concept_id:local_mapping_missing", adapter["blockers"]
        )

    def test_verified_binding_requires_mapping_key_and_provenance(self) -> None:
        incomplete = deepcopy(self.raw)
        incomplete["source_fields"][0]["catalog_binding"] = {
            "status": "verified",
            "input_code_field": "dbuid",
            "mapping_code_field": None,
            "target_domain": "Visit",
            "provenance": "synthetic",
        }
        with self.assertRaisesRegex(ValueError, "both catalog code fields"):
            normalize_visit_detail_mapping_config(incomplete)

        anonymous = deepcopy(self.raw)
        anonymous["source_fields"][0]["catalog_binding"] = {
            "status": "verified",
            "input_code_field": "dbuid",
            "mapping_code_field": "cc",
            "target_domain": "Visit",
            "provenance": "  ",
        }
        with self.assertRaisesRegex(ValueError, "requires provenance"):
            normalize_visit_detail_mapping_config(anonymous)

        complete = normalize_visit_detail_mapping_config(verified_config())
        binding = complete["binding_by_source_field"][MOVEMENTTYPE_SOURCE_FIELD]
        self.assertIsNotNone(binding)
        self.assertEqual(binding.binding_status, "verified")
        self.assertEqual(binding.mapping_code_field, "cc")
        self.assertIsNone(complete["binding_by_source_field"][STAYTYPEID_SOURCE_FIELD])

    def test_unbound_candidate_catalog_stays_without_a_binding(self) -> None:
        config = normalize_visit_detail_mapping_config(self.raw)
        self.assertIsNone(config["binding_by_source_field"][STAYTYPEID_SOURCE_FIELD])

    def test_unsupported_candidate_catalog_is_rejected(self) -> None:
        broken = deepcopy(self.raw)
        broken["source_fields"][0]["candidate_catalog_id"] = 999999
        with self.assertRaisesRegex(ValueError, "supported ORBIS catalog"):
            normalize_visit_detail_mapping_config(broken)

    def test_unknown_binding_status_is_rejected(self) -> None:
        broken = deepcopy(self.raw)
        broken["source_fields"][0]["catalog_binding"]["status"] = "auto_approved"
        with self.assertRaisesRegex(ValueError, "unsupported status"):
            normalize_visit_detail_mapping_config(broken)

    def test_pending_candidate_may_not_carry_a_target_concept(self) -> None:
        broken = deepcopy(self.raw)
        broken["pending_target_candidates"][0]["target_concept_id"] = 1234
        with self.assertRaisesRegex(ValueError, "must not carry a target concept"):
            normalize_visit_detail_mapping_config(broken)

    def test_pending_candidate_must_stay_pending(self) -> None:
        broken = deepcopy(self.raw)
        broken["pending_target_candidates"][0]["approval_status"] = "approved"
        with self.assertRaisesRegex(ValueError, "must stay pending"):
            normalize_visit_detail_mapping_config(broken)

    def test_mapping_must_target_a_configured_concept(self) -> None:
        broken = deepcopy(self.raw)
        broken["mappings"] = [
            {
                "source_system": MOVEMENTTYPE_SOURCE_FIELD,
                "source_code": "157114",
                "target_concept_id": 424242,
                "approval_status": "pending",
                "provenance": "synthetic",
                "vocabulary_version": "UNVERIFIED",
            }
        ]
        with self.assertRaisesRegex(ValueError, "configured concept"):
            normalize_visit_detail_mapping_config(broken)

    def test_approved_mapping_requires_reviewer_identity(self) -> None:
        broken = deepcopy(self.raw)
        broken["mappings"] = [
            {
                "source_system": TYPE_CONCEPT_SOURCE_SYSTEM,
                "source_code": TYPE_CONCEPT_SOURCE_CODE,
                "target_concept_id": 32817,
                "approval_status": "approved",
                "provenance": "synthetic",
                "vocabulary_version": "synthetic-v1",
            }
        ]
        with self.assertRaisesRegex(ValueError, "reviewed_by and reviewed_at"):
            normalize_visit_detail_mapping_config(broken)

    def test_missing_configuration_sections_are_rejected(self) -> None:
        incomplete = dict(self.raw)
        del incomplete["concept_roles"]
        with self.assertRaisesRegex(ValueError, "missing required fields"):
            normalize_visit_detail_mapping_config(incomplete)

    def test_concept_roles_must_define_both_target_fields(self) -> None:
        broken = deepcopy(self.raw)
        del broken["concept_roles"][TYPE_CONCEPT_TARGET_FIELD]
        with self.assertRaisesRegex(ValueError, "must define exactly"):
            normalize_visit_detail_mapping_config(broken)


class VisitDetailMappingShadowReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = normalize_visit_detail_mapping_config(raw_config())
        self.candidates = concept_frame(((157114, 11), (157114, 11)))

    def _report(self, resolver: FakeResolver, candidates: pd.DataFrame | None = None):
        return summarize_visit_detail_mapping_shadow(
            self.candidates if candidates is None else candidates,
            resolver,
            config=self.config,
        )

    def test_pending_binding_is_reported_without_touching_concepts(self) -> None:
        before = self.candidates.copy()
        report = self._report(FakeResolver({}))
        self.assertEqual(report["records"], 2)
        self.assertFalse(report["applied_to_transformation"])
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertEqual(
            report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]["pending_review"], 2
        )
        self.assertEqual(
            report["reasons"][f"{MOVEMENTTYPE_SOURCE_FIELD}:catalog_field_binding_pending_review"],
            2,
        )
        self.assertEqual(report["current_concept_state"], {"detail_null_type_null": 2})
        self.assertEqual(report["mapped_target_differs_from_current"], 0)
        pd.testing.assert_frame_equal(self.candidates, before)
        self.assertTrue(self.candidates["visit_detail_concept_id"].isna().all())
        self.assertTrue(self.candidates["visit_detail_type_concept_id"].isna().all())

    def test_missing_and_pending_bindings_keep_distinct_reasons(self) -> None:
        resolver = FakeResolver(
            {
                (STAYTYPEID_SOURCE_FIELD, "11"): (
                    MappingStatus.PENDING_REVIEW,
                    ("catalog_field_binding_missing",),
                    None,
                )
            }
        )
        report = self._report(resolver)
        self.assertEqual(
            report["reasons"][f"{STAYTYPEID_SOURCE_FIELD}:catalog_field_binding_missing"], 2
        )
        self.assertEqual(
            report["reasons"][f"{MOVEMENTTYPE_SOURCE_FIELD}:catalog_field_binding_pending_review"],
            2,
        )

    def test_unknown_and_invalid_codes_keep_their_own_status(self) -> None:
        resolver = FakeResolver(
            {
                (MOVEMENTTYPE_SOURCE_FIELD, "157114"): (
                    MappingStatus.UNMAPPED,
                    ("catalog_code_not_found",),
                    None,
                ),
                (STAYTYPEID_SOURCE_FIELD, "11"): (
                    MappingStatus.INVALID,
                    ("invalid_source_code_or_language",),
                    None,
                ),
            }
        )
        report = self._report(resolver)
        self.assertEqual(report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]["unmapped"], 2)
        self.assertEqual(report["status_counts"][STAYTYPEID_SOURCE_FIELD]["invalid"], 2)
        self.assertEqual(
            report["reasons"][f"{MOVEMENTTYPE_SOURCE_FIELD}:catalog_code_not_found"], 2
        )

    def test_unapproved_and_ambiguous_mappings_do_not_become_targets(self) -> None:
        resolver = FakeResolver(
            {
                (MOVEMENTTYPE_SOURCE_FIELD, "157114"): (
                    MappingStatus.PENDING_REVIEW,
                    ("local_mapping_pending_review",),
                    None,
                ),
                (STAYTYPEID_SOURCE_FIELD, "11"): (
                    MappingStatus.AMBIGUOUS,
                    ("multiple_local_mappings",),
                    None,
                ),
            }
        )
        report = self._report(resolver)
        self.assertEqual(
            report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]["pending_review"], 2
        )
        self.assertEqual(report["status_counts"][STAYTYPEID_SOURCE_FIELD]["ambiguous"], 2)
        self.assertEqual(report["mapped_target_differs_from_current"], 0)
        self.assertTrue(self.candidates["visit_detail_concept_id"].isna().all())

    def test_mapped_target_is_reported_as_difference_but_never_applied(self) -> None:
        resolver = FakeResolver(
            {
                (MOVEMENTTYPE_SOURCE_FIELD, "157114"): (
                    MappingStatus.MAPPED,
                    (),
                    visit_concept(),
                )
            }
        )
        report = self._report(resolver)
        self.assertEqual(report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]["mapped"], 2)
        self.assertEqual(report["mapped_target_differs_from_current"], 2)
        self.assertFalse(report["applied_to_transformation"])
        self.assertTrue(self.candidates["visit_detail_concept_id"].isna().all())

    def test_missing_source_codes_are_counted(self) -> None:
        candidates = concept_frame(((157114, 11), (None, None)))
        report = self._report(FakeResolver({}), candidates)
        self.assertEqual(
            report["missing_source_code_counts"],
            {MOVEMENTTYPE_SOURCE_FIELD: 1, STAYTYPEID_SOURCE_FIELD: 1},
        )
        self.assertEqual(report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]["pending_review"], 1)

    def test_pending_candidates_are_counted_without_targets(self) -> None:
        report = self._report(FakeResolver({}))
        pending = report["pending_target_candidates"]
        self.assertEqual(pending["configured_entries"], 1)
        self.assertEqual(pending["observed_rows_by_source_field"], {MOVEMENTTYPE_SOURCE_FIELD: 2})
        self.assertFalse(pending["target_concept_id_configured"])

    def test_report_covers_every_mapping_status(self) -> None:
        report = self._report(FakeResolver({}))
        self.assertEqual(
            set(report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]),
            {"mapped", "unmapped", "ambiguous", "invalid", "pending_review"},
        )

    def test_report_never_contains_source_values(self) -> None:
        report = self._report(FakeResolver({}))
        self.assertNotIn("157114", str(report))
        self.assertNotIn("11", str(report["reasons"]))

    def test_missing_required_columns_raise(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing columns"):
            summarize_visit_detail_mapping_shadow(
                pd.DataFrame({"visit_detail_concept_id": [pd.NA]}),
                FakeResolver({}),
                config=self.config,
            )


class VisitDetailEngineWiringTests(unittest.TestCase):
    """Proves the shadow path drives the real shared resolver, using only synthetic SQLite data."""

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
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                self.catalog.insert().values(
                    catalogid=12511,
                    dbuid="157114",
                    lid="1",
                    cc="157114",
                    shorttext="synthetic",
                    longtext="synthetic",
                    lang="de",
                )
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_pending_binding_blocks_before_any_catalog_lookup(self) -> None:
        resolver = create_visit_detail_catalog_resolver(
            self.engine,
            config=normalize_visit_detail_mapping_config(raw_config()),
            source_schema="main",
            target_schema="main",
        )
        report = summarize_visit_detail_mapping_shadow(
            concept_frame(((157114, 11),)), resolver, config=normalize_visit_detail_mapping_config(raw_config())
        )
        self.assertEqual(
            report["reasons"][f"{MOVEMENTTYPE_SOURCE_FIELD}:catalog_field_binding_pending_review"],
            1,
        )
        self.assertEqual(
            report["reasons"][f"{STAYTYPEID_SOURCE_FIELD}:catalog_field_binding_missing"], 1
        )

    def test_verified_binding_reaches_target_concept_validation(self) -> None:
        config = normalize_visit_detail_mapping_config(verified_config())
        resolver = create_visit_detail_catalog_resolver(
            self.engine, config=config, source_schema="main", target_schema="main"
        )
        report = summarize_visit_detail_mapping_shadow(
            concept_frame(((157114, 11),)), resolver, config=config
        )
        self.assertEqual(
            report["reasons"][f"{MOVEMENTTYPE_SOURCE_FIELD}:target_concept_not_found"], 1
        )
        self.assertEqual(report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]["unmapped"], 1)
        self.assertEqual(report["mapped_target_differs_from_current"], 0)
        self.assertTrue(
            all(mapping.approval_status == "approved" for mapping in config["mapping_registry"].mappings)
        )


class VisitDetailApprovalAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.approved = normalize_visit_detail_mapping_config(verified_config())
        self.lookup = FakeConceptLookup(
            {1234: visit_concept(), 32817: type_concept()},
            {"Synthetic Visit": "synthetic-v1", "Type Concept": "synthetic-v1"},
        )

    def _build(self, config=None, **kwargs):
        payload = {
            "reviewer": "synthetic-clinical-reviewer",
            "reviewed_at": "2026-12-18",
            "provenance": "synthetic-review-ticket",
        }
        payload.update(kwargs)
        return build_approved_visit_detail_concepts(
            self.approved if config is None else config,
            self.lookup,
            **payload,
        )

    def test_adapter_builds_only_from_a_fully_approved_configuration(self) -> None:
        approved = self._build()
        self.assertEqual(approved.visit_detail_concept_id, 1234)
        self.assertEqual(approved.visit_detail_type_concept_id, 32817)
        self.assertEqual(approved.approved_by, "synthetic-clinical-reviewer")
        self.assertEqual(approved.approved_at, "2026-12-18")
        self.assertEqual(approved.provenance, "synthetic-review-ticket")
        self.assertTrue(describe_adapter_blockers(self.approved)["activatable"])

    def test_adapter_refuses_the_repository_configuration(self) -> None:
        with self.assertRaisesRegex(ValueError, "not activatable") as ctx:
            build_approved_visit_detail_concepts(
                load_visit_detail_mapping_config(),
                self.lookup,
                reviewer="synthetic-clinical-reviewer",
                reviewed_at="2026-12-18",
                provenance="synthetic-review-ticket",
            )
        self.assertIn("local_mapping_missing", str(ctx.exception))

    def test_adapter_requires_reviewer_and_provenance(self) -> None:
        with self.assertRaisesRegex(ValueError, "reviewer identity"):
            self._build(reviewer="  ")
        with self.assertRaisesRegex(ValueError, "provenance reference"):
            self._build(provenance="")

    def test_adapter_requires_iso_review_date(self) -> None:
        with self.assertRaisesRegex(ValueError, "ISO review date"):
            self._build(reviewed_at="18.12.2026")

    def test_adapter_requires_verified_catalog_binding(self) -> None:
        pending = normalize_visit_detail_mapping_config(raw_config())
        with self.assertRaisesRegex(ValueError, "catalog_binding_not_verified"):
            build_approved_visit_detail_concepts(
                pending,
                self.lookup,
                reviewer="synthetic-clinical-reviewer",
                reviewed_at="2026-12-18",
                provenance="synthetic-review-ticket",
            )

    def test_adapter_rejects_ambiguous_local_mapping(self) -> None:
        ambiguous = deepcopy(verified_config())
        ambiguous["mappings"].append(dict(ambiguous["mappings"][0]))
        with self.assertRaisesRegex(ValueError, "local_mapping_ambiguous"):
            self._build(normalize_visit_detail_mapping_config(ambiguous))

    def test_adapter_rejects_unverified_mapping_version(self) -> None:
        config = deepcopy(verified_config())
        config["mappings"][0]["vocabulary_version"] = "UNVERIFIED"
        with self.assertRaisesRegex(ValueError, "vocabulary_version_unverified"):
            self._build(normalize_visit_detail_mapping_config(config))

    def test_adapter_rejects_missing_and_wrong_domain_concepts(self) -> None:
        self.lookup.concepts = {32817: type_concept()}
        with self.assertRaisesRegex(ValueError, "missing from the vocabulary"):
            self._build()
        self.lookup.concepts = {
            1234: visit_concept(domain_id="Type Concept"),
            32817: type_concept(),
        }
        with self.assertRaisesRegex(ValueError, "wrong domain"):
            self._build()

    def test_adapter_rejects_non_standard_and_invalid_concepts(self) -> None:
        self.lookup.concepts = {
            1234: visit_concept(standard_concept="C"),
            32817: type_concept(),
        }
        with self.assertRaisesRegex(ValueError, "not a standard concept"):
            self._build()
        self.lookup.concepts = {
            1234: visit_concept(invalid_reason="D"),
            32817: type_concept(),
        }
        with self.assertRaisesRegex(ValueError, "is invalid"):
            self._build()

    def test_adapter_rejects_concepts_outside_validity_dates(self) -> None:
        self.lookup.concepts = {
            1234: visit_concept(valid_start_date=date(2030, 1, 1)),
            32817: type_concept(),
        }
        with self.assertRaisesRegex(ValueError, "validity dates"):
            self._build()

    def test_adapter_rejects_vocabulary_version_mismatch(self) -> None:
        self.lookup.repository.versions["Synthetic Visit"] = "synthetic-v2"
        with self.assertRaisesRegex(ValueError, "does not match"):
            self._build()

    def test_adapter_reports_multiple_blockers_together(self) -> None:
        config = deepcopy(verified_config())
        config["source_fields"][0]["catalog_binding"]["status"] = "pending"
        config["mappings"][1]["approval_status"] = "pending"
        for key in ("reviewed_by", "reviewed_at"):
            config["mappings"][1].pop(key, None)
        blockers = describe_adapter_blockers(
            normalize_visit_detail_mapping_config(config)
        )["blockers"]
        self.assertIn("visit_detail_concept_id:catalog_binding_not_verified", blockers)
        self.assertIn("visit_detail_type_concept_id:mapping_not_approved", blockers)


class VisitDetailShadowRunnerWiringTests(unittest.TestCase):
    def test_shadow_flag_is_rejected_with_execution(self) -> None:
        argv = [
            "run_visit_detail_postgres_etl.py",
            "--mapping-shadow",
            "--execute",
            "--authorize-single-visit-detail-load",
            "--visit-detail-id",
            "7",
            "--row-limit",
            "1",
        ]
        with patch.object(sys, "argv", argv):
            with self.assertRaises(SystemExit) as ctx:
                main()
        self.assertEqual(ctx.exception.code, 2)

    def test_shadow_flag_is_rejected_for_single_record_path(self) -> None:
        argv = [
            "run_visit_detail_postgres_etl.py",
            "--mapping-shadow",
            "--visit-detail-id",
            "7",
            "--row-limit",
            "1",
        ]
        with patch.object(sys, "argv", argv):
            with self.assertRaises(SystemExit) as ctx:
                main()
        self.assertEqual(ctx.exception.code, 2)

    def test_shadow_wrapper_forwards_observer_and_reports_only(self) -> None:
        seen: dict[str, object] = {}

        def fake_pipeline(engine, **kwargs):
            seen["observer"] = kwargs["shadow_observer"]
            observer = kwargs["shadow_observer"]
            self.assertIsNotNone(observer)
            observer(concept_frame(((157114, 11),)))
            empty = pd.DataFrame()
            return pd.DataFrame(), pd.DataFrame(), empty, empty, pd.DataFrame({"status": []})

        def fake_resolver(engine, *, config, **kwargs):
            seen["config_keys"] = sorted(config.keys())
            return FakeResolver({})

        with (
            patch("run_visit_detail_postgres_etl._run_visit_detail_pipeline", fake_pipeline),
            patch(
                "run_visit_detail_postgres_etl.create_visit_detail_catalog_resolver",
                fake_resolver,
            ),
        ):
            report = run_visit_detail_mapping_shadow(None, row_limit=5)

        self.assertIn("mapping_registry", seen["config_keys"])
        self.assertEqual(report["records"], 1)
        self.assertEqual(report["pipeline_load_ready"], 0)
        self.assertEqual(report["pipeline_pending"], 0)
        self.assertEqual(report["current_concept_state"], {"detail_null_type_null": 1})
        self.assertFalse(report["applied_to_transformation"])
        self.assertFalse(report["adapter"]["activatable"])

    def test_shadow_wrapper_handles_an_empty_batch(self) -> None:
        def fake_pipeline(engine, **kwargs):
            kwargs["shadow_observer"](concept_frame(()))
            empty = pd.DataFrame()
            return pd.DataFrame(), pd.DataFrame(), empty, empty, empty

        with (
            patch("run_visit_detail_postgres_etl._run_visit_detail_pipeline", fake_pipeline),
            patch(
                "run_visit_detail_postgres_etl.create_visit_detail_catalog_resolver",
                lambda engine, *, config, **kwargs: FakeResolver({}),
            ),
        ):
            report = run_visit_detail_mapping_shadow(None, row_limit=5)

        self.assertEqual(report["records"], 0)
        self.assertEqual(report["status_counts"][MOVEMENTTYPE_SOURCE_FIELD]["pending_review"], 0)


if __name__ == "__main__":
    unittest.main()

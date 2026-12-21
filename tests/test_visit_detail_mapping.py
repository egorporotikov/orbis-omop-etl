"""Synthetic tests for the read-only VISIT_DETAIL vocabulary mapping shadow path."""

from copy import deepcopy
from contextlib import contextmanager, ExitStack
from datetime import date, datetime
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from sqlalchemy import Column, Date, Integer, MetaData, String, Table, create_engine

from run_visit_detail_postgres_etl import main, run_visit_detail_mapping_shadow
from shared.visit_detail_mapping import (
    MAPPING_MODE_APPROVED,
    MAPPING_MODE_SHADOW,
    ResolvedVisitDetailMapping,
    build_approved_visit_detail_concepts,
    create_visit_detail_catalog_resolver,
    describe_adapter_blockers,
    load_visit_detail_mapping_config,
    mapping_overview,
    registry_approval_metadata,
    resolve_approved_visit_detail_concepts,
    resolve_mapping_mode,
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
    is_unverified_version,
    normalize_visit_detail_mapping_config,
)
from synthetic_visit_rules import approved_visit_rules
from transform.visit_detail_transform import transform_visit_detail_candidates
from validation.visit_detail_validation import validate_visit_detail_candidates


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
        self.assertEqual(overview["approved_mappings"], 2)
        self.assertEqual(overview["configured_mappings"], 2)
        self.assertEqual(overview["pending_target_candidates"], 1)
        self.assertEqual(
            [field["candidate_catalog_id"] for field in overview["source_fields"]],
            [12511, 85656],
        )
        self.assertEqual(
            [field["binding_status"] for field in overview["source_fields"]],
            ["verified", "pending"],
        )
        adapter = describe_adapter_blockers(config)
        self.assertTrue(adapter["activatable"])
        self.assertEqual(adapter["blockers"], [])
        for blocker in (
            "visit_detail_concept_id:local_mapping_missing",
            "visit_detail_type_concept_id:local_mapping_missing",
            "visit_detail_concept_id:catalog_binding_not_verified",
            "visit_detail_concept_id:mapping_not_approved",
            "visit_detail_concept_id:reviewer_identity_missing",
            "visit_detail_concept_id:vocabulary_version_unverified",
        ):
            self.assertNotIn(blocker, adapter["blockers"])
        self.assertEqual(
            {
                field["binding_status"]
                for field in overview["source_fields"]
            },
            {"verified", "pending"},
            "the staytypeid binding question is still open after the concept approval",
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

    def test_adapter_refuses_a_de_signed_copy_of_the_repository_configuration(self) -> None:
        raw = json.loads(
            (
                Path(__file__).resolve().parents[1] / "mappings" / "visit_detail_mapping.json"
            ).read_text(encoding="utf-8")
        )
        for entry in raw["mappings"]:
            entry["approval_status"] = "pending"
            entry.pop("reviewed_by", None)
            entry.pop("reviewed_at", None)
        with self.assertRaisesRegex(ValueError, "not activatable") as ctx:
            build_approved_visit_detail_concepts(
                normalize_visit_detail_mapping_config(raw),
                self.lookup,
                reviewer="synthetic-clinical-reviewer",
                reviewed_at="2026-12-18",
                provenance="synthetic-review-ticket",
            )
        message = str(ctx.exception)
        for role in ("visit_detail_concept_id", "visit_detail_type_concept_id"):
            self.assertIn(f"{role}:mapping_not_approved", message)
            self.assertIn(f"{role}:reviewer_identity_missing", message)
            self.assertNotIn(f"{role}:local_mapping_missing", message)

    def test_adapter_no_longer_blocks_the_signed_repository_configuration(self) -> None:
        adapter = describe_adapter_blockers(load_visit_detail_mapping_config())
        self.assertTrue(adapter["activatable"])
        self.assertEqual(adapter["blockers"], [])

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
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertTrue(
            report["adapter"]["activatable"],
            "the shipped pair is approved, yet shadow mode still applies nothing",
        )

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


class RegistryApprovalMetadataTests(unittest.TestCase):
    """Phase 3: the LocalMappingRegistry is the only source of approved mappings."""

    def setUp(self) -> None:
        self.approved = normalize_visit_detail_mapping_config(verified_config())

    def test_metadata_is_read_from_the_registry_records(self) -> None:
        metadata = registry_approval_metadata(self.approved)
        self.assertEqual(metadata["reviewer"], "synthetic-reviewer")
        self.assertEqual(metadata["reviewed_at"], "2026-12-01")
        self.assertIn(TYPE_CONCEPT_TARGET_FIELD, metadata["provenance"])
        self.assertIn(DETAIL_CONCEPT_TARGET_FIELD, metadata["provenance"])
        self.assertEqual(
            metadata["roles"][DETAIL_CONCEPT_TARGET_FIELD]["target_concept_id"], 1234
        )
        self.assertEqual(
            metadata["roles"][TYPE_CONCEPT_TARGET_FIELD]["vocabulary_version"], "synthetic-v1"
        )

    def test_shipped_registry_carries_exactly_the_signed_pair(self) -> None:
        config = load_visit_detail_mapping_config()
        mappings = config["mapping_registry"].mappings
        self.assertEqual(len(mappings), 2)
        self.assertTrue(
            all(mapping.approval_status == "approved" for mapping in mappings),
            "decision A approved both records and nothing else",
        )
        self.assertEqual(
            {mapping.reviewed_by for mapping in mappings}, {"Egor Porotikov"}
        )
        self.assertEqual(
            {mapping.reviewed_at for mapping in mappings}, {"2026-12-21"}
        )
        metadata = registry_approval_metadata(config)
        self.assertEqual(metadata["reviewer"], "Egor Porotikov")
        self.assertEqual(metadata["reviewed_at"], "2026-12-21")
        self.assertEqual(
            {
                role: entry["target_concept_id"]
                for role, entry in metadata["roles"].items()
            },
            {
                DETAIL_CONCEPT_TARGET_FIELD: 9201,
                TYPE_CONCEPT_TARGET_FIELD: 32817,
            },
        )
        self.assertEqual(
            metadata["roles"][DETAIL_CONCEPT_TARGET_FIELD]["vocabulary_version"],
            "Visit 20211216",
        )
        self.assertEqual(
            metadata["roles"][TYPE_CONCEPT_TARGET_FIELD]["vocabulary_version"],
            "Type Concept 20260202",
        )
        # provenance for the approval still comes only from the registry records themselves
        self.assertTrue(metadata["provenance"].strip())

    def test_pending_mapping_is_never_resolved(self) -> None:
        config = deepcopy(verified_config())
        config["mappings"][1]["approval_status"] = "pending"
        for key in ("reviewed_by", "reviewed_at"):
            config["mappings"][1].pop(key)
        with self.assertRaisesRegex(ValueError, "never resolved"):
            registry_approval_metadata(normalize_visit_detail_mapping_config(config))

    def test_ambiguous_registry_entry_is_rejected(self) -> None:
        config = deepcopy(verified_config())
        config["mappings"].append(dict(config["mappings"][0]))
        with self.assertRaisesRegex(ValueError, "ambiguous in the registry"):
            registry_approval_metadata(normalize_visit_detail_mapping_config(config))

    def test_reviewers_must_agree_across_the_pair(self) -> None:
        config = deepcopy(verified_config())
        config["mappings"][1]["reviewed_by"] = "another-reviewer"
        with self.assertRaisesRegex(ValueError, "different reviewers"):
            registry_approval_metadata(normalize_visit_detail_mapping_config(config))

    def test_review_dates_must_agree_across_the_pair(self) -> None:
        config = deepcopy(verified_config())
        config["mappings"][1]["reviewed_at"] = "2026-12-02T10:00:00"
        with self.assertRaisesRegex(ValueError, "different dates"):
            registry_approval_metadata(normalize_visit_detail_mapping_config(config))


class ApprovedMappingResolutionTests(unittest.TestCase):
    """Phases 2, 4, 5 and 6: automatic resolution, vocabulary checks, pending stays blocked."""

    def setUp(self) -> None:
        self.approved = normalize_visit_detail_mapping_config(verified_config())
        self.lookup = FakeConceptLookup(
            {1234: visit_concept(), 32817: type_concept()},
            {"Synthetic Visit": "synthetic-v1", "Type Concept": "synthetic-v1"},
        )

    def _resolve(self, config=None):
        return resolve_approved_visit_detail_concepts(
            None,
            config=self.approved if config is None else config,
            concept_lookup=self.lookup,
        )

    def test_mode_defaults_to_shadow_and_validates_input(self) -> None:
        self.assertEqual(resolve_mapping_mode(None), MAPPING_MODE_SHADOW)
        self.assertEqual(resolve_mapping_mode("APPROVED"), MAPPING_MODE_APPROVED)
        for invalid in ("auto", "hardcoded", ""):
            with self.assertRaisesRegex(ValueError, "shadow or approved"):
                resolve_mapping_mode(invalid)

    def test_approved_mode_resolves_the_pair_from_the_registry(self) -> None:
        resolved = self._resolve()
        self.assertIsInstance(resolved, ResolvedVisitDetailMapping)
        self.assertEqual(resolved.approvals.visit_detail_concept_id, 1234)
        self.assertEqual(resolved.approvals.visit_detail_type_concept_id, 32817)
        self.assertEqual(resolved.approvals.approved_by, "synthetic-reviewer")
        self.assertEqual(resolved.approvals.approved_at, "2026-12-01")
        self.assertEqual(resolved.target_schema, "dev_omop")

    def test_resolution_report_is_aggregate_and_marks_itself_applied(self) -> None:
        report = self._resolve().as_report()
        self.assertEqual(report["mapping_mode"], MAPPING_MODE_APPROVED)
        self.assertTrue(report["applied_to_transformation"])
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertEqual(report["visit_detail_concept_id"], 1234)
        self.assertEqual(
            report["vocabulary_versions"],
            {DETAIL_CONCEPT_TARGET_FIELD: "synthetic-v1", TYPE_CONCEPT_TARGET_FIELD: "synthetic-v1"},
        )
        self.assertNotIn("157114", str(report))

    def test_signed_shipped_registry_resolves_9201_and_32817_automatically(self) -> None:
        shipped = load_visit_detail_mapping_config()
        lookup = FakeConceptLookup(
            {
                9201: visit_concept(
                    concept_id=9201, vocabulary_id="Visit", concept_code="SYN-9201"
                ),
                32817: type_concept(),
            },
            {"Visit": "Visit 20211216", "Type Concept": "Type Concept 20260202"},
        )
        resolved = resolve_approved_visit_detail_concepts(
            None, config=shipped, concept_lookup=lookup
        )
        self.assertEqual(resolved.approvals.visit_detail_concept_id, 9201)
        self.assertEqual(resolved.approvals.visit_detail_type_concept_id, 32817)
        self.assertEqual(resolved.approvals.approved_by, "Egor Porotikov")
        self.assertEqual(resolved.approvals.approved_at, "2026-12-21")
        report = resolved.as_report()
        self.assertEqual(report["resolved_from"], "local_mapping_registry")
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertEqual(
            report["vocabulary_versions"],
            {DETAIL_CONCEPT_TARGET_FIELD: "Visit 20211216", TYPE_CONCEPT_TARGET_FIELD: "Type Concept 20260202"},
        )
        self.assertNotIn("157114", str(report), "the resolution report stays aggregate-only")

    def test_wrong_installed_version_still_refuses_the_shipped_pair(self) -> None:
        shipped = load_visit_detail_mapping_config()
        lookup = FakeConceptLookup(
            {
                9201: visit_concept(
                    concept_id=9201, vocabulary_id="Visit", concept_code="SYN-9201"
                ),
                32817: type_concept(),
            },
            {"Visit": "Visit 20990101", "Type Concept": "Type Concept 20260202"},
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            resolve_approved_visit_detail_concepts(
                None, config=shipped, concept_lookup=lookup
            )

    def test_de_signed_shipped_configuration_stays_blocked(self) -> None:
        raw = json.loads(
            (
                Path(__file__).resolve().parents[1] / "mappings" / "visit_detail_mapping.json"
            ).read_text(encoding="utf-8")
        )
        for entry in raw["mappings"]:
            entry["approval_status"] = "pending"
            entry.pop("reviewed_by", None)
            entry.pop("reviewed_at", None)
        with self.assertRaisesRegex(ValueError, "approved mapping mode is blocked") as ctx:
            resolve_approved_visit_detail_concepts(
                None,
                config=normalize_visit_detail_mapping_config(raw),
                concept_lookup=self.lookup,
            )
        message = str(ctx.exception)
        for blocker in (
            "visit_detail_concept_id:mapping_not_approved",
            "visit_detail_concept_id:reviewer_identity_missing",
            "visit_detail_type_concept_id:mapping_not_approved",
            "visit_detail_type_concept_id:reviewer_identity_missing",
        ):
            self.assertIn(blocker, message)
        self.assertNotIn("vocabulary_version_unverified", message)
        self.assertIn("never auto-approved", message)

    def test_resolution_validates_the_installed_vocabulary_version(self) -> None:
        self.lookup.repository.versions["Type Concept"] = "synthetic-v9"
        with self.assertRaisesRegex(ValueError, "does not match"):
            self._resolve()

    def test_resolution_rejects_a_concept_missing_from_the_vocabulary(self) -> None:
        self.lookup.concepts = {32817: type_concept()}
        with self.assertRaisesRegex(ValueError, "missing from the vocabulary"):
            self._resolve()

    def test_resolution_never_falls_back_to_a_hardcoded_concept(self) -> None:
        config = deepcopy(verified_config())
        config["mappings"][0]["target_concept_id"] = 1234
        config["mappings"][0]["approval_status"] = "pending"
        for key in ("reviewed_by", "reviewed_at"):
            config["mappings"][0].pop(key)
        with self.assertRaisesRegex(ValueError, "blocked"):
            self._resolve(normalize_visit_detail_mapping_config(config))

    def test_resolution_requires_an_engine_without_an_injected_lookup(self) -> None:
        with self.assertRaisesRegex(ValueError, "engine or a concept lookup"):
            resolve_approved_visit_detail_concepts(
                None, config=self.approved, concept_lookup=None
            )


class ApprovedModePipelineTests(unittest.TestCase):
    """A registry-resolved pair must load the same row without disturbing any reference."""

    def _candidate(self):
        return transform_visit_detail_candidates(
            pd.DataFrame(
                [
                    {
                        "fallid": 1001,
                        "persnr": 501,
                        "falltyp": 2,
                        "fallaufenthaltid": 9001,
                        "movementtype": 157114,
                        "staytypeid": 11,
                        "beginn": datetime(2020, 1, 2, 9, 0),
                        "ende": datetime(2020, 1, 3, 10, 0),
                        "visit_occurrence_id": 1001,
                        "parent_status": "valid",
                        "parent_person_id": 501,
                        "parent_visit_start_datetime": datetime(2020, 1, 1, 8, 0),
                        "parent_visit_end_datetime": datetime(2020, 1, 5, 12, 0),
                        "oebeneid_station": 7001,
                        "oebeneid_department": 6001,
                    }
                ]
            ),
            care_site_rule="station_then_department",
        )

    def test_resolved_pair_makes_the_row_load_ready_and_keeps_references(self) -> None:
        config = normalize_visit_detail_mapping_config(verified_config())
        lookup = FakeConceptLookup(
            {1234: visit_concept(), 32817: type_concept()},
            {"Synthetic Visit": "synthetic-v1", "Type Concept": "synthetic-v1"},
        )
        resolved = resolve_approved_visit_detail_concepts(
            None, config=config, concept_lookup=lookup
        )
        load_ready, pending, _ = validate_visit_detail_candidates(
            self._candidate(),
            approved_concepts=resolved.approvals,
            concept_lookup=lookup,
        )
        self.assertEqual(len(load_ready), 1)
        self.assertTrue(pending.empty)
        self.assertEqual(int(load_ready.iloc[0]["visit_detail_concept_id"]), 1234)
        self.assertEqual(int(load_ready.iloc[0]["visit_detail_type_concept_id"]), 32817)
        self.assertEqual(int(load_ready.iloc[0]["visit_occurrence_id"]), 1001)
        self.assertEqual(int(load_ready.iloc[0]["person_id"]), 501)
        self.assertEqual(int(load_ready.iloc[0]["care_site_id"]), 7001)

    def test_blocked_mapping_leaves_the_same_row_pending(self) -> None:
        load_ready, pending, quality = validate_visit_detail_candidates(self._candidate())
        self.assertTrue(load_ready.empty)
        self.assertEqual(len(pending), 1)
        self.assertEqual(quality.iloc[0]["record_status"], "pending_validation")


def _patched_main(argv: list[str], resolver=None, visit_resolver=None):
    """Run runner main() with the database and pipeline seams replaced."""
    calls: dict[str, object] = {}

    @contextmanager
    def fake_engine(settings, *args, **kwargs):
        yield "synthetic-engine"

    def resolve_visit_rules(engine, **kwargs):
        calls["visit_rules"] = kwargs.get("rules") or kwargs.get("visit_rules")
        return SimpleNamespace(
            rules=approved_visit_rules(),
            as_report=lambda: {"mapping_mode": "approved", "resolved_from": "synthetic-registry"},
        )

    if visit_resolver is None:
        visit_resolver = resolve_visit_rules

    def record_pipeline(engine, **kwargs):
        calls["aggregate"] = kwargs
        empty = pd.DataFrame()
        return empty, empty, empty

    def record_dry_run(engine, visit_detail_id, **kwargs):
        calls["dry_run"] = kwargs
        return SimpleNamespace(
            source_attendance_records=1,
            parent_fall_records=1,
            valid_details=1,
            pending_details=0,
            load_result=SimpleNamespace(
                loaded_rows=0, dry_run=True, existing_id_conflicts=0
            ),
        )

    def record_single_load(engine, visit_detail_id, **kwargs):
        calls["single_load"] = kwargs
        raise AssertionError("approved mode must not reach a write here")

    with ExitStack() as stack:
        for target, replacement in (
            ("load_settings", lambda: SimpleNamespace(source_schema="main", target_schema="main")),
            ("database_engine", fake_engine),
            ("run_visit_detail_postgres_etl", record_pipeline),
            ("run_visit_detail_end_to_end_dry_run", record_dry_run),
            ("run_visit_detail_single_load", record_single_load),
            ("log_visit_detail_quality_diagnostics", lambda *args: None),
            ("resolve_approved_visit_detail_concepts", resolver),
            ("resolve_approved_visit_concept_rules", visit_resolver),
        ):
            stack.enter_context(
                patch(f"run_visit_detail_postgres_etl.{target}", replacement)
            )
        stack.enter_context(patch.object(sys, "argv", argv))
        exit_code = main()
    return exit_code, calls


class VisitDetailMappingModeRunnerTests(unittest.TestCase):
    """Phase 7: the mode is configuration-controlled and never weakens an existing guard."""

    def _resolved(self) -> ResolvedVisitDetailMapping:
        config = normalize_visit_detail_mapping_config(verified_config())
        lookup = FakeConceptLookup(
            {1234: visit_concept(), 32817: type_concept()},
            {"Synthetic Visit": "synthetic-v1", "Type Concept": "synthetic-v1"},
        )
        return resolve_approved_visit_detail_concepts(
            None, config=config, concept_lookup=lookup
        )

    def _exit_code(self, argv: list[str]) -> int:
        with patch.object(sys, "argv", argv):
            with self.assertRaises(SystemExit) as ctx:
                main()
        return ctx.exception.code

    def test_mode_defaults_to_shadow(self) -> None:
        exit_code, calls = _patched_main(["runner.py"])
        self.assertEqual(exit_code, 0)
        self.assertIsNone(calls["aggregate"]["approved_concepts"])

    def test_shadow_mode_keeps_a_manually_supplied_pair(self) -> None:
        exit_code, calls = _patched_main(
            [
                "runner.py",
                "--approved-detail-concept-id",
                "1234",
                "--approved-detail-type-concept-id",
                "32817",
                "--approved-by",
                "synthetic-reviewer",
                "--approved-at",
                "2026-12-01",
                "--approved-provenance",
                "synthetic-ticket",
            ]
        )
        self.assertEqual(exit_code, 0)
        supplied = calls["aggregate"]["approved_concepts"]
        self.assertEqual(supplied.visit_detail_concept_id, 1234)

    def test_approved_mode_resolves_without_any_cli_concept(self) -> None:
        exit_code, calls = _patched_main(
            ["runner.py", "--mapping-mode", "approved"],
            resolver=lambda engine, **kwargs: self._resolved(),
        )
        self.assertEqual(exit_code, 0)
        applied = calls["aggregate"]["approved_concepts"]
        self.assertEqual(applied.visit_detail_concept_id, 1234)
        self.assertEqual(applied.approved_by, "synthetic-reviewer")

    def test_approved_mode_feeds_the_single_record_dry_run(self) -> None:
        exit_code, calls = _patched_main(
            [
                "runner.py",
                "--mapping-mode",
                "approved",
                "--end-to-end-dry-run",
                "--visit-detail-id",
                "9001",
                "--row-limit",
                "1",
            ],
            resolver=lambda engine, **kwargs: self._resolved(),
        )
        self.assertEqual(exit_code, 0)
        self.assertEqual(
            calls["dry_run"]["approved_concepts"].visit_detail_type_concept_id, 32817
        )

    def test_blocked_approval_stops_the_run_before_any_load(self) -> None:
        def blocked(engine, **kwargs):
            raise ValueError("VISIT_DETAIL approved mapping mode is blocked: pending")

        exit_code, calls = _patched_main(
            [
                "runner.py",
                "--mapping-mode",
                "approved",
                "--execute",
                "--authorize-single-visit-detail-load",
                "--visit-detail-id",
                "9001",
                "--row-limit",
                "1",
            ],
            resolver=blocked,
        )
        self.assertEqual(exit_code, 1)
        self.assertNotIn("single_load", calls)
        self.assertNotIn("aggregate", calls)

    def test_write_guard_still_applies_in_approved_mode(self) -> None:
        argv = [
            "runner.py",
            "--mapping-mode",
            "approved",
            "--execute",
            "--visit-detail-id",
            "9001",
            "--row-limit",
            "1",
        ]
        self.assertEqual(self._exit_code(argv), 2)

    def test_approved_mode_is_rejected_with_the_shadow_report(self) -> None:
        argv = ["runner.py", "--mapping-mode", "approved", "--mapping-shadow"]
        self.assertEqual(self._exit_code(argv), 2)

    def test_approved_mode_is_rejected_with_manual_concept_flags(self) -> None:
        argv = [
            "runner.py",
            "--mapping-mode",
            "approved",
            "--approved-by",
            "someone",
        ]
        self.assertEqual(self._exit_code(argv), 2)

    def test_unknown_mode_is_rejected(self) -> None:
        self.assertEqual(
            self._exit_code(["runner.py", "--mapping-mode", "hardcoded"]), 2
        )


class ShippedSignedConfigurationTests(unittest.TestCase):
    """What the recorded decision on the real file does and does not do.

    The shipped mapping file now carries the signed decision of 2026-12-21. These tests read it and,
    by removing that decision in memory only, prove that the adapter and the resolver rest on the
    reviewer fields alone. Nothing is ever written back, and no synthetic reviewer identity is
    allowed to appear in the shipped file.
    """

    VERSIONS = {"Visit": "Visit 20211216", "Type Concept": "Type Concept 20260202"}

    def setUp(self) -> None:
        self.lookup = FakeConceptLookup(
            {
                9201: visit_concept(
                    concept_id=9201,
                    concept_name="Inpatient Visit",
                    vocabulary_id="Visit",
                    concept_code="Inpatient Visit",
                ),
                32817: type_concept(),
            },
            dict(self.VERSIONS),
        )

    def shipped_raw(self) -> dict:
        return json.loads(
            (
                Path(__file__).resolve().parents[1] / "mappings" / "visit_detail_mapping.json"
            ).read_text(encoding="utf-8")
        )

    def unsigned_copy(self, **breaks: object):
        """The shipped file with its decision removed in memory, to prove what the decision carries."""
        raw = self.shipped_raw()
        for entry in raw["mappings"]:
            entry["approval_status"] = "pending"
            entry.pop("reviewed_by", None)
            entry.pop("reviewed_at", None)
            if breaks.get("unpin_version"):
                entry["vocabulary_version"] = "UNVERIFIED"
        return raw

    def test_shipped_file_is_signed_with_the_recorded_reviewer(self) -> None:
        raw = self.shipped_raw()
        self.assertEqual(len(raw["mappings"]), 2)
        for entry in raw["mappings"]:
            self.assertEqual(entry["approval_status"], "approved")
            self.assertEqual(entry["reviewed_by"], "Egor Porotikov")
            self.assertEqual(entry["reviewed_at"], "2026-12-21")
            self.assertFalse(is_unverified_version(entry["vocabulary_version"]))
            self.assertIn("not a clinical approval", entry["version_pinning_basis"])
            self.assertIn("APPROVED 2026-12-21", entry["provenance"])
        config = load_visit_detail_mapping_config()
        self.assertTrue(describe_adapter_blockers(config)["activatable"])
        self.assertEqual(describe_adapter_blockers(config)["blockers"], [])

    def test_removing_the_shipped_signature_re_blocks_the_adapter(self) -> None:
        config = normalize_visit_detail_mapping_config(self.unsigned_copy())
        adapter = describe_adapter_blockers(config)
        self.assertFalse(adapter["activatable"])
        self.assertEqual(
            adapter["blockers"],
            [
                "visit_detail_concept_id:mapping_not_approved",
                "visit_detail_concept_id:reviewer_identity_missing",
                "visit_detail_type_concept_id:mapping_not_approved",
                "visit_detail_type_concept_id:reviewer_identity_missing",
            ],
        )
        with self.assertRaisesRegex(ValueError, "approved mapping mode is blocked"):
            resolve_approved_visit_detail_concepts(
                None, config=config, concept_lookup=self.lookup
            )

    def test_approved_record_without_a_reviewer_key_is_rejected(self) -> None:
        raw = self.shipped_raw()
        for entry in raw["mappings"]:
            entry.pop("reviewed_by")
        with self.assertRaisesRegex(ValueError, "requires reviewed_by and reviewed_at"):
            normalize_visit_detail_mapping_config(raw)

    def test_unpinning_the_version_re_blocks_the_shipped_shape(self) -> None:
        config = normalize_visit_detail_mapping_config(
            self.unsigned_copy(unpin_version=True)
        )
        for entry in config["mappings"]:
            entry["approval_status"] = "approved"
            entry["reviewed_by"] = "Egor Porotikov"
            entry["reviewed_at"] = "2026-12-21"
        with self.assertRaisesRegex(ValueError, "vocabulary_version_unverified"):
            resolve_approved_visit_detail_concepts(
                None, config=config, concept_lookup=self.lookup
            )

    def test_no_synthetic_reviewer_ever_reached_the_shipped_file(self) -> None:
        text = (
            Path(__file__).resolve().parents[1] / "mappings" / "visit_detail_mapping.json"
        ).read_text(encoding="utf-8")
        self.assertNotIn("SYNTHETIC", text)
        self.assertNotIn("synthetic-reviewer", text)
        self.assertEqual(text.count('"reviewed_by": "Egor Porotikov"'), 2)


if __name__ == "__main__":
    unittest.main()

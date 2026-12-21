"""Synthetic tests for centralized VISIT mapping and shadow comparison."""

from datetime import date
import sys
import unittest
from unittest.mock import patch

import pandas as pd
from sqlalchemy import Column, Date, Integer, MetaData, String, Table, create_engine

from copy import deepcopy
import json

from run_visit_occurrence_postgres_etl import (
    main,
    run_visit_occurrence_mapping_shadow,
)
from shared.visit_occurrence_mapping import (
    compare_visit_mapping_shadow,
    create_visit_catalog_resolver,
    describe_visit_adapter_blockers,
    load_visit_mapping_config,
    resolve_approved_visit_concept_rules,
    resolve_visit_mapping_mode,
    validate_visit_target_concepts,
)
from shared.vocabulary.models import Concept, MappingStatus
from shared.vocabulary.orbis_catalog import OrbisCatalogResolution
from synthetic_visit_rules import approved_visit_rules
from transform.visit_occurrence_transform import transform_visit_occurrence
from validation.visit_occurrence_validation import validate_visit_occurrence


SHIPPED_REVIEWER = "Egor Porotikov"
SHIPPED_REVIEW_DATE = "2026-12-21"


def _installed_concept(concept_id: int, name: str) -> dict:
    return {
        "concept_id": concept_id,
        "concept_name": name,
        "domain_id": "Visit",
        "vocabulary_id": "Visit",
        "standard_concept": "S",
        "invalid_reason": None,
        "valid_start_date": date(1970, 1, 1),
        "valid_end_date": date(2099, 12, 31),
    }


class VisitOccurrenceMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_visit_mapping_config()
        self.candidates = pd.DataFrame(
            {
                "visit_concept_id": [9202, 9201, 9201, pd.NA, pd.NA],
                "_status_ids": [(1,), (11,), (1, 11), (9,), ()],
            }
        )

    def test_config_records_confirmed_binding_and_signed_clinical_mappings(self) -> None:
        mappings = {
            (mapping["source_system"], mapping["source_code"]): mapping["target_concept_id"]
            for mapping in self.config["mappings"]
        }
        self.assertEqual(
            mappings,
            {
                ("ORBIS.fall_status.fallstatus", "1"): 9202,
                ("ORBIS.fall_status.fallstatus", "11"): 9201,
                ("ORBIS.visit_occurrence.visit_type_concept", "fall_status"): 32817,
            },
        )
        binding = self.config["catalog_binding"]
        self.assertEqual(self.config["source_field"], "ORBIS.fall_status.fallstatus")
        self.assertEqual(self.config["source_catalog_id"], 85656)
        self.assertEqual(binding["status"], "verified")
        self.assertEqual(binding["input_code_field"], "lid")
        self.assertEqual(binding["mapping_code_field"], "lid")
        self.assertIn("2026-12-18", binding["provenance"])
        self.assertTrue(
            all(mapping["approval_status"] == "approved" for mapping in self.config["mappings"])
        )
        self.assertEqual(
            {mapping["reviewed_by"] for mapping in self.config["mappings"]}, {SHIPPED_REVIEWER}
        )
        self.assertEqual(
            {mapping["reviewed_at"] for mapping in self.config["mappings"]}, {SHIPPED_REVIEW_DATE}
        )
        self.assertEqual(
            describe_visit_adapter_blockers(self.config),
            {"activatable": True, "blockers": []},
        )

    def test_binding_and_approval_provenance_stay_separate_claims(self) -> None:
        status_records = [
            mapping
            for mapping in self.config["mappings"]
            if mapping["source_system"] == self.config["source_field"]
        ]
        self.assertEqual(len(status_records), 2)
        for mapping in status_records:
            self.assertIn("approved by the reviewer on 2026-12-21", mapping["provenance"])
            self.assertIn(
                "recorded by the ETL implementation", mapping["provenance"]
            )
            self.assertIn("not a clinical approval", mapping["version_pinning_basis"])
            self.assertEqual(mapping["version_pinned_on"], SHIPPED_REVIEW_DATE)
        type_record = next(
            mapping
            for mapping in self.config["mappings"]
            if mapping["source_system"] != self.config["source_field"]
        )
        self.assertIn("generic provenance type", type_record["approved_limitation"])
        self.assertIn("Binding confirmation is separate from clinical approval",
                      self.config["catalog_binding"]["provenance"])

    def _install_target(self, engine, *, visit_version: str = "Visit 20211216") -> None:
        """Create the catalog view plus the installed target vocabulary the shipped pin expects."""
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
            Column("concept_code", String),
            Column("domain_id", String, nullable=False),
            Column("vocabulary_id", String, nullable=False),
            Column("standard_concept", String),
            Column("invalid_reason", String),
            Column("valid_start_date", Date),
            Column("valid_end_date", Date),
        )
        vocabulary = Table(
            "vocabulary",
            metadata,
            Column("vocabulary_id", String, primary_key=True),
            Column("vocabulary_name", String, nullable=False),
            Column("vocabulary_reference", String),
            Column("vocabulary_version", String),
        )
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(catalog.insert(), [
                {"catalogid": 85656, "dbuid": "856561", "lid": "1", "cc": None,
                 "shorttext": "amb", "longtext": "synthetic", "lang": "de"},
                {"catalogid": 85656, "dbuid": "8565611", "lid": "11", "cc": None,
                 "shorttext": "stat", "longtext": "synthetic", "lang": "de"},
            ])
            connection.execute(concept.insert(), [
                _installed_concept(9201, "Inpatient Visit"),
                _installed_concept(9202, "Outpatient Visit"),
            ])
            connection.execute(vocabulary.insert(), [
                {"vocabulary_id": "Visit", "vocabulary_name": "synthetic Visit",
                 "vocabulary_reference": None, "vocabulary_version": visit_version},
            ])

    def _shadow_summary(self, *, visit_version: str = "Visit 20211216") -> dict:
        engine = create_engine("sqlite:///:memory:")
        self._install_target(engine, visit_version=visit_version)
        try:
            resolver = create_visit_catalog_resolver(
                engine, config=self.config, source_schema="main", target_schema="main",
            )
            return compare_visit_mapping_shadow(self.candidates, resolver)
        finally:
            engine.dispose()

    def test_approved_mappings_resolve_against_the_pinned_installed_version(self) -> None:
        summary = self._shadow_summary()

        self.assertEqual(summary["records"], 5)
        self.assertEqual(summary["comparison_baseline"], "current_pipeline")
        self.assertEqual(summary["matching"], 3)
        self.assertEqual(summary["differing"], 0)
        self.assertEqual(summary["unresolved"], 2)
        self.assertEqual(summary["status_counts"]["mapped"], 3)
        self.assertEqual(summary["unresolved_reasons"]["unknown_status"], 1)
        self.assertEqual(summary["unresolved_reasons"]["missing_status"], 1)
        self.assertNotIn("local_mapping_pending_review", summary["unresolved_reasons"])

    def test_a_vocabulary_version_other_than_the_pin_stays_unresolved(self) -> None:
        summary = self._shadow_summary(visit_version="Visit 20200101")

        self.assertEqual(summary["matching"], 0)
        self.assertEqual(summary["status_counts"]["invalid"], 3)
        self.assertEqual(summary["unresolved_reasons"]["vocabulary_version_mismatch"], 3)

    def test_reviewed_precedence_becomes_the_comparison_reference(self) -> None:
        summary = compare_visit_mapping_shadow(
            self.candidates,
            _SyntheticResolver({
                "1": _resolution(MappingStatus.MAPPED, 9202),
                "11": _resolution(MappingStatus.MAPPED, 9201),
            }),
            reference_rules=approved_visit_rules(),
        )

        self.assertEqual(summary["comparison_baseline"], "approved_registry_rules")
        self.assertEqual(summary["matching"], 3)
        self.assertEqual(summary["differing"], 0)
        self.assertEqual(summary["unresolved"], 2)

    def test_reference_rules_never_write_into_the_candidates(self) -> None:
        before = self.candidates.to_dict(orient="records")
        compare_visit_mapping_shadow(
            self.candidates,
            _SyntheticResolver({
                "1": _resolution(MappingStatus.MAPPED, 9202),
                "11": _resolution(MappingStatus.MAPPED, 9202),
            }),
            reference_rules=approved_visit_rules(),
        )

        self.assertEqual(self.candidates.to_dict(orient="records"), before)

    def test_pending_binding_still_blocks_before_any_catalog_lookup(self) -> None:
        config = dict(self.config)
        config["catalog_binding"] = {
            "status": "pending",
            "input_code_field": None,
            "mapping_code_field": None,
            "provenance": None,
        }
        engine = create_engine("sqlite:///:memory:")
        try:
            resolver = create_visit_catalog_resolver(
                engine,
                config=config,
                source_schema="main",
                target_schema="main",
            )
            summary = compare_visit_mapping_shadow(self.candidates, resolver)
        finally:
            engine.dispose()

        self.assertEqual(summary["unresolved"], 5)
        self.assertEqual(summary["unresolved_reasons"]["catalog_field_binding_pending_review"], 3)
        self.assertEqual(summary["status_counts"]["pending_review"], 3)
        self.assertEqual(sum(summary["status_counts"].values()), 3)
        self.assertNotIn("local_mapping_pending_review", summary["unresolved_reasons"])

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


class VisitOccurrenceShadowRunnerTests(unittest.TestCase):
    def test_mapping_shadow_flag_is_rejected_with_execution(self) -> None:
        argv = [
            "run_visit_occurrence_postgres_etl.py",
            "--mapping-shadow",
            "--execute",
            "--authorize-single-visit-load",
            "--visit-id",
            "7",
            "--row-limit",
            "1",
        ]
        with patch.object(sys, "argv", argv):
            with self.assertRaises(SystemExit) as ctx:
                main()
        self.assertEqual(ctx.exception.code, 2)

    def test_mapping_shadow_flag_is_rejected_for_single_visit_path(self) -> None:
        argv = [
            "run_visit_occurrence_postgres_etl.py",
            "--mapping-shadow",
            "--visit-id",
            "7",
            "--row-limit",
            "1",
        ]
        with patch.object(sys, "argv", argv):
            with self.assertRaises(SystemExit) as ctx:
                main()
        self.assertEqual(ctx.exception.code, 2)

    def test_mapping_shadow_wrapper_reports_aggregates_without_applying(self) -> None:
        candidates = pd.DataFrame(
            {"visit_concept_id": [9202, pd.NA], "_status_ids": [(1,), (11,)]}
        )
        seen: dict[str, object] = {}

        def fake_extract(engine, **kwargs):
            seen["row_limit"] = kwargs["row_limit"]
            return pd.DataFrame({"fallid": [1, 2]}), pd.DataFrame({"fallstatusid": [1, 11]})

        def fake_transform(falls, fall_statuses):
            return candidates, pd.DataFrame()

        def fake_resolver(engine, *, config, **kwargs):
            seen["binding_status"] = config["catalog_binding"]["status"]
            return _SyntheticResolver(
                {
                    "1": _resolution(MappingStatus.MAPPED, 9202),
                    "11": _resolution(
                        MappingStatus.PENDING_REVIEW, issue="local_mapping_pending_review"
                    ),
                }
            )

        def fake_validate(config, lookup, **kwargs):
            return (
                {
                    "concept_id": 9201,
                    "status": "invalid_or_unverified",
                    "installed_vocabulary_version": "Visit 20211216",
                    "issues": ("vocabulary_version_mismatch",),
                },
            )

        with (
            patch(
                "run_visit_occurrence_postgres_etl.extract_visit_occurrence_postgres",
                fake_extract,
            ),
            patch(
                "run_visit_occurrence_postgres_etl.transform_visit_occurrence", fake_transform
            ),
            patch(
                "run_visit_occurrence_postgres_etl.create_visit_catalog_resolver", fake_resolver
            ),
            patch(
                "run_visit_occurrence_postgres_etl.validate_visit_target_concepts", fake_validate
            ),
        ):
            report = run_visit_occurrence_mapping_shadow(None, row_limit=5)

        self.assertEqual(seen["row_limit"], 5)
        self.assertEqual(seen["binding_status"], "verified")
        self.assertEqual(report["records"], 2)
        self.assertEqual(report["matching"], 1)
        self.assertEqual(report["differing"], 0)
        self.assertEqual(report["unresolved"], 1)
        self.assertEqual(report["status_counts"]["mapped"], 1)
        self.assertEqual(report["status_counts"]["pending_review"], 1)
        self.assertEqual(report["status_counts"]["unmapped"], 0)
        self.assertEqual(report["binding_status"], "verified")
        self.assertEqual(report["catalog_id"], 85656)
        self.assertEqual(report["mapping_approval_statuses"], {"approved": 3})
        self.assertEqual(report["comparison_baseline"], "current_pipeline")
        self.assertEqual(
            report["approval_adapter"], {"activatable": True, "blockers": []}
        )
        self.assertFalse(report["applied_to_transformation"])
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertEqual(report["target_concepts"][0]["concept_id"], 9201)
        self.assertEqual(
            report["target_concepts"][0]["installed_vocabulary_version"], "Visit 20211216"
        )


SYNTHETIC_VISIT_VERSION = "Synthetic Visit 1"
SYNTHETIC_TYPE_VERSION = "Synthetic Type Concept 1"


def _synthetic_visit_config(**breaks) -> dict:
    """A complete, approved VISIT_OCCURRENCE configuration carrying synthetic versions."""
    mappings = [
        {
            "source_system": "ORBIS.fall_status.fallstatus",
            "source_code": "11",
            "source_catalog_id": 85656,
            "target_concept_id": 9201,
            "approval_status": "approved",
            "reviewed_by": "synthetic-reviewer",
            "reviewed_at": "2026-12-21",
            "provenance": "synthetic-approval",
            "vocabulary_version": SYNTHETIC_VISIT_VERSION,
        },
        {
            "source_system": "ORBIS.fall_status.fallstatus",
            "source_code": "1",
            "source_catalog_id": 85656,
            "target_concept_id": 9202,
            "approval_status": "approved",
            "reviewed_by": "synthetic-reviewer",
            "reviewed_at": "2026-12-21",
            "provenance": "synthetic-approval",
            "vocabulary_version": SYNTHETIC_VISIT_VERSION,
        },
        {
            "source_system": "ORBIS.visit_occurrence.visit_type_concept",
            "source_code": "fall_status",
            "target_concept_id": 32817,
            "approval_status": "approved",
            "reviewed_by": "synthetic-reviewer",
            "reviewed_at": "2026-12-21",
            "provenance": "synthetic-approval",
            "vocabulary_version": SYNTHETIC_TYPE_VERSION,
        },
    ]
    precedence = breaks.get("precedence", ["11", "1"])
    return {
        "version": "synthetic",
        "source_field": "ORBIS.fall_status.fallstatus",
        "source_catalog_id": 85656,
        "language": "de",
        "catalog_binding": breaks.get("catalog_binding", {
            "status": "verified",
            "input_code_field": "lid",
            "mapping_code_field": "lid",
            "provenance": "synthetic",
        }),
        "target_concepts": [
            {"concept_id": 9201, "vocabulary_version": SYNTHETIC_VISIT_VERSION},
            {"concept_id": 9202, "vocabulary_version": SYNTHETIC_VISIT_VERSION},
            {"concept_id": 32817, "vocabulary_version": SYNTHETIC_TYPE_VERSION},
        ],
        "concept_roles": {
            "visit_concept_id": {
                "match": "approved_status_codes",
                "source_system": "ORBIS.fall_status.fallstatus",
                "required_domain": "Visit",
                "requires_standard": True,
                "precedence": precedence,
            },
            "visit_type_concept_id": {
                "match": "single_code",
                "source_system": "ORBIS.visit_occurrence.visit_type_concept",
                "source_code": "fall_status",
                "required_domain": "Type Concept",
                "requires_standard": True,
            },
        },
        "mappings": mappings,
    }


def _synthetic_lookup() -> _SyntheticLookup:
    return _SyntheticLookup(
        {
            9201: _concept(9201, "Inpatient Visit", "Synthetic Visit", "Visit"),
            9202: _concept(9202, "Outpatient Visit", "Synthetic Visit", "Visit"),
            32817: _concept(32817, "EHR", "Synthetic Type Concept", "Type Concept"),
        },
        {
            "Synthetic Visit": SYNTHETIC_VISIT_VERSION,
            "Synthetic Type Concept": SYNTHETIC_TYPE_VERSION,
        },
    )


class ApprovedVisitConceptRulesTests(unittest.TestCase):
    """The transformer gets concepts only from an approved, reviewed rules object."""

    def test_transformer_module_holds_no_concept_ids_of_its_own(self) -> None:
        import transform.visit_occurrence_transform as module

        for name in (
            "INPATIENT_VISIT_CONCEPT_ID",
            "OUTPATIENT_VISIT_CONCEPT_ID",
            "VISIT_TYPE_CONCEPT_ID",
            "INPATIENT_STATUS_ID",
            "OUTPATIENT_STATUS_ID",
        ):
            self.assertFalse(
                hasattr(module, name),
                f"{name} would be a hardcoded clinical mapping again",
            )

    def _frame(self):
        falls = pd.DataFrame(
            {
                "fallid": ["11", "1", "13", "14"],
                "persnr": ["501", "502", "503", "504"],
                "aufndat": ["01.03.2024 08:00:00"] * 4,
                "entldat": ["01.03.2024 09:00:00"] * 4,
                "falltyp": ["2"] * 4,
            }
        )
        statuses = pd.DataFrame(
            {
                "fallid": ["11", "1", "13", "14"],
                "fallstatusid": ["11", "1", "13", None],
            }
        )
        return falls, statuses

    def test_without_rules_nothing_is_classified(self) -> None:
        falls, statuses = self._frame()
        candidates, status_records = transform_visit_occurrence(falls, statuses)
        visits, report = validate_visit_occurrence(candidates, status_records)

        self.assertTrue(visits.empty)
        self.assertEqual(
            candidates["visit_concept_id"].isna().tolist(), [True, True, True, True]
        )
        self.assertEqual(
            candidates["visit_type_concept_id"].isna().tolist(), [True, True, True, True]
        )
        self.assertFalse(candidates["_concept_rules_applied"].any())
        self.assertEqual(
            report.loc[report["record_type"] == "fall", "record_status"].tolist(),
            ["pending_classification"] * 3 + ["pending_classification"],
        )
        self.assertIn(
            "concept_rules_missing",
            report.loc[report["record_type"] == "fall", "quality_issues"].iloc[0],
        )

    def test_approved_rules_reproduce_the_previous_hardcoded_assignment(self) -> None:
        falls, statuses = self._frame()
        rules = approved_visit_rules()
        candidates, status_records = transform_visit_occurrence(falls, statuses, rules=rules)
        visits, report = validate_visit_occurrence(candidates, status_records, rules=rules)

        self.assertEqual(candidates["visit_concept_id"].tolist()[:2], [9201, 9202])
        self.assertEqual(candidates["visit_concept_id"].isna().tolist()[2:], [True, True])
        self.assertEqual(candidates["visit_type_concept_id"].tolist(), [32817] * 4)
        self.assertTrue(candidates["_concept_rules_applied"].all())
        self.assertEqual(visits["visit_occurrence_id"].tolist(), [11, 1])
        self.assertEqual(
            report.loc[report["record_type"] == "fall", "record_status"].tolist(),
            ["included", "included", "pending_classification", "pending_classification"],
        )

    def test_reviewed_precedence_wins_over_a_later_approved_code(self) -> None:
        rules = approved_visit_rules()

        self.assertEqual(rules.classify([1, 11]), 9201)
        self.assertEqual(rules.classify([11, 1]), 9201)
        self.assertEqual(rules.classify([1]), 9202)
        self.assertIsNone(rules.classify([13]))
        self.assertIsNone(rules.classify([]))

    def test_unclassified_and_unknown_codes_never_receive_a_concept(self) -> None:
        unclassified = ["0", "9", "10", "12", "13", "20", "25", "99", "43897", "-1"]
        rules = approved_visit_rules()
        for code in unclassified:
            self.assertIsNone(rules.classify([int(code)]), f"lid {code} is not approved")

        fall_ids = [str(21 + offset) for offset in range(len(unclassified))] + ["88"]
        falls = pd.DataFrame(
            {
                "fallid": fall_ids,
                "persnr": [str(600 + offset) for offset in range(len(fall_ids))],
                "aufndat": ["01.03.2024 08:00:00"] * len(fall_ids),
                "entldat": ["01.03.2024 09:00:00"] * len(fall_ids),
                "falltyp": ["2"] * len(fall_ids),
            }
        )
        statuses = pd.DataFrame(
            {
                "fallid": fall_ids,
                "fallstatusid": unclassified + ["11"],
            }
        )

        candidates, status_records = transform_visit_occurrence(falls, statuses, rules=rules)
        visits, report = validate_visit_occurrence(candidates, status_records, rules=rules)

        self.assertEqual(candidates["visit_concept_id"].isna().tolist()[:-1], [True] * len(unclassified))
        self.assertEqual(candidates["visit_concept_id"].iloc[-1], 9201)
        self.assertEqual(visits["visit_occurrence_id"].tolist(), [88])
        fall_report = report.loc[report["record_type"] == "fall"]
        self.assertEqual(
            fall_report["record_status"].tolist(),
            ["pending_classification"] * len(unclassified) + ["included"],
        )
        for issue in fall_report["quality_issues"].iloc[: len(unclassified)]:
            self.assertIn("no approved inpatient or outpatient classification status", issue)
        self.assertNotIn("visit_concept_id", report.columns)
        self.assertNotIn("visit_type_concept_id", report.columns)
        self.assertEqual(
            sorted(set(visits["visit_concept_id"].dropna().astype(int))), [9201]
        )

    def test_rules_refuse_an_incomplete_or_unreviewed_shape(self) -> None:
        with self.assertRaisesRegex(ValueError, "at least one status code"):
            approved_visit_rules(visit_concept_by_status_code={})
        with self.assertRaisesRegex(ValueError, "cover exactly the approved status codes"):
            approved_visit_rules(classification_precedence=(11,))
        with self.assertRaisesRegex(ValueError, "must not repeat"):
            approved_visit_rules(classification_precedence=(11, 11, 1))
        with self.assertRaisesRegex(ValueError, "reviewer identity"):
            approved_visit_rules(approved_by="  ")
        with self.assertRaisesRegex(ValueError, "provenance"):
            approved_visit_rules(provenance=" ")
        with self.assertRaisesRegex(ValueError, "visit_type_concept_id"):
            approved_visit_rules(visit_type_concept_id=None)


class ShippedVisitOccurrenceApprovalTests(unittest.TestCase):
    """The shipped signature is what makes the VISIT_OCCURRENCE adapter usable."""

    def setUp(self) -> None:
        self.config = load_visit_mapping_config()

    def test_shipped_configuration_resolves_the_reviewed_concept_set(self) -> None:
        resolved = resolve_approved_visit_concept_rules(
            None,
            config=_synthetic_visit_config(),
            concept_lookup=_synthetic_lookup(),
        )

        self.assertEqual(
            dict(resolved.rules.visit_concept_by_status_code), {11: 9201, 1: 9202}
        )
        self.assertEqual(resolved.rules.visit_type_concept_id, 32817)
        self.assertEqual(resolved.rules.approved_by, "synthetic-reviewer")
        self.assertEqual(resolved.precedence, ("11", "1"))
        report = resolved.as_report()
        self.assertEqual(report["resolved_from"], "local_mapping_registry")
        self.assertTrue(report["applied_to_transformation"])
        self.assertFalse(report["approval_gate_bypassed"])
        self.assertNotIn("provenance", json.dumps(report).lower().split("approved_by")[-1])

    def test_shipped_adapter_is_activatable(self) -> None:
        self.assertEqual(
            describe_visit_adapter_blockers(self.config),
            {"activatable": True, "blockers": []},
        )

    def test_removing_the_signature_blocks_every_concept_role_again(self) -> None:
        config = deepcopy(self.config)
        for record in config["mappings"]:
            record["approval_status"] = "pending"
            record.pop("reviewed_by", None)
            record.pop("reviewed_at", None)

        blockers = describe_visit_adapter_blockers(config)["blockers"]

        self.assertIn("visit_concept_id[11]:mapping_not_approved", blockers)
        self.assertIn("visit_concept_id[1]:mapping_not_approved", blockers)
        self.assertIn("visit_type_concept_id:mapping_not_approved", blockers)
        with self.assertRaisesRegex(ValueError, "never auto-approved"):
            resolve_approved_visit_concept_rules(
                None, config=config, concept_lookup=_synthetic_lookup()
            )

    def test_an_approved_record_without_a_reviewer_is_rejected_by_the_registry(self) -> None:
        config = deepcopy(self.config)
        config["mappings"][0].pop("reviewed_by")

        with self.assertRaisesRegex(ValueError, "requires reviewed_by and reviewed_at"):
            describe_visit_adapter_blockers(config)

    def test_unpinning_a_version_re_blocks_the_shipped_shape(self) -> None:
        config = deepcopy(self.config)
        config["mappings"][0]["vocabulary_version"] = "UNVERIFIED"

        self.assertIn(
            "visit_concept_id[11]:vocabulary_version_unverified",
            describe_visit_adapter_blockers(config)["blockers"],
        )

    def test_an_unbound_status_code_and_an_unverified_binding_both_block(self) -> None:
        missing = deepcopy(self.config)
        missing["concept_roles"]["visit_concept_id"]["precedence"] = ["11", "1", "13"]
        self.assertIn(
            "visit_concept_id[13]:local_mapping_missing",
            describe_visit_adapter_blockers(missing)["blockers"],
        )

        unbound = deepcopy(self.config)
        unbound["catalog_binding"] = {
            "status": "pending",
            "input_code_field": None,
            "mapping_code_field": None,
            "provenance": None,
        }
        self.assertIn(
            "visit_concept_id:catalog_binding_not_verified",
            describe_visit_adapter_blockers(unbound)["blockers"],
        )

    def test_an_ambiguous_record_blocks_the_role_it_belongs_to(self) -> None:
        config = deepcopy(self.config)
        duplicate = dict(config["mappings"][0])
        duplicate["target_concept_id"] = 9202
        config["mappings"].append(duplicate)

        blockers = describe_visit_adapter_blockers(config)["blockers"]

        self.assertIn("visit_concept_id[11]:ambiguous_mapping", blockers)
        self.assertNotIn("visit_type_concept_id:local_mapping_ambiguous", blockers)

    def test_the_type_concept_may_not_reuse_the_status_source_system(self) -> None:
        config = deepcopy(self.config)
        config["concept_roles"]["visit_type_concept_id"]["source_system"] = config[
            "source_field"
        ]

        with self.assertRaisesRegex(ValueError, "not a clinical classification"):
            describe_visit_adapter_blockers(config)

    def test_installed_version_drift_refuses_the_pair(self) -> None:
        with self.assertRaisesRegex(ValueError, "installed vocabulary version does not match"):
            resolve_approved_visit_concept_rules(
                None,
                config=_synthetic_visit_config(),
                concept_lookup=_SyntheticLookup(
                    {
                        9201: _concept(9201, "Inpatient Visit", "Synthetic Visit", "Visit"),
                        9202: _concept(9202, "Outpatient Visit", "Synthetic Visit", "Visit"),
                        32817: _concept(32817, "EHR", "Synthetic Type Concept", "Type Concept"),
                    },
                    {
                        "Synthetic Visit": "Synthetic Visit 2",
                        "Synthetic Type Concept": SYNTHETIC_TYPE_VERSION,
                    },
                ),
            )


class VisitMappingModeResolutionTests(unittest.TestCase):
    def test_default_mode_applies_the_registry_and_shadow_does_not(self) -> None:
        self.assertEqual(resolve_visit_mapping_mode(None), "approved")
        self.assertEqual(resolve_visit_mapping_mode("SHADOW"), "shadow")
        with self.assertRaisesRegex(ValueError, "shadow or approved"):
            resolve_visit_mapping_mode("auto")


class OfflineApprovedMappingGateTests(unittest.TestCase):
    """The CSV path may skip vocabulary checks, but only when it says so explicitly."""

    def test_offline_resolution_requires_an_explicit_allow_flag(self) -> None:
        with self.assertRaisesRegex(ValueError, "concept lookup"):
            resolve_approved_visit_concept_rules(None)

    def test_offline_resolution_marks_the_vocabulary_unverified(self) -> None:
        resolved = resolve_approved_visit_concept_rules(
            None, allow_unverified_vocabulary=True
        )

        self.assertFalse(resolved.rules.vocabulary_verified)
        self.assertEqual(dict(resolved.rules.visit_concept_by_status_code), {11: 9201, 1: 9202})
        self.assertEqual(resolved.rules.approved_by, SHIPPED_REVIEWER)


if __name__ == "__main__":
    unittest.main()

"""Synthetic tests for the CONDITION_OCCURRENCE Phase 3 adapter, transformer and validator.

Everything here runs offline: hand-built frames, stub analyzers and stub concept lookups. No test
calls ``load_settings()``, no test touches ``dev_omop``, and the shipped
``mappings/condition_occurrence_mapping.json`` is never edited - approved behaviour is exercised
only through an injected synthetic configuration. The reviewer identities inside those synthetic
records are test data, not persons.
"""

from datetime import date
import json
from pathlib import Path
import tempfile
import types
import unittest

import pandas as pd

from extract.condition_occurrence_postgres_extract import (
    catalog_version_years_from_dictionary,
)
from reporting.condition_report import (
    format_condition_transformation_lines,
    summarize_condition_transformation,
)
from shared.condition_mapping_analysis import (
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_MAPPED_UNIQUE,
    CODE_STATE_TARGET_AMBIGUOUS,
    CODE_STATE_TARGET_WRONG_DOMAIN,
    ConditionCodeClassification,
)
from shared.condition_occurrence_mapping import (
    ApprovedConditionConcepts,
    COMPATIBILITY_CONFIRMED,
    COMPATIBILITY_PENDING,
    ConditionCodeResolver,
    condition_mapping_overview,
    load_condition_mapping_config,
    resolve_approved_condition_concepts,
)
from transform.condition_occurrence_transform import (
    CATALOG_DATE_STATE_BEYOND,
    CATALOG_DATE_STATE_NO_DATE,
    CATALOG_DATE_STATE_OK,
    CATALOG_DATE_STATE_PRECATALOG,
    CATALOG_DATE_STATE_UNKNOWN,
    MAIN_STATE_MULTIPLE,
    OMOP_CONDITION_OCCURRENCE_COLUMNS,
    RECORD_STATE_EXCLUDED,
    RECORD_STATE_PENDING_APPROVAL,
    START_STATE_OK_OPEN,
    START_STATE_REJECTED_WINDOW,
    ApprovedConditionRules,
    transform_condition_occurrence,
)
from validation.condition_occurrence_validation import (
    validate_condition_candidates,
    validate_condition_columns,
)


AS_OF = date(2026, 12, 22)
SHIPPED_MAPPING_PATH = Path("mappings", "condition_occurrence_mapping.json")

CODE_TABLE = {
    "A01.0": (CODE_STATE_MAPPED_UNIQUE, 2001),
    "E11": (CODE_STATE_MAPPED_UNIQUE, 2551),
    "X9": (CODE_STATE_TARGET_AMBIGUOUS, None),
    "K1": (CODE_STATE_TARGET_WRONG_DOMAIN, None),
    "Z99": (CODE_STATE_CODE_ABSENT, None),
    "E11*": (CODE_STATE_CODE_ABSENT, None),
}


class StubAnalyzer:
    """Mirrors the real analyzer: the vocabulary result is cached per code, versions restate it."""

    def __init__(self) -> None:
        self.calls = 0
        self._by_code: dict[str, ConditionCodeClassification] = {}

    def classify(self, diagnosis_code: str, catalog_version_id):
        code = str(diagnosis_code)
        entry = self._by_code.get(code)
        if entry is None:
            self.calls += 1
            state, target = CODE_TABLE.get(code, (CODE_STATE_CODE_ABSENT, None))
            entry = ConditionCodeClassification(
                diagnosis_code=code,
                catalog_version_id=None,
                state=state,
                target_concept_id=target,
                target_concept_count=1 if state == CODE_STATE_MAPPED_UNIQUE else (2 if state == CODE_STATE_TARGET_AMBIGUOUS else 0),
            )
            self._by_code[code] = entry
        return ConditionCodeClassification(
            diagnosis_code=code,
            catalog_version_id=None if catalog_version_id is None else int(catalog_version_id),
            state=entry.state,
            target_concept_id=entry.target_concept_id,
            target_concept_count=entry.target_concept_count,
        )


def make_resolver(*, confirmed=(43,)) -> ConditionCodeResolver:
    return ConditionCodeResolver(StubAnalyzer(), confirmed_catalog_version_ids=set(confirmed))


def type_concept_stub(version: str | None = None):
    concept = types.SimpleNamespace(
        concept_id=32020,
        domain_id="Type Concept",
        vocabulary_id="Condition Type",
        concept_class_id="Condition Type",
        standard_concept=None,
        invalid_reason=None,
        valid_start_date=date(1970, 1, 1),
        valid_end_date=date(2099, 12, 31),
    )
    return types.SimpleNamespace(
        lookup_by_id=lambda concept_id: concept if concept_id == 32020 else None,
        repository=types.SimpleNamespace(get_vocabulary_version=lambda vocabulary_id: version),
    )


def condition_lookup_stub():
    standard = types.SimpleNamespace(
        domain_id="Condition", invalid_reason=None, standard_concept="S"
    )
    return types.SimpleNamespace(lookup_by_id=lambda concept_id: standard)


def approved_config_payload(
    *, target_id: int = 32020, pin: str | None = None, confirmed_ids=(43,)
):
    config = json.loads(SHIPPED_MAPPING_PATH.read_text(encoding="utf-8"))
    config["approval"].update(
        {"status": "approved", "signed_by": "synthetic-reviewer", "signed_at": "2026-12-22"}
    )
    config["terminology_activatable"] = True
    for entry in config["proposed_rules"]:
        entry["approval_status"] = "approved"
    config["version_compatibility"]["confirmed_catalog_version_ids"] = list(confirmed_ids)
    config["version_compatibility"]["pending_catalog_version_ids"] = []
    record = config["mappings"][0]
    record["target_concept_id"] = target_id
    record["vocabulary_version"] = pin or record["vocabulary_version"]
    record["approval_status"] = "approved"
    record["reviewed_by"] = "synthetic-reviewer"
    record["reviewed_at"] = "2026-12-22T12:00:00+00:00"
    return config


def load_synthetic_approved_config(**kwargs):
    payload = approved_config_payload(**kwargs)
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary, "condition_occurrence_mapping.json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        return load_condition_mapping_config(path)


def synthetic_concepts() -> ApprovedConditionConcepts:
    return ApprovedConditionConcepts(
        condition_type_concept_id=32020,
        approved_by="synthetic-reviewer",
        approved_at="2026-12-22",
        provenance="synthetic test decision, no clinical meaning",
        vocabulary_pin="Condition Type unversioned (measured 2026-12-22)",
    )


def frames(*, rows=None):
    rows = rows or [
        {
            "classification_key": 101,
            "diagnosis_key": 1,
            "case_id": 7001,
            "code": "A01.0",
            "version": 43,
            "cancellation": None,
            "feststdatum": "2024-05-10",
            "hauptneben": "H",
            "person": "000123",
            "person_in_target": True,
            "visit_in_target": True,
            "start": "2024-05-01",
            "end": "2024-05-20",
        }
    ]
    diagnoses = pd.DataFrame(
        [
            {
                "diagnosis_key": row["diagnosis_key"],
                "case_id": row["case_id"],
                "diagnosis_master_id": row["diagnosis_key"] * 10,
                "diagnosis_code": row["code"],
                "catalog_version_id": row["version"],
            }
            for row in rows
        ]
    )
    classifications = pd.DataFrame(
        [
            {
                "classification_key": row["classification_key"],
                "diagnosis_key": row["diagnosis_key"],
                "diagnosis_kind_id": 1,
                "main_or_secondary": row["hauptneben"],
                "determined_at": row["feststdatum"],
                "cancellation_type_id": row["cancellation"],
            }
            for row in rows
        ]
    )
    cases = pd.DataFrame(
        [
            {
                "case_id": row["case_id"],
                "person_source_id": row["person"],
                "person_in_target": row["person_in_target"],
                "visit_in_target": row["visit_in_target"],
            }
            for row in rows
        ]
    ).drop_duplicates("case_id")
    windows = pd.DataFrame(
        [
            {
                "case_id": row["case_id"],
                "case_start_at": row["start"],
                "case_end_at": row["end"],
            }
            for row in rows
        ]
    ).drop_duplicates("case_id")
    return diagnoses, classifications, cases, windows


def make_row(**overrides):
    base = {
        "classification_key": 101,
        "diagnosis_key": 1,
        "case_id": 7001,
        "code": "A01.0",
        "version": 43,
        "cancellation": None,
        "feststdatum": "2024-05-10",
        "hauptneben": "H",
        "person": "000123",
        "person_in_target": True,
        "visit_in_target": True,
        "start": "2024-05-01",
        "end": "2024-05-20",
    }
    base.update(overrides)
    return base


class ConditionMappingConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_condition_mapping_config()

    def test_shipped_gate_is_open_after_the_signed_confirmation(self) -> None:
        overview = condition_mapping_overview(self.config)
        self.assertEqual(overview["approval_status"], "approved")
        self.assertTrue(overview["adapter"]["activatable"], overview["adapter"]["blockers"])
        self.assertEqual(overview["version_compatibility"]["confirmed"], 22)
        gate = overview["version_compatibility"]["title_gate"]
        self.assertEqual(gate["mode"], "unchanged_vs_reference_catalog")
        self.assertTrue(gate["mandatory"])
        self.assertEqual(gate["reference_catalog_version_id"], 43)
        self.assertEqual(
            gate["bound_historical_versions"],
            [21, 22, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42],
        )
        concepts = resolve_approved_condition_concepts(
            None, config=self.config, concept_lookup=type_concept_stub()
        )
        self.assertEqual(concepts.condition_type_concept_id, 32020)
        self.assertEqual(concepts.approved_by, "Egor Porotikov")
        self.assertEqual(concepts.approved_at, "2026-12-22")

    def test_shipped_rules_bind_the_title_gate_to_the_signed_stage_a_and_b_versions(self) -> None:
        concepts = resolve_approved_condition_concepts(
            None, config=self.config, concept_lookup=type_concept_stub()
        )
        rules = ApprovedConditionRules.from_config(self.config, concepts)
        self.assertTrue(rules.title_gate_enabled)
        self.assertEqual(rules.title_gate_reference_id, 43)
        self.assertEqual(
            sorted(rules.title_gate_bound_versions),
            [21, 22, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42],
        )
        self.assertTrue(rules.title_gate_binds(21))
        self.assertTrue(rules.title_gate_binds(30))
        self.assertTrue(rules.title_gate_binds(31))
        self.assertTrue(rules.title_gate_binds(42))
        self.assertFalse(rules.title_gate_binds(43))
        self.assertFalse(rules.title_gate_binds(23))
        self.assertFalse(rules.title_gate_binds(20))
        self.assertFalse(rules.title_gate_binds(None))

    def test_historical_versions_without_the_gate_are_invalid(self) -> None:
        payload = approved_config_payload()
        payload["version_compatibility"]["confirmed_catalog_version_ids"] = [40, 43]
        payload["version_compatibility"].pop("title_gate")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary, "condition_occurrence_mapping.json")
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError) as raised:
                load_condition_mapping_config(path)
        self.assertIn("title_gate_required_for_confirmed_versions", str(raised.exception))

    def test_optional_or_unbound_gate_is_refused_at_load(self) -> None:
        for mutate in ("optional", "wrong_reference"):
            payload = approved_config_payload()
            gate = payload["version_compatibility"]["title_gate"]
            if mutate == "optional":
                gate["mandatory"] = False
            else:
                gate["reference_catalog_version_id"] = 99
            with self.subTest(mutate=mutate):
                with tempfile.TemporaryDirectory() as temporary:
                    path = Path(temporary, "condition_occurrence_mapping.json")
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaises(ValueError) as raised:
                        load_condition_mapping_config(path)
                self.assertIn("title_gate", str(raised.exception))

    def test_rules_raise_when_a_bypassed_config_confirms_history_without_gate(self) -> None:
        concepts = resolve_approved_condition_concepts(
            None, config=self.config, concept_lookup=type_concept_stub()
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary, "condition_occurrence_mapping.json")
            path.write_text(
                json.dumps(approved_config_payload(confirmed_ids=(40, 43))), encoding="utf-8"
            )
            loaded = load_condition_mapping_config(path)
        loaded["version_compatibility"].pop("title_gate")
        with self.assertRaises(ValueError) as raised:
            ApprovedConditionRules.from_config(loaded, concepts)
        self.assertIn("title gate", str(raised.exception))

    def test_pending_config_closes_the_gate_again(self) -> None:
        payload = approved_config_payload()
        payload["approval"]["status"] = "pending"
        payload["approval"]["signed_by"] = None
        payload["approval"]["signed_at"] = None
        payload["terminology_activatable"] = False
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary, "condition_occurrence_mapping.json")
            path.write_text(json.dumps(payload), encoding="utf-8")
            config = load_condition_mapping_config(path)
        with self.assertRaises(ValueError) as raised:
            resolve_approved_condition_concepts(None, config=config, concept_lookup=type_concept_stub())
        self.assertIn("cd_decisions_pending", str(raised.exception))

    def test_confirmed_catalog_version_gates_the_versions_blocker(self) -> None:
        payload = approved_config_payload()
        payload["version_compatibility"]["confirmed_catalog_version_ids"] = []
        payload["version_compatibility"]["pending_catalog_version_ids"] = [20, 43]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary, "condition_occurrence_mapping.json")
            path.write_text(json.dumps(payload), encoding="utf-8")
            config = load_condition_mapping_config(path)
        blockers = condition_mapping_overview(config)["adapter"]["blockers"]
        self.assertIn("version_compatibility:no_catalog_version_confirmed(pending=2)", blockers)

    def test_dagger_activation_stays_off_alone(self) -> None:
        concepts = resolve_approved_condition_concepts(
            None, config=self.config, concept_lookup=type_concept_stub()
        )
        rules = ApprovedConditionRules.from_config(self.config, concepts)
        self.assertFalse(rules.dagger_rule_approved)
        enabled = dict(self.config)
        enabled["dagger_strip_activation"] = {"status": "enabled"}
        self.assertTrue(ApprovedConditionRules.from_config(enabled, concepts).dagger_rule_approved)

    def test_approved_status_without_signature_is_refused_at_load(self) -> None:
        payload = approved_config_payload()
        payload["approval"]["signed_by"] = None
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary, "condition_occurrence_mapping.json")
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError) as raised:
                load_condition_mapping_config(path)
        self.assertIn("signed_by", str(raised.exception))

    def test_incomplete_rule_set_is_refused(self) -> None:
        payload = approved_config_payload()
        payload["proposed_rules"] = payload["proposed_rules"][:11]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary, "condition_occurrence_mapping.json")
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_condition_mapping_config(path)


class ApprovedConditionGateTests(unittest.TestCase):
    def test_synthetic_approved_config_yields_the_reviewed_concept(self) -> None:
        config = load_synthetic_approved_config()
        self.assertTrue(condition_mapping_overview(config)["adapter"]["activatable"])
        concepts = resolve_approved_condition_concepts(
            None, config=config, concept_lookup=type_concept_stub()
        )
        self.assertEqual(concepts.condition_type_concept_id, 32020)
        self.assertEqual(concepts.approved_at, "2026-12-22")

    def test_vocabulary_pin_drift_breaks_the_gate(self) -> None:
        config = load_synthetic_approved_config(
            pin="Condition Type 20260101 (claimed)"
        )
        with self.assertRaises(ValueError) as raised:
            resolve_approved_condition_concepts(
                None, config=config, concept_lookup=type_concept_stub()
            )
        self.assertIn("version", str(raised.exception))

    def test_visit_type_concept_32817_is_refused(self) -> None:
        config = load_synthetic_approved_config(target_id=32817)
        with self.assertRaises(ValueError) as raised:
            resolve_approved_condition_concepts(
                None, config=config, concept_lookup=type_concept_stub()
            )
        self.assertIn("forbidden_visit_type_concept", str(raised.exception))
        with self.assertRaises(ValueError):
            ApprovedConditionConcepts(
                condition_type_concept_id=32817,
                approved_by="synthetic-reviewer",
                approved_at="2026-12-22",
                provenance="synthetic",
                vocabulary_pin="x",
            )

    def test_invalid_installed_concept_state_breaks_the_gate(self) -> None:
        config = load_synthetic_approved_config()
        broken = type_concept_stub()
        original = broken.lookup_by_id(32020)
        fields = dict(vars(original))
        fields["invalid_reason"] = "D"
        broken_concept = types.SimpleNamespace(**fields)
        broken.lookup_by_id = lambda concept_id: broken_concept if concept_id == 32020 else None
        with self.assertRaises(ValueError):
            resolve_approved_condition_concepts(
                None, config=config, concept_lookup=broken
            )


class ResolverTests(unittest.TestCase):
    def test_unconfirmed_version_never_assigns_a_concept(self) -> None:
        resolver = make_resolver(confirmed=())
        resolution = resolver.resolve("A01.0", 43)
        self.assertEqual(resolution.compatibility, COMPATIBILITY_PENDING)
        self.assertFalse(resolution.assigns_concept)
        self.assertEqual(resolution.concept_state, "no_matching_concept_pending_review")
        self.assertEqual(resolution.target_concept_id, 0)

    def test_confirmed_version_assigns_unique_target(self) -> None:
        resolver = make_resolver()
        resolution = resolver.resolve("A01.0", 43)
        self.assertEqual(resolution.compatibility, COMPATIBILITY_CONFIRMED)
        self.assertEqual(resolution.target_concept_id, 2001)

    def test_pair_cache_and_per_code_reuse_across_versions(self) -> None:
        resolver = make_resolver()
        resolver.resolve("A01.0", 43)
        resolver.resolve("A01.0", 43)
        self.assertEqual(resolver.cache_hits, 1)
        resolver.resolve("A01.0", 25)
        self.assertEqual(resolver.analyzer.calls, 1)

    def test_dagger_rule_is_off_by_default(self) -> None:
        resolver = make_resolver()
        resolution = resolver.resolve_with_dagger_strip("E11*", 43)
        self.assertEqual(resolution.classification.state, CODE_STATE_CODE_ABSENT)
        self.assertFalse(resolution.dagger_stripped)
        enabled = resolver.resolve_with_dagger_strip("E11*", 43, enabled=True)
        self.assertTrue(enabled.dagger_stripped)
        self.assertEqual(enabled.target_concept_id, 2551)


class GateClosedTransformerTests(unittest.TestCase):
    def test_gate_closed_frame_applies_no_concept(self) -> None:
        diagnoses, classifications, cases, windows = frames()
        candidates = transform_condition_occurrence(
            classifications, diagnoses, cases, windows, make_resolver(), as_of=AS_OF
        )
        self.assertEqual(len(candidates), 1)
        row = candidates.iloc[0]
        self.assertIsNone(row["condition_concept_id"])
        self.assertIsNone(row["condition_type_concept_id"])
        self.assertEqual(row["_record_state"], RECORD_STATE_PENDING_APPROVAL)
        outcome = validate_condition_candidates(candidates)
        self.assertEqual(len(outcome.load_ready), 0)
        self.assertEqual(len(outcome.pending), 1)
        self.assertEqual(outcome.summary()["concepts_written"], 0)

    def test_structural_pass_without_resolver(self) -> None:
        diagnoses, classifications, cases, windows = frames()
        candidates = transform_condition_occurrence(
            classifications, diagnoses, cases, windows, None, as_of=AS_OF
        )
        self.assertEqual(candidates.iloc[0]["_code_state"], "not_resolved_structural_pass")


class OpenGateTransformerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = ApprovedConditionRules(
            concepts=synthetic_concepts(),
            source_value_format="{diagnosis_code} [{catalog_version_id}]",
        )

    def _transform(self, rows, *, rules=None, confirmed=(43,)):
        diagnoses, classifications, cases, windows = frames(rows=rows)
        return transform_condition_occurrence(
            classifications,
            diagnoses,
            cases,
            windows,
            make_resolver(confirmed=confirmed),
            rules=self.rules if rules is None else rules,
            as_of=AS_OF,
        )

    def test_full_load_ready_path(self) -> None:
        candidates = self._transform([make_row()])
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 2001)
        self.assertEqual(row["condition_type_concept_id"], 32020)
        self.assertEqual(row["condition_source_value"], "A01.0 [43]")
        self.assertEqual(row["person_id"], 123)
        self.assertEqual(row["visit_occurrence_id"], 7001)
        outcome = validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )
        self.assertEqual(len(outcome.load_ready), 1, outcome.summary())

    def test_cancelled_row_excluded_cd_d1(self) -> None:
        candidates = self._transform([make_row(cancellation=3)])
        self.assertEqual(candidates.iloc[0]["_record_state"], RECORD_STATE_EXCLUDED)
        outcome = validate_condition_candidates(
            candidates, approved_concepts=synthetic_concepts()
        )
        self.assertEqual(len(outcome.excluded), 1)

    def test_date_outside_case_window_dropped_cd_d3(self) -> None:
        candidates = self._transform([make_row(feststdatum="2024-07-01")])
        self.assertIsNone(candidates.iloc[0]["condition_start_date"])
        self.assertEqual(
            candidates.iloc[0]["_start_state"], START_STATE_REJECTED_WINDOW
        )
        outcome = validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )
        self.assertEqual(len(outcome.excluded), 1)
        self.assertIn("cd_d3", outcome.excluded.iloc[0]["_dq_reason"])

    def test_open_case_uses_lower_bound_only(self) -> None:
        candidates = self._transform([make_row(end=None, feststdatum="2024-05-10")])
        self.assertEqual(
            candidates.iloc[0]["_start_state"], START_STATE_OK_OPEN
        )
        self.assertIsNotNone(candidates.iloc[0]["condition_start_date"])

    def test_ambiguous_target_gets_concept_zero_pending_cd_d5(self) -> None:
        candidates = self._transform([make_row(code="X9")])
        self.assertEqual(candidates.iloc[0]["condition_concept_id"], 0)
        outcome = validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )
        self.assertEqual(len(outcome.pending), 1)
        self.assertIn("cd_d5", outcome.pending.iloc[0]["_dq_reason"])

    def test_wrong_domain_excluded_cd_d4(self) -> None:
        candidates = self._transform([make_row(code="K1")])
        self.assertEqual(candidates.iloc[0]["_record_state"], RECORD_STATE_EXCLUDED)

    def test_unconfirmed_version_keeps_concept_zero_cd_d6(self) -> None:
        candidates = self._transform([make_row()], confirmed=())
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 0)
        self.assertEqual(row["_code_state"], CODE_STATE_MAPPED_UNIQUE)

    def test_multiple_main_rows_annotated_not_ranked_cd_d2(self) -> None:
        rows = [
            make_row(classification_key=101, diagnosis_key=1, code="A01.0"),
            make_row(classification_key=102, diagnosis_key=2, code="E11"),
        ]
        candidates = self._transform(rows)
        self.assertEqual(len(candidates), 2)
        for state in candidates["_main_state"]:
            self.assertEqual(state, MAIN_STATE_MULTIPLE)

    def test_duplicate_identifier_rejected_cd_d10(self) -> None:
        rows = [
            make_row(classification_key=101, diagnosis_key=1),
            make_row(classification_key=101, diagnosis_key=2, code="E11"),
        ]
        candidates = self._transform(rows)
        outcome = validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )
        self.assertEqual(len(outcome.rejected), 2)
        self.assertIn("cd_d10", outcome.rejected.iloc[0]["_dq_reason"])

    def test_missing_parent_visit_stays_pending_cd_d8(self) -> None:
        candidates = self._transform([make_row(visit_in_target=False)])
        outcome = validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )
        self.assertEqual(len(outcome.pending), 1)
        self.assertIn("cd_d8", outcome.pending.iloc[0]["_dq_reason"])
        self.assertIsNone(candidates.iloc[0]["visit_occurrence_id"])

    def test_status_concept_must_stay_null_cd_d7(self) -> None:
        candidates = self._transform([make_row()])
        tampered = candidates.copy()
        tampered.loc[0, "condition_status_concept_id"] = 4018296
        outcome = validate_condition_candidates(
            tampered,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )
        self.assertEqual(len(outcome.rejected), 1)
        self.assertIn("cd_d7", outcome.rejected.iloc[0]["_dq_reason"])

    def test_person_missing_in_target_stays_pending(self) -> None:
        candidates = self._transform([make_row(person_in_target=False)])
        outcome = validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )
        self.assertEqual(len(outcome.pending), 1)


class TitleGateTransformerTests(unittest.TestCase):
    """Stage A title gate (dossier section 10.1): unchanged titles only, everything else held."""

    def setUp(self) -> None:
        self.rules = ApprovedConditionRules(
            concepts=synthetic_concepts(),
            source_value_format="{diagnosis_code} [{catalog_version_id}]",
            title_gate_reference_id=43,
            title_gate_bound_versions=frozenset({39, 40, 41, 42}),
        )

    def _transform(self, rows, *, title_states, confirmed=(40, 43)):
        diagnoses, classifications, cases, windows = frames(rows=rows)
        return transform_condition_occurrence(
            classifications,
            diagnoses,
            cases,
            windows,
            make_resolver(confirmed=confirmed),
            rules=self.rules,
            title_states=title_states,
            as_of=AS_OF,
        )

    def _validate(self, candidates):
        return validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )

    def test_confirmed_historical_version_with_unchanged_title_is_applied(self) -> None:
        candidates = self._transform(
            [make_row(version=40)], title_states={("A01.0", 40): "unchanged"}
        )
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 2001)
        self.assertEqual(row["_title_gate_state"], "unchanged")
        self.assertEqual(row["_concept_state"], "unique_standard_condition_target_applied")
        self.assertEqual(len(self._validate(candidates).load_ready), 1)

    def test_changed_title_is_held_with_its_own_pending_reason(self) -> None:
        candidates = self._transform(
            [make_row(version=40)], title_states={("A01.0", 40): "changed"}
        )
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 0)
        self.assertEqual(row["_concept_state"], "held_by_title_gate_cd_d6a")
        outcome = self._validate(candidates)
        self.assertEqual(len(outcome.load_ready), 0)
        self.assertEqual(len(outcome.pending), 1)
        self.assertEqual(
            outcome.pending.iloc[0]["_dq_reason"], "code_changed_or_removed_vs_reference_cd_d6a"
        )

    def test_removed_code_is_held(self) -> None:
        candidates = self._transform(
            [make_row(version=40)], title_states={("A01.0", 40): "removed"}
        )
        self.assertEqual(candidates.iloc[0]["_title_gate_state"], "removed")
        self.assertEqual(candidates.iloc[0]["condition_concept_id"], 0)

    def test_unmeasured_pair_fails_closed(self) -> None:
        candidates = self._transform([make_row(version=40)], title_states={})
        self.assertEqual(candidates.iloc[0]["_title_gate_state"], "unknown")
        self.assertEqual(candidates.iloc[0]["condition_concept_id"], 0)

    def test_reference_version_is_never_gated(self) -> None:
        candidates = self._transform([make_row()], title_states={})
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 2001)
        self.assertIsNone(row["_title_gate_state"])

    def test_unconfirmed_version_stays_on_the_cd_d6_path_not_the_gate(self) -> None:
        candidates = self._transform([make_row(version=25)], title_states={})
        outcome = self._validate(candidates)
        self.assertEqual(len(outcome.pending), 1)
        self.assertIn("cd_d5", outcome.pending.iloc[0]["_dq_reason"])

    def test_ambiguous_historical_code_stays_on_the_cd_d5_path(self) -> None:
        candidates = self._transform(
            [make_row(version=40, code="X9")], title_states={("X9", 40): "unchanged"}
        )
        self.assertEqual(candidates.iloc[0]["condition_concept_id"], 0)
        outcome = self._validate(candidates)
        self.assertIn("cd_d5", outcome.pending.iloc[0]["_dq_reason"])


class CatalogDateGuardTests(unittest.TestCase):
    """Diagnosis-date plausibility guard: diagtypid stays authoritative, the date only watches."""

    def setUp(self) -> None:
        self.rules = ApprovedConditionRules(
            concepts=synthetic_concepts(),
            source_value_format="{diagnosis_code} [{catalog_version_id}]",
        )

    def _transform(self, rows, *, catalog_years, confirmed=(43,)):
        diagnoses, classifications, cases, windows = frames(rows=rows)
        return transform_condition_occurrence(
            classifications,
            diagnoses,
            cases,
            windows,
            make_resolver(confirmed=confirmed),
            rules=self.rules,
            catalog_years=catalog_years,
            as_of=AS_OF,
        )

    def _validate(self, candidates):
        return validate_condition_candidates(
            candidates,
            approved_concepts=synthetic_concepts(),
            concept_lookup=condition_lookup_stub(),
        )

    def test_catalog_year_dictionary_parsing(self) -> None:
        dictionary = pd.DataFrame(
            [
                {"catalog_version_id": 43, "catalog_name": "ICD-10-GM Version 2026 (BfArM)", "catalog_year_code": "2026"},
                {"catalog_version_id": 21, "catalog_name": "ICD 10 Version 2004", "catalog_year_code": None},
                {"catalog_version_id": 2, "catalog_name": "ICD9 Vers. 6.0", "catalog_year_code": None},
            ]
        )
        self.assertEqual(catalog_version_years_from_dictionary(dictionary), {43: 2026, 21: 2004})

    def test_horizon_states(self) -> None:
        cases = (
            ({"43": 2022}, CATALOG_DATE_STATE_OK),
            ({"43": 2021}, CATALOG_DATE_STATE_OK),
            ({"43": 2020}, CATALOG_DATE_STATE_BEYOND),
            ({"43": 2025}, CATALOG_DATE_STATE_PRECATALOG),
        )
        for years, expected in cases:
            candidates = self._transform([make_row()], catalog_years={int(k): v for k, v in years.items()})
            self.assertEqual(candidates.iloc[0]["_catalog_date_state"], expected, years)

    def test_unknown_and_missing_states(self) -> None:
        candidates = self._transform([make_row()], catalog_years={})
        self.assertEqual(candidates.iloc[0]["_catalog_date_state"], CATALOG_DATE_STATE_UNKNOWN)
        candidates = self._transform([make_row()], catalog_years={40: 2023})
        self.assertEqual(candidates.iloc[0]["_catalog_date_state"], CATALOG_DATE_STATE_UNKNOWN)
        candidates = self._transform(
            [make_row(feststdatum=None, end="2024-05-20")], catalog_years={43: 2022}
        )
        self.assertEqual(candidates.iloc[0]["_catalog_date_state"], CATALOG_DATE_STATE_NO_DATE)

    def test_guard_never_rewrites_the_applied_concept_or_version(self) -> None:
        candidates = self._transform([make_row()], catalog_years={43: 2025})
        row = candidates.iloc[0]
        self.assertEqual(row["condition_concept_id"], 2001)
        self.assertEqual(row["_catalog_version_id"], 43)
        self.assertEqual(row["_concept_state"], "unique_standard_condition_target_applied")
        self.assertEqual(row["_catalog_date_state"], CATALOG_DATE_STATE_PRECATALOG)

    def test_implausible_date_stops_load_ready_with_its_own_reason(self) -> None:
        outcome = self._validate(self._transform([make_row()], catalog_years={43: 2025}))
        self.assertEqual(len(outcome.load_ready), 0)
        self.assertEqual(len(outcome.pending), 1)
        self.assertEqual(
            outcome.pending.iloc[0]["_dq_reason"],
            "diagnosed_date_outside_catalog_horizon_plausibility_guard",
        )

    def test_guard_inactive_without_catalog_dictionary_keeps_load_ready(self) -> None:
        outcome = self._validate(self._transform([make_row()], catalog_years={}))
        self.assertEqual(len(outcome.load_ready), 1, outcome.summary())

    def test_ok_horizon_keeps_load_ready(self) -> None:
        outcome = self._validate(self._transform([make_row()], catalog_years={43: 2022}))
        self.assertEqual(len(outcome.load_ready), 1, outcome.summary())


class ContractAndReportingTests(unittest.TestCase):
    def test_contract_matches_measured_installed_shape(self) -> None:
        self.assertEqual(len(OMOP_CONDITION_OCCURRENCE_COLUMNS), 16)
        self.assertIn("condition_status_source_value", OMOP_CONDITION_OCCURRENCE_COLUMNS)
        self.assertNotIn("stop_code", OMOP_CONDITION_OCCURRENCE_COLUMNS)
        self.assertNotIn("verified_status", OMOP_CONDITION_OCCURRENCE_COLUMNS)

    def test_validate_columns_reports_missing_contract_columns(self) -> None:
        missing = validate_condition_columns(pd.DataFrame({"person_id": [1]}))
        self.assertIn("condition_occurrence_id", missing)

    def test_reporting_stays_aggregate_only(self) -> None:
        diagnoses, classifications, cases, windows = frames()
        candidates = transform_condition_occurrence(
            classifications, diagnoses, cases, windows, make_resolver(), as_of=AS_OF
        )
        report = summarize_condition_transformation(candidates)
        lines = format_condition_transformation_lines(report)
        text = "\n".join(lines)
        self.assertIn("auto selection performed: false", text)
        self.assertNotIn("A01.0", text)
        self.assertNotIn("7001", text)


if __name__ == "__main__":
    unittest.main()

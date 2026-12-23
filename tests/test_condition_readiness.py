"""Synthetic tests for the CONDITION_OCCURRENCE readiness analysis.

These tests run offline against in-memory SQLite and hand-built frames. They never call
``load_settings()``, never touch ``dev_omop``, and assert the discipline of Phase 2: an ambiguous
standard target is reported, never selected, and the approval gate never reports itself activatable.
"""

import json
from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest

import pandas as pd
from sqlalchemy import insert

from reporting.condition_report import (
    DATE_CLASS_AFTER_AS_OF,
    DATE_CLASS_BEYOND_HORIZON,
    DATE_CLASS_IMPLAUSIBLE_LOW,
    DATE_CLASS_MISSING,
    DATE_CLASS_PLAUSIBLE,
    DATE_CLASS_UNPARSEABLE,
    analyse_condition_readiness,
    classify_determined_date,
    empty_case_frame,
    empty_classification_frame,
    empty_diagnosis_frame,
    validate_frame_columns,
    DIAGNOSIS_FRAME_COLUMNS,
)
from run_condition_occurrence_readiness import run_condition_occurrence_readiness, write_report_file
from shared.condition_mapping_analysis import (
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_MAPPED_UNIQUE,
    CODE_STATE_MAPS_TO_MISSING,
    CODE_STATE_SOURCE_INVALID,
    CODE_STATE_TARGET_AMBIGUOUS,
    CODE_STATE_TARGET_WRONG_DOMAIN,
    CODE_STATES,
    CONDITION_MAPPING_FILENAME,
    OPEN_CONDITION_DECISIONS,
    ConditionConceptAnalyzer,
    describe_condition_approval_gate,
    validate_resolved_code_count,
)
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository
from extract.condition_occurrence_postgres_extract import (
    MAX_PERSON_LIMIT,
    require_source_tables,
    validate_person_limit,
)
from extract.postgres_utils import read_only_connection
from synthetic_condition_db import (
    AS_OF,
    TARGET_VOCABULARY_VERSION,
    concept_row,
    create_condition_database,
    create_scenario_database,
    relationship_row,
)


AS_OF_DATE = date(2026, 12, 21)


class CountingMapper(ConceptMapper):
    """ConceptMapper that counts vocabulary resolutions so caching can be asserted."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.calls = 0

    def resolve(self, **kwargs):
        self.calls += 1
        return super().resolve(**kwargs)


def analyzer_for(tables, *, batch_size: int = 2, as_of: date | None = AS_OF_DATE):
    engine = tables["_engine"]
    repository = VocabularyRepository(engine, schema="main", batch_size=batch_size)
    mapper = CountingMapper(repository, ConceptLookup(repository, batch_size=batch_size))
    return ConditionConceptAnalyzer(mapper, repository=repository, as_of=as_of), mapper


def vocabulary_tables():
    engine, tables = create_condition_database()
    with engine.begin() as connection:
        connection.execute(
            insert(tables["concept"]),
            [
                concept_row(1001, "A01.0"),
                concept_row(1002, "B02.1"),
                concept_row(1003, "C03.2"),
                concept_row(1005, "D04.3", invalid="D"),
                concept_row(1006, "E05.4"),
                concept_row(1007, "F06.5"),
                concept_row(2001, "S1", vocabulary_id="SNOMED", standard="S"),
                concept_row(2002, "S2", vocabulary_id="SNOMED", standard="S"),
                concept_row(2003, "L1", vocabulary_id="LOINC", domain_id="Measurement", standard="S"),
            ],
        )
        connection.execute(
            insert(tables["concept_relationship"]),
            [
                relationship_row(1001, 2001),
                relationship_row(1002, 2001),
                relationship_row(1002, 2002),
                relationship_row(1006, 2003),
                relationship_row(1007, 2001, ),
            ],
        )
        connection.execute(
            insert(tables["vocabulary"]),
            [
                {
                    "vocabulary_id": "ICD10GM",
                    "vocabulary_name": "ICD10GM",
                    "vocabulary_reference": None,
                    "vocabulary_version": TARGET_VOCABULARY_VERSION,
                    "vocabulary_concept_id": 4082490,
                }
            ],
        )
    tables["_engine"] = engine
    return tables


class ConditionConceptAnalyzerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tables = vocabulary_tables()
        self.analyzer, self.mapper = analyzer_for(self.tables)

    def test_unique_standard_target_is_the_only_loadable_state(self) -> None:
        classification = self.analyzer.classify("A01.0", 43)
        self.assertEqual(classification.state, CODE_STATE_MAPPED_UNIQUE)
        self.assertEqual(classification.target_concept_id, 2001)
        self.assertEqual(classification.target_vocabulary_id, "SNOMED")
        self.assertTrue(classification.is_loadable)

    def test_ambiguous_standard_target_is_reported_and_never_selected(self) -> None:
        classification = self.analyzer.classify("B02.1", 43)
        self.assertEqual(classification.state, CODE_STATE_TARGET_AMBIGUOUS)
        self.assertIsNone(classification.target_concept_id)
        self.assertEqual(classification.target_concept_count, 2)
        self.assertIn("multiple_valid_targets", classification.issues)
        self.assertFalse(classification.is_loadable)

    def test_code_without_maps_to_is_unmapped(self) -> None:
        classification = self.analyzer.classify("C03.2", 43)
        self.assertEqual(classification.state, CODE_STATE_MAPS_TO_MISSING)
        self.assertEqual(classification.source_concept_id, 1003)
        self.assertIsNone(classification.target_concept_id)

    def test_code_absent_from_vocabulary_is_separate_from_missing_maps_to(self) -> None:
        classification = self.analyzer.classify("Z99.9", 43)
        self.assertEqual(classification.state, CODE_STATE_CODE_ABSENT)
        self.assertIn("source_concept_not_found", classification.issues)

    def test_deprecated_source_code_is_not_resolved_through_its_old_target(self) -> None:
        classification = self.analyzer.classify("D04.3", 21)
        self.assertEqual(classification.state, CODE_STATE_SOURCE_INVALID)
        self.assertIsNone(classification.target_concept_id)

    def test_target_outside_condition_domain_is_not_a_loadable_target(self) -> None:
        classification = self.analyzer.classify("E05.4", 21)
        self.assertEqual(classification.state, CODE_STATE_TARGET_WRONG_DOMAIN)
        self.assertIsNone(classification.target_concept_id)

    def test_catalog_version_is_kept_on_every_pair(self) -> None:
        first = self.analyzer.classify("A01.0", 43)
        second = self.analyzer.classify("A01.0", 21)
        self.assertEqual([first.catalog_version_id, second.catalog_version_id], [43, 21])
        self.assertEqual(self.mapper.calls, 1, "vocabulary result must be reused per code")
        self.assertEqual(len(self.analyzer.classifications), 2)

    def test_report_counts_rows_and_codes_and_applies_nothing(self) -> None:
        frame = pd.DataFrame(
            {
                "diagnosis_code": ["A01.0", "A01.0", "B02.1", "C03.2", "Z99.9", "D04.3", "E05.4"],
                "catalog_version_id": [43, 21, 43, 43, 43, 21, 21],
            }
        )
        self.analyzer.classify_frame(frame)
        report = self.analyzer.as_report()
        self.assertEqual(report["classified_pairs"], 7)
        self.assertEqual(report["distinct_codes"], 6)
        self.assertEqual(report["loadable_rows"], 2)
        self.assertEqual(report["ambiguous_target_rows"], 1)
        self.assertEqual(report["unmapped_rows"], 2)
        self.assertEqual(set(report["state_counts_rows"]), set(CODE_STATES))
        self.assertEqual(
            sorted(report["per_catalog_version"]), ["21", "43"], "versions must stay separate"
        )
        self.assertEqual(report["targets_applied"], 0)
        self.assertFalse(report["auto_selection_performed"])
        self.assertEqual(report["vocabulary_version"], TARGET_VOCABULARY_VERSION)

    def test_classify_frame_on_empty_input_returns_empty_frame(self) -> None:
        result = self.analyzer.classify_frame(pd.DataFrame())
        self.assertTrue(result.empty)
        self.assertEqual(self.mapper.calls, 0)


class ConditionApprovalGateTests(unittest.TestCase):
    def test_missing_mapping_file_blocks_every_concept_slot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            gate = describe_condition_approval_gate(temporary)
        self.assertFalse(gate["mapping_file_present"])
        self.assertFalse(gate["activatable"])
        self.assertEqual(gate["configured_mappings"], 0)
        self.assertIn(f"{CONDITION_MAPPING_FILENAME}:mapping_file_missing", gate["blockers"])
        for slot in ("condition_concept_id", "condition_status_concept_id", "condition_type_concept_id"):
            self.assertTrue(
                any(blocker.startswith(f"{slot}:decision_open") for blocker in gate["blockers"]),
                f"{slot} must stay blocked while its decision is open",
            )
        self.assertEqual(len(gate["decisions_open"]), 12)
        self.assertEqual(gate["decisions_open"], list(OPEN_CONDITION_DECISIONS))
        self.assertFalse(gate["auto_approval_performed"])

    def test_missing_installed_vocabulary_version_is_a_blocker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            gate = describe_condition_approval_gate(temporary, installed_vocabulary_version=None)
        self.assertIn("condition_vocabulary_version_not_installed", gate["blockers"])

    def test_pending_registry_record_is_never_counted_as_approved(self) -> None:
        record = {
            "source_system": "ORBIS_ICD10GM",
            "source_code": "A01.0",
            "target_concept_id": 2001,
            "approval_status": "pending",
            "provenance": "readiness analysis 21.12.2026",
            "vocabulary_version": TARGET_VOCABULARY_VERSION,
        }
        with tempfile.TemporaryDirectory() as temporary:
            Path(temporary, CONDITION_MAPPING_FILENAME).write_text(
                json.dumps({"mappings": [record]}), encoding="utf-8"
            )
            gate = describe_condition_approval_gate(
                temporary, installed_vocabulary_version=TARGET_VOCABULARY_VERSION
            )
        self.assertEqual(gate["pending_mappings"], 1)
        self.assertEqual(gate["approved_mappings"], 0)
        self.assertFalse(gate["activatable"])
        self.assertIn("condition_concept_id:approved_mapping_missing", gate["blockers"])

    def test_repository_ships_condition_mapping_as_the_signed_decision(self) -> None:
        path = Path("mappings", CONDITION_MAPPING_FILENAME)
        self.assertTrue(path.exists())
        with path.open(encoding="utf-8") as handle:
            config = json.load(handle)
        self.assertEqual(config["approval"]["status"], "approved")
        self.assertEqual(config["approval"]["signed_by"], "Egor Porotikov")
        self.assertEqual(config["approval"]["signed_at"], "2026-12-22")
        self.assertTrue(config["terminology_activatable"])
        self.assertEqual(
            sorted(entry["cd"] for entry in config["proposed_rules"]),
            sorted(OPEN_CONDITION_DECISIONS),
        )
        for entry in config["proposed_rules"]:
            self.assertEqual(entry["approval_status"], "approved")
            self.assertEqual(entry["reviewed_by"], "Egor Porotikov")
        self.assertEqual(config["dagger_strip_activation"]["status"], "off_by_default")
        registry = config["mappings"]
        self.assertEqual(len(registry), 1)
        record = registry[0]
        self.assertEqual(record["approval_status"], "approved")
        self.assertEqual(record["reviewed_by"], "Egor Porotikov")
        self.assertTrue(record["reviewed_at"].startswith("2026-12-22"))
        self.assertEqual(record["target_concept_id"], 32020)
        self.assertIn("fallbezogene EHR-Diagnosen", record["approved_scope"])
        self.assertEqual(record["vocabulary_version"].split(" ", 2)[0], "Condition")
        self.assertEqual(
            config["version_compatibility"]["confirmed_catalog_version_ids"],
            [21, 22, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43],
        )
        self.assertEqual(config["version_compatibility"]["pending_catalog_version_ids"], [10, 20, 23])
        gate = config["version_compatibility"]["title_gate"]
        self.assertEqual(gate["mode"], "unchanged_vs_reference_catalog")
        self.assertTrue(gate["mandatory"])
        self.assertEqual(gate["reference_catalog_version_id"], 43)
        self.assertEqual(
            gate["pending_reason"], "code_changed_or_removed_vs_reference_cd_d6a"
        )
        # The loader was built on 2026-12-23 by the owner's explicit single-load instruction
        # (docs/condition_single_load_plan.md section 4). The original guard - "the loader stays
        # absent" - was retired by that decision, not by the rule approval. What stays enforced
        # is the shape of the loader: dry-run default, double-flag writes, single row, no bulk.
        loader_path = Path("load", "condition_occurrence_load.py")
        self.assertTrue(loader_path.exists())
        loader_source = loader_path.read_text(encoding="utf-8")
        self.assertIn("execute: bool = False", loader_source)
        self.assertEqual(loader_source.count("connection.execute(condition_table.insert()"), 1)
        runner_path = Path("run_condition_occurrence_single_load.py")
        self.assertTrue(runner_path.exists())
        runner_source = runner_path.read_text(encoding="utf-8")
        self.assertIn("--authorize-single-condition-load", runner_source)
        import re as _re

        for bulk_option in ("--row-limit", "--selection-mode", "--person-limit"):
            self.assertIsNone(
                _re.search(r'add_argument\(\s*"' + bulk_option, runner_source),
                f"the single-load runner must never offer {bulk_option}",
            )
        transformer_source = Path("transform", "condition_occurrence_transform.py").read_text(
            encoding="utf-8"
        )
        for forbidden in ("32020", "32817"):
            self.assertNotIn(forbidden, transformer_source)


class DeterminedDateClassificationTests(unittest.TestCase):
    def test_plausible_date(self) -> None:
        self.assertEqual(
            classify_determined_date(datetime(2024, 5, 1), as_of=AS_OF_DATE), DATE_CLASS_PLAUSIBLE
        )

    def test_missing_and_blank_values(self) -> None:
        for value in (None, pd.NaT, float("nan"), "   "):
            self.assertEqual(classify_determined_date(value, as_of=AS_OF_DATE), DATE_CLASS_MISSING)

    def test_implausible_low_and_far_future_and_unparseable(self) -> None:
        self.assertEqual(
            classify_determined_date(datetime(20, 1, 1), as_of=AS_OF_DATE), DATE_CLASS_IMPLAUSIBLE_LOW
        )
        self.assertEqual(
            classify_determined_date("4000-01-01 00:00:00", as_of=AS_OF_DATE), DATE_CLASS_BEYOND_HORIZON
        )
        self.assertEqual(
            classify_determined_date(datetime(2026, 12, 25), as_of=AS_OF_DATE), DATE_CLASS_AFTER_AS_OF
        )
        self.assertEqual(classify_determined_date("kein datum", as_of=AS_OF_DATE), DATE_CLASS_UNPARSEABLE)

    def test_dates_outside_pandas_range_still_classify(self) -> None:
        self.assertEqual(
            classify_determined_date("9999-12-31 00:00:00", as_of=AS_OF_DATE), DATE_CLASS_BEYOND_HORIZON
        )


class ReadinessMetricsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.diagnoses = pd.DataFrame(
            [
                _diagnosis_row(8001, 501, "A01.0", 43, assignment_code=2),
                _diagnosis_row(8002, 501, "B02.1", 43, assignment_code=2),
                _diagnosis_row(8007, 501, "A01.0", 21),
                _diagnosis_row(8004, 502, "Z99.9", 43),
            ]
        )
        self.classifications = pd.DataFrame(
            [
                _classification_row(9001, 8001, hauptneben="H", determined_at=datetime(2024, 5, 1)),
                _classification_row(9002, 8001, hauptneben="N", determined_at=datetime(20, 1, 1)),
                _classification_row(9003, 8002, hauptneben="H", determined_at=datetime(4000, 1, 1)),
                _classification_row(
                    9004, 8002, hauptneben="H", determined_at=datetime(2026, 1, 1), cancelled=3
                ),
                _classification_row(9005, 8007, hauptneben="N", determined_at=None),
            ]
        )
        self.cases = pd.DataFrame(
            [
                _case_row(501, 9001, 2, person_in_target=True, visit_in_target=True, classifiable=True),
                _case_row(502, 9002, 1, person_in_target=False, visit_in_target=False, classifiable=False),
            ]
        )

    def test_volume_and_duplicate_profile(self) -> None:
        report = analyse_condition_readiness(
            self.diagnoses, self.classifications, self.cases, as_of=AS_OF_DATE
        )
        self.assertEqual(report["sample_volume"]["diagnosis_rows"], 4)
        self.assertEqual(report["sample_volume"]["distinct_persons"], 2)
        self.assertEqual(report["sample_volume"]["distinct_code_version_pairs"], 4)
        self.assertEqual(report["sample_volume"]["diagnosed_rows_without_classification"], 1)
        duplicates = report["duplicate_classification"]
        self.assertEqual(duplicates["case_code_pairs"], 3)
        self.assertEqual(duplicates["case_code_pairs_with_repeated_diagnosis_rows"], 1)
        self.assertEqual(duplicates["max_diagnosis_rows_per_case_code"], 2)
        self.assertEqual(duplicates["diagnosed_rows_with_multiple_classifications"], 2)

    def test_cancelled_rows_do_not_count_as_main_diagnosis(self) -> None:
        report = analyse_condition_readiness(
            self.diagnoses, self.classifications, self.cases, as_of=AS_OF_DATE
        )
        main_secondary = report["main_secondary"]
        self.assertEqual(main_secondary["classification_rows_cancelled"], 1)
        self.assertEqual(
            main_secondary["main_or_secondary_value_counts"], {"N": 2, "H": 3}
        , "distributions must be keyed by value, never by row position")
        self.assertEqual(main_secondary["suspicion_rows"], 0)
        self.assertEqual(main_secondary["suspicion_value_counts"], {})
        self.assertEqual(main_secondary["diagnosed_cases_with_multiple_active_main"], 1)
        self.assertEqual(main_secondary["diagnosed_cases_with_exactly_one_active_main"], 0)
        self.assertEqual(main_secondary["diagnosed_cases_without_active_main"], 1)

    def test_date_profile_classes_every_row(self) -> None:
        report = analyse_condition_readiness(
            self.diagnoses, self.classifications, self.cases, as_of=AS_OF_DATE
        )
        classes = report["date_quality"]["determined_at_class_counts"]
        self.assertEqual(classes[DATE_CLASS_PLAUSIBLE], 2)
        self.assertEqual(classes[DATE_CLASS_MISSING], 1)
        self.assertEqual(classes[DATE_CLASS_IMPLAUSIBLE_LOW], 1)
        self.assertEqual(classes[DATE_CLASS_BEYOND_HORIZON], 1)
        self.assertEqual(report["date_quality"]["determined_at_implausible_rows"], 2)

    def test_person_and_visit_references_stay_separate(self) -> None:
        report = analyse_condition_readiness(
            self.diagnoses, self.classifications, self.cases, as_of=AS_OF_DATE
        )
        person = report["references"]["person_state"]
        visit = report["references"]["visit_state"]
        self.assertEqual(person["cases_with_person_in_target_person"], 1)
        self.assertEqual(person["cases_with_person_absent_in_target_person"], 1)
        self.assertEqual(visit["cases_with_visit_in_target"], 1)
        self.assertEqual(visit["cases_without_visit_in_target"], 1)
        self.assertEqual(visit["cases_with_classifiable_case_status"], 1)
        self.assertEqual(visit["cases_completed_by_source_type"], 1)
        self.assertEqual(visit["case_type_value_counts"], {"2": 1, "1": 1})

    def test_orga_unit_reference_against_target_care_site(self) -> None:
        self.classifications.loc[0, "orga_unit_present"] = True
        self.classifications.loc[0, "orga_unit_in_target"] = True
        self.classifications.loc[1, "orga_unit_present"] = True
        self.classifications.loc[1, "orga_unit_in_target"] = False
        report = analyse_condition_readiness(
            self.diagnoses, self.classifications, self.cases, as_of=AS_OF_DATE
        )
        orga = report["references"]["orga_unit_state"]
        self.assertEqual(orga["classification_rows_with_orga_unit"], 2)
        self.assertEqual(orga["classification_rows_with_orga_unit_in_target"], 1)
        self.assertEqual(orga["classification_rows_with_orga_unit_absent_in_target"], 1)

    def test_coding_profile_counts_values_not_rows(self) -> None:
        report = analyse_condition_readiness(
            self.diagnoses, self.classifications, self.cases, as_of=AS_OF_DATE
        )
        coding = report["coding"]
        self.assertEqual(coding["assignment_value_counts"], {"(null)": 2, "2": 2})
        self.assertEqual(coding["assignment_distinct_value_count"], 2)
        self.assertEqual(coding["house_catalog_value_counts"], {"N": 4})
        self.assertEqual(coding["rows_without_description"], 0)

    def test_frames_must_carry_the_measured_columns(self) -> None:
        with self.assertRaises(ValueError):
            analyse_condition_readiness(
                pd.DataFrame(), self.classifications, self.cases, as_of=AS_OF_DATE
            )
        validate_frame_columns(empty_diagnosis_frame(), DIAGNOSIS_FRAME_COLUMNS, "diagnosis")
        validate_frame_columns(empty_classification_frame(), ("classification_key",), "classification")
        validate_frame_columns(empty_case_frame(), ("case_id",), "case")

    def test_empty_frames_produce_zero_counters(self) -> None:
        report = analyse_condition_readiness(
            empty_diagnosis_frame(), empty_classification_frame(), empty_case_frame(), as_of=AS_OF_DATE
        )
        self.assertEqual(report["sample_volume"]["diagnosis_rows"], 0)
        self.assertIsNone(report["sample_volume"]["classification_rows_per_diagnosed_row"])
        self.assertIsNone(report["references"]["person_state"]["person_absent_share"])


class ReadinessGuardTests(unittest.TestCase):
    def test_person_limit_ceiling_is_enforced_not_clamped(self) -> None:
        self.assertEqual(validate_person_limit(MAX_PERSON_LIMIT), MAX_PERSON_LIMIT)
        with self.assertRaises(ValueError):
            validate_person_limit(MAX_PERSON_LIMIT + 1)
        with self.assertRaises(ValueError):
            validate_person_limit(0)
        with self.assertRaises(ValueError):
            validate_person_limit(True)

    def test_report_file_must_stay_below_data_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError):
                write_report_file({"scope": "sample"}, Path(temporary, "report.json"))

    def test_missing_source_table_fails_before_any_query(self) -> None:
        engine, tables = create_condition_database()
        tables["diagnosen"].drop(engine)
        with read_only_connection(engine) as connection:
            with self.assertRaises(ValueError) as raised:
                require_source_tables(connection, "main", "main")
        self.assertIn("diagnosen", str(raised.exception))


class ReadinessRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine, self.tables = create_scenario_database()

    def _run(self, **kwargs):
        with tempfile.TemporaryDirectory() as temporary:
            return run_condition_occurrence_readiness(
                self.engine,
                source_schema="main",
                target_schema="main",
                person_limit=MAX_PERSON_LIMIT,
                scope="sample",
                mappings_dir=temporary,
                batch_size=50,
                as_of=AS_OF,
                **kwargs,
            )

    def test_read_only_sample_reports_the_measured_scenario(self) -> None:
        report = self._run()
        self.assertTrue(report["read_only"])
        self.assertEqual(report["concepts_applied"], 0)
        self.assertFalse(report["auto_selection_performed"])
        self.assertEqual(report["installed_vocabulary_version"], TARGET_VOCABULARY_VERSION)
        sample = report["sample"]
        self.assertEqual(sample["selected_persons"], 2)
        self.assertEqual(sample["catalog_versions"]["entries"], 2)
        self.assertEqual(sample["mapping"]["classified_pairs"], 7)
        self.assertEqual(sample["mapping"]["loadable_rows"], 2)
        self.assertEqual(sample["mapping"]["ambiguous_target_rows"], 1)
        quality = sample["data_quality"]
        self.assertEqual(quality["sample_volume"]["diagnosis_rows"], 7)
        self.assertEqual(quality["sample_volume"]["classification_rows"], 5)
        self.assertEqual(quality["references"]["person_state"]["cases_with_person_in_target_person"], 1)
        self.assertEqual(quality["references"]["visit_state"]["cases_without_visit_in_target"], 1)
        self.assertEqual(
            quality["references"]["orga_unit_state"]["classification_rows_with_orga_unit_in_target"], 1
        )
        self.assertFalse(report["approval_gate"]["activatable"])
        self.assertTrue(report["approval_gate"]["blockers"])

    def test_log_lines_carry_no_identifier_or_source_code(self) -> None:
        from run_condition_occurrence_readiness import format_condition_report_lines

        report = self._run()
        lines = format_condition_report_lines(report)
        self.assertTrue(lines)
        for forbidden in ("9001", "9002", "A01.0", "B02.1", "501", "502"):
            for line in lines:
                self.assertNotIn(forbidden, line, f"aggregate log line leaked {forbidden}")

    def test_row_ceiling_fails_loud_instead_of_truncating(self) -> None:
        with self.assertRaises(ValueError) as raised:
            self._run(max_diagnosis_rows=5)
        self.assertIn("ceiling", str(raised.exception))

    def test_person_selection_above_the_ceiling_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            run_condition_occurrence_readiness(
                self.engine,
                source_schema="main",
                target_schema="main",
                person_limit=MAX_PERSON_LIMIT + 1,
                scope="sample",
                mappings_dir="mappings",
                as_of=AS_OF,
            )

    def test_too_many_distinct_codes_refuse_before_the_first_vocabulary_read(self) -> None:
        with self.assertRaises(ValueError) as raised:
            self._run(max_resolved_codes=5)
        message = str(raised.exception)
        self.assertIn("distinct diagnosis codes", message)
        self.assertIn("population", message)

    def test_code_ceiling_is_validated(self) -> None:
        self.assertEqual(validate_resolved_code_count(4, 5), 5)
        self.assertEqual(validate_resolved_code_count(0, 1), 1)
        with self.assertRaises(ValueError):
            validate_resolved_code_count(0, 0)
        with self.assertRaises(ValueError):
            validate_resolved_code_count(-1, 5)


def _diagnosis_row(key, case_id, code, version, **overrides):
    row = {
        "diagnosis_key": key,
        "case_id": case_id,
        "diagnosis_master_id": key + 100,
        "diagnosis_code": code,
        "catalog_version_id": version,
        "description_present": True,
        "short_text_present": False,
        "code_has_star": False,
        "code_has_dagger": False,
        "code_has_no_dot": False,
        "secondary_code_present": False,
        "external_secondary_present": False,
        "assignment_code": None,
        "house_catalog_flag": "N",
    }
    row.update(overrides)
    return row


def _classification_row(key, diagnosis_key, **overrides):
    row = {
        "classification_key": key,
        "diagnosis_key": diagnosis_key,
        "diagnosis_kind_id": 1,
        "diagnosis_type_code": 1,
        "main_or_secondary": "N",
        "determined_at": None,
        "suspicion_code": None,
        "cancellation_type_id": None,
        "cause_of_death_flag": False,
        "validity_closed": False,
        "orga_unit_present": False,
        "orga_unit_in_target": False,
        "outpatient_case_present": False,
        "diacos_reference_present": False,
        "external_code_present": False,
        "case_reference_missing": False,
    }
    if "cancelled" in overrides:
        overrides["cancellation_type_id"] = overrides.pop("cancelled")
    if "hauptneben" in overrides:
        overrides["main_or_secondary"] = overrides.pop("hauptneben")
    row.update(overrides)
    return row


def _case_row(case_id, person_id, case_type, **overrides):
    row = {
        "case_id": case_id,
        "person_source_id": person_id,
        "case_type": case_type,
        "case_start_present": True,
        "case_end_present": True,
        "person_present": True,
        "person_in_target": False,
        "visit_in_target": False,
        "case_status_classifiable": False,
    }
    if "classifiable" in overrides:
        overrides["case_status_classifiable"] = overrides.pop("classifiable")
    row.update(overrides)
    return row


if __name__ == "__main__":
    unittest.main()

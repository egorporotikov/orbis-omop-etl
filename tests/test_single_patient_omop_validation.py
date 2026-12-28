"""Synthetic offline tests for the read-only single-patient post-load validator.

File-backed SQLite via the shared harness; the validator is exercised through the same DI the
production runner leaves open. The synthetic DB may be written BY THE TESTS to create broken
target states - the validator itself must only ever read (guard-tested below). No real schema,
network, ``.env`` or dev_omop access.
"""

from pathlib import Path
import re
import tempfile
import unittest

import pandas as pd
from sqlalchemy import delete, update

from single_patient_harness import (
    CLASSIFICATION_LOSER,
    DETAIL_ID,
    FALL_ID,
    PERSON_ID,
    SinglePatientFixtureMixin,
)
import validate_single_patient_omop as cli
import validation.single_patient_omop_validation as validator
from validation.single_patient_omop_validation import (
    STATUS_ALIGNED,
    STATUS_ATTENTION,
    STATUS_ERROR,
)

_ROOT = Path(__file__).resolve().parent.parent

WRITE_SQL_PATTERNS = (
    re.compile(r"\bINSERT\s+INTO\b", re.IGNORECASE),
    re.compile(r"\bUPDATE\s+\"?[A-Za-z_.]+\"?\s+SET\b", re.IGNORECASE),
    re.compile(r"\bDELETE\s+FROM\b", re.IGNORECASE),
    re.compile(r"\bMERGE\s+INTO\b", re.IGNORECASE),
)
WRITE_AUTHORITY_MARKERS = (
    'add_argument("--execute',
    'add_argument("--authorize',
    "load_person(",
    "load_visit_occurrence(",
    "load_visit_detail(",
    "load_condition_occurrence(",
)


class SinglePatientOmopValidationTests(SinglePatientFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        self.validate_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.validate_tmp.cleanup)
        self.DATABASE_URL = f"sqlite:///{Path(self.validate_tmp.name) / 'omop_validate.db'}"
        super().setUp()

    def _validate(self, person_id=PERSON_ID, **overrides):
        report = validator.validate_single_patient_omop(
            self.engine, person_id, **self._stage_values(person_id, **overrides)
        )
        return report["validation"]

    def _load_chain(self) -> None:
        self._seed_source()
        report = self._write()
        self.assertEqual(report["write"]["status"], "committed")

    def _target_delete(self, table, row_id) -> None:
        with self.engine.begin() as connection:
            connection.execute(delete(table).where(
                table.c[list(table.primary_key)[0].name] == row_id
            ))

    def test_aligned_after_full_single_transaction_load(self) -> None:
        self._load_chain()
        report = self._validate()
        self.assertEqual(report["status"], STATUS_ALIGNED)
        self.assertEqual(report["findings"], 0)
        for table in ("person", "visit_occurrence", "visit_detail", "condition_occurrence"):
            counters = report["tables"][table]
            self.assertEqual(
                (counters["expected"], counters["in_target"], counters["missing_from_target"],
                 counters["extra_in_target"], counters["deviating_rows"]),
                (1, 1, 0, 0, 0),
                table,
            )
        self.assertEqual(report["deduplication"]["double_loaded_groups"], 0)
        self.assertEqual(report["care_site"]["care_site_reference_missing"], 0)
        self.assertTrue(all(value == 0 for value in report["violations"].values()))
        # validation is idempotent and read-only: a second run changes nothing
        snapshot = self._target_snapshot()
        self.assertEqual(self._validate()["status"], STATUS_ALIGNED)
        self.assertEqual(self._target_snapshot(), snapshot)

    def test_existing_target_rows_are_validated_functionally(self) -> None:
        """Pre-existing rows are compared field-by-field, not just counted by ID.

        The fixture's hand-seeded person/visit/detail rows deliberately differ from what the
        pipelines derive (missing birth month/day, hand-picked concepts) - the validator must
        report exactly those deviations instead of waving the IDs through. The seeded condition
        row is the grandfathered group member and checks out clean.
        """
        self._seed_source()
        self._seed_target(person=True, visit=True, detail=True, condition=True)
        report = self._validate()
        self.assertEqual(report["status"], STATUS_ATTENTION)
        for table in ("person", "visit_occurrence", "visit_detail"):
            self.assertEqual(report["tables"][table]["deviating_rows"], 1, table)
        condition = report["tables"]["condition_occurrence"]
        self.assertEqual(
            (condition["expected"], condition["in_target"], condition["deviating_rows"]),
            (1, 1, 0),
        )
        self.assertEqual(report["grandfathering"]["grandfathered_groups"], 1)
        self.assertEqual(report["grandfathering"]["grandfathered_group_not_loaded"], 0)
        self.assertEqual(condition["extra_in_target"], 0)
        self.assertEqual(report["violations"]["condition_occurrence_nonloadable_in_target"], 0)

    def test_missing_row_is_reported_separately_as_attention(self) -> None:
        self._load_chain()
        self._target_delete(self.detail, DETAIL_ID)
        report = self._validate()
        self.assertEqual(report["status"], STATUS_ATTENTION)
        counters = report["tables"]["visit_detail"]
        self.assertEqual(counters["missing_from_target"], 1)
        self.assertEqual(counters["extra_in_target"], 0)
        self.assertEqual(counters["deviating_rows"], 0)

    def test_unexpected_row_is_reported_separately_as_attention(self) -> None:
        self._load_chain()
        row = self._visit_row(999999, PERSON_ID)
        with self.engine.begin() as connection:
            connection.execute(self.visit.insert().values(row))
        report = self._validate()
        self.assertEqual(report["status"], STATUS_ATTENTION)
        counters = report["tables"]["visit_occurrence"]
        self.assertEqual(counters["extra_in_target"], 1)
        self.assertEqual(counters["missing_from_target"], 0)

    def test_date_deviation_is_counted_in_the_date_field_class(self) -> None:
        from datetime import date, datetime

        self._load_chain()
        with self.engine.begin() as connection:
            connection.execute(
                update(self.visit)
                .where(self.visit.c.visit_occurrence_id == FALL_ID)
                .values(
                    visit_start_date=date(2001, 1, 1),
                    visit_start_datetime=datetime(2001, 1, 1),
                )
            )
        report = self._validate()
        self.assertEqual(report["status"], STATUS_ATTENTION)
        counters = report["tables"]["visit_occurrence"]
        self.assertEqual(counters["deviating_rows"], 1)
        self.assertGreaterEqual(counters.get("date_field_mismatches", 0), 1)
        self.assertEqual(counters["missing_from_target"], 0)
        self.assertEqual(counters["extra_in_target"], 0)

    def test_double_loaded_dedup_group_is_a_hard_finding(self) -> None:
        self._load_chain()
        with self.engine.begin() as connection:
            connection.execute(
                self.condition.insert().values(
                    self._condition_row(CLASSIFICATION_LOSER, PERSON_ID, FALL_ID)
                )
            )
        report = self._validate()
        self.assertEqual(report["status"], STATUS_ATTENTION)
        self.assertEqual(report["deduplication"]["double_loaded_groups"], 1)
        # the planted row is a known candidate (grandfathering now sees it loaded), so it is
        # caught by the GROUP check - never as "extra" from an unknown provenance
        self.assertEqual(report["tables"]["condition_occurrence"]["extra_in_target"], 0)

    def test_pending_candidate_planted_in_target_is_a_hard_finding(self) -> None:
        self._load_chain()
        diagnoses, classifications, cases, windows = self.condition_frames()
        diagnoses = pd.concat(
            [diagnoses, pd.DataFrame([{"diagnosis_key": 2, "case_id": FALL_ID,
                                       "diagnosis_master_id": 11, "diagnosis_code": "B02.1",
                                       "catalog_version_id": 43}])],
            ignore_index=True,
        )
        classifications = pd.concat(
            [classifications, pd.DataFrame([{"classification_key": 9103, "diagnosis_key": 2,
                                             "diagnosis_kind_id": 2, "main_or_secondary": "N",
                                             "determined_at": "2024-03-01",
                                             "cancellation_type_id": None}])],
            ignore_index=True,
        )
        with self.engine.begin() as connection:
            connection.execute(
                self.condition.insert().values(self._condition_row(9103, PERSON_ID, FALL_ID))
            )
        report = self._validate(
            condition_frames=(diagnoses, classifications, cases, windows)
        )
        self.assertEqual(report["status"], STATUS_ATTENTION)
        # the ambiguous code is pending (CD-D5) - a pending row inside the target is a violation
        self.assertEqual(report["violations"]["condition_occurrence_nonloadable_in_target"], 1)
        self.assertEqual(report["tables"]["condition_occurrence"]["extra_in_target"], 0)

    def test_missing_parent_reference_is_a_violation(self) -> None:
        self._load_chain()
        with self.engine.begin() as connection:
            connection.execute(
                update(self.condition)
                .values(visit_occurrence_id=FALL_ID + 500)
            )
        report = self._validate()
        self.assertEqual(report["status"], STATUS_ATTENTION)
        self.assertEqual(report["violations"]["condition_occurrence_parent_visit_violations"], 1)

    def test_failed_read_phase_returns_error_and_reads_target_nothing_more(self) -> None:
        self._load_chain()
        snapshot = self._target_snapshot()
        report = self._validate(
            condition_config=self.approved_condition_config(gate_open=False),
        )
        self.assertEqual(report["status"], STATUS_ERROR)
        self.assertIn("condition_occurrence", report["stage_errors"])
        self.assertEqual(self._target_snapshot(), snapshot)
        self.assertEqual(cli.EXIT_BY_STATUS[STATUS_ERROR], 1)

    def test_compare_table_separates_missing_extra_and_deviating(self) -> None:
        expected = {
            1: {"visit_occurrence_id": 1, "visit_start_date": "2024-03-01"},
            2: {"visit_occurrence_id": 2, "visit_start_date": "2024-03-02"},
        }
        actual = {
            1: {"visit_occurrence_id": 1, "visit_start_date": "1999-12-31"},
            3: {"visit_occurrence_id": 3, "visit_start_date": "2024-03-03"},
        }
        counters = validator._compare_table(
            "visit_occurrence",
            {row_id: dict(row) for row_id, row in expected.items()},
            actual,
        )
        self.assertEqual(counters["missing_from_target"], 1)
        self.assertEqual(counters["extra_in_target"], 1)
        self.assertEqual(counters["deviating_rows"], 1)
        self.assertEqual(counters["date_field_mismatches"], 1)

    def test_date_and_datetime_normalization_equivalence(self) -> None:
        from datetime import date, datetime

        self.assertEqual(
            validator._normalize("visit_start_date", date(2024, 3, 1)),
            validator._normalize("visit_start_date", datetime(2024, 3, 1, 0, 0)),
        )
        self.assertEqual(
            validator._normalize("visit_start_datetime", "2024-03-01T08:00:00"),
            ("datetime", "2024-03-01T08:00:00"),
        )
        self.assertEqual(validator._normalize("visit_end_date", None), ("none", None))


class ValidatorSourceGuardTests(unittest.TestCase):
    """The validator and its runner are read-only by construction, not by convention."""

    def _sources(self):
        return {
            "validation/single_patient_omop_validation.py": (
                _ROOT / "validation" / "single_patient_omop_validation.py"
            ).read_text(encoding="utf-8"),
            "validate_single_patient_omop.py": (
                _ROOT / "validate_single_patient_omop.py"
            ).read_text(encoding="utf-8"),
        }

    def test_no_write_sql_or_write_authority_anywhere(self) -> None:
        for name, source in self._sources().items():
            for pattern in WRITE_SQL_PATTERNS:
                self.assertIsNone(pattern.search(source), f"{name}: {pattern.pattern}")
            for marker in WRITE_AUTHORITY_MARKERS:
                self.assertNotIn(marker, source, f"{name}: {marker}")

    def test_reads_go_through_read_only_connection_and_contract_columns(self) -> None:
        source = self._sources()["validation/single_patient_omop_validation.py"]
        self.assertIn("read_only_connection", source)
        for contract in (
            "OMOP_PERSON_COLUMNS",
            "OMOP_VISIT_OCCURRENCE_COLUMNS",
            "OMOP_VISIT_DETAIL_COLUMNS",
            "OMOP_CONDITION_OCCURRENCE_COLUMNS",
        ):
            self.assertIn(contract, source)

    def test_cli_exposes_no_write_surface(self) -> None:
        flags = {
            action
            for action in cli.build_parser()._actions
            for action in action.option_strings
        }
        self.assertEqual(
            flags,
            {"-h", "--help", "--person-id", "--source-schema", "--target-schema",
             "--batch-size", "--care-site-rule"},
        )


if __name__ == "__main__":
    unittest.main()

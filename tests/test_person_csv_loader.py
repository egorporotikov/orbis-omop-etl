"""Synthetic load tests against an isolated in-memory SQLite fixture."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, create_engine, select
from sqlalchemy.exc import SQLAlchemyError

from load.person_csv_loader import load_person_csv


class PersonCsvLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary_directory.name)
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        person_columns = (
            "person_id",
            "gender_concept_id",
            "year_of_birth",
            "month_of_birth",
            "day_of_birth",
            "birth_datetime",
            "race_concept_id",
            "ethnicity_concept_id",
            "location_id",
            "provider_id",
            "care_site_id",
            "person_source_value",
            "gender_source_value",
            "gender_source_concept_id",
            "race_source_value",
            "race_source_concept_id",
            "ethnicity_source_value",
            "ethnicity_source_concept_id",
        )
        integer_columns = {
            "person_id",
            "gender_concept_id",
            "year_of_birth",
            "month_of_birth",
            "day_of_birth",
            "race_concept_id",
            "ethnicity_concept_id",
            "location_id",
            "provider_id",
            "care_site_id",
            "gender_source_concept_id",
            "race_source_concept_id",
            "ethnicity_source_concept_id",
        }
        required_columns = {
            "person_id",
            "gender_concept_id",
            "year_of_birth",
            "race_concept_id",
            "ethnicity_concept_id",
        }
        self.person_table = Table(
            "person",
            metadata,
            *[
                Column(
                    name,
                    Integer if name in integer_columns else (
                        DateTime if name == "birth_datetime" else String
                    ),
                    primary_key=name == "person_id",
                    nullable=name not in required_columns,
                )
                for name in person_columns
            ],
        )
        metadata.create_all(self.engine)
        self.input_path = self.directory / "person.csv"
        self.report_path = self.directory / "report.csv"

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_directory.cleanup()

    def _write_csv(self, rows: list[dict[str, object]]) -> None:
        pd.DataFrame(rows).to_csv(self.input_path, index=False)

    @staticmethod
    def _person_row(person_id: str) -> dict[str, object]:
        return {
            "person_id": person_id,
            "gender_concept_id": 8507,
            "year_of_birth": 1980,
            "month_of_birth": 12,
            "day_of_birth": 31,
            "birth_datetime": None,
            "race_concept_id": 0,
            "ethnicity_concept_id": 0,
            "location_id": None,
            "provider_id": None,
            "care_site_id": None,
            "person_source_value": person_id,
            "gender_source_value": "M",
            "gender_source_concept_id": None,
            "race_source_value": None,
            "race_source_concept_id": None,
            "ethnicity_source_value": None,
            "ethnicity_source_concept_id": None,
        }

    def test_birth_datetime_round_trips_as_datetime_value(self) -> None:
        row = self._person_row("0007")
        row["birth_datetime"] = "1980-12-31 00:00:00"
        self._write_csv([row])

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
        )

        with self.engine.connect() as connection:
            value = connection.execute(
                select(self.person_table.c.birth_datetime)
            ).scalar_one()
        self.assertEqual(result.loaded_rows, 1)
        self.assertEqual(value, datetime(1980, 12, 31))

    def test_default_dry_run_checks_target_without_inserting(self) -> None:
        self._write_csv([self._person_row("0001")])

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
        )

        with self.engine.connect() as connection:
            rows = connection.execute(select(self.person_table)).all()
        report = pd.read_csv(self.report_path)
        self.assertTrue(result.dry_run)
        self.assertEqual(result.loaded_rows, 0)
        self.assertEqual(rows, [])
        self.assertEqual(report.loc[0, "load_status"], "dry_run_ready")

    def test_execute_inserts_new_rows_and_reports_existing_ids(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(self.person_table.insert(), self._person_row("2"))
        missing_birth_components = self._person_row("0003")
        missing_birth_components["month_of_birth"] = None
        missing_birth_components["day_of_birth"] = None
        self._write_csv([self._person_row("0002"), missing_birth_components])

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
        )

        with self.engine.connect() as connection:
            rows = connection.execute(
                select(
                    self.person_table.c.person_id,
                    self.person_table.c.year_of_birth,
                    self.person_table.c.month_of_birth,
                )
            ).all()
        report = pd.read_csv(self.report_path)
        self.assertEqual(sorted(row.person_id for row in rows), [2, 3])
        optional_row = next(row for row in rows if row.person_id == 3)
        self.assertEqual(optional_row.year_of_birth, 1980)
        self.assertIsNone(optional_row.month_of_birth)
        self.assertEqual(result.existing_rows, 1)
        self.assertEqual(result.loaded_rows, 1)
        self.assertEqual(result.valid_rows, 2)
        self.assertEqual(report["load_status"].tolist(), ["already_exists", "loaded"])

    def test_repeated_execution_skips_existing_ids_without_overwriting(self) -> None:
        original_row = self._person_row("0005")
        self._write_csv([original_row])
        first_result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
            batch_size=1,
        )
        changed_row = self._person_row("5")
        changed_row["year_of_birth"] = 1990
        self._write_csv([changed_row])

        second_result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
            batch_size=1,
        )

        with self.engine.connect() as connection:
            rows = connection.execute(
                select(self.person_table.c.person_id, self.person_table.c.year_of_birth)
            ).all()
        report = pd.read_csv(self.report_path)
        self.assertEqual(first_result.loaded_rows, 1)
        self.assertEqual(second_result.existing_rows, 1)
        self.assertEqual(second_result.loaded_rows, 0)
        self.assertEqual([(row.person_id, row.year_of_birth) for row in rows], [(5, 1980)])
        self.assertEqual(report.loc[0, "load_status"], "already_exists")

    def test_duplicate_input_ids_are_reported_and_not_inserted(self) -> None:
        self._write_csv([self._person_row("0004"), self._person_row("4")])

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
            batch_size=1,
        )

        with self.engine.connect() as connection:
            rows = connection.execute(select(self.person_table)).all()
        report = pd.read_csv(self.report_path)
        self.assertEqual(result.invalid_rows, 2)
        self.assertEqual(rows, [])
        self.assertEqual(report["load_status"].tolist(), ["invalid", "invalid"])
        self.assertTrue(report["validation_issues"].str.contains("duplicate").all())

    def test_missing_required_column_generates_report_and_fails(self) -> None:
        self._write_csv([{"person_id": "1"}])

        with self.assertLogs("orbis_omop.person_loader", level="WARNING"):
            with self.assertRaisesRegex(ValueError, "missing required PERSON columns"):
                load_person_csv(
                    self.engine,
                    self.input_path,
                    self.report_path,
                    target_schema="main",
                )

        report = pd.read_csv(self.report_path)
        self.assertEqual(report.loc[0, "load_status"], "invalid_input")
        self.assertIn("gender_concept_id", report.loc[0, "validation_issues"])

    def test_insert_error_rolls_back_transaction_and_writes_report(self) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_person_two BEFORE INSERT ON person "
                "WHEN NEW.person_id = 2 BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )
        self._write_csv([self._person_row("1"), self._person_row("2")])

        with self.assertLogs("orbis_omop.person_loader", level="ERROR"):
            with self.assertRaises(SQLAlchemyError):
                load_person_csv(
                    self.engine,
                    self.input_path,
                    self.report_path,
                    target_schema="main",
                    execute=True,
                    batch_size=1,
                )

        with self.engine.connect() as connection:
            rows = connection.execute(select(self.person_table)).all()
        report = pd.read_csv(self.report_path)
        self.assertEqual(rows, [])
        self.assertEqual(report["load_status"].tolist(), ["database_error", "database_error"])


if __name__ == "__main__":
    unittest.main()

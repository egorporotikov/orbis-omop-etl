"""Synthetic load tests against an isolated in-memory SQLite fixture."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd
from sqlalchemy import BigInteger, Column, Integer, MetaData, String, Table, create_engine, select
from sqlalchemy.exc import SQLAlchemyError

from load.person_csv_loader import load_person_csv


class PersonCsvLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary_directory.name)
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.person_table = Table(
            "person",
            metadata,
            Column("person_id", BigInteger, primary_key=True),
            Column("gender_concept_id", Integer, nullable=False),
            Column("year_of_birth", Integer),
            Column("month_of_birth", Integer),
            Column("day_of_birth", Integer),
            Column("race_concept_id", Integer, nullable=False),
            Column("ethnicity_concept_id", Integer, nullable=False),
            Column("person_source_value", String),
            Column("gender_source_value", String),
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
            "race_concept_id": 0,
            "ethnicity_concept_id": 0,
            "person_source_value": person_id,
            "gender_source_value": "M",
        }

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
        missing_birth_year = self._person_row("0003")
        missing_birth_year["year_of_birth"] = None
        self._write_csv([self._person_row("0002"), missing_birth_year])

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
        )

        with self.engine.connect() as connection:
            rows = connection.execute(
                select(self.person_table.c.person_id, self.person_table.c.year_of_birth)
            ).all()
        report = pd.read_csv(self.report_path)
        self.assertEqual(sorted(row.person_id for row in rows), [2, 3])
        self.assertIsNone(next(row.year_of_birth for row in rows if row.person_id == 3))
        self.assertEqual(result.existing_rows, 1)
        self.assertEqual(result.loaded_rows, 1)
        self.assertEqual(result.valid_rows, 2)
        self.assertEqual(report["load_status"].tolist(), ["already_exists", "loaded"])

    def test_duplicate_input_ids_are_reported_and_not_inserted(self) -> None:
        self._write_csv([self._person_row("0004"), self._person_row("4")])

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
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
                )

        with self.engine.connect() as connection:
            rows = connection.execute(select(self.person_table)).all()
        report = pd.read_csv(self.report_path)
        self.assertEqual(rows, [])
        self.assertEqual(report["load_status"].tolist(), ["database_error", "database_error"])


if __name__ == "__main__":
    unittest.main()

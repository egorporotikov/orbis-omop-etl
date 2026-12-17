"""Synthetic PERSON CSV-to-SQLite integration tests."""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    inspect,
    select,
)
from sqlalchemy.exc import SQLAlchemyError

from load.person_csv_loader import load_person_csv
from run_person_csv_etl import run_person_csv_etl


PERSON_COLUMNS = (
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
INTEGER_COLUMNS = (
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
)
REQUIRED_COLUMNS = {
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
}


def _create_person_table(engine) -> Table:
    columns = []
    for name in PERSON_COLUMNS:
        if name == "person_id":
            columns.append(Column(name, Integer, primary_key=True, nullable=False))
        elif name in INTEGER_COLUMNS:
            columns.append(
                Column(name, Integer, nullable=name not in REQUIRED_COLUMNS)
            )
        elif name == "birth_datetime":
            columns.append(Column(name, DateTime, nullable=True))
        else:
            columns.append(Column(name, String, nullable=True))

    metadata = MetaData()
    table = Table("person", metadata, *columns, schema="main")
    metadata.create_all(engine)
    return table


class PersonPipelineIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary_directory.name)
        self.engine = create_engine("sqlite:///:memory:")
        self.person_table = _create_person_table(self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_directory.cleanup()

    def _run_csv_etl(
        self,
        source: pd.DataFrame,
        name: str,
    ) -> tuple[tuple[int, int], Path, Path, Path]:
        input_path = self.directory / f"{name}_source.csv"
        person_path = self.directory / f"{name}_person.csv"
        quality_path = self.directory / f"{name}_quality.csv"
        source.to_csv(input_path, index=False)
        counts = run_person_csv_etl(
            input_path,
            person_path,
            quality_path,
            as_of_date=date(2021, 12, 31),
        )
        return counts, person_path, quality_path, input_path

    def _database_rows(self) -> list[dict[str, object]]:
        with self.engine.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(select(self.person_table)).mappings().all()
            ]

    @staticmethod
    def _summary(report: pd.DataFrame) -> dict[str, int]:
        summary = report.loc[report["dq_report_section"] == "summary"]
        return dict(
            zip(
                summary["dq_statistic"],
                summary["dq_statistic_value"].astype(int),
            )
        )

    def test_csv_etl_dry_run_and_execute_preserve_contract_and_quality_results(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1001", "1002", "1003", "1004", "", "1006", "1007"],
                "gebdat": [
                    "29.02.2000",
                    "1985-06-15",
                    "1980-12-31",
                    "not-a-date",
                    "1970-01-01",
                    "not-a-date",
                    "",
                ],
                "geschlecht": ["M", " w ", "U", "D", "X", "W", "M"],
                "sex": ["1", "2", "3", "4", "5", "2", "1"],
                "storno_datum": [
                    None,
                    None,
                    "2020-01-01",
                    None,
                    None,
                    "2020-02-01",
                    None,
                ],
            }
        )
        transform_counts, person_path, quality_path, _ = self._run_csv_etl(
            source,
            "main",
        )

        person_csv = pd.read_csv(person_path, dtype={"person_id": "string"})
        quality_report = pd.read_csv(quality_path, dtype={"persnr": "string"})
        detail = quality_report.loc[quality_report["dq_report_section"] == "record"]
        statistics = self._summary(quality_report)
        self.assertEqual(transform_counts, (3, 5))
        self.assertEqual(person_csv.columns.tolist(), list(PERSON_COLUMNS))
        self.assertNotIn("storno_datum", person_csv.columns)
        self.assertEqual(person_csv["person_id"].tolist(), ["1001", "1002", "1003"])
        self.assertEqual(
            person_csv["gender_concept_id"].tolist(),
            [8507, 8532, 0],
        )
        self.assertEqual(
            list(
                zip(
                    person_csv["year_of_birth"],
                    person_csv["month_of_birth"],
                    person_csv["day_of_birth"],
                )
            ),
            [(2000, 2, 29), (1985, 6, 15), (1980, 12, 31)],
        )
        self.assertEqual(
            detail["record_status"].tolist(),
            [
                "cancelled_retained",
                "invalid",
                "invalid",
                "invalid_and_cancelled",
                "invalid",
            ],
        )
        self.assertEqual(
            detail["quality_issues"].tolist(),
            [
                "cancelled source record",
                "year_of_birth must not be null; invalid birth date",
                "missing person identifier",
                "year_of_birth must not be null; invalid birth date; cancelled source record",
                "year_of_birth must not be null; missing birth date",
            ],
        )
        self.assertEqual(
            statistics,
            {
                "source_records": 7,
                "cancelled_records": 2,
                "cancellation_reporting_enabled": 1,
                "exclude_cancelled_enabled": 0,
                "cancelled_records_excluded": 0,
                "cancelled_records_in_detail_report": 2,
                "invalid_records": 4,
                "person_records_written": 3,
                "gender_source_fields_processed": 2,
                "gender_source_values_processed": 14,
                "gender_mapped_values": 4,
                "gender_explicitly_unmapped_values": 3,
                "gender_unknown_values": 7,
                "gender_ambiguous_values": 0,
                "gender_unapproved_values": 0,
                "gender_missing_values": 0,
                "gender_conflicts": 0,
            },
        )

        load_report_path = self.directory / "load_report.csv"
        dry_run = load_person_csv(
            self.engine,
            person_path,
            load_report_path,
            target_schema="main",
        )
        dry_run_report = pd.read_csv(load_report_path)
        self.assertTrue(dry_run.dry_run)
        self.assertEqual(dry_run.input_rows, 3)
        self.assertEqual(dry_run.valid_rows, 3)
        self.assertEqual(dry_run.loaded_rows, 0)
        self.assertEqual(dry_run_report["load_status"].tolist(), ["dry_run_ready"] * 3)
        self.assertEqual(self._database_rows(), [])

        executed = load_person_csv(
            self.engine,
            person_path,
            load_report_path,
            target_schema="main",
            execute=True,
        )
        load_report = pd.read_csv(load_report_path)
        rows = sorted(self._database_rows(), key=lambda row: row["person_id"])
        self.assertFalse(executed.dry_run)
        self.assertEqual(executed.loaded_rows, 3)
        self.assertEqual(executed.invalid_rows, 0)
        self.assertEqual(load_report["load_status"].tolist(), ["loaded"] * 3)
        self.assertEqual([list(row) for row in rows], [list(PERSON_COLUMNS)] * 3)
        self.assertEqual(
            [row["person_id"] for row in rows],
            [1001, 1002, 1003],
        )
        self.assertEqual(
            [row["gender_concept_id"] for row in rows],
            [8507, 8532, 0],
        )
        self.assertEqual(
            [
                (
                    row["year_of_birth"],
                    row["month_of_birth"],
                    row["day_of_birth"],
                )
                for row in rows
            ],
            [(2000, 2, 29), (1985, 6, 15), (1980, 12, 31)],
        )
        self.assertEqual(rows[1]["gender_source_value"], " w ")
        self.assertEqual(rows[0]["person_source_value"], "1001")
        self.assertEqual(
            [row["birth_datetime"] for row in rows],
            [
                datetime(2000, 2, 29),
                datetime(1985, 6, 15),
                datetime(1980, 12, 31),
            ],
        )
        for row in rows:
            self.assertIsNone(row["location_id"])
            self.assertIsNone(row["provider_id"])
            self.assertIsNone(row["care_site_id"])
            self.assertIsNone(row["race_source_value"])
            self.assertIsNone(row["ethnicity_source_value"])
            for column in INTEGER_COLUMNS:
                if row[column] is not None:
                    self.assertIs(type(row[column]), int, column)

        schema_columns = inspect(self.engine).get_columns("person", schema="main")
        self.assertEqual(
            [column["name"] for column in schema_columns],
            list(PERSON_COLUMNS),
        )
        expected_types = {
            "person_id": "INTEGER",
            "birth_datetime": "DATETIME",
            "location_id": "VARCHAR",
            "provider_id": "VARCHAR",
            "care_site_id": "VARCHAR",
            "person_source_value": "VARCHAR",
            "gender_source_value": "VARCHAR",
            "race_source_value": "VARCHAR",
            "ethnicity_source_value": "VARCHAR",
        }
        expected_types.update(
            {
                column: "INTEGER"
                for column in INTEGER_COLUMNS
                if column != "person_id"
            }
        )
        self.assertEqual(
            {
                column["name"]: str(column["type"]).upper()
                for column in schema_columns
            },
            expected_types,
        )

    def test_duplicate_ids_are_rejected_at_validation_and_loader_boundaries(self) -> None:
        exact_duplicate = pd.DataFrame(
            {
                "persnr": ["2001", "2001"],
                "gebdat": ["1980-12-31", "1981-01-01"],
                "geschlecht": ["M", "W"],
            }
        )
        exact_counts, exact_person_path, exact_quality_path, _ = self._run_csv_etl(
            exact_duplicate,
            "exact_duplicate",
        )
        exact_person_csv = pd.read_csv(exact_person_path)
        exact_report = pd.read_csv(exact_quality_path)
        exact_detail = exact_report.loc[exact_report["dq_report_section"] == "record"]
        self.assertEqual(exact_counts, (0, 2))
        self.assertTrue(exact_person_csv.empty)
        self.assertEqual(
            exact_detail["quality_issues"].tolist(),
            ["duplicate person identifier", "duplicate person identifier"],
        )

        leading_zero_ids = pd.DataFrame(
            {
                "persnr": ["001", "1"],
                "gebdat": ["1980-12-31", "1981-01-01"],
                "geschlecht": ["M", "W"],
            }
        )
        normalized_counts, normalized_person_path, _, _ = self._run_csv_etl(
            leading_zero_ids,
            "normalized_duplicate",
        )
        normalized_person_csv = pd.read_csv(
            normalized_person_path,
            dtype={"person_id": "string"},
        )
        self.assertEqual(normalized_counts, (0, 2))
        self.assertTrue(normalized_person_csv.empty)

        load_report_path = self.directory / "duplicate_load_report.csv"
        load_result = load_person_csv(
            self.engine,
            normalized_person_path,
            load_report_path,
            target_schema="main",
            execute=True,
        )
        load_report = pd.read_csv(
            load_report_path,
            dtype={"person_id": "string"},
        )
        self.assertEqual(load_result.invalid_rows, 0)
        self.assertEqual(load_result.loaded_rows, 0)
        self.assertTrue(load_report.empty)
        self.assertEqual(self._database_rows(), [])

    def test_failed_sqlite_transaction_rolls_back_all_etl_valid_rows(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["3001", "3002", "3003"],
                "gebdat": ["1980-12-31"] * 3,
                "geschlecht": ["M", "W", "U"],
            }
        )
        transform_counts, person_path, _, _ = self._run_csv_etl(source, "rollback")
        self.assertEqual(transform_counts, (3, 0))
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_person_3002 BEFORE INSERT ON person "
                "WHEN NEW.person_id = 3002 BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )

        load_report_path = self.directory / "rollback_load_report.csv"
        with self.assertLogs("orbis_omop.person_loader", level="ERROR"):
            with self.assertRaises(SQLAlchemyError):
                load_person_csv(
                    self.engine,
                    person_path,
                    load_report_path,
                    target_schema="main",
                    execute=True,
                )

        load_report = pd.read_csv(load_report_path)
        self.assertEqual(self._database_rows(), [])
        self.assertEqual(
            load_report["load_status"].tolist(),
            ["database_error", "database_error", "database_error"],
        )


if __name__ == "__main__":
    unittest.main()

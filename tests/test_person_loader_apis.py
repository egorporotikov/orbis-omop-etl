"""Synthetic SQLite contract tests for both PERSON loading APIs."""

import tempfile
import unittest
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
    select,
)
from sqlalchemy.exc import SQLAlchemyError

from load.person_csv_loader import ID_MAX, ID_MIN, load_person_csv
from load.person_load import load_person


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


def _person_row(person_id: int | str) -> dict[str, object]:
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
        "person_source_value": f"synthetic-{person_id}",
        "gender_source_value": "M",
        "gender_source_concept_id": 101,
        "race_source_value": None,
        "race_source_concept_id": 102,
        "ethnicity_source_value": None,
        "ethnicity_source_concept_id": 103,
    }


def _create_person_table(engine, columns: tuple[str, ...] = PERSON_COLUMNS) -> Table:
    definitions = []
    for name in columns:
        if name == "person_id":
            definitions.append(Column(name, Integer, primary_key=True, nullable=False))
        elif name in INTEGER_COLUMNS:
            definitions.append(Column(name, Integer, nullable=name not in REQUIRED_COLUMNS))
        elif name == "birth_datetime":
            definitions.append(Column(name, DateTime, nullable=True))
        else:
            definitions.append(Column(name, String, nullable=True))
    metadata = MetaData()
    table = Table("person", metadata, *definitions, schema="main")
    metadata.create_all(engine)
    return table


class PersonLoaderApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary_directory.name)
        self.engine = create_engine("sqlite:///:memory:")
        self.person_table = _create_person_table(self.engine)
        self.input_path = self.directory / "person.csv"
        self.report_path = self.directory / "report.csv"

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_directory.cleanup()

    def _frame(self, rows: list[dict[str, object]]) -> pd.DataFrame:
        return pd.DataFrame(rows, columns=PERSON_COLUMNS)

    def _write_csv(self, frame: pd.DataFrame) -> None:
        frame.to_csv(self.input_path, index=False)

    def _database_rows(self) -> list[dict[str, object]]:
        with self.engine.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(select(self.person_table)).mappings().all()
            ]

    def _assert_integer_columns(self, row: dict[str, object]) -> None:
        for column in INTEGER_COLUMNS:
            value = row[column]
            if value is not None:
                self.assertIs(type(value), int, column)

    def test_csv_loader_handles_all_18_columns_integer_fields_and_nulls(self) -> None:
        first = _person_row(11)
        second = _person_row(12)
        for column in (
            "month_of_birth",
            "day_of_birth",
            "location_id",
            "provider_id",
            "care_site_id",
            "gender_source_value",
            "race_source_value",
            "ethnicity_source_value",
            "gender_source_concept_id",
            "race_source_concept_id",
            "ethnicity_source_concept_id",
        ):
            second[column] = None
        self._write_csv(self._frame([first, second]))

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
        )

        rows = sorted(self._database_rows(), key=lambda row: row["person_id"])
        self.assertEqual(result.loaded_rows, 2)
        self.assertEqual(list(rows[0]), list(PERSON_COLUMNS))
        self.assertEqual(rows[0]["person_source_value"], "synthetic-11")
        self.assertEqual(rows[0]["gender_source_value"], "M")
        self.assertEqual(rows[0]["gender_source_concept_id"], 101)
        self.assertEqual(rows[0]["race_source_concept_id"], 102)
        self.assertEqual(rows[0]["ethnicity_source_concept_id"], 103)
        self._assert_integer_columns(rows[0])
        self.assertEqual(rows[1]["person_id"], 12)
        self.assertIsNone(rows[1]["month_of_birth"])
        self.assertIsNone(rows[1]["day_of_birth"])
        self.assertIsNone(rows[1]["location_id"])
        self.assertIsNone(rows[1]["gender_source_value"])
        self.assertIsNone(rows[1]["gender_source_concept_id"])
        self.assertIsNone(rows[1]["race_source_concept_id"])
        self.assertIsNone(rows[1]["ethnicity_source_concept_id"])
        self._assert_integer_columns(rows[1])

    def test_dataframe_loader_handles_all_18_columns_integer_fields_and_nulls(self) -> None:
        first = _person_row(21)
        second = _person_row(22)
        second["month_of_birth"] = None
        second["day_of_birth"] = None
        second["location_id"] = None
        second["provider_id"] = None
        second["care_site_id"] = None
        second["gender_source_value"] = None
        second["gender_source_concept_id"] = None
        second["race_source_concept_id"] = None
        second["ethnicity_source_concept_id"] = None
        person = self._frame([first, second])

        result = load_person(
            self.engine,
            person,
            target_schema="main",
            execute=True,
        )

        rows = sorted(self._database_rows(), key=lambda row: row["person_id"])
        self.assertEqual(result.loaded_rows, 2)
        self.assertEqual(list(rows[0]), list(PERSON_COLUMNS))
        self.assertEqual(rows[0]["person_source_value"], "synthetic-21")
        self.assertEqual(rows[0]["gender_source_concept_id"], 101)
        self.assertEqual(rows[0]["race_source_concept_id"], 102)
        self.assertEqual(rows[0]["ethnicity_source_concept_id"], 103)
        self._assert_integer_columns(rows[0])
        self.assertEqual(rows[1]["year_of_birth"], 1980)
        self.assertIsNone(rows[1]["month_of_birth"])
        self.assertIsNone(rows[1]["gender_source_value"])
        self.assertIsNone(rows[1]["gender_source_concept_id"])
        self._assert_integer_columns(rows[1])

    def test_csv_dry_run_checks_existing_ids_without_modifying_target(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(self.person_table.insert(), _person_row(31))
        self._write_csv(self._frame([_person_row(31), _person_row(32)]))

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
        )

        report = pd.read_csv(self.report_path)
        self.assertTrue(result.dry_run)
        self.assertEqual(result.loaded_rows, 0)
        self.assertEqual([row["person_id"] for row in self._database_rows()], [31])
        self.assertEqual(report["load_status"].tolist(), ["already_exists", "dry_run_ready"])

    def test_csv_loader_accepts_signed_32_bit_boundaries_and_rejects_invalid_ids(self) -> None:
        identifiers = [
            str(ID_MIN),
            str(ID_MAX),
            str(ID_MIN - 1),
            str(ID_MAX + 1),
            "",
            "not-numeric",
        ]
        self._write_csv(self._frame([_person_row(value) for value in identifiers]))

        result = load_person_csv(
            self.engine,
            self.input_path,
            self.report_path,
            target_schema="main",
            execute=True,
        )

        report = pd.read_csv(self.report_path, dtype={"person_id": "string"})
        self.assertEqual(result.loaded_rows, 2)
        self.assertEqual(result.invalid_rows, 4)
        self.assertEqual(
            report["load_status"].tolist(),
            ["loaded", "loaded", "invalid", "invalid", "invalid", "invalid"],
        )
        self.assertEqual(
            [row["person_id"] for row in self._database_rows()],
            [ID_MIN, ID_MAX],
        )
        self.assertIn(
            "signed 32-bit integer range",
            report.loc[2, "validation_issues"],
        )
        self.assertIn(
            "signed 32-bit integer range",
            report.loc[3, "validation_issues"],
        )
        self.assertIn("missing person identifier", report.loc[4, "validation_issues"])
        self.assertIn("invalid person identifier", report.loc[5, "validation_issues"])

    def test_csv_dry_run_rejects_noninteger_source_concept_ids(self) -> None:
        for column in (
            "gender_source_concept_id",
            "race_source_concept_id",
            "ethnicity_source_concept_id",
        ):
            with self.subTest(column=column):
                row = _person_row(35)
                row[column] = "not-an-integer"
                self._write_csv(self._frame([row]))

                result = load_person_csv(
                    self.engine,
                    self.input_path,
                    self.report_path,
                    target_schema="main",
                )

                report = pd.read_csv(self.report_path)
                self.assertEqual(result.invalid_rows, 1)
                self.assertEqual(report.loc[0, "load_status"], "invalid")
                self.assertIn(
                    f"{column} must be an integer",
                    report.loc[0, "validation_issues"],
                )
                self.assertEqual(self._database_rows(), [])

    def test_both_loaders_enforce_required_non_null_columns(self) -> None:
        for column in sorted(REQUIRED_COLUMNS):
            with self.subTest(column=column):
                row = _person_row(36)
                row[column] = None
                person = self._frame([row])
                issue_text = "person identifier" if column == "person_id" else column
                with self.assertRaisesRegex(ValueError, issue_text):
                    load_person(self.engine, person, target_schema="main")

                self._write_csv(person)
                result = load_person_csv(
                    self.engine,
                    self.input_path,
                    self.report_path,
                    target_schema="main",
                )
                report = pd.read_csv(self.report_path)
                self.assertEqual(result.invalid_rows, 1)
                self.assertEqual(report.loc[0, "load_status"], "invalid")
                self.assertIn(issue_text, report.loc[0, "validation_issues"])
                self.assertEqual(self._database_rows(), [])

    def test_csv_loader_reports_missing_required_and_target_columns(self) -> None:
        missing_required = self._frame([_person_row(41)]).drop(columns=["gender_concept_id"])
        self._write_csv(missing_required)
        with self.assertRaisesRegex(ValueError, "missing required PERSON columns"):
            load_person_csv(
                self.engine,
                self.input_path,
                self.report_path,
                target_schema="main",
            )
        input_report = pd.read_csv(self.report_path)
        self.assertEqual(input_report.loc[0, "load_status"], "invalid_input")
        self.assertIn("gender_concept_id", input_report.loc[0, "validation_issues"])

        self.person_table.drop(self.engine)
        self.person_table = _create_person_table(self.engine, PERSON_COLUMNS[:-1])
        self._write_csv(self._frame([_person_row(42)]))
        with self.assertRaisesRegex(ValueError, "missing required PERSON columns"):
            load_person_csv(
                self.engine,
                self.input_path,
                self.report_path,
                target_schema="main",
            )
        target_report = pd.read_csv(self.report_path)
        self.assertEqual(target_report.loc[0, "load_status"], "target_schema_error")
        self.assertIn("ethnicity_source_concept_id", target_report.loc[0, "validation_issues"])

    def test_dataframe_loader_rejects_missing_required_columns_and_duplicate_ids(self) -> None:
        missing_required = self._frame([_person_row(51)]).drop(columns=["gender_concept_id"])
        with self.assertRaisesRegex(ValueError, "missing required PERSON columns"):
            load_person(self.engine, missing_required, target_schema="main")

        duplicate_rows = self._frame([_person_row(52), _person_row(52)])
        with self.assertRaisesRegex(ValueError, "must be unique"):
            load_person(
                self.engine,
                duplicate_rows,
                target_schema="main",
                batch_size=1,
            )
        self.assertEqual(self._database_rows(), [])

    def test_both_loaders_reject_columns_outside_the_18_column_contract(self) -> None:
        person = self._frame([_person_row(53)])
        person["unexpected_column"] = "synthetic"
        with self.assertRaisesRegex(ValueError, "unexpected PERSON columns"):
            load_person(self.engine, person, target_schema="main")

        self._write_csv(person)
        with self.assertRaisesRegex(ValueError, "unexpected PERSON columns"):
            load_person_csv(
                self.engine,
                self.input_path,
                self.report_path,
                target_schema="main",
            )
        report = pd.read_csv(self.report_path)
        self.assertEqual(report.loc[0, "load_status"], "invalid_input")

    def test_both_loaders_reject_target_tables_with_extra_columns(self) -> None:
        self.person_table.drop(self.engine)
        self.person_table = _create_person_table(
            self.engine,
            PERSON_COLUMNS + ("unexpected_column",),
        )
        person = self._frame([_person_row(54)])

        with self.assertRaisesRegex(ValueError, "unexpected PERSON columns"):
            load_person(self.engine, person, target_schema="main")

        self._write_csv(person)
        with self.assertRaisesRegex(ValueError, "unexpected PERSON columns"):
            load_person_csv(
                self.engine,
                self.input_path,
                self.report_path,
                target_schema="main",
            )
        report = pd.read_csv(self.report_path)
        self.assertEqual(report.loc[0, "load_status"], "target_schema_error")

    def test_dataframe_loader_rejects_invalid_ids_and_integer_values(self) -> None:
        for person_id in ("", "not-numeric", ID_MAX + 1, ID_MIN - 1):
            with self.subTest(person_id=person_id):
                with self.assertRaises(ValueError):
                    load_person(
                        self.engine,
                        self._frame([_person_row(person_id)]),
                        target_schema="main",
                    )

        invalid_source_concept = _person_row(56)
        invalid_source_concept["gender_source_concept_id"] = "not-an-integer"
        with self.assertRaisesRegex(ValueError, "gender_source_concept_id must be an integer"):
            load_person(
                self.engine,
                self._frame([invalid_source_concept]),
                target_schema="main",
            )

    def test_dataframe_loader_normalizes_leading_zero_ids_and_rejects_collisions(self) -> None:
        row = _person_row("00057")
        person = self._frame([row])
        result = load_person(
            self.engine,
            person,
            target_schema="main",
            execute=True,
        )
        self.assertEqual(result.loaded_rows, 1)
        self.assertEqual(self._database_rows()[0]["person_id"], 57)
        self.assertEqual(self._database_rows()[0]["person_source_value"], "synthetic-00057")

        duplicate_rows = self._frame([_person_row("00058"), _person_row("58")])
        with self.assertRaisesRegex(ValueError, "must be unique"):
            load_person(
                self.engine,
                duplicate_rows,
                target_schema="main",
                batch_size=1,
            )

    def test_both_loaders_reject_malformed_optional_integer_fields(self) -> None:
        for column in (
            "location_id",
            "provider_id",
            "care_site_id",
            "gender_source_concept_id",
            "race_source_concept_id",
            "ethnicity_source_concept_id",
        ):
            with self.subTest(column=column):
                row = _person_row(59)
                row[column] = "not-an-integer"
                with self.assertRaisesRegex(ValueError, column):
                    load_person(
                        self.engine,
                        self._frame([row]),
                        target_schema="main",
                    )

                self._write_csv(self._frame([row]))
                result = load_person_csv(
                    self.engine,
                    self.input_path,
                    self.report_path,
                    target_schema="main",
                )
                report = pd.read_csv(self.report_path)
                self.assertEqual(result.invalid_rows, 1)
                self.assertEqual(report.loc[0, "load_status"], "invalid")
                self.assertIn(column, report.loc[0, "validation_issues"])

    def test_dataframe_loader_target_column_failure_does_not_insert_rows(self) -> None:
        self.person_table.drop(self.engine)
        self.person_table = _create_person_table(self.engine, PERSON_COLUMNS[:-1])

        with self.assertRaisesRegex(ValueError, "missing required PERSON columns"):
            load_person(
                self.engine,
                self._frame([_person_row(61)]),
                target_schema="main",
            )

        self.assertEqual(self._database_rows(), [])

    def test_dataframe_loader_rolls_back_all_rows_when_one_insert_fails(self) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_person_62 BEFORE INSERT ON person "
                "WHEN NEW.person_id = 62 BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )

        with self.assertRaises(SQLAlchemyError):
            load_person(
                self.engine,
                self._frame([_person_row(61), _person_row(62)]),
                target_schema="main",
                execute=True,
                batch_size=1,
            )

        self.assertEqual(self._database_rows(), [])

    def test_dataframe_loader_skips_existing_ids_without_overwriting(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(self.person_table.insert(), _person_row(71))

        conflicting_record = _person_row(71)
        conflicting_record["year_of_birth"] = 1990
        result = load_person(
            self.engine,
            self._frame([conflicting_record]),
            target_schema="main",
            execute=True,
            batch_size=1,
        )

        rows = self._database_rows()
        self.assertEqual(result.existing_rows, 1)
        self.assertEqual(result.loaded_rows, 0)
        self.assertEqual([row["person_id"] for row in rows], [71])
        self.assertEqual(rows[0]["year_of_birth"], 1980)
        self.assertEqual(rows[0]["person_source_value"], "synthetic-71")

    def test_dataframe_dry_run_is_default_and_batch_processing_is_idempotent(self) -> None:
        person = self._frame([_person_row(72), _person_row(73)])
        dry_run = load_person(
            self.engine,
            person,
            target_schema="main",
            batch_size=1,
        )
        self.assertTrue(dry_run.dry_run)
        self.assertEqual(dry_run.loaded_rows, 0)
        self.assertEqual(self._database_rows(), [])

        first_run = load_person(
            self.engine,
            person,
            target_schema="main",
            execute=True,
            batch_size=1,
        )
        second_run = load_person(
            self.engine,
            person,
            target_schema="main",
            execute=True,
            batch_size=1,
        )
        self.assertEqual(first_run.loaded_rows, 2)
        self.assertEqual(second_run.existing_rows, 2)
        self.assertEqual(second_run.loaded_rows, 0)
        self.assertEqual(
            sorted(row["person_id"] for row in self._database_rows()),
            [72, 73],
        )

    def test_in_memory_identifier_index_is_dry_run_only_and_never_writes_report(self) -> None:
        person = self._frame([_person_row(74)])
        with self.assertRaisesRegex(ValueError, "restricted to dry-runs"):
            load_person(
                self.engine,
                person,
                target_schema="main",
                execute=True,
                in_memory_identifier_index=True,
            )
        with self.assertRaisesRegex(ValueError, "cannot write row-level"):
            load_person(
                self.engine,
                person,
                target_schema="main",
                in_memory_identifier_index=True,
                report_path=self.report_path,
            )

        result = load_person(
            self.engine,
            person,
            target_schema="main",
            in_memory_identifier_index=True,
        )
        self.assertTrue(result.dry_run)
        self.assertFalse(self.report_path.exists())
        self.assertEqual(self._database_rows(), [])


if __name__ == "__main__":
    unittest.main()

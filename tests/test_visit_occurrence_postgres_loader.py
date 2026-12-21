"""Synthetic SQLite tests for controlled VISIT_OCCURRENCE loading."""

from datetime import date, datetime
import unittest

import pandas as pd
from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    select,
)
from sqlalchemy.exc import SQLAlchemyError

from load.visit_occurrence_load import load_visit_occurrence
from run_visit_occurrence_postgres_etl import (
    run_visit_occurrence_end_to_end_dry_run,
    run_visit_occurrence_single_visit_load,
)
from transform.visit_occurrence_transform import OMOP_VISIT_OCCURRENCE_COLUMNS
from synthetic_visit_rules import approved_visit_rules


INTEGER_COLUMNS = {
    "visit_occurrence_id",
    "person_id",
    "visit_concept_id",
    "visit_type_concept_id",
    "provider_id",
    "care_site_id",
    "visit_source_concept_id",
    "admitted_from_concept_id",
    "discharged_to_concept_id",
    "preceding_visit_occurrence_id",
}
REQUIRED_COLUMNS = {
    "visit_occurrence_id",
    "person_id",
    "visit_concept_id",
    "visit_start_date",
    "visit_type_concept_id",
}


class VisitOccurrencePostgresLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.person = Table(
            "person",
            metadata,
            Column("person_id", Integer, primary_key=True),
            schema="main",
        )
        self.visit = Table(
            "visit_occurrence",
            metadata,
            *[
                Column(
                    column,
                    Integer
                    if column in INTEGER_COLUMNS
                    else Date
                    if column in {"visit_start_date", "visit_end_date"}
                    else DateTime
                    if column in {"visit_start_datetime", "visit_end_datetime"}
                    else String,
                    primary_key=column == "visit_occurrence_id",
                    nullable=column not in REQUIRED_COLUMNS,
                )
                for column in OMOP_VISIT_OCCURRENCE_COLUMNS
            ],
            schema="main",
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
        self.fall = Table(
            "fall",
            metadata,
            Column("fallid", Integer, primary_key=True),
            Column("persnr", Integer, nullable=False),
            Column("aufndat", DateTime, nullable=False),
            Column("entldat", DateTime),
            Column("falltyp", Integer, nullable=False),
            schema="main",
        )
        self.fall_status = Table(
            "fall_status",
            metadata,
            Column("fallid", Integer, nullable=False),
            Column("fallstatus", Integer),
            Column("fallstatusid", Integer),
            schema="main",
        )
        self.fall_aufenthalt = Table(
            "fall_aufenthalt",
            metadata,
            Column("fallaufenthaltid", Integer, primary_key=True),
            Column("fallid", Integer, nullable=False),
            Column("beginn", DateTime),
            Column("oebeneid_station", Integer),
            schema="main",
        )
        self.care_site = Table(
            "care_site",
            metadata,
            Column("care_site_id", Integer, primary_key=True),
            Column("care_site_name", String),
            Column("place_of_service_concept_id", Integer),
            Column("location_id", Integer),
            Column("care_site_source_value", String),
            Column("place_of_service_source_value", String),
            schema="main",
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                self.person.insert(),
                [{"person_id": person_id} for person_id in range(501, 506)],
            )
            connection.execute(
                self.concept.insert(),
                [
                    self._concept_row(9201, "Visit", "Visit", "9201", "S"),
                    self._concept_row(9202, "Visit", "Visit", "9202", "S"),
                    self._concept_row(32817, "Type Concept", "Type Concept", "32817", None),
                ],
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _concept_row(
        concept_id: int,
        domain: str,
        vocabulary: str,
        code: str,
        standard: str | None,
    ) -> dict[str, object]:
        return {
            "concept_id": concept_id,
            "concept_name": f"synthetic-{concept_id}",
            "domain_id": domain,
            "vocabulary_id": vocabulary,
            "concept_code": code,
            "standard_concept": standard,
            "valid_start_date": date(1970, 1, 1),
            "valid_end_date": date(2099, 12, 31),
            "invalid_reason": None,
        }

    @staticmethod
    def _visit_row(
        visit_id: int = 1001,
        person_id: int = 501,
        start: datetime = datetime(2024, 3, 1, 8),
        end: datetime | None = datetime(2024, 3, 1, 9),
    ) -> dict[str, object]:
        return {
            "visit_occurrence_id": visit_id,
            "person_id": person_id,
            "visit_concept_id": 9201,
            "visit_start_date": start.date(),
            "visit_start_datetime": start,
            "visit_end_date": None if end is None else end.date(),
            "visit_end_datetime": end,
            "visit_type_concept_id": 32817,
            "provider_id": None,
            "care_site_id": None,
            "visit_source_value": f"synthetic-{visit_id}",
            "visit_source_concept_id": 0,
            "admitted_from_concept_id": 0,
            "admitted_from_source_value": None,
            "discharged_to_concept_id": 0,
            "discharged_to_source_value": None,
            "preceding_visit_occurrence_id": None,
        }

    @staticmethod
    def _frame(*rows: dict[str, object]) -> pd.DataFrame:
        return pd.DataFrame(rows, columns=OMOP_VISIT_OCCURRENCE_COLUMNS)

    def _target_ids(self) -> list[int]:
        with self.engine.connect() as connection:
            return connection.execute(
                select(self.visit.c.visit_occurrence_id).order_by(
                    self.visit.c.visit_occurrence_id
                )
            ).scalars().all()

    def _target_care_site_ids(self) -> list[int]:
        with self.engine.connect() as connection:
            return connection.execute(
                select(self.visit.c.care_site_id)
                .where(self.visit.c.care_site_id.is_not(None))
                .order_by(self.visit.c.care_site_id)
            ).scalars().all()

    def test_valid_single_visit_inserts_all_17_columns(self) -> None:
        result = load_visit_occurrence(
            self.engine,
            self._frame(self._visit_row()),
            target_schema="main",
            execute=True,
        )

        self.assertEqual(result.loaded_rows, 1)
        with self.engine.connect() as connection:
            inserted = connection.execute(select(self.visit)).mappings().one()
        self.assertEqual(set(inserted), set(OMOP_VISIT_OCCURRENCE_COLUMNS))
        self.assertEqual(inserted["person_id"], 501)

    def test_missing_person_reference_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "person_id absent"):
            load_visit_occurrence(
                self.engine,
                self._frame(self._visit_row(person_id=999)),
                target_schema="main",
                execute=True,
            )
        self.assertEqual(self._target_ids(), [])

    def test_duplicate_visit_ids_in_input_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "must be unique"):
            load_visit_occurrence(
                self.engine,
                self._frame(self._visit_row(), self._visit_row()),
                target_schema="main",
                execute=True,
            )
        self.assertEqual(self._target_ids(), [])

    def test_required_fields_and_signed_integer_ranges_are_enforced(self) -> None:
        missing_person = self._visit_row()
        missing_person["person_id"] = None
        with self.assertRaisesRegex(ValueError, "required integer field"):
            load_visit_occurrence(
                self.engine,
                self._frame(missing_person),
                target_schema="main",
            )

        out_of_range_id = self._visit_row(visit_id=2**31)
        with self.assertRaisesRegex(ValueError, "signed 32-bit"):
            load_visit_occurrence(
                self.engine,
                self._frame(out_of_range_id),
                target_schema="main",
            )

        missing_column = self._frame(self._visit_row()).drop(columns=["visit_type_concept_id"])
        with self.assertRaisesRegex(ValueError, "missing required columns"):
            load_visit_occurrence(
                self.engine,
                missing_column,
                target_schema="main",
            )

        invalid_text = self._visit_row()
        invalid_text["visit_source_value"] = 1001
        with self.assertRaisesRegex(ValueError, "visit_source_value must be text"):
            load_visit_occurrence(
                self.engine,
                self._frame(invalid_text),
                target_schema="main",
            )

    def test_invalid_dates_are_rejected(self) -> None:
        invalid_start = self._visit_row()
        invalid_start["visit_start_date"] = "not-a-date"
        with self.assertRaisesRegex(ValueError, "visit_start_date is invalid"):
            load_visit_occurrence(
                self.engine,
                self._frame(invalid_start),
                target_schema="main",
            )

        reversed_end = self._visit_row(end=datetime(2024, 2, 29, 9))
        with self.assertRaisesRegex(ValueError, "precedes"):
            load_visit_occurrence(
                self.engine,
                self._frame(reversed_end),
                target_schema="main",
            )

    def test_missing_visit_end_date_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "visit_end_date is required"):
            load_visit_occurrence(
                self.engine,
                self._frame(self._visit_row(end=None)),
                target_schema="main",
                execute=True,
            )
        self.assertEqual(self._target_ids(), [])

        with self.assertRaisesRegex(ValueError, "visit_end_date is required"):
            load_visit_occurrence(
                self.engine,
                self._frame(self._visit_row(end=None)),
                target_schema="main",
            )
        self.assertEqual(self._target_ids(), [])

    def test_invalid_vocabulary_concepts_are_rejected(self) -> None:
        for column in ("visit_concept_id", "visit_type_concept_id"):
            with self.subTest(column=column):
                invalid = self._visit_row()
                invalid[column] = 999999
                with self.assertRaisesRegex(ValueError, "installed Vocabulary"):
                    load_visit_occurrence(
                        self.engine,
                        self._frame(invalid),
                        target_schema="main",
                    )

    def test_dry_run_checks_target_without_inserting(self) -> None:
        result = load_visit_occurrence(
            self.engine,
            self._frame(self._visit_row()),
            target_schema="main",
        )

        self.assertTrue(result.dry_run)
        self.assertEqual(result.loaded_rows, 0)
        self.assertEqual(self._target_ids(), [])

    def test_insert_failure_rolls_back_every_visit_in_transaction(self) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_visit BEFORE INSERT ON visit_occurrence "
                "WHEN NEW.visit_occurrence_id = 1002 "
                "BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )

        with self.assertRaises(SQLAlchemyError):
            load_visit_occurrence(
                self.engine,
                self._frame(self._visit_row(1001), self._visit_row(1002, 502)),
                target_schema="main",
                execute=True,
            )
        self.assertEqual(self._target_ids(), [])

    def test_repeated_execution_skips_existing_id_without_overwriting(self) -> None:
        original = self._frame(self._visit_row())
        first = load_visit_occurrence(
            self.engine,
            original,
            target_schema="main",
            execute=True,
        )
        changed = self._visit_row()
        changed["visit_source_value"] = "different-synthetic-encounter"
        second = load_visit_occurrence(
            self.engine,
            self._frame(changed),
            target_schema="main",
            execute=True,
        )

        self.assertEqual(first.loaded_rows, 1)
        self.assertEqual(second.existing_id_conflicts, 1)
        self.assertEqual(second.loaded_rows, 0)
        with self.engine.connect() as connection:
            source_value = connection.execute(
                select(self.visit.c.visit_source_value)
            ).scalar_one()
        self.assertEqual(source_value, "synthetic-1001")

    def test_single_visit_runner_dry_run_and_authorized_execution(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.fall.insert().values(
                    fallid=2001,
                    persnr=501,
                    aufndat=datetime(2024, 3, 1, 8),
                    entldat=datetime(2024, 3, 1, 9),
                    falltyp=2,
                )
            )
            connection.execute(
                self.fall_status.insert().values(
                    fallid=2001,
                    fallstatus=11,
                    fallstatusid=11,
                )
            )
            # CS-D9: the first attendance carries a negative placeholder, so the second station wins
            connection.execute(
                self.care_site.insert().values(
                    care_site_id=4300,
                    care_site_name="Synthetic station",
                    care_site_source_value="SYN4300",
                )
            )
            connection.execute(
                self.fall_aufenthalt.insert(),
                [
                    {
                        "fallaufenthaltid": 9001,
                        "fallid": 2001,
                        "beginn": datetime(2024, 3, 1, 8),
                        "oebeneid_station": -7,
                    },
                    {
                        "fallaufenthaltid": 9002,
                        "fallid": 2001,
                        "beginn": datetime(2024, 3, 1, 9),
                        "oebeneid_station": 4300,
                    },
                ],
            )

        dry_run = run_visit_occurrence_end_to_end_dry_run(
            self.engine,
            2001,
            source_schema="main",
            target_schema="main",
            rules=approved_visit_rules(),
        )
        self.assertEqual(dry_run.source_fall_records, 1)
        self.assertEqual(dry_run.valid_visits, 1)
        self.assertEqual(dry_run.load_result.loaded_rows, 0)
        self.assertEqual(dry_run.care_site_rule_id, "CS-D9")
        self.assertEqual(dry_run.care_site_states, {"first_valid_station": 1})
        self.assertEqual(self._target_ids(), [])

        with self.assertRaisesRegex(ValueError, "explicit authorization"):
            run_visit_occurrence_single_visit_load(
                self.engine,
                2001,
                source_schema="main",
                target_schema="main",
            )

        with self.assertRaisesRegex(ValueError, "approved VISIT concept rules"):
            run_visit_occurrence_single_visit_load(
                self.engine,
                2001,
                authorized=True,
                source_schema="main",
                target_schema="main",
            )
        self.assertEqual(self._target_ids(), [])

        result = run_visit_occurrence_single_visit_load(
            self.engine,
            2001,
            authorized=True,
            source_schema="main",
            target_schema="main",
            rules=approved_visit_rules(),
        )
        self.assertEqual(result.load_result.loaded_rows, 1)
        self.assertEqual(self._target_ids(), [2001])
        self.assertEqual(self._target_care_site_ids(), [4300])

    def test_care_site_reference_absent_from_target_is_refused(self) -> None:
        # CS-D4 identity verification is mandatory even though the selection already filters by it
        with self.engine.begin() as connection:
            connection.execute(
                self.fall.insert().values(
                    fallid=2101,
                    persnr=501,
                    aufndat=datetime(2024, 3, 1, 8),
                    entldat=datetime(2024, 3, 1, 9),
                    falltyp=2,
                )
            )
            connection.execute(
                self.fall_status.insert().values(
                    fallid=2101, fallstatus=11, fallstatusid=11
                )
            )
            connection.execute(
                self.fall_aufenthalt.insert().values(
                    fallaufenthaltid=9101,
                    fallid=2101,
                    beginn=datetime(2024, 3, 1, 8),
                    oebeneid_station=4999,
                )
            )

        visits = pd.DataFrame(
            [
                {
                    "visit_occurrence_id": 2101,
                    "person_id": 501,
                    "visit_concept_id": 9201,
                    "visit_start_date": date(2024, 3, 1),
                    "visit_start_datetime": datetime(2024, 3, 1, 8),
                    "visit_end_date": date(2024, 3, 1),
                    "visit_end_datetime": datetime(2024, 3, 1, 9),
                    "visit_type_concept_id": 32817,
                    "provider_id": None,
                    "care_site_id": 4999,
                    "visit_source_value": "2101",
                    "visit_source_concept_id": 0,
                    "admitted_from_concept_id": 0,
                    "admitted_from_source_value": None,
                    "discharged_to_concept_id": 0,
                    "discharged_to_source_value": None,
                    "preceding_visit_occurrence_id": None,
                }
            ]
        )
        with self.assertRaisesRegex(ValueError, "absent from target CARE_SITE"):
            load_visit_occurrence(
                self.engine, visits, target_schema="main", execute=True
            )
        self.assertEqual(self._target_ids(), [])


if __name__ == "__main__":
    unittest.main()
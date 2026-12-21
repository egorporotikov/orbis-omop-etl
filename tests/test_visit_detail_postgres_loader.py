"""Synthetic SQLite tests for controlled VISIT_DETAIL loading."""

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

from load.visit_detail_load import load_visit_detail
from run_visit_detail_postgres_etl import (
    run_visit_detail_end_to_end_dry_run,
    run_visit_detail_single_load,
)
from transform.visit_detail_transform import OMOP_VISIT_DETAIL_COLUMNS
from transform.visit_occurrence_transform import OMOP_VISIT_OCCURRENCE_COLUMNS
from synthetic_visit_rules import approved_visit_rules
from validation.visit_detail_validation import ApprovedVisitDetailConcepts


DETAIL_INTEGER_COLUMNS = {
    "visit_detail_id",
    "person_id",
    "visit_detail_concept_id",
    "visit_detail_type_concept_id",
    "provider_id",
    "care_site_id",
    "visit_detail_source_concept_id",
    "admitted_from_concept_id",
    "discharged_to_concept_id",
    "preceding_visit_detail_id",
    "parent_visit_detail_id",
    "visit_occurrence_id",
}
DETAIL_REQUIRED_COLUMNS = {
    "visit_detail_id",
    "person_id",
    "visit_detail_concept_id",
    "visit_detail_start_date",
    "visit_detail_end_date",
    "visit_detail_type_concept_id",
    "visit_occurrence_id",
}
VISIT_INTEGER_COLUMNS = {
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
VISIT_REQUIRED_COLUMNS = {
    "visit_occurrence_id",
    "person_id",
    "visit_concept_id",
    "visit_start_date",
    "visit_type_concept_id",
}
DETAIL_CONCEPTS = ApprovedVisitDetailConcepts(
    visit_detail_concept_id=9203,
    visit_detail_type_concept_id=32817,
    approved_by="synthetic-reviewer",
    approved_at="2026-12-18",
    provenance="synthetic-fixture-review",
)


class VisitDetailPostgresLoaderTests(unittest.TestCase):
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
                    if column in VISIT_INTEGER_COLUMNS
                    else Date
                    if column in {"visit_start_date", "visit_end_date"}
                    else DateTime
                    if column in {"visit_start_datetime", "visit_end_datetime"}
                    else String,
                    primary_key=column == "visit_occurrence_id",
                    nullable=column not in VISIT_REQUIRED_COLUMNS,
                )
                for column in OMOP_VISIT_OCCURRENCE_COLUMNS
            ],
            schema="main",
        )
        self.detail = Table(
            "visit_detail",
            metadata,
            *[
                Column(
                    column,
                    Integer
                    if column in DETAIL_INTEGER_COLUMNS
                    else Date
                    if column in {"visit_detail_start_date", "visit_detail_end_date"}
                    else DateTime
                    if column
                    in {"visit_detail_start_datetime", "visit_detail_end_datetime"}
                    else String,
                    primary_key=column == "visit_detail_id",
                    nullable=column not in DETAIL_REQUIRED_COLUMNS,
                )
                for column in OMOP_VISIT_DETAIL_COLUMNS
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
            Column("movementtype", Integer, nullable=False),
            Column("staytypeid", Integer, nullable=False),
            Column("beginn", DateTime, nullable=False),
            Column("ende", DateTime),
            Column("oebeneid_station", Integer),
            Column("oebeneid_department", Integer),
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
                    self._concept_row(9201, "Visit", "Visit", "9201"),
                    self._concept_row(9203, "Visit", "Visit", "9203"),
                    self._concept_row(32817, "Type Concept", "Type Concept", "32817"),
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
        standard: str = "S",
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
    def _parent_row(
        visit_id: int = 2001,
        person_id: int = 501,
    ) -> dict[str, object]:
        return {
            "visit_occurrence_id": visit_id,
            "person_id": person_id,
            "visit_concept_id": 9201,
            "visit_start_date": date(2024, 3, 1),
            "visit_start_datetime": datetime(2024, 3, 1, 8),
            "visit_end_date": date(2024, 3, 1),
            "visit_end_datetime": datetime(2024, 3, 1, 17),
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
    def _detail_row(
        detail_id: int = 3001,
        person_id: int = 501,
        parent_id: int = 2001,
        start: datetime = datetime(2024, 3, 1, 9),
        end: datetime | None = datetime(2024, 3, 1, 15),
        care_site_id: int | None = None,
    ) -> dict[str, object]:
        return {
            "visit_detail_id": detail_id,
            "person_id": person_id,
            "visit_detail_concept_id": 9203,
            "visit_detail_start_date": start.date(),
            "visit_detail_start_datetime": start,
            "visit_detail_end_date": None if end is None else end.date(),
            "visit_detail_end_datetime": end,
            "visit_detail_type_concept_id": 32817,
            "provider_id": None,
            "care_site_id": care_site_id,
            "visit_detail_source_value": f"synthetic-{detail_id}",
            "visit_detail_source_concept_id": 0,
            "admitted_from_concept_id": 0,
            "admitted_from_source_value": None,
            "discharged_to_concept_id": 0,
            "discharged_to_source_value": None,
            "preceding_visit_detail_id": None,
            "parent_visit_detail_id": None,
            "visit_occurrence_id": parent_id,
        }

    @staticmethod
    def _frame(*rows: dict[str, object]) -> pd.DataFrame:
        return pd.DataFrame(rows, columns=OMOP_VISIT_DETAIL_COLUMNS)

    def _load(self, *rows: dict[str, object], execute: bool = False):
        return load_visit_detail(
            self.engine,
            self._frame(*rows),
            target_schema="main",
            execute=execute,
        )

    def _target_ids(self) -> list[int]:
        with self.engine.connect() as connection:
            return connection.execute(
                select(self.detail.c.visit_detail_id).order_by(
                    self.detail.c.visit_detail_id
                )
            ).scalars().all()

    def _load_parent(self, visit_id: int = 2001, person_id: int = 501) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.visit.insert().values(self._parent_row(visit_id, person_id))
            )

    def test_valid_single_detail_inserts_all_19_columns(self) -> None:
        self._load_parent()
        result = self._load(self._detail_row(), execute=True)

        self.assertEqual(result.loaded_rows, 1)
        with self.engine.connect() as connection:
            inserted = connection.execute(select(self.detail)).mappings().one()
        self.assertEqual(set(inserted), set(OMOP_VISIT_DETAIL_COLUMNS))
        self.assertEqual(inserted["person_id"], 501)
        self.assertEqual(inserted["visit_occurrence_id"], 2001)

    def test_missing_person_reference_is_rejected(self) -> None:
        self._load_parent()
        with self.assertRaisesRegex(ValueError, "person_id absent"):
            self._load(self._detail_row(person_id=999), execute=True)
        self.assertEqual(self._target_ids(), [])

    def test_missing_parent_visit_reference_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "absent from target VISIT_OCCURRENCE"):
            self._load(self._detail_row(), execute=True)
        self.assertEqual(self._target_ids(), [])

    def test_parent_reference_is_checked_without_execution(self) -> None:
        with self.assertRaisesRegex(ValueError, "load the parent visit first"):
            self._load(self._detail_row())
        self.assertEqual(self._target_ids(), [])

    def test_duplicate_detail_ids_in_input_are_rejected(self) -> None:
        self._load_parent()
        with self.assertRaisesRegex(ValueError, "must be unique"):
            self._load(self._detail_row(), self._detail_row(), execute=True)
        self.assertEqual(self._target_ids(), [])

    def test_required_fields_and_signed_integer_ranges_are_enforced(self) -> None:
        missing_person = self._detail_row()
        missing_person["person_id"] = None
        with self.assertRaisesRegex(ValueError, "required integer field"):
            self._load(missing_person)

        missing_parent = self._detail_row()
        missing_parent["visit_occurrence_id"] = None
        with self.assertRaisesRegex(ValueError, "required integer field"):
            self._load(missing_parent)

        out_of_range_id = self._detail_row(detail_id=2**31)
        with self.assertRaisesRegex(ValueError, "signed 32-bit"):
            self._load(out_of_range_id)

        missing_column = self._frame(self._detail_row()).drop(
            columns=["visit_detail_type_concept_id"]
        )
        with self.assertRaisesRegex(ValueError, "missing required columns"):
            load_visit_detail(self.engine, missing_column, target_schema="main")

        invalid_text = self._detail_row()
        invalid_text["visit_detail_source_value"] = 3001
        with self.assertRaisesRegex(ValueError, "visit_detail_source_value must be text"):
            self._load(invalid_text)

    def test_invalid_dates_are_rejected(self) -> None:
        invalid_start = self._detail_row()
        invalid_start["visit_detail_start_date"] = "not-a-date"
        with self.assertRaisesRegex(ValueError, "visit_detail_start_date is invalid"):
            self._load(invalid_start)

        reversed_end = self._detail_row(end=datetime(2024, 2, 29, 15))
        with self.assertRaisesRegex(ValueError, "precedes"):
            self._load(reversed_end)

    def test_missing_visit_detail_end_date_is_rejected(self) -> None:
        self._load_parent()
        with self.assertRaisesRegex(ValueError, "visit_detail_end_date is required"):
            self._load(self._detail_row(end=None), execute=True)
        self.assertEqual(self._target_ids(), [])

    def test_uninstalled_and_zero_concepts_are_rejected(self) -> None:
        uninstalled = self._detail_row()
        uninstalled["visit_detail_concept_id"] = 999999
        with self.assertRaisesRegex(ValueError, "installed Vocabulary"):
            self._load(uninstalled)

        zero_type = self._detail_row()
        zero_type["visit_detail_type_concept_id"] = 0
        with self.assertRaisesRegex(ValueError, "not 0"):
            self._load(zero_type)

        non_standard = self._detail_row()
        non_standard["visit_detail_type_concept_id"] = 9201
        with self.assertRaisesRegex(ValueError, "not a Type Concept concept"):
            self._load(non_standard)

    def test_dry_run_checks_target_without_inserting(self) -> None:
        self._load_parent()
        result = self._load(self._detail_row())

        self.assertTrue(result.dry_run)
        self.assertEqual(result.valid_rows, 1)
        self.assertEqual(result.loaded_rows, 0)
        self.assertEqual(self._target_ids(), [])

    def test_insert_failure_rolls_back_every_detail_in_transaction(self) -> None:
        self._load_parent()
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_detail BEFORE INSERT ON visit_detail "
                "WHEN NEW.visit_detail_id = 3002 "
                "BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )

        with self.assertRaises(SQLAlchemyError):
            self._load(
                self._detail_row(3001),
                self._detail_row(3002, end=datetime(2024, 3, 1, 16)),
                execute=True,
            )
        self.assertEqual(self._target_ids(), [])

    def test_repeated_execution_skips_existing_id_without_overwriting(self) -> None:
        self._load_parent()
        first = self._load(self._detail_row(), execute=True)
        changed = self._detail_row()
        changed["visit_detail_source_value"] = "different-synthetic-attendance"
        second = self._load(changed, execute=True)

        self.assertEqual(first.loaded_rows, 1)
        self.assertEqual(second.existing_id_conflicts, 1)
        self.assertEqual(second.loaded_rows, 0)
        with self.engine.connect() as connection:
            source_value = connection.execute(
                select(self.detail.c.visit_detail_source_value)
            ).scalar_one()
        self.assertEqual(source_value, "synthetic-3001")

    def _seed_source(
        self,
        station_id: int | None = 7001,
        department_id: int | None = 6001,
    ) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.fall.insert().values(
                    fallid=2001,
                    persnr=501,
                    aufndat=datetime(2024, 3, 1, 8),
                    entldat=datetime(2024, 3, 1, 17),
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
            connection.execute(
                self.fall_aufenthalt.insert().values(
                    fallaufenthaltid=3001,
                    fallid=2001,
                    movementtype=157114,
                    staytypeid=11,
                    beginn=datetime(2024, 3, 1, 9),
                    ende=datetime(2024, 3, 1, 15),
                    oebeneid_station=station_id,
                    oebeneid_department=department_id,
                )
            )

    def _seed_care_site(self, *care_site_ids: int) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.care_site.insert(),
                [
                    {
                        "care_site_id": care_site_id,
                        "care_site_name": f"synthetic-site-{care_site_id}",
                        "place_of_service_concept_id": None,
                        "location_id": None,
                        "care_site_source_value": f"SITE{care_site_id}",
                        "place_of_service_source_value": None,
                    }
                    for care_site_id in care_site_ids
                ],
            )

    def test_single_detail_runner_dry_run_without_approval_is_pending(self) -> None:
        self._seed_source()
        result = run_visit_detail_end_to_end_dry_run(
            self.engine,
            3001,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),

        )

        self.assertEqual(result.source_attendance_records, 1)
        self.assertEqual(result.parent_fall_records, 1)
        self.assertEqual(result.valid_details, 0)
        self.assertEqual(result.pending_details, 1)
        self.assertEqual(result.load_result.loaded_rows, 0)
        self.assertEqual(self._target_ids(), [])

    def test_single_detail_runner_dry_run_reports_missing_parent(self) -> None:
        self._seed_source()
        result = run_visit_detail_end_to_end_dry_run(
            self.engine,
            4004,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),

        )

        self.assertEqual(result.source_attendance_records, 0)
        self.assertEqual(result.parent_fall_records, 0)
        self.assertEqual(result.load_result.loaded_rows, 0)
        self.assertEqual(self._target_ids(), [])

    def test_single_detail_runner_requires_approval_and_authorization(self) -> None:
        self._seed_source()
        self._load_parent()
        with self.assertRaisesRegex(ValueError, "explicit authorization"):
            run_visit_detail_single_load(
                self.engine,
                3001,
                source_schema="main",
                target_schema="main",
                visit_rules=approved_visit_rules(),

                approved_concepts=DETAIL_CONCEPTS,
            )
        with self.assertRaisesRegex(ValueError, "approved"):
            run_visit_detail_single_load(
                self.engine,
                3001,
                authorized=True,
                source_schema="main",
                target_schema="main",
                visit_rules=approved_visit_rules(),

            )
        self.assertEqual(self._target_ids(), [])

    def test_single_detail_runner_refuses_detail_without_target_parent(self) -> None:
        self._seed_source()
        with self.assertRaisesRegex(ValueError, "absent from target VISIT_OCCURRENCE"):
            run_visit_detail_single_load(
                self.engine,
                3001,
                authorized=True,
                source_schema="main",
                target_schema="main",
                visit_rules=approved_visit_rules(),

                approved_concepts=DETAIL_CONCEPTS,
            )
        self.assertEqual(self._target_ids(), [])

    def test_single_detail_runner_loads_after_parent_is_loaded(self) -> None:
        self._seed_source()
        self._load_parent()
        # the decided default rule carries the station unit, so the target must hold it
        self._seed_care_site(7001)
        result = run_visit_detail_single_load(
            self.engine,
            3001,
            authorized=True,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),

            approved_concepts=DETAIL_CONCEPTS,
        )

        self.assertEqual(result.valid_details, 1)
        self.assertEqual(result.pending_details, 0)
        self.assertEqual(result.load_result.loaded_rows, 1)
        self.assertEqual(self._target_ids(), [3001])


    def test_care_site_reference_must_exist_in_target(self) -> None:
        self._load_parent()
        with self.assertRaisesRegex(ValueError, "absent from target CARE_SITE"):
            self._load(self._detail_row(care_site_id=9999))
        self.assertEqual(self._target_ids(), [])

    def test_existing_care_site_reference_is_loaded(self) -> None:
        self._load_parent()
        self._seed_care_site(7001)
        result = self._load(self._detail_row(care_site_id=7001), execute=True)

        self.assertEqual(result.loaded_rows, 1)
        with self.engine.connect() as connection:
            inserted = connection.execute(select(self.detail)).mappings().one()
        self.assertEqual(inserted["care_site_id"], 7001)

    def test_runner_resolves_care_site_rule_against_target(self) -> None:
        self._seed_source()
        self._load_parent()
        with self.assertRaisesRegex(ValueError, "absent from target CARE_SITE"):
            run_visit_detail_single_load(
                self.engine,
                3001,
                authorized=True,
                source_schema="main",
                target_schema="main",
                visit_rules=approved_visit_rules(),

                approved_concepts=DETAIL_CONCEPTS,
                care_site_rule="station_then_department",
            )
        self.assertEqual(self._target_ids(), [])

        self._seed_care_site(7001, 6001)
        dry_run = run_visit_detail_end_to_end_dry_run(
            self.engine,
            3001,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),

            approved_concepts=DETAIL_CONCEPTS,
            care_site_rule="station_then_department",
        )
        self.assertEqual(dry_run.valid_details, 1)
        self.assertEqual(dry_run.load_result.input_rows, 1)
        self.assertEqual(self._target_ids(), [])

        loaded = run_visit_detail_single_load(
            self.engine,
            3001,
            authorized=True,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),

            approved_concepts=DETAIL_CONCEPTS,
            care_site_rule="station_then_department",
        )
        self.assertEqual(loaded.load_result.loaded_rows, 1)
        with self.engine.connect() as connection:
            inserted = connection.execute(select(self.detail)).mappings().one()
        self.assertEqual(inserted["care_site_id"], 7001)

    def test_runner_keeps_care_site_null_when_rule_is_off(self) -> None:
        self._seed_source()
        self._load_parent()
        loaded = run_visit_detail_single_load(
            self.engine,
            3001,
            authorized=True,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),

            approved_concepts=DETAIL_CONCEPTS,
            care_site_rule="none",
        )

        self.assertEqual(loaded.load_result.loaded_rows, 1)
        with self.engine.connect() as connection:
            inserted = connection.execute(select(self.detail)).mappings().one()
        self.assertIsNone(inserted["care_site_id"])

    def test_runner_default_fills_care_site_from_the_station(self) -> None:
        # Decision CS-D2: the default rule is station_then_department, so a default run carries the
        # station unit and the loader still requires it to exist in target CARE_SITE.
        self._seed_source()
        self._load_parent()
        with self.assertRaisesRegex(ValueError, "absent from target CARE_SITE"):
            run_visit_detail_single_load(
                self.engine,
                3001,
                authorized=True,
                source_schema="main",
                target_schema="main",
                visit_rules=approved_visit_rules(),

                approved_concepts=DETAIL_CONCEPTS,
            )
        self.assertEqual(self._target_ids(), [])

        self._seed_care_site(7001)
        loaded = run_visit_detail_single_load(
            self.engine,
            3001,
            authorized=True,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),

            approved_concepts=DETAIL_CONCEPTS,
        )
        self.assertEqual(loaded.load_result.loaded_rows, 1)
        with self.engine.connect() as connection:
            inserted = connection.execute(select(self.detail)).mappings().one()
        self.assertEqual(inserted["care_site_id"], 7001)


if __name__ == "__main__":
    unittest.main()

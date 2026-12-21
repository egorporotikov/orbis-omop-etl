"""Synthetic parent-first integration tests: PERSON -> VISIT_OCCURRENCE -> VISIT_DETAIL -> CARE_SITE.

Runs the real guarded runners against in-memory SQLite so the dependency chain, the
approval gates and the rollback behaviour are exercised without any database access.
All fixtures are synthetic; nothing here touches a real schema.
"""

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
from sqlalchemy.types import TypeEngine

from load.visit_detail_load import load_visit_detail
from run_visit_detail_postgres_etl import (
    run_visit_detail_end_to_end_dry_run,
    run_visit_detail_single_load,
)
from run_visit_occurrence_postgres_etl import (
    run_visit_occurrence_end_to_end_dry_run,
    run_visit_occurrence_single_visit_load,
)
from transform.visit_detail_transform import OMOP_VISIT_DETAIL_COLUMNS
from transform.visit_occurrence_transform import OMOP_VISIT_OCCURRENCE_COLUMNS
from synthetic_visit_rules import approved_visit_rules
from validation.visit_detail_validation import ApprovedVisitDetailConcepts

FALL_ID = 2001
PERSON_ID = 501
STATION_ID = 7001
DEPARTMENT_ID = 6001
PARENT_START = datetime(2024, 3, 1, 8, 0)
PARENT_END = datetime(2024, 3, 1, 17, 30)

DETAIL_CONCEPTS = ApprovedVisitDetailConcepts(
    visit_detail_concept_id=9203,
    visit_detail_type_concept_id=32817,
    approved_by="synthetic-reviewer",
    approved_at="2026-12-18",
    provenance="synthetic-fixture-review",
)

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


def _column(
    name: str,
    *,
    integer_columns: set[str],
    required: set[str],
    primary_key: str,
) -> Column:
    if name in integer_columns:
        sql_type: TypeEngine = Integer()
    elif name.endswith("_datetime"):
        sql_type = DateTime()
    elif name.endswith("_date"):
        sql_type = Date()
    else:
        sql_type = String()
    return Column(
        name,
        sql_type,
        primary_key=name == primary_key,
        nullable=name not in required,
    )


class ParentFirstIntegrationTests(unittest.TestCase):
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
                _column(
                    column,
                    integer_columns=VISIT_INTEGER_COLUMNS,
                    required=VISIT_REQUIRED_COLUMNS,
                    primary_key="visit_occurrence_id",
                )
                for column in OMOP_VISIT_OCCURRENCE_COLUMNS
            ],
            schema="main",
        )
        self.detail = Table(
            "visit_detail",
            metadata,
            *[
                _column(
                    column,
                    integer_columns=DETAIL_INTEGER_COLUMNS,
                    required=DETAIL_REQUIRED_COLUMNS,
                    primary_key="visit_detail_id",
                )
                for column in OMOP_VISIT_DETAIL_COLUMNS
            ],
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
            schema="main",
        )
        self.fall_aufenthalt = Table(
            "fall_aufenthalt",
            metadata,
            Column("fallaufenthaltid", Integer, primary_key=True),
            Column("fallid", Integer, nullable=False),
            Column("movementtype", Integer, nullable=False),
            Column("staytypeid", Integer, nullable=False),
            Column("beginn", DateTime),
            Column("ende", DateTime),
            Column("oebeneid_station", Integer),
            Column("oebeneid_department", Integer),
            schema="main",
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                self.person.insert(),
                [{"person_id": person_id} for person_id in range(PERSON_ID, PERSON_ID + 5)],
            )
            connection.execute(
                self.concept.insert(),
                [
                    self._concept_row(9201, "Visit"),
                    self._concept_row(9202, "Visit"),
                    self._concept_row(9203, "Visit"),
                    self._concept_row(32817, "Type Concept"),
                ],
            )
            connection.execute(
                self.care_site.insert(),
                [self._care_site_row(STATION_ID), self._care_site_row(DEPARTMENT_ID)],
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _concept_row(concept_id: int, domain: str) -> dict[str, object]:
        return {
            "concept_id": concept_id,
            "concept_name": f"synthetic-{concept_id}",
            "domain_id": domain,
            "vocabulary_id": domain,
            "concept_code": str(concept_id),
            "standard_concept": "S",
            "valid_start_date": date(1970, 1, 1),
            "valid_end_date": date(2099, 12, 31),
            "invalid_reason": None,
        }

    @staticmethod
    def _care_site_row(care_site_id: int) -> dict[str, object]:
        return {
            "care_site_id": care_site_id,
            "care_site_name": f"synthetic-site-{care_site_id}",
            "place_of_service_concept_id": None,
            "location_id": None,
            "care_site_source_value": f"SITE{care_site_id}",
            "place_of_service_source_value": None,
        }

    @staticmethod
    def _attendance_row(
        detail_id: int,
        beginn: datetime | None,
        ende: datetime | None,
        *,
        station_id: int | None = STATION_ID,
        department_id: int | None = DEPARTMENT_ID,
    ) -> dict[str, object]:
        return {
            "fallaufenthaltid": detail_id,
            "fallid": FALL_ID,
            "movementtype": 157114,
            "staytypeid": 11,
            "beginn": beginn,
            "ende": ende,
            "oebeneid_station": station_id,
            "oebeneid_department": department_id,
        }

    @staticmethod
    def _ready_detail_row(detail_id: int, beginn: datetime, ende: datetime) -> dict[str, object]:
        return {
            "visit_detail_id": detail_id,
            "person_id": PERSON_ID,
            "visit_detail_concept_id": 9203,
            "visit_detail_start_date": beginn.date(),
            "visit_detail_start_datetime": beginn,
            "visit_detail_end_date": ende.date(),
            "visit_detail_end_datetime": ende,
            "visit_detail_type_concept_id": 32817,
            "provider_id": None,
            "care_site_id": STATION_ID,
            "visit_detail_source_value": f"synthetic-{detail_id}",
            "visit_detail_source_concept_id": 0,
            "admitted_from_concept_id": 0,
            "admitted_from_source_value": None,
            "discharged_to_concept_id": 0,
            "discharged_to_source_value": None,
            "preceding_visit_detail_id": None,
            "parent_visit_detail_id": None,
            "visit_occurrence_id": FALL_ID,
        }

    def _seed_case(
        self,
        attendances: list[dict[str, object]] | None = None,
        *,
        parent_end: datetime | None = PARENT_END,
        status_code: int | None = 11,
    ) -> None:
        rows = (
            [self._attendance_row(3001, datetime(2024, 3, 1, 9), datetime(2024, 3, 1, 12))]
            if attendances is None
            else attendances
        )
        with self.engine.begin() as connection:
            connection.execute(
                self.fall.insert().values(
                    fallid=FALL_ID,
                    persnr=PERSON_ID,
                    aufndat=PARENT_START,
                    entldat=parent_end,
                    falltyp=2,
                )
            )
            if status_code is not None:
                connection.execute(
                    self.fall_status.insert().values(fallid=FALL_ID, fallstatus=status_code)
                )
            connection.execute(self.fall_aufenthalt.insert(), rows)

    def _ids(self, table: Table, column: str) -> list[int]:
        with self.engine.connect() as connection:
            return list(
                connection.execute(
                    select(table.c[column]).order_by(table.c[column])
                ).scalars()
            )

    def _detail_records(self) -> list[dict[str, object]]:
        with self.engine.connect() as connection:
            return [dict(row._mapping) for row in connection.execute(select(self.detail)).all()]

    def _dry_run_parent(self, visit_id: int = FALL_ID):
        return run_visit_occurrence_end_to_end_dry_run(
            self.engine,
            visit_id,
            source_schema="main",
            target_schema="main",
            rules=approved_visit_rules(),
        )

    def _load_parent(self, visit_id: int = FALL_ID):
        return run_visit_occurrence_single_visit_load(
            self.engine,
            visit_id,
            authorized=True,
            source_schema="main",
            target_schema="main",
            rules=approved_visit_rules(),
        )

    def _dry_run_detail(self, detail_id: int = 3001, **kwargs):
        return run_visit_detail_end_to_end_dry_run(
            self.engine,
            detail_id,
            source_schema="main",
            target_schema="main",
            visit_rules=approved_visit_rules(),
            **kwargs,
        )

    def _load_detail(
        self,
        detail_id: int = 3001,
        *,
        care_site_rule: str = "none",
        approved_concepts: ApprovedVisitDetailConcepts | None = DETAIL_CONCEPTS,
    ):
        return run_visit_detail_single_load(
            self.engine,
            detail_id,
            authorized=True,
            source_schema="main",
            target_schema="main",
            approved_concepts=approved_concepts,
            care_site_rule=care_site_rule,
            visit_rules=approved_visit_rules(),
        )

    def test_full_chain_loads_person_visit_detail_and_care_site(self) -> None:
        self._seed_case()
        dry_run = self._dry_run_parent()
        self.assertEqual(dry_run.source_fall_records, 1)
        self.assertEqual(dry_run.valid_visits, 1)
        self.assertEqual(dry_run.load_result.loaded_rows, 0)
        self.assertEqual(self._ids(self.visit, "visit_occurrence_id"), [])

        parent = self._load_parent()
        self.assertEqual(parent.load_result.loaded_rows, 1)
        self.assertEqual(self._ids(self.visit, "visit_occurrence_id"), [FALL_ID])

        result = self._load_detail(care_site_rule="station_then_department")
        self.assertEqual(result.valid_details, 1)
        self.assertEqual(result.pending_details, 0)
        self.assertEqual(result.load_result.loaded_rows, 1)

        inserted = self._detail_records()[0]
        self.assertEqual(inserted["visit_detail_id"], 3001)
        self.assertEqual(inserted["person_id"], PERSON_ID)
        self.assertEqual(inserted["visit_occurrence_id"], FALL_ID)
        self.assertEqual(inserted["care_site_id"], STATION_ID)
        self.assertEqual(inserted["visit_detail_type_concept_id"], 32817)

    def test_missing_parent_visit_blocks_authorized_detail_load(self) -> None:
        self._seed_case()
        with self.assertRaisesRegex(ValueError, "absent from target VISIT_OCCURRENCE"):
            self._load_detail(care_site_rule="station_then_department")
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])
        self.assertEqual(self._ids(self.visit, "visit_occurrence_id"), [])

    def test_parent_without_discharge_date_blocks_chain(self) -> None:
        self._seed_case(parent_end=None)
        dry_run = self._dry_run_parent()
        self.assertEqual(dry_run.valid_visits, 0)
        self.assertEqual(dry_run.load_result.input_rows, 0)
        with self.assertRaisesRegex(ValueError, "exactly one valid completed source visit"):
            self._load_parent()

        detail_dry_run = self._dry_run_detail()
        self.assertEqual(detail_dry_run.valid_details, 0)
        self.assertEqual(detail_dry_run.load_result.input_rows, 0)
        with self.assertRaisesRegex(ValueError, "load-ready VISIT_DETAIL row"):
            self._load_detail()
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])
        self.assertEqual(self._ids(self.visit, "visit_occurrence_id"), [])

    def test_parent_without_status_code_has_no_visit_concept(self) -> None:
        self._seed_case(status_code=None)
        dry_run = self._dry_run_parent()
        self.assertEqual(dry_run.valid_visits, 0)
        with self.assertRaisesRegex(ValueError, "exactly one valid completed source visit"):
            self._load_parent()
        self.assertEqual(self._ids(self.visit, "visit_occurrence_id"), [])

    def test_detail_outside_parent_interval_is_not_load_ready(self) -> None:
        self._seed_case(
            attendances=[
                self._attendance_row(
                    3001, datetime(2024, 3, 1, 9), datetime(2024, 3, 1, 18)
                )
            ]
        )
        self._load_parent()
        dry_run = self._dry_run_detail(approved_concepts=DETAIL_CONCEPTS)
        self.assertEqual(dry_run.valid_details, 0)
        self.assertEqual(dry_run.pending_details, 0)

        with self.assertRaisesRegex(ValueError, "load-ready VISIT_DETAIL row"):
            self._load_detail()
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])

    def test_detail_without_end_date_is_not_load_ready(self) -> None:
        self._seed_case(
            attendances=[self._attendance_row(3001, datetime(2024, 3, 1, 9), None)]
        )
        self._load_parent()
        dry_run = self._dry_run_detail(approved_concepts=DETAIL_CONCEPTS)
        self.assertEqual(dry_run.valid_details, 0)

        with self.assertRaisesRegex(ValueError, "load-ready VISIT_DETAIL row"):
            self._load_detail()
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])

    def test_detail_ending_exactly_at_parent_end_is_accepted(self) -> None:
        self._seed_case(
            attendances=[self._attendance_row(3001, datetime(2024, 3, 1, 9), PARENT_END)]
        )
        self._load_parent()
        result = self._load_detail(care_site_rule="department")
        self.assertEqual(result.valid_details, 1)
        self.assertEqual(result.load_result.loaded_rows, 1)
        inserted = self._detail_records()[0]
        self.assertEqual(inserted["care_site_id"], DEPARTMENT_ID)
        self.assertEqual(inserted["visit_detail_end_datetime"], PARENT_END)

    def test_missing_care_site_reference_blocks_authorized_detail_load(self) -> None:
        self._seed_case()
        self._load_parent()
        with self.engine.begin() as connection:
            connection.execute(self.care_site.delete())
        with self.assertRaisesRegex(ValueError, "absent from target CARE_SITE"):
            self._load_detail(care_site_rule="station_then_department")
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])

    def test_unresolvable_care_site_unit_stays_null_and_loads(self) -> None:
        self._seed_case(
            attendances=[
                self._attendance_row(
                    3001,
                    datetime(2024, 3, 1, 9),
                    datetime(2024, 3, 1, 12),
                    station_id=None,
                    department_id=None,
                )
            ]
        )
        self._load_parent()
        result = self._load_detail(care_site_rule="station_then_department")
        self.assertEqual(result.load_result.loaded_rows, 1)
        self.assertIsNone(self._detail_records()[0]["care_site_id"])

    def test_existing_target_ids_are_conflicts_not_updates(self) -> None:
        self._seed_case()
        self.assertEqual(self._load_parent().load_result.loaded_rows, 1)
        repeated_parent = self._load_parent()
        self.assertEqual(repeated_parent.load_result.existing_id_conflicts, 1)
        self.assertEqual(repeated_parent.load_result.loaded_rows, 0)

        self.assertEqual(self._load_detail().load_result.loaded_rows, 1)
        repeated_detail = self._load_detail()
        self.assertEqual(repeated_detail.load_result.existing_id_conflicts, 1)
        self.assertEqual(repeated_detail.load_result.loaded_rows, 0)
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [3001])
        self.assertEqual(self._ids(self.visit, "visit_occurrence_id"), [FALL_ID])

    def test_failed_detail_insert_rolls_back_the_whole_batch(self) -> None:
        self._seed_case()
        self._load_parent()
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_detail BEFORE INSERT ON visit_detail "
                "WHEN NEW.visit_detail_id = 3002 "
                "BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )
        frame = pd.DataFrame(
            [
                self._ready_detail_row(3001, datetime(2024, 3, 1, 9), datetime(2024, 3, 1, 12)),
                self._ready_detail_row(3002, datetime(2024, 3, 1, 13), datetime(2024, 3, 1, 16)),
            ],
            columns=OMOP_VISIT_DETAIL_COLUMNS,
        )
        with self.assertRaises(SQLAlchemyError):
            load_visit_detail(self.engine, frame, target_schema="main", execute=True)
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])
        self.assertEqual(self._ids(self.visit, "visit_occurrence_id"), [FALL_ID])

    def test_repeated_dry_run_is_stable_and_writes_nothing(self) -> None:
        self._seed_case()
        self._load_parent()
        first = self._dry_run_detail(
            approved_concepts=DETAIL_CONCEPTS,
            care_site_rule="station_then_department",
        )
        second = self._dry_run_detail(
            approved_concepts=DETAIL_CONCEPTS,
            care_site_rule="station_then_department",
        )

        self.assertTrue(first.load_result.dry_run)
        self.assertTrue(second.load_result.dry_run)
        self.assertEqual(first.valid_details, second.valid_details)
        self.assertEqual(first.pending_details, second.pending_details)
        self.assertEqual(first.load_result.input_rows, second.load_result.input_rows)
        self.assertEqual(first.load_result.valid_rows, second.load_result.valid_rows)
        self.assertEqual(first.load_result.existing_id_conflicts, 0)
        self.assertEqual(second.load_result.existing_id_conflicts, 0)
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])

    def test_detail_load_without_approval_or_authorization_is_refused(self) -> None:
        self._seed_case()
        self._load_parent()
        dry_run = self._dry_run_detail()
        self.assertEqual(dry_run.valid_details, 0)
        self.assertEqual(dry_run.pending_details, 1)

        with self.assertRaisesRegex(ValueError, "explicit authorization"):
            run_visit_detail_single_load(
                self.engine,
                3001,
                source_schema="main",
                target_schema="main",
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
        self.assertEqual(self._ids(self.detail, "visit_detail_id"), [])


if __name__ == "__main__":
    unittest.main()

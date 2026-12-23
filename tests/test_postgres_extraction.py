"""Synthetic SQLite tests for read-only PostgreSQL extraction paths."""

from datetime import date, datetime
import unittest
from unittest.mock import MagicMock

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    event,
    select,
)

from extract.person_postgres_extract import (
    PERSON_SOURCE_COLUMNS,
    extract_person_postgres,
)
from extract.postgres_utils import (
    DEFAULT_POSTGRES_ROW_LIMIT,
    read_only_connection,
    validate_extraction_limits,
)
from extract.visit_occurrence_postgres_extract import (
    extract_visit_occurrence_postgres,
)
from synthetic_visit_rules import approved_visit_rules
from run_person_postgres_etl import (
    run_person_postgres_end_to_end_dry_run,
    run_person_postgres_etl,
    run_person_postgres_single_patient_load,
)
from run_visit_occurrence_postgres_etl import run_visit_occurrence_postgres_etl


class PostgresExtractionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.patient = Table(
            "patient",
            metadata,
            Column("persnr", Integer, primary_key=True),
            Column("unselected_patient_field", String),
            schema="main",
        )
        self.natperson = Table(
            "natperson",
            metadata,
            Column("persnr", Integer, primary_key=True),
            Column("gebdat", DateTime),
            Column("geschlecht", String),
            Column("sex", Integer),
            Column("storno_datum", DateTime),
            Column("unselected_demographic_field", String),
            schema="main",
        )
        self.fall = Table(
            "fall",
            metadata,
            Column("fallid", Integer, primary_key=True),
            Column("persnr", Integer),
            Column("aufndat", DateTime),
            Column("entldat", DateTime),
            Column("falltyp", Integer),
            Column("unselected_fall_field", String),
            schema="main",
        )
        self.fall_status = Table(
            "fall_status",
            metadata,
            Column("fallid", Integer),
            Column("fallstatus", Integer),
            Column("fallstatusid", Integer),
            schema="main",
        )
        # the CS-D9 case rule reads attendances and verifies units; these stay empty here so the
        # extraction tests keep testing extraction and report no_attendance_rows for care_site_id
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
        self.person_target = Table(
            "person",
            metadata,
            *[
                Column(
                    name,
                    Integer
                    if name in integer_columns
                    else DateTime
                    if name == "birth_datetime"
                    else String,
                    primary_key=name == "person_id",
                    nullable=name not in required_columns,
                )
                for name in person_columns
            ],
            schema="main",
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                self.concept.insert(),
                [
                    {
                        "concept_id": 8507,
                        "concept_name": "MALE",
                        "domain_id": "Gender",
                        "vocabulary_id": "Gender",
                        "concept_code": "M",
                        "standard_concept": "S",
                        "valid_start_date": date(1970, 1, 1),
                        "valid_end_date": date(2099, 12, 31),
                    },
                    {
                        "concept_id": 8532,
                        "concept_name": "FEMALE",
                        "domain_id": "Gender",
                        "vocabulary_id": "Gender",
                        "concept_code": "F",
                        "standard_concept": "S",
                        "valid_start_date": date(1970, 1, 1),
                        "valid_end_date": date(2099, 12, 31),
                    },
                ],
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_person_join_selects_only_transformer_fields_and_honors_batches_and_limit(
        self,
    ) -> None:
        with self.engine.begin() as connection:
            for person_id in (1, 2, 3):
                connection.execute(
                    self.patient.insert().values(
                        persnr=person_id,
                        unselected_patient_field="synthetic",
                    )
                )
                connection.execute(
                    self.natperson.insert().values(
                        persnr=person_id,
                        gebdat=datetime(1980 + person_id, 1, 2),
                        geschlecht="M",
                        sex=1,
                        unselected_demographic_field="synthetic",
                    )
                )

        people, quality_report = run_person_postgres_etl(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
            target_schema="main",
        )

        extracted = extract_person_postgres(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
        )
        self.assertEqual(extracted.columns.tolist(), list(PERSON_SOURCE_COLUMNS))
        self.assertEqual(extracted["persnr"].tolist(), [1, 2])
        self.assertEqual(people["person_id"].tolist(), [1, 2])
        self.assertTrue(quality_report.empty)
        self.assertNotIn("unselected_patient_field", extracted.columns)
        self.assertNotIn("unselected_demographic_field", extracted.columns)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(select(self.patient.c.persnr)).scalars().all(), [1, 2, 3])

    def test_missing_in_omop_selection_filters_before_ordered_limit(self) -> None:
        with self.engine.begin() as connection:
            rows = [
                (1, datetime(1980, 1, 1), None),
                (2, None, None),
                (3, datetime(1899, 12, 31), None),
                (4, datetime(2200, 1, 1), None),
                (5, datetime(1980, 1, 1), datetime(2020, 1, 1)),
                (6, datetime(1980, 1, 1), None),
                (7, datetime(1981, 1, 1), None),
            ]
            for person_id, birth_date, cancellation_date in rows:
                connection.execute(
                    self.patient.insert().values(
                        persnr=person_id,
                        unselected_patient_field="synthetic",
                    )
                )
                connection.execute(
                    self.natperson.insert().values(
                        persnr=person_id,
                        gebdat=birth_date,
                        geschlecht="M",
                        sex=13062,
                        storno_datum=cancellation_date,
                        unselected_demographic_field="synthetic",
                    )
                )
            connection.execute(
                self.person_target.insert().values(
                    person_id=1,
                    gender_concept_id=8507,
                    year_of_birth=1970,
                    race_concept_id=0,
                    ethnicity_concept_id=0,
                    person_source_value="synthetic-existing",
                )
            )

        candidates = extract_person_postgres(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=1,
            selection_mode="missing-in-omop",
            target_schema="main",
        )
        self.assertEqual(candidates["persnr"].tolist(), [6])

        statements: list[str] = []

        def capture_statement(*args: object) -> None:
            statements.append(str(args[2]).lstrip().split(None, 1)[0].upper())

        event.listen(self.engine, "before_cursor_execute", capture_statement)
        try:
            result = run_person_postgres_end_to_end_dry_run(
                self.engine,
                source_schema="main",
                batch_size=1,
                row_limit=1,
                target_schema="main",
                selection_mode="missing-in-omop",
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", capture_statement)

        self.assertEqual(result.source_records, 1)
        self.assertEqual(result.valid_records, 1)
        self.assertEqual(result.rejected_records, 0)
        self.assertEqual(result.quality_records, 0)
        self.assertEqual(result.load_result.input_rows, 1)
        self.assertEqual(result.load_result.existing_rows, 0)
        self.assertEqual(result.load_result.valid_rows, 1)
        self.assertEqual(result.load_result.loaded_rows, 0)
        self.assertTrue(result.load_result.dry_run)
        self.assertFalse({"INSERT", "UPDATE", "DELETE"} & set(statements))

    def test_visit_extractor_can_select_one_exact_completed_fall(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.fall.insert(),
                [
                    {
                        "fallid": 601,
                        "persnr": 701,
                        "aufndat": datetime(2024, 1, 1),
                        "entldat": datetime(2024, 1, 2),
                        "falltyp": 2,
                    },
                    {
                        "fallid": 602,
                        "persnr": 702,
                        "aufndat": datetime(2024, 1, 1),
                        "entldat": datetime(2024, 1, 2),
                        "falltyp": 1,
                    },
                ],
            )
            connection.execute(
                self.fall_status.insert(),
                [
                    {"fallid": 601, "fallstatus": 11, "fallstatusid": 11},
                    {"fallid": 602, "fallstatus": 1, "fallstatusid": 1},
                ],
            )

        falls, statuses = extract_visit_occurrence_postgres(
            self.engine,
            source_schema="main",
            row_limit=1,
            selection_mode="completed",
            visit_ids=[601],
        )

        self.assertEqual(falls["fallid"].tolist(), [601])
        self.assertEqual(statuses["fallid"].tolist(), [601])

    def test_person_selection_mode_rejects_unknown_values(self) -> None:
        with self.assertRaisesRegex(ValueError, "selection_mode must be"):
            extract_person_postgres(
                self.engine,
                source_schema="main",
                selection_mode="unknown",  # type: ignore[arg-type]
            )

    def test_end_to_end_dry_run_checks_target_ids_without_executing_writes(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.patient.insert(),
                [
                    {"persnr": 1, "unselected_patient_field": "synthetic"},
                    {"persnr": 2, "unselected_patient_field": "synthetic"},
                ],
            )
            connection.execute(
                self.natperson.insert(),
                [
                    {
                        "persnr": 1,
                        "gebdat": datetime(1980, 1, 2),
                        "geschlecht": "M",
                        "sex": 13062,
                        "storno_datum": None,
                    },
                    {
                        "persnr": 2,
                        "gebdat": datetime(1981, 2, 3),
                        "geschlecht": "W",
                        "sex": 13061,
                        "storno_datum": None,
                    },
                ],
            )
            connection.execute(
                self.person_target.insert().values(
                    person_id=1,
                    gender_concept_id=8507,
                    year_of_birth=1970,
                    race_concept_id=0,
                    ethnicity_concept_id=0,
                    person_source_value="unrelated-synthetic-record",
                )
            )

        statements: list[str] = []

        def capture_statement(*args: object) -> None:
            statements.append(str(args[2]).lstrip().split(None, 1)[0].upper())

        event.listen(self.engine, "before_cursor_execute", capture_statement)
        try:
            result = run_person_postgres_end_to_end_dry_run(
                self.engine,
                source_schema="main",
                batch_size=1,
                row_limit=2,
                target_schema="main",
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", capture_statement)

        self.assertEqual(result.source_records, 2)
        self.assertEqual(result.valid_records, 2)
        self.assertEqual(result.rejected_records, 0)
        self.assertEqual(result.quality_records, 0)
        self.assertEqual(result.load_result.input_rows, 2)
        self.assertEqual(result.load_result.existing_rows, 1)
        self.assertEqual(result.load_result.valid_rows, 2)
        self.assertEqual(result.load_result.loaded_rows, 0)
        self.assertTrue(result.load_result.dry_run)
        self.assertFalse({"INSERT", "UPDATE", "DELETE"} & set(statements))
        with self.engine.connect() as connection:
            existing = connection.execute(
                select(
                    self.person_target.c.person_id,
                    self.person_target.c.year_of_birth,
                    self.person_target.c.person_source_value,
                )
            ).one()
        self.assertEqual(existing.person_id, 1)
        self.assertEqual(existing.year_of_birth, 1970)
        self.assertEqual(existing.person_source_value, "unrelated-synthetic-record")

    def test_end_to_end_dry_run_rejects_limits_over_50(self) -> None:
        with self.assertRaisesRegex(ValueError, "between 1 and 50"):
            run_person_postgres_end_to_end_dry_run(
                self.engine,
                source_schema="main",
                row_limit=51,
                target_schema="main",
            )

    def test_authorized_single_patient_load_inserts_exactly_the_selected_person(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.patient.insert().values(
                    persnr=501,
                    unselected_patient_field="synthetic",
                )
            )
            connection.execute(
                self.natperson.insert().values(
                    persnr=501,
                    gebdat=datetime(1980, 1, 2),
                    geschlecht="M",
                    sex=13062,
                    storno_datum=None,
                )
            )

        with self.assertRaisesRegex(ValueError, "explicit authorization"):
            run_person_postgres_single_patient_load(
                self.engine,
                501,
                source_schema="main",
                target_schema="main",
                execute=True,
            )

        result = run_person_postgres_single_patient_load(
            self.engine,
            501,
            source_schema="main",
            target_schema="main",
            authorized=True,
            execute=True,
        )
        self.assertEqual(result.source_records, 1)
        self.assertEqual(result.valid_records, 1)
        self.assertEqual(result.load_result.loaded_rows, 1)
        with self.engine.connect() as connection:
            ids = connection.execute(select(self.person_target.c.person_id)).scalars().all()
        self.assertEqual(ids, [501])

    def test_visit_extract_uses_fallstatus_not_fallstatusid_and_preserves_rules(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.fall.insert(),
                [
                    {
                        "fallid": 101,
                        "persnr": 501,
                        "aufndat": datetime(2024, 1, 1, 8),
                        "entldat": datetime(2024, 1, 1, 9),
                        "falltyp": 2,
                        "unselected_fall_field": "synthetic",
                    },
                    {
                        "fallid": 102,
                        "persnr": 502,
                        "aufndat": datetime(2024, 1, 2, 8),
                        "entldat": datetime(2024, 1, 2, 9),
                        "falltyp": 2,
                        "unselected_fall_field": None,
                    },
                    {
                        "fallid": 103,
                        "persnr": 503,
                        "aufndat": datetime(2024, 1, 3, 8),
                        "entldat": datetime(2024, 1, 3, 9),
                        "falltyp": 2,
                        "unselected_fall_field": None,
                    },
                ],
            )
            connection.execute(
                self.fall_status.insert(),
                [
                    {"fallid": 101, "fallstatus": 1, "fallstatusid": 11},
                    {"fallid": 101, "fallstatus": 11, "fallstatusid": 1},
                    {"fallid": 102, "fallstatus": 1, "fallstatusid": 11},
                    {"fallid": 103, "fallstatus": 11, "fallstatusid": 1},
                ],
            )

        falls, statuses = extract_visit_occurrence_postgres(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
        )
        visits, _ = run_visit_occurrence_postgres_etl(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
            rules=approved_visit_rules(),
        )

        self.assertEqual(falls["fallid"].tolist(), [101, 102])
        self.assertEqual(statuses.columns.tolist(), ["fallid", "fallstatusid"])
        self.assertEqual(
            sorted(statuses["fallstatusid"].tolist()),
            [1, 1, 11],
        )
        self.assertEqual(visits["visit_occurrence_id"].tolist(), [101, 102])
        self.assertEqual(visits["visit_concept_id"].tolist(), [9201, 9202])

    def test_visit_selection_modes_filter_before_limit_only_in_completed_mode(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.fall.insert(),
                [
                    {
                        "fallid": 100,
                        "persnr": 500,
                        "aufndat": datetime(2024, 1, 1, 8),
                        "entldat": datetime(2024, 1, 1, 9),
                        "falltyp": 1,
                        "unselected_fall_field": None,
                    },
                    {
                        "fallid": 101,
                        "persnr": 501,
                        "aufndat": datetime(2024, 1, 2, 8),
                        "entldat": datetime(2024, 1, 2, 9),
                        "falltyp": 2,
                        "unselected_fall_field": None,
                    },
                    {
                        "fallid": 102,
                        "persnr": 502,
                        "aufndat": datetime(2024, 1, 3, 8),
                        "entldat": datetime(2024, 1, 3, 9),
                        "falltyp": 2,
                        "unselected_fall_field": None,
                    },
                ],
            )
            connection.execute(
                self.fall_status.insert(),
                [
                    {"fallid": 100, "fallstatus": 11, "fallstatusid": 11},
                    {"fallid": 101, "fallstatus": 11, "fallstatusid": 11},
                    {"fallid": 102, "fallstatus": 1, "fallstatusid": 1},
                ],
            )

        default_falls, _ = extract_visit_occurrence_postgres(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
        )
        completed_falls, _ = extract_visit_occurrence_postgres(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
            selection_mode="completed",
        )
        all_falls, _ = extract_visit_occurrence_postgres(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
            selection_mode="all",
        )
        all_visits, quality_records = run_visit_occurrence_postgres_etl(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
            selection_mode="all",
            rules=approved_visit_rules(),
        )

        self.assertEqual(default_falls["fallid"].tolist(), [101, 102])
        self.assertEqual(completed_falls["fallid"].tolist(), [101, 102])
        self.assertEqual(all_falls["fallid"].tolist(), [100, 101])
        self.assertEqual(all_visits["visit_occurrence_id"].tolist(), [101])
        self.assertEqual(
            quality_records["record_status"].tolist(),
            ["excluded", "included"],
        )

    def test_default_row_limit_and_invalid_extraction_limits(self) -> None:
        self.assertEqual(DEFAULT_POSTGRES_ROW_LIMIT, 50)
        with self.assertRaisesRegex(ValueError, "batch_size"):
            validate_extraction_limits(batch_size=0, row_limit=10)
        with self.assertRaisesRegex(ValueError, "row_limit"):
            validate_extraction_limits(batch_size=10, row_limit=0)

    def test_postgresql_transaction_is_explicitly_read_only(self) -> None:
        engine = MagicMock()
        connection = MagicMock()
        connection.dialect.name = "postgresql"
        engine.connect.return_value.__enter__.return_value = connection

        with read_only_connection(engine) as extracted_connection:
            self.assertIs(extracted_connection, connection)

        self.assertEqual(
            [call.args[0] for call in connection.exec_driver_sql.call_args_list],
            ["SET TRANSACTION READ ONLY", "SET LOCAL cursor_tuple_fraction = 1.0"],
        )

    def test_non_postgres_connection_skips_postgres_only_pragmas(self) -> None:
        engine = MagicMock()
        connection = MagicMock()
        connection.dialect.name = "sqlite"
        engine.connect.return_value.__enter__.return_value = connection

        with read_only_connection(engine):
            pass

        connection.exec_driver_sql.assert_not_called()


if __name__ == "__main__":
    unittest.main()

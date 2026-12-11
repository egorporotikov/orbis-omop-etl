"""Synthetic SQLite tests for read-only PostgreSQL extraction paths."""

from datetime import datetime
import unittest
from unittest.mock import MagicMock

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
from run_person_postgres_etl import run_person_postgres_etl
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
        metadata.create_all(self.engine)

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
        )

        extracted = extract_person_postgres(
            self.engine,
            source_schema="main",
            batch_size=1,
            row_limit=2,
        )
        self.assertEqual(extracted.columns.tolist(), list(PERSON_SOURCE_COLUMNS))
        self.assertEqual(extracted["persnr"].tolist(), [1, 2])
        self.assertEqual(people["person_id"].tolist(), ["1", "2"])
        self.assertTrue(quality_report.empty)
        self.assertNotIn("unselected_patient_field", extracted.columns)
        self.assertNotIn("unselected_demographic_field", extracted.columns)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(select(self.patient.c.persnr)).scalars().all(), [1, 2, 3])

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

        connection.exec_driver_sql.assert_called_once_with("SET TRANSACTION READ ONLY")


if __name__ == "__main__":
    unittest.main()

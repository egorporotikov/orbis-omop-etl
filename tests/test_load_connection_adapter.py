"""Transaction-adapter tests: each guarded loader on an EXTERNAL connection.

The external mode (``connection=...``) must keep every guard on the code path, never commit on
its own and never overwrite: commit/rollback belong to the outer transaction. File-backed
SQLite so the nested read connections are real. The CONDITION adapter runs through the
single-patient write suite (it shares the same seam); here PERSON, VISIT_OCCURRENCE and
VISIT_DETAIL are exercised directly.
"""

import tempfile
from pathlib import Path
import unittest

import pandas as pd
from sqlalchemy import select

from single_patient_harness import (
    DETAIL_ID,
    FALL_ID,
    PERSON_ID,
    SinglePatientFixtureMixin,
)
from load.person_load import load_person
from load.visit_detail_load import load_visit_detail
from load.visit_occurrence_load import load_visit_occurrence
from transform.person_transform import OMOP_PERSON_COLUMNS
from transform.visit_detail_transform import OMOP_VISIT_DETAIL_COLUMNS
from transform.visit_occurrence_transform import OMOP_VISIT_OCCURRENCE_COLUMNS


class LoaderConnectionAdapterTests(SinglePatientFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        self.adapter_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.adapter_tmp.cleanup)
        self.DATABASE_URL = f"sqlite:///{Path(self.adapter_tmp.name) / 'adapter.db'}"
        super().setUp()

    def test_person_adapter_rolls_back_with_outer_transaction(self) -> None:
        frame = pd.DataFrame([self._person_row(777)], columns=OMOP_PERSON_COLUMNS)
        with self.engine.connect() as connection:
            transaction = connection.begin()
            result = load_person(
                self.engine, frame, "main", execute=True, connection=connection
            )
            self.assertEqual(result.loaded_rows, 1)
            self.assertEqual(result.dry_run, False)
            self.assertEqual(self._person_count(connection), 1)
            transaction.rollback()
        self.assertEqual(self._count(self.person), 0)

    def test_person_adapter_existing_id_is_conflict_not_update(self) -> None:
        self._seed_target(person=True, visit=False)
        frame = pd.DataFrame([self._person_row(PERSON_ID)], columns=OMOP_PERSON_COLUMNS)
        with self.engine.connect() as connection:
            transaction = connection.begin()
            result = load_person(
                self.engine, frame, "main", execute=True, connection=connection
            )
            self.assertEqual(result.existing_rows, 1)
            self.assertEqual(result.loaded_rows, 0)
            transaction.commit()
        self.assertEqual(self._count(self.person), 1)

    def test_visit_adapter_rolls_back_with_outer_transaction(self) -> None:
        self._seed_target(person=True, visit=False)
        frame = pd.DataFrame(
            [self._visit_row(FALL_ID + 50, PERSON_ID)], columns=OMOP_VISIT_OCCURRENCE_COLUMNS
        )
        with self.engine.connect() as connection:
            transaction = connection.begin()
            result = load_visit_occurrence(
                self.engine, frame, target_schema="main", execute=True, connection=connection
            )
            self.assertEqual(result.loaded_rows, 1)
            self.assertEqual(self._table_count(connection, self.visit), 1)
            transaction.rollback()
        self.assertEqual(self._count(self.visit), 0)

    def test_visit_adapter_existing_id_is_conflict_not_update(self) -> None:
        self._seed_target(person=True, visit=True)
        frame = pd.DataFrame(
            [self._visit_row(FALL_ID, PERSON_ID)], columns=OMOP_VISIT_OCCURRENCE_COLUMNS
        )
        with self.engine.connect() as connection:
            result = load_visit_occurrence(
                self.engine, frame, target_schema="main", execute=True, connection=connection
            )
            self.assertEqual(result.existing_id_conflicts, 1)
            self.assertEqual(result.loaded_rows, 0)
        self.assertEqual(self._count(self.visit), 1)

    def test_detail_adapter_rolls_back_with_outer_transaction(self) -> None:
        self._seed_target(person=True, visit=True)
        frame = pd.DataFrame(
            [self._detail_row(DETAIL_ID, FALL_ID, PERSON_ID)],
            columns=OMOP_VISIT_DETAIL_COLUMNS,
        )
        with self.engine.connect() as connection:
            transaction = connection.begin()
            result = load_visit_detail(
                self.engine, frame, target_schema="main", execute=True, connection=connection
            )
            self.assertEqual(result.loaded_rows, 1)
            transaction.rollback()
        self.assertEqual(self._count(self.detail), 0)

    def test_detail_adapter_keeps_parent_guard_on_external_connection(self) -> None:
        self._seed_target(person=True, visit=False)
        frame = pd.DataFrame(
            [self._detail_row(DETAIL_ID, FALL_ID, PERSON_ID)],
            columns=OMOP_VISIT_DETAIL_COLUMNS,
        )
        with self.engine.connect() as connection:
            transaction = connection.begin()
            with self.assertRaisesRegex(ValueError, "absent from target VISIT_OCCURRENCE"):
                load_visit_detail(
                    self.engine, frame, target_schema="main", execute=True,
                    connection=connection,
                )
            transaction.rollback()
        self.assertEqual(self._count(self.detail), 0)

    def test_external_connection_dry_run_inserts_nothing(self) -> None:
        self._seed_target(person=True, visit=False)
        frame = pd.DataFrame(
            [self._visit_row(FALL_ID + 60, PERSON_ID)], columns=OMOP_VISIT_OCCURRENCE_COLUMNS
        )
        with self.engine.connect() as connection:
            result = load_visit_occurrence(
                self.engine, frame, target_schema="main", execute=False, connection=connection
            )
            self.assertTrue(result.dry_run)
            self.assertEqual(result.loaded_rows, 0)
        self.assertEqual(self._count(self.visit), 0)

    def _person_count(self, connection) -> int:
        return len(connection.execute(select(self.person)).all())

    def _table_count(self, connection, table) -> int:
        return len(connection.execute(select(table)).all())


if __name__ == "__main__":
    unittest.main()

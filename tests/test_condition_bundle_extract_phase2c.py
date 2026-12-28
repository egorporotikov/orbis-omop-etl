"""Phase 2C tests: the two CTE bundle extractors must equal the four original extractors.

Synthetic SQLite through the shared CONDITION fixture; no real schema, no network. The
SQLite path runs without the PostgreSQL-only MATERIALIZED keyword (dialect-guarded).
"""

from datetime import datetime
import tempfile
from pathlib import Path
import unittest

from sqlalchemy import create_engine, insert
from sqlalchemy.pool import NullPool

import extract.condition_occurrence_postgres_extract as bundle_module
from extract.condition_occurrence_postgres_extract import (
    extract_condition_case_windows,
    extract_condition_cases,
    extract_condition_cases_with_windows,
    extract_condition_classifications,
    extract_condition_diagnoses,
    extract_condition_diagnosis_classifications,
    split_diagnosis_classification_bundle,
)
from extract.postgres_utils import read_only_connection
from synthetic_condition_db import SOURCE_TABLES, TARGET_TABLES, build_tables
import pandas as pd


def _compare(old, new, sort_col):
    if list(old.columns) != list(new.columns):
        raise AssertionError(f"columns differ: {list(old.columns)} vs {list(new.columns)}")
    if old.empty and new.empty:
        return
    a = old.sort_values(sort_col, kind="mergesort").reset_index(drop=True).astype(object)
    b = new.sort_values(sort_col, kind="mergesort").reset_index(drop=True).astype(object)
    if not a.equals(b):
        raise AssertionError(f"frames differ for {sort_col}:\n{a}\nvs\n{b}")


class BundleEquivalenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = create_engine(
            f"sqlite:///{Path(self.tmp.name) / 'bundle.db'}", poolclass=NullPool
        )
        self.addCleanup(self.engine.dispose)
        from sqlalchemy import MetaData

        metadata = MetaData()
        self.tables = build_tables(metadata)
        metadata.create_all(self.engine)
        self._seed()

    def _seed(self):
        t = self.tables
        with self.engine.begin() as connection:
            connection.execute(t["fall"].insert(), [
                # patient 1: two cases + one case without any diagnosis
                {"fallid": 100, "persnr": 1, "falltyp": 2, "aufndat": datetime(2024, 3, 1), "entldat": datetime(2024, 3, 5)},
                {"fallid": 101, "persnr": 1, "falltyp": 2, "aufndat": datetime(2024, 6, 1), "entldat": None},
                {"fallid": 102, "persnr": 1, "falltyp": 1, "aufndat": None, "entldat": None},
                # patient 2: one case, no diagnoses at all
                {"fallid": 200, "persnr": 2, "falltyp": 2, "aufndat": datetime(2024, 1, 1), "entldat": datetime(2024, 1, 2)},
            ])
            connection.execute(t["fall_status"].insert(), [
                {"fallstatusid": 1, "fallid": 100, "fallstatus": 11, "stornoartid": None},
                {"fallstatusid": 2, "fallid": 101, "fallstatus": 11, "stornoartid": 9},
                {"fallstatusid": 3, "fallid": 200, "fallstatus": 1, "stornoartid": None},
            ])
            connection.execute(t["diagnosen"].insert(), [
                {"diagnoseid": 10, "diagnr": "A01.0", "diagtypid": 43, "diagbez": "Title", "diagkurz": "T"},
                {"diagnoseid": 11, "diagnr": "B99*", "diagtypid": 21, "diagbez": None, "diagkurz": None},
            ])
            connection.execute(t["fall_diagnosen"].insert(), [
                {"falldiagnosenid": 1000, "fallid": 100, "diagnoseid": 10, "sekdiagnoseid": None,
                 "sekfremddiagid": None, "zuord": 1, "hauskatalog": "N"},
                {"falldiagnosenid": 1001, "fallid": 101, "diagnoseid": 11, "sekdiagnoseid": 9,
                 "sekfremddiagid": None, "zuord": None, "hauskatalog": None},
            ])
            connection.execute(t["fall_diag_arten"].insert(), [
                # fd 1000: two classifications - one NULLs, one with a real translated case ref
                {"falldiagartid": 500, "fall_diagnosenid": 1000, "diagartid": 2,
                 "diagnosistype": None, "hauptneben": "H", "feststdatum": datetime(2024, 3, 2),
                 "verdacht": None, "stornoartid": None, "todesursache": None,
                 "gueltig_bis": None, "oebeneid": 7, "fall_ambuid": 0, "diacosid": None,
                 "fremddiagid": None, "fallid_trans": 100},
                {"falldiagartid": 501, "fall_diagnosenid": 1000, "diagartid": 5,
                 "diagnosistype": None, "hauptneben": "N", "feststdatum": None,
                 "verdacht": None, "stornoartid": 3, "todesursache": None,
                 "gueltig_bis": datetime(2025, 1, 1), "oebeneid": None, "fall_ambuid": None,
                 "diacosid": None, "fremddiagid": None, "fallid_trans": None},
                # fd 1001 has NO classification rows -> LEFT JOIN NULL semantics
            ])
        with self.engine.begin() as connection:
            person_values = {c.name: None for c in t["person"].columns}
            person_values["person_id"] = 1
            connection.execute(t["person"].insert().values(**person_values))
            visit_values = {c.name: None for c in t["visit_occurrence"].columns}
            visit_values.update({"visit_occurrence_id": 100, "person_id": 1})
            connection.execute(t["visit_occurrence"].insert().values(**visit_values))
            cs_values = {c.name: None for c in t["care_site"].columns}
            cs_values["care_site_id"] = 7
            if "care_site_name" in cs_values:
                cs_values["care_site_name"] = "X"
            connection.execute(t["care_site"].insert().values(**cs_values))

    def _old(self, connection, pid):
        kwargs = dict(source_schema="main", target_schema="main", person_ids=[pid], batch_size=100)
        cases = extract_condition_cases(connection, **kwargs)
        diag = extract_condition_diagnoses(connection, source_schema="main", person_ids=[pid], batch_size=100)
        cls = extract_condition_classifications(connection, target_schema="main", person_ids=[pid], batch_size=100, source_schema="main")
        win = extract_condition_case_windows(connection, source_schema="main", person_ids=[pid], batch_size=100)
        return cases, diag, cls, win

    def _new(self, connection, pid):
        kwargs = dict(source_schema="main", target_schema="main", person_ids=[pid], batch_size=100)
        cases, win = extract_condition_cases_with_windows(connection, **kwargs)
        diag, cls = extract_condition_diagnosis_classifications(connection, **kwargs)
        return cases, diag, cls, win

    def test_every_frame_matches_the_original_extractors(self):
        for pid in (1, 2):
            with read_only_connection(self.engine) as connection:
                old = self._old(connection, pid)
            with read_only_connection(self.engine) as connection:
                new = self._new(connection, pid)
            for label, o, n, col in zip(
                ("cases", "diagnoses", "classifications", "windows"),
                old, new, ("case_id", "diagnosis_key", "classification_key", "case_id"),
            ):
                with self.subTest(pid=pid, frame=label):
                    _compare(o, n, col)

    def test_left_join_null_and_status_semantics_present(self):
        with read_only_connection(self.engine) as connection:
            cases, diag, cls, win = self._new(connection, 1)
        self.assertEqual(len(cases), 3)
        self.assertEqual(len(diag), 2)
        self.assertEqual(len(cls), 2)  # fd 1001 without classification: no row (INNER semantics kept)
        self.assertTrue(bool(cases.set_index("case_id").loc[101, "case_end_present"]) is False)
        # fall 101 status is storno'ed -> not classifiable
        self.assertFalse(bool(cases.set_index("case_id").loc[101, "case_status_classifiable"]))
        self.assertTrue(bool(cases.set_index("case_id").loc[100, "case_status_classifiable"]))
        row = cls.set_index("classification_key").loc[501]
        self.assertIsNone(row["determined_at"])
        self.assertTrue(bool(row["validity_closed"]))
        self.assertTrue(bool(row["case_reference_missing"]))  # fallid_trans NULL -> no ft row

    def test_empty_person_selection_matches(self):
        with read_only_connection(self.engine) as connection:
            o_cases = extract_condition_cases(connection, source_schema="main", target_schema="main", person_ids=[], batch_size=100)
            o_win = extract_condition_case_windows(connection, source_schema="main", person_ids=[], batch_size=100)
            n_cases, n_win = extract_condition_cases_with_windows(
                connection, source_schema="main", target_schema="main", person_ids=[], batch_size=100
            )
        self.assertTrue(o_cases.empty and n_cases.empty)
        _compare(o_win, n_win, "case_id")
        with read_only_connection(self.engine) as connection:
            o_diag = extract_condition_diagnoses(connection, source_schema="main", person_ids=[], batch_size=100)
            o_cls = extract_condition_classifications(connection, source_schema="main", target_schema="main", person_ids=[], batch_size=100)
            n_diag, n_cls = extract_condition_diagnosis_classifications(
                connection, source_schema="main", target_schema="main", person_ids=[], batch_size=100
            )
        self.assertTrue(o_diag.empty and n_diag.empty and o_cls.empty and n_cls.empty)

    def test_sqlite_uses_no_materialized_keyword(self):
        with self.engine.connect() as connection:
            self.assertEqual(bundle_module._materialize_keyword(connection), "")

    def test_postgres_dialect_adds_materialized(self):
        class _Fake:
            class dialect:
                name = "postgresql"

        self.assertEqual(bundle_module._materialize_keyword(_Fake()), "MATERIALIZED ")

    def test_splitter_caps_and_empty_handling(self):
        empty_diag, empty_cls = split_diagnosis_classification_bundle(pd.DataFrame())
        self.assertTrue(empty_diag.empty and empty_cls.empty)
        self.assertEqual(list(empty_cls.columns)[0], "classification_key")
        row = {c: 1 for c in bundle_module._DIAGNOSIS_BUNDLE_COLUMNS}
        row.update({c: 1 for c in bundle_module._CLASSIFICATION_BUNDLE_COLUMNS})
        frame = pd.DataFrame([row, {**row, "classification_key": 2, "diagnosis_key": 2}])
        with self.assertRaises(ValueError):
            split_diagnosis_classification_bundle(frame, max_classification_rows=1)


if __name__ == "__main__":
    unittest.main()

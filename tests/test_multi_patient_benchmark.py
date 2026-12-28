"""Synthetic offline tests for the read-only multi-patient benchmark runner.

The benchmark re-runs the UNCHANGED single-patient dry run per patient; these tests pin the
deterministic cohort selection, the aggregate metric math, the failure accounting and the
read-only/PII guards. File-backed SQLite via the shared harness; no real schema, network,
``.env`` or dev_omop access.
"""

from datetime import datetime
import logging
from pathlib import Path
import re
import tempfile
import unittest

from sqlalchemy import insert

from single_patient_harness import (
    PERSON_ID,
    SYNTHETIC_DETAIL_APPROVAL,
    SinglePatientFixtureMixin,
)
import run_multi_patient_omop_benchmark as bench

_ROOT = Path(__file__).resolve().parent.parent

WRITE_MARKERS = (
    "INSERT INTO",
    "DELETE FROM",
    "MERGE INTO",
    'add_argument("--execute',
    'add_argument("--authorize',
    "load_person(",
    "load_visit_occurrence(",
    "load_visit_detail(",
    "load_condition_occurrence(",
)


class MultiPatientBenchmarkTests(SinglePatientFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        self.bench_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.bench_tmp.cleanup)
        self.DATABASE_URL = f"sqlite:///{Path(self.bench_tmp.name) / 'bench.db'}"
        super().setUp()

    def _shared(self):
        return {
            "visit_rules": self._visit_rules(),
            "approved_detail_concepts": SYNTHETIC_DETAIL_APPROVAL,
            "condition_config": self.approved_condition_config(),
            "condition_concepts": None,
            "condition_resolver": self._resolver(),
            "concept_lookup": None,
            "catalog_years": {43: 2024, 21: 2004},
            "as_of": __import__("datetime").date(2026, 12, 23),
        }

    def _resolver(self):
        from single_patient_harness import stub_resolver

        return stub_resolver()

    def _run(self, **overrides):
        values = {
            "limit": 10,
            "source_schema": "main",
            "target_schema": "main",
            "batch_size": 100,
            "care_site_rule": "none",
            "shared_services": self._shared(),
        }
        values.update(overrides)
        return bench.run_multi_patient_benchmark(self.engine, **values)

    def _seed_completed_patient(self, person_id, fall_id) -> None:
        with self.engine.begin() as connection:
            connection.execute(self.patient.insert().values(persnr=person_id))
            connection.execute(
                self.fall.insert().values(
                    fallid=fall_id,
                    persnr=person_id,
                    aufndat=datetime(2024, 1, 1),
                    entldat=datetime(2024, 1, 5),
                    falltyp=2,
                )
            )
            connection.execute(
                self.person.insert().values(self._person_row(person_id))
            )

    def test_selection_is_deterministic_and_eligibility_gated(self) -> None:
        self._seed_completed_patient(777, 7001)
        self._seed_completed_patient(101, 7002)
        # an ORBIS patient without an approved target person row is NOT benchmark-eligible
        with self.engine.begin() as connection:
            connection.execute(self.patient.insert().values(persnr=103))
            connection.execute(
                self.fall.insert().values(
                    fallid=7003, persnr=103, aufndat=datetime(2024, 2, 1),
                    entldat=datetime(2024, 2, 2), falltyp=2,
                )
            )
            # an open case does not qualify either
            connection.execute(self.patient.insert().values(persnr=105))
            connection.execute(
                self.fall.insert().values(
                    fallid=7004, persnr=105, aufndat=datetime(2024, 3, 1),
                    entldat=None, falltyp=1,
                )
            )
        first = bench.select_benchmark_patients(
            self.engine, source_schema="main", target_schema="main", limit=10, batch_size=50
        )
        second = bench.select_benchmark_patients(
            self.engine, source_schema="main", target_schema="main", limit=10, batch_size=50
        )
        self.assertEqual(first, [101, 777])
        self.assertEqual(first, second)
        limited = bench.select_benchmark_patients(
            self.engine, source_schema="main", target_schema="main", limit=1, batch_size=50
        )
        self.assertEqual(limited, [101])

    def test_limit_is_validated_and_capped(self) -> None:
        for bad in (0, -1, bench.MAX_BENCHMARK_PATIENTS + 1):
            with self.assertRaises(ValueError):
                bench.validate_benchmark_limit(bad)
        with self.assertRaises(ValueError):
            self._run(limit=bench.MAX_BENCHMARK_PATIENTS + 1, patient_ids=[])
        self.assertEqual(bench.MAX_BENCHMARK_PATIENTS, 1000)

    def test_benchmark_aggregates_one_patient_end_to_end(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        metrics = self._run(patient_ids=[PERSON_ID])
        self.assertEqual(metrics["patients_selected"], 1)
        self.assertEqual(metrics["patients_processed"], 1)
        self.assertEqual(metrics["dry_run_success"], 1)
        self.assertEqual(metrics["dry_run_failed"], 0)
        self.assertEqual(metrics["visit_occurrence"]["already_in_target"], 1)
        self.assertEqual(metrics["visit_detail"]["load_ready"], 1)
        # the harness seeds no ORBIS diagnosis rows, so the production extraction path (no
        # condition_frames DI in the benchmark) legitimately finds 0 classifications
        self.assertEqual(metrics["condition_occurrence"]["load_ready"], 0)

    def test_metric_totals_sum_across_patients(self) -> None:
        class FakeTable:
            def __init__(self, buckets):
                self.buckets = buckets

        reports = [
            {
                "stage_errors": {},
                "tables": {
                    "person": FakeTable({"already_in_target": 1}),
                    "visit_occurrence": FakeTable({"load_ready": 2}),
                    "visit_detail": FakeTable({"load_ready": 3, "pending": 1}),
                    "condition_occurrence": FakeTable({"load_ready": 1, "excluded": 4}),
                },
                "visit_care_site_states": {"first_valid_station": 2, "no_care_site": 1},
                "deduplication": {"selected": 1, "superseded": 2, "grandfathered": 4},
            },
            {
                "stage_errors": {},
                "tables": {
                    "visit_detail": FakeTable({"pending": 2}),
                    "condition_occurrence": FakeTable({"pending": 5}),
                },
                "visit_care_site_states": {"first_valid_station": 1},
                "deduplication": {"grandfathered": 1},
            },
        ]
        queue = list(reports)
        metrics = self._run(patient_ids=[1, 2], run_patient=lambda _pid: queue.pop(0))
        self.assertEqual(metrics["visit_detail"]["load_ready"], 3)
        self.assertEqual(metrics["visit_detail"]["pending"], 3)
        self.assertEqual(metrics["condition_occurrence"]["pending"], 5)
        self.assertEqual(metrics["condition_occurrence"]["excluded"], 4)
        self.assertEqual(metrics["deduplication"]["grandfathered"], 5)
        self.assertEqual(metrics["care_site"]["state_counts"]["first_valid_station"], 3)
        self.assertEqual(metrics["care_site"]["cases_total"], 4)
        self.assertEqual(metrics["dry_run_success"], 2)
        for key in ("total_seconds", "mean", "p50", "p95", "max"):
            self.assertIn(key, metrics["runtime"])
        self.assertGreaterEqual(metrics["runtime"]["total_seconds"], 0.0)

    def test_stage_failure_and_raised_errors_are_counted_not_fatal(self) -> None:
        def failing(person_id):
            if person_id == 1:
                raise ValueError("synthetic patient failure")
            return {"stage_errors": {"condition_occurrence": "X"}, "tables": {}}

        metrics = self._run(patient_ids=[1, 2, 3], run_patient=failing)
        self.assertEqual(metrics["patients_processed"], 2)
        self.assertEqual(metrics["dry_run_failed"], 3)  # 1 raised + 2 stage-error reports
        self.assertEqual(metrics["dry_run_success"], 0)
        self.assertEqual(metrics["failed_stages"]["ValueError"], 1)
        self.assertEqual(metrics["failed_stages"]["condition_occurrence"], 2)
        self.assertGreaterEqual(metrics["runtime"]["max"], 0.0)

    def test_empty_cohort_is_reported_without_failing(self) -> None:
        metrics = self._run(patient_ids=[])
        self.assertEqual(metrics["patients_selected"], 0)
        self.assertEqual(metrics["patients_processed"], 0)

    def test_logs_carry_no_patient_identifier_or_source_code(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        with self.assertLogs(level="INFO") as captured:
            self._run(patient_ids=[PERSON_ID])
        joined = "\n".join(captured.output)
        self.assertIn("MULTI_PATIENT BENCHMARK summary", joined)
        self.assertNotIn(str(PERSON_ID), joined)
        self.assertNotIn("A01.0", joined)


class BenchmarkSourceGuardTests(unittest.TestCase):
    def test_benchmark_runner_is_read_only_and_bulk_free(self) -> None:
        source = (_ROOT / "run_multi_patient_omop_benchmark.py").read_text(encoding="utf-8")
        for marker in WRITE_MARKERS:
            self.assertNotIn(marker, source)
        self.assertNotRegex(source, re.compile(r"\bUPDATE\s+\"?[A-Za-z_.]+\"?\s+SET\b"))
        self.assertIn("read_only_connection", source)
        self.assertIn("MAX_BENCHMARK_PATIENTS = 1_000", source)
        flags = {
            option
            for action in bench.build_parser()._actions
            for option in action.option_strings
        }
        self.assertEqual(
            flags,
            {"-h", "--help", "--limit", "--source-schema", "--target-schema",
             "--batch-size", "--care-site-rule"},
        )


if __name__ == "__main__":
    unittest.main()

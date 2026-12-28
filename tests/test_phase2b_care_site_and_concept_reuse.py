"""Phase 2B tests: per-run CS-D9 reuse and per-run approved-condition-concept reuse.

Synthetic file-backed SQLite through the shared single-patient harness only; no real
schema, no network, no .env. These reuse paths exist inside ONE run invocation only:
this file also guards that they are not module globals and not used by the write path.
"""

import inspect
from pathlib import Path
import tempfile
import unittest

from single_patient_harness import SinglePatientFixtureMixin
import run_single_patient_omop_load as runner


class _Counting:
    def __init__(self, module, name):
        self.module = module
        self.name = name
        self.original = getattr(module, name)
        self.calls = 0
        self.last_result = None

    def __enter__(self):
        counting = self

        def wrapper(*args, **kwargs):
            counting.calls += 1
            counting.last_result = counting.original(*args, **kwargs)
            return counting.last_result

        setattr(self.module, self.name, wrapper)
        return self

    def __exit__(self, *exc):
        setattr(self.module, self.name, self.original)
        return False


class CareSiteReuseTests(SinglePatientFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.DATABASE_URL = f"sqlite:///{Path(self.tmp.name) / 'p2b.db'}"
        super().setUp()

    def test_one_resolution_per_dry_run(self):
        with _Counting(runner, "resolve_visit_occurrence_care_site_units") as counter:
            report = self._run()
        self.assertEqual(counter.calls, 1)
        self.assertEqual(report["stages"]["care_site"], "ok")
        self.assertIn("care_site", report)

    def test_report_identical_with_and_without_reuse(self):
        plain = self._run()
        with _Counting(runner, "resolve_visit_occurrence_care_site_units"):
            reused = self._run()
        self.assertEqual(
            plain["care_site"], reused["care_site"]
        )
        self.assertEqual(
            plain["visit_care_site_states"], reused["visit_care_site_states"]
        )

    def test_stage_without_cache_still_resolves_on_its_own(self):
        context = runner.RunContext(
            source_schema="main", target_schema="main", batch_size=100,
            care_site_rule="none",
        )
        with _Counting(runner, "resolve_visit_occurrence_care_site_units") as counter:
            report: dict = {}
            runner._care_site_report(self.engine, context, [], report)
        self.assertEqual(counter.calls, 1)
        with _Counting(runner, "resolve_visit_occurrence_care_site_units") as counter:
            cached = {"rule": None, "assignments": None, "state_summary": {}}
            report2: dict = {}
            runner._care_site_report(
                self.engine, context, [], report2, cached_resolution=cached
            )
        self.assertEqual(counter.calls, 0)
        self.assertEqual(report2["care_site"]["states"], {})
        self.assertEqual(report2["care_site"]["units_referenced"], 0)

    def test_run_state_is_created_per_invocation_not_as_a_global(self):
        source = inspect.getsource(runner.run_single_patient_omop_dry_run)
        self.assertIn("run_state: dict[str, Any] = {}", source)
        module_level = [
            name for name in vars(runner)
            if "CARE_SITE" in name.upper() and "CACHE" in name.upper()
        ]
        self.assertEqual(module_level, [])


class ApprovedConditionConceptsReuseTests(SinglePatientFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.DATABASE_URL = f"sqlite:///{Path(self.tmp.name) / 'p2b2.db'}"
        super().setUp()

    def test_per_patient_verification_by_default(self):
        with _Counting(runner, "resolve_approved_condition_concepts") as counter:
            first = self._run()
            second = self._run()
        self.assertEqual(counter.calls, 2)
        self.assertEqual(first["stages"]["condition_occurrence"], "ok")

    def test_injected_concepts_skip_reverification_and_keep_results(self):
        with _Counting(runner, "resolve_approved_condition_concepts") as counter:
            baseline = self._run()
        resolved = counter.last_result
        self.assertIsNotNone(resolved)
        with _Counting(runner, "resolve_approved_condition_concepts") as counter:
            reused = self._run(condition_concepts=resolved)
        self.assertEqual(counter.calls, 0)
        self.assertEqual(
            baseline["condition_gate"], reused["condition_gate"]
        )
        baseline_table = baseline["tables"]["condition_occurrence"].buckets
        reused_table = reused["tables"]["condition_occurrence"].buckets
        self.assertEqual(baseline_table, reused_table)
        self.assertEqual(
            baseline["deduplication"], reused["deduplication"]
        )

    def test_write_source_never_injects_condition_concepts(self):
        source = inspect.getsource(runner.run_single_patient_omop_write)
        # the write path keeps its per-run resolution untouched: it never passes the
        # condition_concepts DI parameter to the dry-run (it consumes the collected one)
        self.assertNotIn("condition_concepts=", source)
        self.assertIn('collect.get("condition_concepts")', source)


if __name__ == "__main__":
    unittest.main()

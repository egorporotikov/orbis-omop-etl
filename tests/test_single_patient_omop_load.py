"""Synthetic end-to-end tests for the read phase of ``run_single_patient_omop_load``.

The shared fixture lives in ``tests/single_patient_harness.py``; everything runs against
in-memory SQLite with synthetic fixtures, no real schema, network or ``.env``. The guarded
write mode has its own suite in ``tests/test_single_patient_omop_write.py``; here the dry-run
default and the write-path guards are asserted.
"""

from pathlib import Path
import unittest

from single_patient_harness import (
    MISSING_UNIT_ID,
    OTHER_PERSON_ID,
    SinglePatientFixtureMixin,
)
import run_single_patient_omop_load as runner


class SinglePatientOmopDryRunTests(SinglePatientFixtureMixin, unittest.TestCase):
    # ------------------------------------------------------------------ tests

    def test_full_dry_run_classifies_all_five_tables_and_writes_nothing(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        before = self._target_snapshot()
        report = self._run()
        self.assertEqual(self._target_snapshot(), before)
        self.assertEqual(report["stage_errors"], {})
        buckets = {
            name: table.buckets for name, table in report["tables"].items()
        }
        self.assertEqual(buckets["person"]["already_in_target"], 1)
        self.assertEqual(buckets["visit_occurrence"]["already_in_target"], 1)
        # parents exist in target -> the new attendance is load-ready, never auto-written
        self.assertEqual(buckets["visit_detail"]["load_ready"], 1)
        # CD-D13: the winner is load-ready, the loser superseded, nothing grandfathered yet
        self.assertEqual(buckets["condition_occurrence"]["load_ready"], 1)
        self.assertEqual(report["deduplication"]["superseded"], 1)
        self.assertEqual(report["deduplication"]["grandfathered"], 0)
        self.assertEqual(report["scope"]["person_found"], 1)
        self.assertEqual(report["scope"]["cases_found"], 1)
        self.assertEqual(report["scope"]["cases_completed"], 1)
        self.assertEqual(report["scope"]["attendances_found"], 1)
        self.assertGreaterEqual(report["care_site"]["units_in_target"], 1)

    def test_missing_parents_stay_pending_never_already_in_target(self) -> None:
        self._seed_source()
        report = self._run(
            condition_frames=None, condition_config=None, condition_resolver=None,
            title_states=None, catalog_years=None,
        )
        buckets = {name: table.buckets for name, table in report["tables"].items()}
        self.assertEqual(buckets["person"]["load_ready"], 1)
        self.assertEqual(buckets["person"]["already_in_target"], 0)
        # parent person is not stored yet -> visits are pending, NOT load-ready
        self.assertEqual(buckets["visit_occurrence"]["pending"], 1)
        self.assertEqual(buckets["visit_occurrence"]["load_ready"], 0)
        # parent visit missing -> details pending on the chain, never treated as stored
        self.assertEqual(buckets["visit_detail"]["pending"], 1)
        self.assertEqual(buckets["visit_detail"]["load_ready"], 0)
        self.assertEqual(self._count(self.person), 0)
        self.assertEqual(self._count(self.visit), 0)
        self.assertEqual(self._count(self.detail), 0)

    def test_existing_target_ids_are_reused_not_duplicated(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True, detail=True, condition=True)
        report = self._run()
        buckets = {name: table.buckets for name, table in report["tables"].items()}
        self.assertEqual(buckets["person"]["already_in_target"], 1)
        self.assertEqual(buckets["visit_occurrence"]["already_in_target"], 1)
        self.assertEqual(buckets["visit_detail"]["already_in_target"], 1)
        # the loaded loser grandfathered the whole group: nothing stays load-ready
        self.assertEqual(report["deduplication"]["grandfathered"], 2)
        self.assertEqual(buckets["condition_occurrence"]["load_ready"], 0)
        # the loaded row itself is honestly already_in_target, its group-mate stays excluded
        self.assertEqual(buckets["condition_occurrence"]["already_in_target"], 1)
        self.assertEqual(buckets["condition_occurrence"]["excluded"], 1)
        self.assertEqual(self._count(self.detail), 1)
        self.assertEqual(self._count(self.condition), 1)

    def test_person_missing_in_source_is_reported_without_failing_the_run(self) -> None:
        report = self._run(
            OTHER_PERSON_ID,
            condition_frames=None, condition_config=None, condition_resolver=None,
            title_states=None, catalog_years=None,
        )
        self.assertEqual(report["scope"]["person_found"], 0)
        self.assertEqual(report["scope"]["cases_found"], 0)
        self.assertEqual(report["stage_errors"], {})
        buckets = {name: table.buckets for name, table in report["tables"].items()}
        for table in buckets.values():
            self.assertEqual(sum(table.values()), 0)

    def test_refused_condition_gate_fails_only_the_condition_stage(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        report = self._run(
            condition_config=self.approved_condition_config(gate_open=False),
        )
        self.assertEqual(report["stages"]["condition_occurrence"], "failed")
        self.assertIn("condition_occurrence", report["stage_errors"])
        self.assertEqual(report["stages"]["person"], "ok")
        self.assertEqual(report["stages"]["visit_detail"], "ok")
        self.assertNotIn("condition_occurrence", report["tables"])
        self.assertEqual(self._count(self.condition), 0)

    def test_care_site_stage_only_references_units_and_never_loads(self) -> None:
        self._seed_source(station_id=MISSING_UNIT_ID)
        self._seed_target(person=True, visit=True)
        before = self._target_snapshot()
        report = self._run()
        self.assertEqual(self._target_snapshot(), before)
        care_site = report["care_site"]
        self.assertGreaterEqual(care_site["units_referenced"], 1)
        self.assertGreaterEqual(care_site["units_missing_in_target"], 1)

    def test_bucket_states_are_exclusive(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        report = self._run()
        for name, table in report["tables"].items():
            for state in runner.BUCKET_STATES:
                self.assertGreaterEqual(table.buckets[state], 0, name)
        condition = report["tables"]["condition_occurrence"].buckets
        self.assertEqual(condition["load_ready"] + condition["already_in_target"], 1)

    # ------------------------------------------------------------- write guards

    def test_parser_flags_are_exactly_the_guarded_set(self) -> None:
        parser = runner.build_parser()
        flags = {flag for action in parser._actions for flag in action.option_strings}
        self.assertEqual(
            flags,
            {
                "-h", "--help", "--person-id", "--batch-size", "--care-site-rule",
                "--execute", "--authorize-single-patient-omop-load",
            },
        )
        for bulk in ("--person-ids", "--all", "--row-limit", "--visit-id", "--limit"):
            self.assertNotIn(bulk, flags)
        args = parser.parse_args(
            ["--person-id", "1", "--execute", "--authorize-single-patient-omop-load"]
        )
        self.assertTrue(args.execute)
        self.assertTrue(args.authorize_single_patient_omop_load)
        # the default stays a read-only dry-run
        default = parser.parse_args(["--person-id", "1"])
        self.assertFalse(default.execute)

    def test_write_request_pair_is_mandatory(self) -> None:
        for execute, authorized in ((True, False), (False, True)):
            with self.assertRaises(ValueError):
                runner.validate_write_request(execute, authorized)
        runner.validate_write_request(False, False)
        runner.validate_write_request(True, True)

    def test_write_without_authorization_never_touches_the_engine(self) -> None:
        class _NeverTouched:
            def __getattr__(self, name):
                raise AssertionError(f"engine must not be touched: {name}")

        with self.assertRaisesRegex(ValueError, "authorization"):
            runner.run_single_patient_omop_write(
                _NeverTouched(), 9001, authorized=False, source_schema="main",
                target_schema="main",
            )

    def test_write_path_goes_only_through_the_four_guarded_loaders(self) -> None:
        code_lines = [
            line
            for line in Path("run_single_patient_omop_load.py").read_text(
                encoding="utf-8"
            ).splitlines()
            if not line.lstrip().startswith(("#", '"', "*"))
        ]
        code = "\n".join(code_lines)
        loader_imports = {
            line.split(" import ")[0].strip()
            for line in code_lines
            if line.strip().startswith("from load.")
        }
        self.assertEqual(
            loader_imports,
            {
                "from load.person_load",
                "from load.visit_occurrence_load",
                "from load.visit_detail_load",
                "from load.condition_occurrence_load",
            },
        )
        for forbidden in (
            "INSERT INTO", ".insert(", "UPDATE ", "DELETE FROM", "MERGE INTO",
            "ON CONFLICT", ".update(", ".delete(", "person_csv_loader", "load_person_csv",
            "run_person_load",
        ):
            self.assertNotIn(forbidden, code)
        for line in code_lines:
            if "execute=True" in line:
                self.assertIn("connection=connection", line)

    def test_person_id_validation(self) -> None:
        self.assertEqual(runner.validate_single_person_id("9001"), 9001)
        for bad in ("0", "-5", "abc", None, 2**31, 1.5):
            with self.assertRaises(ValueError):
                runner.validate_single_person_id(bad)


if __name__ == "__main__":
    unittest.main()

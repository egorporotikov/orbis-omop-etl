"""Synthetic tests for the guarded single-patient WRITE mode (one transaction per patient).

File-backed SQLite (see the harness docstring): the outer write transaction and the loaders'
own read connections are then real, separate connections, so commit/rollback assertions are
meaningful. No real schema, network, ``.env`` or dev_omop access; the authorization for a real
patient stays with the owner.
"""

from pathlib import Path
import tempfile
import unittest

from single_patient_harness import (
    CLASSIFICATION_WINNER,
    DETAIL_ID,
    FALL_ID,
    PERSON_ID,
    SinglePatientFixtureMixin,
)
import run_single_patient_omop_load as runner
from shared.condition_occurrence_mapping import ApprovedConditionConcepts
from sqlalchemy import select

SYNTHETIC_CONCEPTS = ApprovedConditionConcepts(
    condition_type_concept_id=32020,
    approved_by="synthetic-reviewer",
    approved_at="2026-12-22",
    provenance="synthetic-fixture-review",
    vocabulary_pin="ICD10GM 2026",
)


def _fake_result(loaded=0):
    class _Result:
        existing_id_conflicts = 0
        loaded_rows = loaded

    return _Result()


class SinglePatientOmopWriteTests(SinglePatientFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        self.write_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.write_tmp.cleanup)
        self.DATABASE_URL = f"sqlite:///{Path(self.write_tmp.name) / 'omop_write.db'}"
        super().setUp()

    def _real_hooks(self, calls: list[str] | None = None):
        """The real guarded loaders as DI hooks, optionally recording the stage order."""

        def wrap(stage, call):
            def hook(engine, frame, *, connection, target_schema):
                if calls is not None:
                    calls.append(stage)
                return call(engine, frame, connection=connection, target_schema=target_schema)

            return hook

        return {
            "person": wrap(
                "person",
                lambda engine, frame, *, connection, target_schema: runner.load_person(
                    engine, frame, target_schema=target_schema, execute=True,
                    connection=connection,
                ),
            ),
            "visit_occurrence": wrap(
                "visit_occurrence",
                lambda engine, frame, *, connection, target_schema: (
                    runner.load_visit_occurrence(
                        engine, frame, target_schema=target_schema, execute=True,
                        connection=connection,
                    )
                ),
            ),
            "visit_detail": wrap(
                "visit_detail",
                lambda engine, frame, *, connection, target_schema: runner.load_visit_detail(
                    engine, frame, target_schema=target_schema, execute=True,
                    connection=connection,
                ),
            ),
            "condition_occurrence": wrap(
                "condition_occurrence",
                lambda engine, frame, *, connection, target_schema: (
                    runner.load_condition_occurrence(
                        engine, frame, approved_concepts=SYNTHETIC_CONCEPTS,
                        target_schema=target_schema, execute=True, connection=connection,
                    )
                ),
            ),
        }

    def test_successful_write_loads_ready_rows_and_commits(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        report = self._write()
        self.assertEqual(report["write"]["status"], "committed")
        self.assertEqual(report["write"].get("error"), None)
        self.assertEqual(report["write"]["loaded"].get("visit_detail"), 1)
        self.assertEqual(report["write"]["loaded"].get("condition_occurrence"), 1)
        self.assertEqual(self._count(self.person), 1)
        self.assertEqual(self._count(self.visit), 1)
        self.assertEqual(self._count(self.detail), 1)
        self.assertEqual(self._count(self.condition), 1)

    def test_parent_first_order_inside_one_transaction(self) -> None:
        """Empty target: the whole chain lands in ONE transaction, in strict parent order."""
        self._seed_source()
        calls: list[str] = []
        report = self._write(load_hooks=self._real_hooks(calls))
        self.assertEqual(report["write"]["status"], "committed")
        self.assertEqual(
            calls,
            ["person", "visit_occurrence", "visit_detail", "condition_occurrence"],
        )
        self.assertEqual(self._count(self.person), 1)
        self.assertEqual(self._count(self.visit), 1)
        self.assertEqual(self._count(self.detail), 1)
        self.assertEqual(self._count(self.condition), 1)

    def test_later_stage_failure_rolls_back_the_whole_patient(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        hooks = self._real_hooks()

        def broken_condition_hook(engine, frame, *, connection, target_schema):
            raise RuntimeError("synthetic condition failure")

        hooks["condition_occurrence"] = broken_condition_hook
        report = self._write(load_hooks=hooks)
        self.assertEqual(report["write"]["status"], "rolled_back")
        self.assertEqual(report["write"]["error"], "RuntimeError")
        # the detail INSERT of the same transaction is gone - no partial success
        self.assertEqual(self._count(self.detail), 0)
        self.assertEqual(self._count(self.condition), 0)
        # pre-existing rows were never touched
        self.assertEqual(self._count(self.person), 1)
        self.assertEqual(self._count(self.visit), 1)

    def test_id_conflict_after_fresh_read_rolls_back_never_updates(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True, detail=True)
        stale_view = {
            "person": {PERSON_ID},
            "visit_occurrence": {FALL_ID},
            "visit_detail": set(),
            "condition_occurrence": set(),
        }

        def stale_fresh_loader(engine, person_id, **_kwargs):
            return {name: set(ids) for name, ids in stale_view.items()}

        before = self._target_snapshot()
        report = self._write(fresh_target_ids=stale_fresh_loader)
        self.assertEqual(report["write"]["status"], "rolled_back")
        self.assertEqual(report["write"]["error"], "ValueError")
        self.assertEqual(self._target_snapshot(), before)

    def test_promotion_never_lifts_a_concept_gate(self) -> None:
        """Parent promotion inside the transaction must not touch non-parent gates.

        The ambiguous code stays concept 0 / PENDING_REVIEW (CD-D5) even after its parent
        visit exists - the gate re-runs unchanged in the re-derived work set.
        """
        import pandas as pd

        self._seed_source()
        diagnoses, classifications, cases, windows = self.condition_frames()
        diagnoses = pd.concat(
            [diagnoses, pd.DataFrame([{"diagnosis_key": 2, "case_id": FALL_ID,
                                        "diagnosis_master_id": 11, "diagnosis_code": "B02.1",
                                        "catalog_version_id": 43}])],
            ignore_index=True,
        )
        classifications = pd.concat(
            [classifications, pd.DataFrame([{"classification_key": 9103, "diagnosis_key": 2,
                                             "diagnosis_kind_id": 2, "main_or_secondary": "N",
                                             "determined_at": "2024-03-01",
                                             "cancellation_type_id": None}])],
            ignore_index=True,
        )
        report = self._write(condition_frames=(diagnoses, classifications, cases, windows))
        self.assertEqual(report["write"]["status"], "committed")
        # the ambiguous classification was pending in the read phase and stays pending
        self.assertEqual(
            report["tables"]["condition_occurrence"].buckets["pending"], 1
        )
        # promotion loaded the whole chain, but only the winner concept passed every gate
        self.assertEqual(report["write"]["loaded"]["condition_occurrence"], 1)
        with self.engine.connect() as connection:
            stored = sorted(
                connection.execute(select(self.condition.c.condition_occurrence_id)).scalars()
            )
        self.assertEqual(stored, [CLASSIFICATION_WINNER])
        self.assertEqual(self._count(self.visit), 1)

    def test_grandfathered_row_already_in_target_is_counted_honestly(self) -> None:
        """The loaded row of a grandfathered group IS already_in_target, not a missing row.

        CD-D13 keeps the whole group out of the write set either way - the bucket only tells
        the truth about where each candidate row stands; the grandfathering view stays in the
        CD-D13 DQ counters.
        """
        self._seed_source()
        self._seed_target(person=True, visit=True, detail=True, condition=True)
        report = self._run()
        buckets = report["tables"]["condition_occurrence"].buckets
        self.assertEqual(report["deduplication"]["grandfathered"], 2)
        self.assertEqual(buckets["already_in_target"], 1)  # the loaded loser itself
        self.assertEqual(buckets["load_ready"], 0)
        self.assertEqual(buckets["excluded"], 1)  # the winner: never re-inserted
        # and the write path still refuses to touch the group
        write = self._write()
        self.assertEqual(write["write"]["status"], "noop")
        self.assertEqual(write["write"]["loaded"], {})
        self.assertEqual(self._count(self.condition), 1)

    def test_second_write_run_is_idempotent_and_grandfathers_the_group(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        first = self._write()
        self.assertEqual(first["write"]["status"], "committed")
        snapshot = self._target_snapshot()
        second = self._write()
        self.assertEqual(second["write"]["status"], "noop")
        self.assertEqual(second["write"]["loaded"], {})
        self.assertEqual(self._target_snapshot(), snapshot)
        # the loaded winner grandfathered its whole diagnosis group on the re-read
        self.assertEqual(second["deduplication"]["grandfathered"], 2)
        self.assertEqual(
            second["tables"]["condition_occurrence"].buckets["already_in_target"], 1
        )

    def test_same_run_parent_promotion_stores_children_once(self) -> None:
        """A parent this transaction inserts promotes its children inside the SAME run.

        The work set is re-derived against the refreshed target view after PERSON and after
        VISIT_OCCURRENCE, so children that only waited on those rows load in this one
        transaction. The refreshed view is exactly what the loaders re-check on the same
        connection, so a promoted child is real, not a stale-view artifact; every other gate
        (concept, title gate, CD-D5, dates, CD-D13) still runs unchanged.
        """
        self._seed_source()
        report = self._write()
        self.assertEqual(report["write"]["status"], "committed")
        self.assertEqual(
            report["write"]["loaded"],
            {"person": 1, "visit_occurrence": 1, "visit_detail": 1, "condition_occurrence": 1},
        )
        with self.engine.connect() as connection:
            stored = list(
                connection.execute(select(self.condition.c.condition_occurrence_id)).scalars()
            )
        # CD-D13 kept exactly the group winner - the loser was superseded, never promoted
        self.assertEqual(stored, [CLASSIFICATION_WINNER])
        self.assertEqual(self._count(self.detail), 1)
        # the promoted chain is now fully in the target: the next run is a clean noop
        second = self._write()
        self.assertEqual(second["write"]["status"], "noop")
        self.assertEqual(second["write"]["loaded"], {})

    def test_failed_read_phase_refuses_the_entire_write(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        report = self._write(
            condition_config=self.approved_condition_config(gate_open=False),
        )
        self.assertEqual(report["write"]["status"], "refused")
        self.assertIn("condition_occurrence", report["stage_errors"])
        # load_ready details exist but nothing was written without a clean read phase
        self.assertEqual(self._count(self.detail), 0)
        self.assertEqual(self._count(self.condition), 0)

    def test_patient_lock_is_acquired_first_and_blocks_parallel_writers(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        calls: list[str] = []

        def recording_lock(connection, person_id):
            calls.append(f"lock:{person_id}")

        hooks = self._real_hooks(calls)
        report = self._write(patient_lock=recording_lock, load_hooks=hooks)
        self.assertEqual(report["write"]["status"], "committed")
        self.assertEqual(calls[0], f"lock:{PERSON_ID}")
        self.assertEqual(self._count(self.detail), 1)

        def blocked_lock(connection, person_id):
            raise TimeoutError("another single-patient writer holds the lock")

        report = self._write(patient_lock=blocked_lock)
        self.assertEqual(report["write"]["status"], "rolled_back")
        # the committed run stays, the blocked run changed nothing and inserted nothing
        self.assertEqual(self._count(self.detail), 1)
        self.assertEqual(self._count(self.condition), 1)

    def test_load_hooks_keep_the_authorization_contract(self) -> None:
        with self.assertRaisesRegex(ValueError, "authorization"):
            self._write(authorized=False)
        self.assertEqual(self._count(self.person), 0)

    def test_dry_run_writes_nothing_on_the_write_backend(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        before = self._target_snapshot()
        report = self._run()
        self.assertEqual(report["stage_errors"], {})
        self.assertEqual(self._target_snapshot(), before)
        self.assertNotIn("write", report)


if __name__ == "__main__":
    unittest.main()

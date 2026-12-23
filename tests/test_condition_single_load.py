"""Synthetic SQLite tests for the controlled CONDITION_OCCURRENCE single loader and runner.

Everything runs offline: the synthetic diagnosis database next to a small OMOP vocabulary, a
synthetic approved configuration (the shipped file is never edited), and stub resolvers. No test
calls ``load_settings()`` and no test touches ``dev_omop``. The synthetic reviewer identities are
test data, not persons.
"""

from datetime import date, datetime
import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd
from sqlalchemy import Column, Date, DateTime, Integer, MetaData, String, Table, create_engine, insert, text
from sqlalchemy.exc import SQLAlchemyError

from load.condition_occurrence_load import load_condition_occurrence
from run_condition_occurrence_single_load import (
    run_condition_occurrence_end_to_end_dry_run,
    run_condition_single_load,
    validate_single_classification_key,
)
from shared.condition_mapping_analysis import (
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_MAPPED_UNIQUE,
    CODE_STATE_TARGET_AMBIGUOUS,
    ConditionCodeClassification,
)
from shared.condition_occurrence_mapping import (
    ApprovedConditionConcepts,
    ConditionCodeResolver,
    load_condition_mapping_config,
)
from transform.condition_occurrence_transform import OMOP_CONDITION_OCCURRENCE_COLUMNS
from synthetic_condition_db import create_scenario_database
from validation.condition_occurrence_validation import validate_condition_columns


SHIPPED_MAPPING_PATH = Path("mappings", "condition_occurrence_mapping.json")
AS_OF = date(2026, 12, 23)
TARGET_TYPE_CONCEPT_ID = 32020
TARGET_CONDITION_CONCEPT_ID = 2001
SELECTED_KEY = 9001  # scenario: A01.0 @ version 43, case 501, person 9001

CONDITION_NOT_NULL = {
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_start_date",
    "condition_type_concept_id",
}
CONDITION_INTEGER = {
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_type_concept_id",
    "condition_status_concept_id",
    "provider_id",
    "visit_occurrence_id",
    "visit_detail_id",
    "condition_source_concept_id",
}
CONDITION_DATETIME = {"condition_start_datetime", "condition_end_datetime"}


def synthetic_approved_config(*, confirmed_ids=(43,), gate_open=True, dedup=False):
    """A synthetic copy of the shipped CONDITION mapping file - never an edit of it.

    ``dedup=False`` (the default) strips the signed CD-D13 block so loader/runner tests stay
    isolated from group selection; the CD-D13 tests pass ``dedup=True`` explicitly.
    """
    config = json.loads(SHIPPED_MAPPING_PATH.read_text(encoding="utf-8"))
    if not dedup:
        config.pop("deduplication", None)
    config["approval"].update(
        {
            "status": "approved" if gate_open else "pending",
            "signed_by": "synthetic-reviewer" if gate_open else None,
            "signed_at": "2026-12-22" if gate_open else None,
        }
    )
    config["terminology_activatable"] = gate_open
    for entry in config["proposed_rules"]:
        entry["approval_status"] = "approved" if gate_open else "pending"
    config["version_compatibility"]["confirmed_catalog_version_ids"] = list(confirmed_ids)
    config["version_compatibility"]["pending_catalog_version_ids"] = []
    record = config["mappings"][0]
    record["approval_status"] = "approved" if gate_open else "pending"
    record["reviewed_by"] = "synthetic-reviewer" if gate_open else None
    record["reviewed_at"] = "2026-12-22T12:00:00+00:00" if gate_open else None
    return config


def synthetic_concepts() -> ApprovedConditionConcepts:
    return ApprovedConditionConcepts(
        condition_type_concept_id=TARGET_TYPE_CONCEPT_ID,
        approved_by="synthetic-reviewer",
        approved_at="2026-12-22",
        provenance="synthetic test decision, no clinical meaning",
        vocabulary_pin="Condition Type unversioned (measured 2026-12-22)",
    )


class StubAnalyzer:
    def classify(self, diagnosis_code: str, catalog_version_id):
        code = str(diagnosis_code)
        state, target = {
            "A01.0": (CODE_STATE_MAPPED_UNIQUE, TARGET_CONDITION_CONCEPT_ID),
            "B02.1": (CODE_STATE_TARGET_AMBIGUOUS, None),
        }.get(code, (CODE_STATE_CODE_ABSENT, None))
        return ConditionCodeClassification(
            diagnosis_code=code,
            catalog_version_id=None if catalog_version_id is None else int(catalog_version_id),
            state=state,
            target_concept_id=target,
            target_concept_count=1 if state == CODE_STATE_MAPPED_UNIQUE else (
                2 if state == CODE_STATE_TARGET_AMBIGUOUS else 0
            ),
        )


def stub_resolver(confirmed=(43,)) -> ConditionCodeResolver:
    return ConditionCodeResolver(StubAnalyzer(), confirmed_catalog_version_ids=set(confirmed))


def held_title_gate_frames():
    """Frames where everything fits except a title-gate hold (version 21, 2006)."""
    diagnoses = pd.DataFrame(
        [
            {
                "diagnosis_key": 1,
                "case_id": 7001,
                "diagnosis_master_id": 10,
                "diagnosis_code": "A01.0",
                "catalog_version_id": 21,
            }
        ]
    )
    classifications = pd.DataFrame(
        [
            {
                "classification_key": 9007,
                "diagnosis_key": 1,
                "diagnosis_kind_id": 1,
                "main_or_secondary": "H",
                "determined_at": "2006-05-10",
                "cancellation_type_id": None,
            }
        ]
    )
    cases = pd.DataFrame(
        [
            {
                "case_id": 7001,
                "person_source_id": 9001,
                "person_in_target": True,
                "visit_in_target": True,
            }
        ]
    )
    windows = pd.DataFrame(
        [{"case_id": 7001, "case_start_at": "2006-05-01", "case_end_at": "2006-05-20"}]
    )
    return diagnoses, classifications, cases, windows


def contract_row(**overrides):
    row = {
        "condition_occurrence_id": SELECTED_KEY,
        "person_id": 9001,
        "condition_concept_id": TARGET_CONDITION_CONCEPT_ID,
        "condition_start_date": date(2024, 5, 1),
        "condition_start_datetime": None,
        "condition_end_date": None,
        "condition_end_datetime": None,
        "condition_type_concept_id": TARGET_TYPE_CONCEPT_ID,
        "condition_status_concept_id": None,
        "stop_reason": None,
        "provider_id": None,
        "visit_occurrence_id": 501,
        "visit_detail_id": None,
        "condition_source_value": "A01.0 [43]",
        "condition_source_concept_id": None,
        "condition_status_source_value": None,
    }
    row.update(overrides)
    return row


class ConditionSingleLoadBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.engine, self.tables = create_scenario_database()
        metadata = MetaData()
        self.condition = Table(
            "condition_occurrence",
            metadata,
            *[
                Column(
                    column,
                    Integer
                    if column in CONDITION_INTEGER
                    else Date
                    if column in {"condition_start_date", "condition_end_date"}
                    else DateTime
                    if column in CONDITION_DATETIME
                    else String,
                    primary_key=column == "condition_occurrence_id",
                    nullable=column not in CONDITION_NOT_NULL,
                )
                for column in OMOP_CONDITION_OCCURRENCE_COLUMNS
            ],
            schema="main",
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                insert(self.tables["person"]),
                [{"person_id": 9002, "person_source_value": "9002"}],
            )
            connection.execute(
                insert(self.tables["concept"]),
                [
                    {
                        "concept_id": TARGET_TYPE_CONCEPT_ID,
                        "concept_name": "synthetic Condition Type EHR",
                        "domain_id": "Type Concept",
                        "vocabulary_id": "Condition Type",
                        "concept_class_id": "Condition Type",
                        "standard_concept": "S",
                        "concept_code": "OMOP4874000",
                        "valid_start_date": date(1970, 1, 1),
                        "valid_end_date": date(2099, 12, 31),
                        "invalid_reason": None,
                    }
                ],
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    def approved_config(self, **kwargs):
        payload = synthetic_approved_config(**kwargs)
        path = Path(self.tmp_dir.name, "condition_occurrence_mapping.json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        return load_condition_mapping_config(path)

    def target_condition_rows(self):
        with self.engine.connect() as connection:
            return connection.execute(
                text("SELECT * FROM main.condition_occurrence")
            ).mappings().all()

    def run_load(self, *, execute=False, authorized=False, config=None, **kwargs):
        return run_condition_single_load(
            self.engine,
            SELECTED_KEY,
            execute=execute,
            authorized=authorized,
            source_schema="main",
            target_schema="main",
            config=self.approved_config() if config is None else config,
            resolver=stub_resolver(),
            title_states={},
            catalog_years={43: 2024, 21: 2004},
            as_of=AS_OF,
            **kwargs,
        )


class CdD13RunnerTests(ConditionSingleLoadBase):
    """Signed CD-D13 is live in the runner: group losers and loaded groups never insert."""

    def two_stage_frames(self):
        diagnoses = pd.DataFrame(
            [
                {
                    "diagnosis_key": 1,
                    "case_id": 501,
                    "diagnosis_master_id": 10,
                    "diagnosis_code": "A01.0",
                    "catalog_version_id": 43,
                }
            ]
        )
        classifications = pd.DataFrame(
            [
                {
                    "classification_key": 9101,
                    "diagnosis_key": 1,
                    "diagnosis_kind_id": 2,
                    "main_or_secondary": "H",
                    "determined_at": "2024-05-02",
                    "cancellation_type_id": None,
                },
                {
                    "classification_key": 9102,
                    "diagnosis_key": 1,
                    "diagnosis_kind_id": 5,
                    "main_or_secondary": "N",
                    "determined_at": "2024-05-10",
                    "cancellation_type_id": None,
                },
            ]
        )
        cases = pd.DataFrame(
            [
                {
                    "case_id": 501,
                    "person_source_id": 9001,
                    "person_in_target": True,
                    "visit_in_target": True,
                }
            ]
        )
        windows = pd.DataFrame(
            [{"case_id": 501, "case_start_at": "2024-05-01", "case_end_at": "2024-05-20"}]
        )
        return diagnoses, classifications, cases, windows

    def run_with_config(self, key, *, dedup=True, **kwargs):
        return run_condition_single_load(
            self.engine,
            key,
            source_schema="main",
            target_schema="main",
            config=self.approved_config(dedup=dedup),
            resolver=stub_resolver(),
            title_states={},
            catalog_years={43: 2024, 21: 2004},
            as_of=AS_OF,
            **kwargs,
        )

    def test_canonical_discharge_stage_is_the_only_load_ready(self) -> None:
        report = self.run_with_config(9102, frames=self.two_stage_frames())
        self.assertTrue(report["load"].dry_run)
        self.assertEqual(report["pipeline"]["load_ready"], 1)
        self.assertEqual(self.target_condition_rows(), [])

    def test_group_loser_is_refused_with_a_cd_d13_note(self) -> None:
        with self.assertRaisesRegex(ValueError, "CD-D13") as raised:
            self.run_with_config(9101, frames=self.two_stage_frames())
        self.assertIn("superseded=1", str(raised.exception))

    def test_grandfathered_group_is_refused_even_for_the_selected_winner(self) -> None:
        with self.assertRaisesRegex(ValueError, "CD-D13") as raised:
            self.run_with_config(
                9102, frames=self.two_stage_frames(), already_loaded_keys={9101}
            )
        self.assertIn("grandfathered=2", str(raised.exception))

    def test_scenario_group_winner_blocks_the_admission_stage(self) -> None:
        with self.assertRaisesRegex(ValueError, "CD-D13") as raised:
            self.run_with_config(SELECTED_KEY)
        self.assertIn("superseded=1", str(raised.exception))
        self.assertEqual(self.target_condition_rows(), [])

    def test_without_the_signed_block_the_old_semantics_stay(self) -> None:
        report = self.run_with_config(SELECTED_KEY, dedup=False)
        self.assertEqual(report["pipeline"]["load_ready"], 1)
        self.assertTrue(report["load"].dry_run)


class RunnerPathTests(ConditionSingleLoadBase):
    def test_dry_run_is_the_default_and_writes_nothing(self) -> None:
        report = run_condition_occurrence_end_to_end_dry_run(
            self.engine,
            SELECTED_KEY,
            source_schema="main",
            target_schema="main",
            config=self.approved_config(),
            resolver=stub_resolver(),
            title_states={},
            catalog_years={43: 2024, 21: 2004},
            as_of=AS_OF,
        )
        self.assertTrue(report["load"].dry_run)
        self.assertEqual(report["load"].loaded_rows, 0)
        self.assertEqual(report["load"].existing_id_conflicts, 0)
        self.assertEqual(report["pipeline"]["load_ready"], 1)
        self.assertEqual(self.target_condition_rows(), [])

    def test_authorized_single_load_inserts_exactly_one_row(self) -> None:
        report = self.run_load(execute=True, authorized=True)
        rows = self.target_condition_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["condition_occurrence_id"], SELECTED_KEY)
        self.assertEqual(rows[0]["person_id"], 9001)
        self.assertEqual(rows[0]["visit_occurrence_id"], 501)
        self.assertEqual(rows[0]["condition_concept_id"], TARGET_CONDITION_CONCEPT_ID)
        self.assertEqual(rows[0]["condition_type_concept_id"], TARGET_TYPE_CONCEPT_ID)
        self.assertEqual(report["writes_performed"], 1)

    def test_execution_without_authorization_flag_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "authorization"):
            self.run_load(execute=True, authorized=False)
        self.assertEqual(self.target_condition_rows(), [])

    def test_authorization_flag_without_execute_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "--execute"):
            self.run_load(execute=False, authorized=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_shadow_mode_never_loads(self) -> None:
        with self.assertRaisesRegex(ValueError, "approved mapping mode"):
            self.run_load(execute=True, authorized=True, mapping_mode="shadow")
        self.assertEqual(self.target_condition_rows(), [])

    def test_unapproved_gate_refuses_before_any_candidate_is_used(self) -> None:
        with self.assertRaisesRegex(ValueError, "approval gate is closed"):
            self.run_load(
                execute=True,
                authorized=True,
                config=self.approved_config(gate_open=False),
            )
        self.assertEqual(self.target_condition_rows(), [])

    def test_missing_person_makes_the_candidate_pending_and_refuses(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM main.person"))
        with self.assertRaisesRegex(ValueError, "exactly one load_ready"):
            self.run_load(execute=True, authorized=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_missing_parent_visit_makes_the_candidate_pending_and_refuses(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM main.visit_occurrence"))
        with self.assertRaisesRegex(ValueError, "exactly one load_ready"):
            self.run_load(execute=True, authorized=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_unconfirmed_catalog_version_refuses_the_candidate(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one load_ready"):
            run_condition_single_load(
                self.engine,
                SELECTED_KEY,
                execute=True,
                authorized=True,
                source_schema="main",
                target_schema="main",
                config=self.approved_config(confirmed_ids=()),
                resolver=stub_resolver(confirmed=()),
                title_states={},
                catalog_years={43: 2024, 21: 2004},
                as_of=AS_OF,
            )
        self.assertEqual(self.target_condition_rows(), [])

    def test_title_gate_hold_refuses_the_candidate(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one load_ready"):
            run_condition_single_load(
                self.engine,
                9007,  # the same code under a confirmed-but-title-changed legacy version
                execute=True,
                authorized=True,
                source_schema="main",
                target_schema="main",
                config=self.approved_config(confirmed_ids=(21, 43)),
                resolver=stub_resolver(confirmed=(21, 43)),
                frames=held_title_gate_frames(),
                title_states={("A01.0", 21): "changed"},
                catalog_years={43: 2024, 21: 2004},
                as_of=AS_OF,
            )
        self.assertEqual(self.target_condition_rows(), [])

    def test_existing_id_is_a_conflict_never_an_overwrite(self) -> None:
        self.run_load(execute=True, authorized=True)
        first = self.target_condition_rows()
        with self.assertRaisesRegex(ValueError, "ID conflict"):
            self.run_load(execute=True, authorized=True)
        self.assertEqual(self.target_condition_rows(), first)

    def test_idempotent_retry_loads_nothing_new(self) -> None:
        self.run_load(execute=True, authorized=True)
        with self.assertRaises(ValueError):
            self.run_load(execute=True, authorized=True)
        self.assertEqual(len(self.target_condition_rows()), 1)

    def test_invalid_classification_key_is_refused(self) -> None:
        for value in (0, -5, "abc", None, "01"):
            with self.assertRaisesRegex(ValueError, "classification-key"):
                validate_single_classification_key(value)


class LoaderContractTests(ConditionSingleLoadBase):
    def load(self, rows, *, execute=False):
        frame = pd.DataFrame(rows, columns=list(OMOP_CONDITION_OCCURRENCE_COLUMNS))
        return load_condition_occurrence(
            self.engine,
            frame,
            approved_concepts=synthetic_concepts(),
            target_schema="main",
            execute=execute,
        )

    def test_loader_default_is_dry_run(self) -> None:
        result = self.load([contract_row()])
        self.assertTrue(result.dry_run)
        self.assertEqual(result.loaded_rows, 0)
        self.assertEqual(self.target_condition_rows(), [])

    def test_execute_inserts_once_and_second_run_only_counts_conflict(self) -> None:
        loaded = self.load([contract_row()], execute=True)
        self.assertEqual(loaded.loaded_rows, 1)
        again = self.load([contract_row()], execute=True)
        self.assertEqual(again.existing_id_conflicts, 1)
        self.assertEqual(again.loaded_rows, 0)
        self.assertEqual(len(self.target_condition_rows()), 1)

    def test_missing_person_reference_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "absent from target PERSON"):
            self.load([contract_row(person_id=999999)], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_missing_parent_visit_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "load the parent visit first"):
            self.load([contract_row(visit_occurrence_id=999)], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_parent_visit_of_a_different_person_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "does not match the parent visit"):
            self.load([contract_row(person_id=9002)], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_tampered_type_concept_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "not the approved decision"):
            self.load([contract_row(condition_type_concept_id=32817)], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_concept_zero_and_invalid_concept_are_refused(self) -> None:
        for concept, pattern in ((0, "not 0"), (1005, "not currently valid")):
            with self.assertRaisesRegex(ValueError, pattern):
                self.load([contract_row(condition_concept_id=concept)], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_concept_outside_condition_domain_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "not a Condition concept"):
            self.load([contract_row(condition_concept_id=TARGET_TYPE_CONCEPT_ID)], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_status_concept_must_stay_null(self) -> None:
        with self.assertRaisesRegex(ValueError, "must stay NULL"):
            self.load([contract_row(condition_status_concept_id=1)], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_v54_only_column_is_refused(self) -> None:
        frame = pd.DataFrame([contract_row()])
        frame["condition_stop_code_id"] = None
        with self.assertRaisesRegex(ValueError, "outside the installed 16-column contract"):
            load_condition_occurrence(
                self.engine,
                frame,
                approved_concepts=synthetic_concepts(),
                target_schema="main",
            )

    def test_duplicate_input_ids_are_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "must be unique"):
            self.load([contract_row(), contract_row()])

    def test_failed_insert_rolls_back_the_transaction(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TRIGGER reject_condition AFTER INSERT ON condition_occurrence "
                    "BEGIN SELECT RAISE(ABORT, 'synthetic insert rejection'); END"
                )
            )
        with self.assertRaises(SQLAlchemyError):
            self.load([contract_row()], execute=True)
        self.assertEqual(self.target_condition_rows(), [])

    def test_load_ready_row_shape_matches_the_installed_contract(self) -> None:
        self.run_load(execute=True, authorized=True)
        stored = pd.DataFrame([dict(self.target_condition_rows()[0])])
        self.assertEqual(validate_condition_columns(stored), [])


if __name__ == "__main__":
    unittest.main()


"""Synthetic integration tests for the controlled single-patient end-to-end workflow.

The tests drive ``run_single_patient_end_to_end`` against in-memory SQLite with synthetic
fixtures only: the real runners, loaders, column contracts and the shared mapping engine are
exercised, while no real schema, network or ``.env`` is touched. Authorized writes are only
ever simulated locally, and the read-only guarantee of the orchestrator is asserted directly.
"""

from datetime import date, datetime
import json
from pathlib import Path
import sys
import tempfile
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

import run_single_patient_end_to_end as orchestrator
from load.visit_detail_load import load_visit_detail
from transform.person_transform import OMOP_PERSON_COLUMNS
from transform.visit_detail_transform import OMOP_VISIT_DETAIL_COLUMNS
from transform.visit_occurrence_transform import OMOP_VISIT_OCCURRENCE_COLUMNS
from validation.care_site_validation import OMOP_CARE_SITE_COLUMNS
from validation.visit_detail_validation import ApprovedVisitDetailConcepts


PERSON_ID = 9001
OTHER_PERSON_ID = 9002
FALL_ID = 7001
OTHER_FALL_ID = 7002
DETAIL_ID = 4001
STATION_ID = 6001
DEPARTMENT_ID = 6002
PARENT_START = datetime(2024, 3, 1, 8, 0)
PARENT_END = datetime(2024, 3, 1, 17, 30)
ATTENDANCE_START = datetime(2024, 3, 1, 9, 0)
ATTENDANCE_END = datetime(2024, 3, 1, 12, 0)

SYNTHETIC_APPROVAL = ApprovedVisitDetailConcepts(
    visit_detail_concept_id=9203,
    visit_detail_type_concept_id=32817,
    approved_by="synthetic-reviewer",
    approved_at="2026-12-18",
    provenance="synthetic-fixture-review",
)

PERSON_INTEGER_COLUMNS = {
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
PERSON_REQUIRED_COLUMNS = {"person_id"}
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


def _contract_column(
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


def _target_table(
    metadata: MetaData,
    name: str,
    columns: tuple[str, ...],
    integer_columns: set[str],
    required: set[str],
    primary_key: str,
) -> Table:
    return Table(
        name,
        metadata,
        *[
            _contract_column(
                column,
                integer_columns=integer_columns,
                required=required,
                primary_key=primary_key,
            )
            for column in columns
        ],
        schema="main",
    )


class ChainStageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.patient = Table(
            "patient",
            metadata,
            Column("persnr", Integer, primary_key=True),
            schema="main",
        )
        self.natperson = Table(
            "natperson",
            metadata,
            Column("persnr", Integer, primary_key=True),
            Column("gebdat", DateTime, nullable=False),
            Column("geschlecht", String),
            Column("sex", Integer),
            Column("storno_datum", DateTime),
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
        self.attendance = Table(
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
        self.catalog_lang = Table(
            "v_catalog_lang",
            metadata,
            Column("catalogid", Integer, nullable=False),
            Column("dbuid", String),
            Column("lid", String),
            Column("cc", String),
            Column("shorttext", String),
            Column("longtext", String),
            Column("language", String, nullable=False),
            schema="main",
        )
        self.person = _target_table(
            metadata,
            "person",
            OMOP_PERSON_COLUMNS,
            PERSON_INTEGER_COLUMNS,
            PERSON_REQUIRED_COLUMNS,
            "person_id",
        )
        self.visit = _target_table(
            metadata,
            "visit_occurrence",
            OMOP_VISIT_OCCURRENCE_COLUMNS,
            VISIT_INTEGER_COLUMNS,
            VISIT_REQUIRED_COLUMNS,
            "visit_occurrence_id",
        )
        self.detail = _target_table(
            metadata,
            "visit_detail",
            OMOP_VISIT_DETAIL_COLUMNS,
            DETAIL_INTEGER_COLUMNS,
            DETAIL_REQUIRED_COLUMNS,
            "visit_detail_id",
        )
        self.care_site = _target_table(
            metadata,
            "care_site",
            OMOP_CARE_SITE_COLUMNS,
            {"place_of_service_concept_id", "location_id"},
            {"care_site_id"},
            "care_site_id",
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
        self.vocabulary = Table(
            "vocabulary",
            metadata,
            Column("vocabulary_id", String, primary_key=True),
            Column("vocabulary_name", String, nullable=False),
            Column("vocabulary_reference", String),
            Column("vocabulary_version", String),
            schema="main",
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                self.vocabulary.insert(),
                [
                    {
                        "vocabulary_id": "Visit",
                        "vocabulary_name": "synthetic Visit",
                        "vocabulary_reference": None,
                        "vocabulary_version": "Visit 20211216",
                    },
                    {
                        "vocabulary_id": "Type Concept",
                        "vocabulary_name": "synthetic Type Concept",
                        "vocabulary_reference": None,
                        "vocabulary_version": "Type Concept 20260202",
                    },
                ],
            )
            connection.execute(
                self.concept.insert(),
                [
                    self._concept_row(9201, "Visit"),
                    self._concept_row(9202, "Visit"),
                    self._concept_row(9203, "Visit"),
                    self._concept_row(32817, "Type Concept"),
                    self._gender_concept_row(8507, "MALE"),
                    self._gender_concept_row(8532, "FEMALE"),
                ],
            )
            connection.execute(
                self.care_site.insert(),
                [self._care_site_row(STATION_ID), self._care_site_row(DEPARTMENT_ID)],
            )
            connection.execute(
                self.catalog_lang.insert(),
                {
                    "catalogid": 12511,
                    "dbuid": "157114",
                    "lid": "ATTENDANCE",
                    "cc": None,
                    "shorttext": "Aufenthalt",
                    "longtext": "Aufenthalt (synthetic)",
                    "language": "de",
                },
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
    def _gender_concept_row(concept_id: int, concept_name: str) -> dict[str, object]:
        return {
            "concept_id": concept_id,
            "concept_name": concept_name,
            "domain_id": "Gender",
            "vocabulary_id": "Gender",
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
            "care_site_source_value": f"SITE{care_site_id}",
            "place_of_service_concept_id": None,
            "location_id": None,
            "place_of_service_source_value": None,
        }

    @staticmethod
    def _person_row(person_id: int) -> dict[str, object]:
        row = {column: None for column in OMOP_PERSON_COLUMNS}
        row.update(
            {
                "person_id": person_id,
                "gender_concept_id": 8507,
                "year_of_birth": 1980,
                "birth_datetime": datetime(1980, 1, 2),
                "person_source_value": str(person_id),
            }
        )
        return row

    @staticmethod
    def _visit_row(visit_id: int, person_id: int) -> dict[str, object]:
        row = {column: None for column in OMOP_VISIT_OCCURRENCE_COLUMNS}
        row.update(
            {
                "visit_occurrence_id": visit_id,
                "person_id": person_id,
                "visit_concept_id": 9201,
                "visit_start_date": PARENT_START.date(),
                "visit_start_datetime": PARENT_START,
                "visit_end_date": PARENT_END.date(),
                "visit_end_datetime": PARENT_END,
                "visit_type_concept_id": 32817,
                "visit_source_value": str(visit_id),
            }
        )
        return row

    @staticmethod
    def _detail_row(detail_id: int, visit_id: int, visit_detail_offset: int = 0) -> dict:
        start = ATTENDANCE_START
        end = ATTENDANCE_END
        row = {column: None for column in OMOP_VISIT_DETAIL_COLUMNS}
        row.update(
            {
                "visit_detail_id": detail_id,
                "person_id": PERSON_ID,
                "visit_detail_concept_id": 9203,
                "visit_detail_start_date": start.date(),
                "visit_detail_start_datetime": start,
                "visit_detail_end_date": end.date(),
                "visit_detail_end_datetime": end,
                "visit_detail_type_concept_id": 32817,
                "care_site_id": STATION_ID,
                "visit_detail_source_value": f"synthetic-{detail_id}",
                "visit_occurrence_id": visit_id,
            }
        )
        return row

    def _seed_chain(
        self,
        *,
        person_in_target: bool = True,
        parent_in_target: bool = True,
        completed: bool = True,
        person_id: int = PERSON_ID,
        fall_id: int = FALL_ID,
        detail_id: int = DETAIL_ID,
    ) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.patient.insert().values(persnr=person_id),
            )
            connection.execute(
                self.natperson.insert().values(
                    persnr=person_id,
                    gebdat=datetime(1980, 1, 2),
                    geschlecht="M",
                    sex=13062,
                    storno_datum=None,
                )
            )
            connection.execute(
                self.fall.insert().values(
                    fallid=fall_id,
                    persnr=person_id,
                    aufndat=PARENT_START,
                    entldat=PARENT_END if completed else None,
                    falltyp=2,
                )
            )
            connection.execute(
                self.fall_status.insert().values(fallid=fall_id, fallstatus=11)
            )
            connection.execute(
                self.attendance.insert().values(
                    fallaufenthaltid=detail_id,
                    fallid=fall_id,
                    movementtype=orchestrator.ATTENDANCE_MOVEMENTTYPE_CODE,
                    staytypeid=orchestrator.INPATIENT_STAYTYPE_CODE,
                    beginn=ATTENDANCE_START,
                    ende=ATTENDANCE_END,
                    oebeneid_station=STATION_ID,
                    oebeneid_department=DEPARTMENT_ID,
                )
            )
            if person_in_target:
                connection.execute(self.person.insert().values(self._person_row(person_id)))
            if parent_in_target:
                connection.execute(
                    self.visit.insert().values(self._visit_row(fall_id, person_id))
                )

    def _context(self, **overrides) -> orchestrator.ChainContext:
        values = {
            "source_schema": "main",
            "target_schema": "main",
            "batch_size": 100,
            "care_site_rule": "none",
            "candidate_mode": orchestrator.CANDIDATE_MODE_AUTO,
            "scan_limit": 10,
        }
        values.update(overrides)
        return orchestrator.ChainContext(**values)

    def _run(self, **overrides) -> tuple[tuple[orchestrator.StageOutcome, ...], orchestrator.ChainContext]:
        context = self._context(**overrides)
        outcomes = orchestrator.run_chain_stages(self.engine, context)
        return outcomes, context

    def _statuses(self, outcomes) -> dict[str, str]:
        return {outcome.stage: outcome.status for outcome in outcomes}

    def _detail(self, outcomes, stage: str) -> str:
        return next(outcome.detail for outcome in outcomes if outcome.stage == stage)

    def _count(self, table: Table) -> int:
        with self.engine.connect() as connection:
            return int(connection.execute(select(table)).all().__len__())

    def test_full_chain_reports_every_stage_and_writes_nothing(self) -> None:
        self._seed_chain()
        before = (
            self._count(self.person),
            self._count(self.visit),
            self._count(self.detail),
        )
        outcomes, context = self._run()

        statuses = self._statuses(outcomes)
        self.assertEqual(
            [statuses[stage] for stage in orchestrator.STAGE_ORDER],
            ["ok"] * len(orchestrator.STAGE_ORDER),
        )
        self.assertIn("mode_used=reuse-existing-parent", self._detail(outcomes, "candidate"))
        self.assertIn("target_person_rows=1", self._detail(outcomes, "foreign_keys"))
        self.assertIn("target_parent_visit_rows=1", self._detail(outcomes, "foreign_keys"))
        self.assertIn("target_care_site_rows=1", self._detail(outcomes, "foreign_keys"))
        self.assertIn("parent_fall_records=1", self._detail(outcomes, "visit_detail"))
        self.assertIn("dry_run=True", self._detail(outcomes, "visit_detail"))
        self.assertIn("pipeline_fills_care_site_id=0", self._detail(outcomes, "care_site"))
        self.assertIn("person:18/18", self._detail(outcomes, "required_columns"))
        self.assertIn("care_site:6/6", self._detail(outcomes, "required_columns"))
        self.assertIn("missing_columns=0", self._detail(outcomes, "required_columns"))
        self.assertTrue(context.selection.parent_visit_in_target)
        self.assertEqual(
            (self._count(self.person), self._count(self.visit), self._count(self.detail)),
            before,
        )

    def test_existing_person_is_reported_as_an_idempotent_no_op(self) -> None:
        self._seed_chain(person_in_target=True)
        outcomes, _ = self._run()

        detail = self._detail(outcomes, "person")
        self.assertIn("candidate_state=already_in_target", detail)
        self.assertIn("source_records=0", detail)
        self.assertIn("loaded_rows=0", detail)
        self.assertEqual(self._count(self.person), 1)

    def test_chain_ready_candidate_blocks_until_the_parents_exist(self) -> None:
        self._seed_chain(person_in_target=False, parent_in_target=False)
        outcomes, context = self._run()

        statuses = self._statuses(outcomes)
        self.assertEqual(statuses["candidate"], "ok")
        self.assertEqual(statuses["person"], "ok")
        self.assertEqual(statuses["visit_occurrence"], "blocked")
        self.assertEqual(statuses["visit_detail"], "blocked")
        self.assertEqual(statuses["care_site"], "ok")
        self.assertIn("mode_used=chain-ready", self._detail(outcomes, "candidate"))
        self.assertIn("source_records=1", self._detail(outcomes, "person"))
        self.assertIn("parent_person_in_target=0", self._detail(outcomes, "visit_occurrence"))
        self.assertIn(
            "missing_target_reference=person,parent_visit",
            self._detail(outcomes, "visit_detail"),
        )
        self.assertFalse(context.selection.person_in_target)
        self.assertEqual(self._count(self.person), 0)
        self.assertEqual(self._count(self.visit), 0)
        self.assertEqual(self._count(self.detail), 0)

    def test_chain_ready_mode_prefers_a_patient_the_target_does_not_have_yet(self) -> None:
        self._seed_chain(person_in_target=True, parent_in_target=False)
        self._seed_chain(
            person_in_target=False,
            parent_in_target=False,
            person_id=OTHER_PERSON_ID,
            fall_id=OTHER_FALL_ID,
            detail_id=4002,
        )
        outcomes, context = self._run(
            candidate_mode=orchestrator.CANDIDATE_MODE_NEW_CHAIN,
            scan_limit=5,
        )

        self.assertEqual(self._statuses(outcomes)["visit_occurrence"], "blocked")
        self.assertEqual(self._statuses(outcomes)["visit_detail"], "blocked")
        self.assertEqual(context.selection.person_id, OTHER_PERSON_ID)
        self.assertEqual(context.selection.visit_occurrence_id, OTHER_FALL_ID)
        self.assertIn("candidate_state=missing_in_target", self._detail(outcomes, "person"))
        self.assertIn("source_records=1", self._detail(outcomes, "person"))
        self.assertIn("references_present=1", self._detail(outcomes, "foreign_keys"))
        self.assertEqual(self._count(self.person), 1)
        self.assertEqual(self._count(self.visit), 0)

    def test_missing_target_care_site_reference_is_never_invented(self) -> None:
        self._seed_chain()
        with self.engine.begin() as connection:
            connection.execute(self.care_site.delete())

        outcomes, _ = self._run()
        statuses = self._statuses(outcomes)
        self.assertEqual(statuses["candidate"], "blocked")
        self.assertIn("eligible_with_care_site=0", self._detail(outcomes, "candidate"))

        context = self._context()
        context.selection = orchestrator.CandidateSelection(
            person_id=PERSON_ID,
            visit_occurrence_id=FALL_ID,
            visit_detail_id=DETAIL_ID,
            care_site_id=STATION_ID,
            person_in_target=True,
            parent_visit_in_target=True,
            care_site_in_target=False,
            mode=orchestrator.CANDIDATE_MODE_REUSE_PARENT,
        )
        outcome = orchestrator._care_site_stage(self.engine, context)
        self.assertEqual(outcome.status, "failed")
        self.assertIn("target_care_site_rows=0", outcome.detail)

    def test_signed_registry_still_loads_nothing_in_default_shadow_mode(self) -> None:
        self._seed_chain()
        outcomes, context = self._run()

        detail = self._detail(outcomes, "visit_detail")
        self.assertIn("valid_details=0", detail)
        self.assertIn("pending_details=1", detail)
        self.assertIn("approval_pending", detail)
        self.assertTrue(
            context.adapter_blockers["activatable"],
            "decision A was signed, so the engine can resolve the pair",
        )
        self.assertEqual(context.adapter_blockers["blockers"], [])
        approval = self._detail(outcomes, "approval_blockers")
        self.assertIn("mapping_mode=shadow", approval)
        self.assertIn("catalog_field_binding_pending_review", approval)
        self.assertEqual(self._count(self.detail), 0)

    def test_reviewer_supplied_concept_pair_makes_the_detail_load_ready_without_writing(self) -> None:
        self._seed_chain()
        outcomes, _ = self._run(
            care_site_rule="station_then_department",
            approved_concepts=SYNTHETIC_APPROVAL,
        )

        detail = self._detail(outcomes, "visit_detail")
        self.assertIn("valid_details=1", detail)
        self.assertIn("pending_details=0", detail)
        self.assertIn("approval_supplied", detail)
        self.assertIn("loaded_rows=0", detail)
        self.assertIn("dry_run=True", detail)
        self.assertEqual(self._count(self.detail), 0)

    def test_existing_target_ids_are_conflicts_not_updates(self) -> None:
        self._seed_chain()
        with self.engine.begin() as connection:
            connection.execute(
                self.detail.insert().values(self._detail_row(DETAIL_ID, FALL_ID))
            )

        outcomes, _ = self._run(
            care_site_rule="station_then_department",
            approved_concepts=SYNTHETIC_APPROVAL,
        )
        detail = self._detail(outcomes, "visit_detail")

        self.assertIn("valid_details=1", detail)
        self.assertIn("existing_id_conflicts=1", detail)
        self.assertIn("loaded_rows=0", detail)
        self.assertEqual(self._count(self.detail), 1)

    def test_failed_detail_insert_rolls_back_the_whole_batch(self) -> None:
        self._seed_chain()
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_detail BEFORE INSERT ON visit_detail "
                "WHEN NEW.visit_detail_id = 4002 "
                "BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )
        outcomes, _ = self._run()
        self.assertEqual(self._statuses(outcomes)["visit_detail"], "ok")

        frame = pd.DataFrame(
            [
                self._detail_row(DETAIL_ID, FALL_ID),
                self._detail_row(4002, FALL_ID),
            ],
            columns=OMOP_VISIT_DETAIL_COLUMNS,
        )
        with self.assertRaises(SQLAlchemyError):
            load_visit_detail(self.engine, frame, target_schema="main", execute=True)

        self.assertEqual(self._count(self.detail), 0)
        self.assertEqual(self._count(self.visit), 1)

    def test_repeated_chain_is_stable_and_writes_nothing(self) -> None:
        self._seed_chain()
        first_outcomes, _ = self._run()
        second_outcomes, _ = self._run()

        self.assertEqual(
            [(outcome.stage, outcome.status) for outcome in first_outcomes],
            [(outcome.stage, outcome.status) for outcome in second_outcomes],
        )
        self.assertEqual(
            [outcome.detail for outcome in first_outcomes],
            [outcome.detail for outcome in second_outcomes],
        )
        self.assertEqual(self._count(self.detail), 0)
        self.assertEqual(self._count(self.visit), 1)
        self.assertEqual(self._count(self.person), 1)

    def test_incomplete_parent_visit_is_not_selected(self) -> None:
        self._seed_chain(completed=False)
        outcomes, _ = self._run()

        self.assertEqual(self._statuses(outcomes)["candidate"], "blocked")
        self.assertIn("scanned=0", self._detail(outcomes, "candidate"))

    def test_stage_subset_reports_skips_in_dependency_order(self) -> None:
        self._seed_chain()
        outcomes = orchestrator.run_chain_stages(
            self.engine,
            self._context(),
            stages=(orchestrator.CARE_SITE_STAGE, orchestrator.PERSON_STAGE),
        )

        self.assertEqual(
            [(outcome.stage, outcome.status) for outcome in outcomes],
            [
                (orchestrator.CANDIDATE_STAGE, "skipped"),
                (orchestrator.FOREIGN_KEY_STAGE, "skipped"),
                (orchestrator.PERSON_STAGE, "skipped"),
                (orchestrator.VISIT_OCCURRENCE_STAGE, "skipped"),
                (orchestrator.VISIT_DETAIL_STAGE, "skipped"),
                (orchestrator.CARE_SITE_STAGE, "skipped"),
                (orchestrator.REQUIRED_COLUMN_STAGE, "skipped"),
                (orchestrator.CONCEPT_MAPPING_STAGE, "skipped"),
                (orchestrator.APPROVAL_BLOCKER_STAGE, "skipped"),
            ],
        )
        self.assertEqual(outcomes[0].detail, "not selected")
        self.assertEqual(outcomes[2].detail, "no candidate selected")
        self.assertEqual(outcomes[5].detail, "no candidate selected")
        self.assertEqual(outcomes[6].detail, "not selected")

    def test_stage_failures_are_contained_and_never_abort_the_chain(self) -> None:
        self._seed_chain()
        calls: list[str] = []

        def failing_stage(engine, context):
            calls.append("person")
            raise ValueError("synthetic stage failure")

        registry = dict(orchestrator.DEFAULT_STAGES)
        registry[orchestrator.PERSON_STAGE] = failing_stage
        outcomes = orchestrator.run_chain_stages(self.engine, self._context(), registry=registry)

        statuses = self._statuses(outcomes)
        self.assertEqual(statuses["person"], "failed")
        self.assertEqual(outcomes[2].detail, "ValueError")
        self.assertEqual(statuses["approval_blockers"], "ok")
        self.assertEqual(calls, ["person"])


class CandidateChoiceTests(unittest.TestCase):
    @staticmethod
    def _row(
        *,
        person_id: int = 1,
        visit_id: int = 10,
        detail_id: int = 100,
        person_in_target: bool = False,
        parent_in_target: bool = False,
        care_site_in_target: bool = True,
    ) -> orchestrator._CandidateRow:
        return orchestrator._CandidateRow(
            person_id=person_id,
            visit_occurrence_id=visit_id,
            visit_detail_id=detail_id,
            care_site_id=STATION_ID,
            person_in_target=person_in_target,
            parent_visit_in_target=parent_in_target,
            care_site_in_target=care_site_in_target,
        )

    def test_auto_prefers_an_existing_parent_chain(self) -> None:
        fresh = self._row(visit_id=11, detail_id=101)
        reusable = self._row(
            person_id=2, visit_id=12, detail_id=102, person_in_target=True, parent_in_target=True
        )
        selection = orchestrator.choose_candidate(
            [fresh, reusable], orchestrator.CANDIDATE_MODE_AUTO
        )

        self.assertEqual(selection.mode, orchestrator.CANDIDATE_MODE_REUSE_PARENT)
        self.assertEqual(selection.visit_occurrence_id, 12)

    def test_auto_falls_back_to_a_full_fresh_chain(self) -> None:
        partial = self._row(visit_id=11, detail_id=101, person_in_target=True)
        fresh = self._row(person_id=2, visit_id=12, detail_id=102)
        selection = orchestrator.choose_candidate(
            [partial, fresh], orchestrator.CANDIDATE_MODE_AUTO
        )

        self.assertEqual(selection.mode, orchestrator.CANDIDATE_MODE_NEW_CHAIN)
        self.assertFalse(selection.person_in_target)
        self.assertFalse(selection.parent_visit_in_target)

    def test_forced_modes_ignore_the_other_path(self) -> None:
        reusable = self._row(person_in_target=True, parent_in_target=True)
        self.assertIsNone(
            orchestrator.choose_candidate([reusable], orchestrator.CANDIDATE_MODE_NEW_CHAIN)
        )
        selection = orchestrator.choose_candidate(
            [self._row()], orchestrator.CANDIDATE_MODE_NEW_CHAIN
        )
        self.assertEqual(selection.mode, orchestrator.CANDIDATE_MODE_NEW_CHAIN)

    def test_candidates_without_a_target_care_site_are_never_selected(self) -> None:
        rows = [self._row(care_site_in_target=False, person_in_target=True, parent_in_target=True)]
        for mode in orchestrator.CANDIDATE_MODES:
            with self.subTest(mode=mode):
                self.assertIsNone(orchestrator.choose_candidate(rows, mode))


class GuardTests(unittest.TestCase):
    def test_parser_offers_no_write_or_authorization_flags(self) -> None:
        options = {action.dest for action in orchestrator.build_parser()._actions}
        for forbidden in (
            "execute",
            "authorize_single_patient_load",
            "authorize_single_visit_load",
            "authorize_single_visit_detail_load",
            "person_id",
            "visit_id",
            "visit_detail_id",
        ):
            self.assertNotIn(forbidden, options)

    def test_module_contains_no_write_path(self) -> None:
        source = Path(orchestrator.__file__).read_text(encoding="utf-8")
        for forbidden in (
            "execute=True",
            "authorized=True",
            "load_person(",
            "load_visit_occurrence(",
            "load_visit_detail(",
        ):
            self.assertNotIn(forbidden, source)

    def test_every_stage_has_an_implementation(self) -> None:
        self.assertEqual(set(orchestrator.DEFAULT_STAGES), set(orchestrator.STAGE_ORDER))

    def test_stage_and_mode_resolution(self) -> None:
        self.assertEqual(
            orchestrator.resolve_stages("visit_detail,candidate,person"),
            (orchestrator.CANDIDATE_STAGE, orchestrator.PERSON_STAGE, orchestrator.VISIT_DETAIL_STAGE),
        )
        with self.assertRaisesRegex(ValueError, "unknown stage"):
            orchestrator.resolve_stages("death")
        with self.assertRaisesRegex(ValueError, "at least one stage"):
            orchestrator.resolve_stages(" , ")
        with self.assertRaisesRegex(ValueError, "unknown candidate mode"):
            orchestrator.resolve_candidate_mode("random-patient")

    def test_care_site_rule_maps_to_the_expected_source_level(self) -> None:
        self.assertEqual(orchestrator.unit_source_column("station"), "oebeneid_station")
        self.assertEqual(orchestrator.unit_source_column("department"), "oebeneid_department")
        self.assertEqual(orchestrator.unit_source_column("station_then_department"), "coalesce")
        self.assertEqual(orchestrator.unit_source_column("none"), "coalesce")

    def test_selection_file_must_stay_inside_the_gitignored_output_directory(self) -> None:
        self.assertIsNone(orchestrator.selection_file_path(None))
        with self.assertRaisesRegex(ValueError, "data/output"):
            orchestrator.selection_file_path("selected_chain.json")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "data" / "output"
            original = orchestrator.SELECTION_FILE_ROOT
            orchestrator.SELECTION_FILE_ROOT = root
            self.addCleanup(setattr, orchestrator, "SELECTION_FILE_ROOT", original)
            path = root / "chain.json"
            self.assertEqual(orchestrator.selection_file_path(str(path)), path.resolve())
            orchestrator.write_selection_file(
                path,
                orchestrator.CandidateSelection(
                    person_id=PERSON_ID,
                    visit_occurrence_id=FALL_ID,
                    visit_detail_id=DETAIL_ID,
                    care_site_id=STATION_ID,
                    person_in_target=True,
                    parent_visit_in_target=True,
                    care_site_in_target=True,
                    mode=orchestrator.CANDIDATE_MODE_REUSE_PARENT,
                ),
            )
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["visit_detail_id"], DETAIL_ID)
            self.assertEqual(sorted(payload), sorted(payload))

    def test_next_steps_name_the_guarded_single_record_runners(self) -> None:
        outcomes = tuple(
            orchestrator.StageOutcome(stage, "ok", "detail") for stage in orchestrator.STAGE_ORDER
        )
        steps = " ".join(orchestrator.next_steps(outcomes))

        self.assertIn("--authorize-single-patient-load", steps)
        self.assertIn("--authorize-single-visit-load", steps)
        self.assertIn("--authorize-single-visit-detail-load", steps)
        self.assertIn("--approved-detail-concept-id", steps)
        self.assertIn("--selection-mode missing-in-omop", steps)
        self.assertIn("nothing here was loaded", steps)
        self.assertIn("shadow mode supplied no concepts", steps)
        self.assertIn("--mapping-mode approved", steps)
        self.assertIn("--end-to-end-dry-run", steps)

    def test_next_steps_do_not_claim_a_write_in_approved_mode_either(self) -> None:
        outcomes = tuple(
            orchestrator.StageOutcome(stage, "ok", "detail") for stage in orchestrator.STAGE_ORDER
        )
        steps = " ".join(
            orchestrator.next_steps(outcomes, orchestrator.MAPPING_MODE_APPROVED)
        )
        self.assertIn("nothing here was loaded", steps)
        self.assertIn("approved mode supplied the reviewed concept pair", steps)
        self.assertNotIn("shadow mode supplied no concepts", steps)
        for text in ("rows written", "loaded 1 row", "bulk"):
            self.assertNotIn(text, steps)

    def test_rejected_command_lines(self) -> None:
        cases = (
            ["--candidate-scan-limit", "0"],
            ["--batch-size", "0"],
            ["--stages", "death"],
            ["--care-site-rule", "ward"],
            ["--candidate-mode", "random-patient"],
            ["--selection-file", "chain.json"],
            ["--approved-detail-concept-id", "9203"],
            ["--execute"],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                with self.assertRaises(SystemExit) as caught:
                    self._run(argv)
                self.assertEqual(caught.exception.code, 2)

    @staticmethod
    def _run(argv: list[str]) -> int:
        original = sys.argv
        sys.argv = ["run_single_patient_end_to_end.py", *argv]
        try:
            return orchestrator.main()
        finally:
            sys.argv = original


if __name__ == "__main__":
    unittest.main()

"""Synthetic end-to-end tests for ``run_single_patient_omop_load``.

Everything runs against in-memory SQLite with synthetic fixtures: the real shared pipelines,
validators, the CS-D9 resolution and the CONDITION approved path (with injected synthetic rules
and a synthetic copy of the signed mapping file) are exercised, while no real schema, network
or ``.env`` is touched. The read-only guarantee of the runner is asserted directly.
"""

from datetime import date, datetime
import json
from pathlib import Path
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
from sqlalchemy.types import TypeEngine

import run_single_patient_omop_load as runner
from shared.condition_mapping_analysis import ConditionCodeClassification
from shared.condition_occurrence_mapping import (
    ConditionCodeResolver,
    load_condition_mapping_config,
)
from transform.condition_occurrence_transform import OMOP_CONDITION_OCCURRENCE_COLUMNS
from transform.person_transform import OMOP_PERSON_COLUMNS
from transform.visit_detail_transform import OMOP_VISIT_DETAIL_COLUMNS
from transform.visit_occurrence_transform import OMOP_VISIT_OCCURRENCE_COLUMNS
from validation.care_site_validation import OMOP_CARE_SITE_COLUMNS
from validation.visit_detail_validation import ApprovedVisitDetailConcepts


SHIPPED_MAPPING_PATH = Path("mappings", "condition_occurrence_mapping.json")

PERSON_ID = 9001
OTHER_PERSON_ID = 9002
FALL_ID = 501
DETAIL_ID = 4001
STATION_ID = 6001
DEPARTMENT_ID = 6002
MISSING_UNIT_ID = 6999
CLASSIFICATION_WINNER = 9102
CLASSIFICATION_LOSER = 9101
TARGET_TYPE_CONCEPT_ID = 32020
TARGET_CONDITION_CONCEPT_ID = 2001
AS_OF = date(2026, 12, 23)

PARENT_START = datetime(2024, 3, 1, 8, 0)
PARENT_END = datetime(2024, 3, 1, 17, 30)
ATTENDANCE_START = datetime(2024, 3, 1, 9, 0)
ATTENDANCE_END = datetime(2024, 3, 1, 12, 0)

SYNTHETIC_DETAIL_APPROVAL = ApprovedVisitDetailConcepts(
    visit_detail_concept_id=9201,
    visit_detail_type_concept_id=32817,
    approved_by="synthetic-reviewer",
    approved_at="2026-12-21",
    provenance="synthetic-fixture-review",
)

PERSON_INTEGER_COLUMNS = {
    "person_id", "gender_concept_id", "year_of_birth", "month_of_birth", "day_of_birth",
    "race_concept_id", "ethnicity_concept_id", "location_id", "provider_id", "care_site_id",
    "gender_source_concept_id", "race_source_concept_id", "ethnicity_source_concept_id",
}
PERSON_REQUIRED_COLUMNS = {"person_id"}
VISIT_INTEGER_COLUMNS = {
    "visit_occurrence_id", "person_id", "visit_concept_id", "visit_type_concept_id",
    "provider_id", "care_site_id", "visit_source_concept_id", "admitted_from_concept_id",
    "discharged_to_concept_id", "preceding_visit_occurrence_id",
}
VISIT_REQUIRED_COLUMNS = {
    "visit_occurrence_id", "person_id", "visit_concept_id", "visit_start_date",
    "visit_type_concept_id",
}
DETAIL_INTEGER_COLUMNS = {
    "visit_detail_id", "person_id", "visit_detail_concept_id", "visit_detail_type_concept_id",
    "provider_id", "care_site_id", "visit_detail_source_concept_id",
    "admitted_from_concept_id", "discharged_to_concept_id", "preceding_visit_detail_id",
    "parent_visit_detail_id", "visit_occurrence_id",
}
DETAIL_REQUIRED_COLUMNS = {
    "visit_detail_id", "person_id", "visit_detail_concept_id", "visit_detail_start_date",
    "visit_detail_end_date", "visit_detail_type_concept_id", "visit_occurrence_id",
}
CONDITION_INTEGER = {
    "condition_occurrence_id", "person_id", "condition_concept_id",
    "condition_type_concept_id", "condition_status_concept_id", "provider_id",
    "visit_occurrence_id", "visit_detail_id", "condition_source_concept_id",
}
CONDITION_NOT_NULL = {
    "condition_occurrence_id", "person_id", "condition_concept_id",
    "condition_start_date", "condition_type_concept_id",
}
CONDITION_DATETIME = {"condition_start_datetime", "condition_end_datetime"}


def synthetic_approved_config(*, confirmed_ids=(43,), gate_open=True, dedup=True):
    """A synthetic copy of the shipped CONDITION mapping file - never an edit of it."""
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


class StubAnalyzer:
    def classify(self, diagnosis_code: str, catalog_version_id):
        code = str(diagnosis_code)
        if code == "A01.0":
            state, target = "mapped_unique_standard_target", TARGET_CONDITION_CONCEPT_ID
            count = 1
        elif code == "B02.1":
            state, target, count = "target_ambiguous", None, 2
        else:
            state, target, count = "code_absent_or_invalid", None, 0
        return ConditionCodeClassification(
            diagnosis_code=code,
            catalog_version_id=None if catalog_version_id is None else int(catalog_version_id),
            state=state,
            target_concept_id=target,
            target_concept_count=count,
        )


def stub_resolver(confirmed=(43,)) -> ConditionCodeResolver:
    return ConditionCodeResolver(StubAnalyzer(), confirmed_catalog_version_ids=set(confirmed))


def _contract_column(name, *, integer_columns, required, primary_key):
    if name in integer_columns:
        sql_type: TypeEngine = Integer()
    elif name.endswith("_datetime"):
        sql_type = DateTime()
    elif name.endswith("_date"):
        sql_type = Date()
    else:
        sql_type = String()
    return Column(
        name, sql_type, primary_key=name == primary_key, nullable=name not in required
    )


def _target_table(metadata, name, columns, integer_columns, required, primary_key):
    return Table(
        name,
        metadata,
        *[
            _contract_column(
                column, integer_columns=integer_columns, required=required, primary_key=primary_key
            )
            for column in columns
        ],
        schema="main",
    )


class SinglePatientOmopDryRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.patient = Table(
            "patient", metadata, Column("persnr", Integer, primary_key=True), schema="main"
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
            Column("fallstatusid", Integer, primary_key=True),
            Column("fallid", Integer, nullable=False),
            Column("fallstatus", Integer),
            Column("stornoartid", Integer),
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
        self.diagnosen = Table(
            "diagnosen",
            metadata,
            Column("diagnoseid", Integer, primary_key=True),
            Column("diagnr", String, nullable=False),
            Column("diagtypid", Integer, nullable=False),
            Column("diagbez", String),
            Column("diagkurz", String),
            schema="main",
        )
        self.fall_diagnosen = Table(
            "fall_diagnosen",
            metadata,
            Column("falldiagnosenid", Integer, primary_key=True),
            Column("fallid", Integer, nullable=False),
            Column("diagnoseid", Integer, nullable=False),
            Column("sekdiagnoseid", Integer),
            Column("sekfremddiagid", Integer),
            Column("zuord", Integer),
            Column("hauskatalog", String),
            schema="main",
        )
        self.fall_diag_arten = Table(
            "fall_diag_arten",
            metadata,
            Column("falldiagartid", Integer, primary_key=True),
            Column("fall_diagnosenid", Integer, nullable=False),
            Column("diagartid", Integer),
            Column("diagnosistype", Integer),
            Column("hauptneben", String),
            Column("feststdatum", DateTime),
            Column("verdacht", String),
            Column("stornoartid", Integer),
            Column("todesursache", String),
            Column("gueltig_bis", DateTime),
            Column("oebeneid", Integer),
            Column("fall_ambuid", Integer),
            Column("diacosid", Integer),
            Column("fremddiagid", String),
            Column("fallid_trans", Integer),
            schema="main",
        )
        self.diagnosetyp = Table(
            "diagnosetyp",
            metadata,
            Column("diagtypid", Integer, primary_key=True),
            Column("diagtyp", String),
            Column("diagtypkurz", String),
            Column("code301", String),
            Column("hl7kurz", String),
            Column("cc", String),
            Column("haus_gesetz", String),
            Column("stichtag_stat", String),
            schema="main",
        )
        self.diagnoseart = Table(
            "diagnoseart",
            metadata,
            Column("diagartid", Integer, primary_key=True),
            Column("diagart", String),
            Column("diagartkurz", String),
            Column("diagunter_oberart", Integer),
            Column("diagtypid", Integer),
            schema="main",
        )
        self.person = _target_table(
            metadata, "person", OMOP_PERSON_COLUMNS, PERSON_INTEGER_COLUMNS,
            PERSON_REQUIRED_COLUMNS, "person_id",
        )
        self.visit = _target_table(
            metadata, "visit_occurrence", OMOP_VISIT_OCCURRENCE_COLUMNS, VISIT_INTEGER_COLUMNS,
            VISIT_REQUIRED_COLUMNS, "visit_occurrence_id",
        )
        self.detail = _target_table(
            metadata, "visit_detail", OMOP_VISIT_DETAIL_COLUMNS, DETAIL_INTEGER_COLUMNS,
            DETAIL_REQUIRED_COLUMNS, "visit_detail_id",
        )
        self.care_site = _target_table(
            metadata, "care_site", OMOP_CARE_SITE_COLUMNS,
            {"place_of_service_concept_id", "location_id"}, {"care_site_id"}, "care_site_id",
        )
        self.condition = _target_table(
            metadata, "condition_occurrence", OMOP_CONDITION_OCCURRENCE_COLUMNS,
            CONDITION_INTEGER, CONDITION_NOT_NULL, "condition_occurrence_id",
        )
        self.concept = Table(
            "concept",
            metadata,
            Column("concept_id", Integer, primary_key=True),
            Column("concept_name", String, nullable=False),
            Column("domain_id", String, nullable=False),
            Column("vocabulary_id", String, nullable=False),
            Column("concept_class_id", String, nullable=False),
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
                    {"vocabulary_id": "Visit", "vocabulary_name": "synthetic Visit",
                     "vocabulary_reference": None, "vocabulary_version": "Visit 20211216"},
                    {"vocabulary_id": "Type Concept", "vocabulary_name": "synthetic Type Concept",
                     "vocabulary_reference": None, "vocabulary_version": "Type Concept 20260202"},
                    {"vocabulary_id": "ICD10GM", "vocabulary_name": "synthetic ICD10GM",
                     "vocabulary_reference": None, "vocabulary_version": "ICD10GM 2026"},
                ],
            )
            connection.execute(
                self.concept.insert(),
                [
                    self._concept_row(9201, "Visit"),
                    self._concept_row(9202, "Visit"),
                    self._concept_row(32817, "Type Concept"),
                    self._concept_row(8507, "Gender", concept_name="MALE"),
                    self._concept_row(8532, "Gender", concept_name="FEMALE"),
                    self._concept_row(
                        TARGET_TYPE_CONCEPT_ID, "Type Concept",
                        vocabulary_id="Condition Type", concept_class_id="Condition Type",
                    ),
                    self._concept_row(
                        TARGET_CONDITION_CONCEPT_ID, "Condition",
                        vocabulary_id="SNOMED", concept_class_id="Clinical Finding",
                    ),
                ],
            )
            connection.execute(
                self.care_site.insert(),
                [self._care_site_row(STATION_ID), self._care_site_row(DEPARTMENT_ID)],
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _concept_row(concept_id, domain, *, vocabulary_id=None, concept_class_id="Synthetic",
                     concept_name=None):
        return {
            "concept_id": concept_id,
            "concept_name": concept_name or f"synthetic-{concept_id}",
            "domain_id": domain,
            "vocabulary_id": vocabulary_id or domain,
            "concept_class_id": concept_class_id,
            "concept_code": str(concept_id),
            "standard_concept": "S",
            "valid_start_date": date(1970, 1, 1),
            "valid_end_date": date(2099, 12, 31),
            "invalid_reason": None,
        }

    @staticmethod
    def _care_site_row(care_site_id):
        return {
            "care_site_id": care_site_id,
            "care_site_name": f"synthetic-site-{care_site_id}",
            "care_site_source_value": f"SITE{care_site_id}",
            "place_of_service_concept_id": None,
            "location_id": None,
            "place_of_service_source_value": None,
        }

    @staticmethod
    def _person_row(person_id):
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
    def _visit_row(visit_id, person_id):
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
    def _detail_row(detail_id, visit_id, person_id):
        row = {column: None for column in OMOP_VISIT_DETAIL_COLUMNS}
        row.update(
            {
                "visit_detail_id": detail_id,
                "person_id": person_id,
                "visit_detail_concept_id": 9201,
                "visit_detail_start_date": ATTENDANCE_START.date(),
                "visit_detail_start_datetime": ATTENDANCE_START,
                "visit_detail_end_date": ATTENDANCE_END.date(),
                "visit_detail_end_datetime": ATTENDANCE_END,
                "visit_detail_type_concept_id": 32817,
                "visit_detail_source_value": str(detail_id),
                "visit_occurrence_id": visit_id,
            }
        )
        return row

    @staticmethod
    def _condition_row(condition_id, person_id, visit_id):
        row = {column: None for column in OMOP_CONDITION_OCCURRENCE_COLUMNS}
        row.update(
            {
                "condition_occurrence_id": condition_id,
                "person_id": person_id,
                "condition_concept_id": TARGET_CONDITION_CONCEPT_ID,
                "condition_start_date": date(2024, 3, 1),
                "condition_type_concept_id": TARGET_TYPE_CONCEPT_ID,
                "visit_occurrence_id": visit_id,
                "condition_source_value": "A01.0 [43]",
            }
        )
        return row

    def _seed_source(self, *, station_id=STATION_ID, detail_id=DETAIL_ID):
        with self.engine.begin() as connection:
            connection.execute(self.patient.insert().values(persnr=PERSON_ID))
            connection.execute(
                self.natperson.insert().values(
                    persnr=PERSON_ID, gebdat=datetime(1980, 1, 2), geschlecht="M",
                    sex=13062, storno_datum=None,
                )
            )
            connection.execute(
                self.fall.insert().values(
                    fallid=FALL_ID, persnr=PERSON_ID, aufndat=PARENT_START,
                    entldat=PARENT_END, falltyp=2,
                )
            )
            connection.execute(
                self.fall_status.insert().values(fallid=FALL_ID, fallstatus=11)
            )
            connection.execute(
                self.attendance.insert().values(
                    fallaufenthaltid=detail_id, fallid=FALL_ID, movementtype=157114,
                    staytypeid=11, beginn=ATTENDANCE_START, ende=ATTENDANCE_END,
                    oebeneid_station=station_id, oebeneid_department=DEPARTMENT_ID,
                )
            )

    def _seed_target(self, *, person=True, visit=True, detail=False, condition=False):
        with self.engine.begin() as connection:
            if person:
                connection.execute(self.person.insert().values(self._person_row(PERSON_ID)))
            if visit:
                connection.execute(self.visit.insert().values(self._visit_row(FALL_ID, PERSON_ID)))
            if detail:
                connection.execute(
                    self.detail.insert().values(self._detail_row(DETAIL_ID, FALL_ID, PERSON_ID))
                )
            if condition:
                connection.execute(
                    self.condition.insert().values(
                        self._condition_row(CLASSIFICATION_LOSER, PERSON_ID, FALL_ID)
                    )
                )

    def condition_frames(self):
        diagnoses = pd.DataFrame(
            [{"diagnosis_key": 1, "case_id": FALL_ID, "diagnosis_master_id": 10,
              "diagnosis_code": "A01.0", "catalog_version_id": 43}]
        )
        classifications = pd.DataFrame(
            [
                {"classification_key": CLASSIFICATION_LOSER, "diagnosis_key": 1,
                 "diagnosis_kind_id": 2, "main_or_secondary": "H",
                 "determined_at": "2024-03-01", "cancellation_type_id": None},
                {"classification_key": CLASSIFICATION_WINNER, "diagnosis_key": 1,
                 "diagnosis_kind_id": 5, "main_or_secondary": "N",
                 "determined_at": "2024-03-01", "cancellation_type_id": None},
            ]
        )
        cases = pd.DataFrame(
            [{"case_id": FALL_ID, "person_source_id": PERSON_ID,
              "person_in_target": True, "visit_in_target": True}]
        )
        windows = pd.DataFrame(
            [{"case_id": FALL_ID, "case_start_at": "2024-03-01", "case_end_at": "2024-03-02"}]
        )
        return diagnoses, classifications, cases, windows

    def approved_condition_config(self, **kwargs):
        payload = synthetic_approved_config(**kwargs)
        path = Path(self.tmp_dir.name, "condition_occurrence_mapping.json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        return load_condition_mapping_config(path)

    def _run(self, person_id=PERSON_ID, *, condition=True, **overrides):
        values = {
            "source_schema": "main",
            "target_schema": "main",
            "batch_size": 100,
            "care_site_rule": "none",
            "visit_rules": None,
            "approved_detail_concepts": SYNTHETIC_DETAIL_APPROVAL,
            "as_of": AS_OF,
        }
        if condition:
            values.update(
                {
                    "condition_config": self.approved_condition_config(),
                    "condition_resolver": stub_resolver(),
                    "condition_frames": self.condition_frames(),
                    "title_states": {},
                    "catalog_years": {43: 2024, 21: 2004},
                }
            )
        values.update(overrides)
        return runner.run_single_patient_omop_dry_run(self.engine, person_id, **values)

    def _count(self, table):
        with self.engine.connect() as connection:
            return len(connection.execute(select(table)).all())

    def _target_snapshot(self):
        return {
            table_name: self._count(table)
            for table_name, table in (
                ("person", self.person), ("visit_occurrence", self.visit),
                ("visit_detail", self.detail), ("care_site", self.care_site),
                ("condition_occurrence", self.condition),
            )
        }

    def _visit_rules(self):
        from synthetic_visit_rules import approved_visit_rules

        return approved_visit_rules()

    # ------------------------------------------------------------------ tests

    def test_full_dry_run_classifies_all_five_tables_and_writes_nothing(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        before = self._target_snapshot()
        report = self._run(visit_rules=self._visit_rules())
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
            visit_rules=self._visit_rules(),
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
        report = self._run(visit_rules=self._visit_rules())
        buckets = {name: table.buckets for name, table in report["tables"].items()}
        self.assertEqual(buckets["person"]["already_in_target"], 1)
        self.assertEqual(buckets["visit_occurrence"]["already_in_target"], 1)
        self.assertEqual(buckets["visit_detail"]["already_in_target"], 1)
        # the loaded loser grandfathered the whole group: nothing stays load-ready
        self.assertEqual(report["deduplication"]["grandfathered"], 2)
        self.assertEqual(buckets["condition_occurrence"]["load_ready"], 0)
        self.assertEqual(self._count(self.detail), 1)
        self.assertEqual(self._count(self.condition), 1)

    def test_person_missing_in_source_is_reported_without_failing_the_run(self) -> None:
        report = self._run(
            OTHER_PERSON_ID,
            visit_rules=self._visit_rules(),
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
            visit_rules=self._visit_rules(),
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
        report = self._run(visit_rules=self._visit_rules())
        self.assertEqual(self._target_snapshot(), before)
        care_site = report["care_site"]
        self.assertGreaterEqual(care_site["units_referenced"], 1)
        self.assertGreaterEqual(care_site["units_missing_in_target"], 1)

    def test_bucket_states_are_exclusive(self) -> None:
        self._seed_source()
        self._seed_target(person=True, visit=True)
        report = self._run(visit_rules=self._visit_rules())
        for name, table in report["tables"].items():
            for state in runner.BUCKET_STATES:
                self.assertGreaterEqual(table.buckets[state], 0, name)
        condition = report["tables"]["condition_occurrence"].buckets
        self.assertEqual(condition["load_ready"] + condition["already_in_target"], 1)

    def test_parser_and_module_have_no_write_path(self) -> None:
        parser = runner.build_parser()
        flags = {flag for action in parser._actions for flag in action.option_strings}
        self.assertEqual(flags, {"-h", "--help", "--person-id", "--batch-size", "--care-site-rule"})
        with self.assertRaises(SystemExit):
            parser.parse_args(["--person-id", "1", "--execute"])
        code_lines = [
            line
            for line in Path("run_single_patient_omop_load.py").read_text(
                encoding="utf-8"
            ).splitlines()
            if not line.lstrip().startswith(("#", '"', "*"))
        ]
        code = "\n".join(code_lines)
        for forbidden in (
            'add_argument("--execute"', 'add_argument("--authorize', "execute=True",
            "INSERT INTO", ".insert(", "from load.", "load_person(", "load_visit_occurrence(",
            "load_visit_detail(", "load_condition_occurrence(",
        ):
            self.assertNotIn(forbidden, code)

    def test_person_id_validation(self) -> None:
        self.assertEqual(runner.validate_single_person_id("9001"), 9001)
        for bad in ("0", "-5", "abc", None, 2**31, 1.5):
            with self.assertRaises(ValueError):
                runner.validate_single_person_id(bad)


if __name__ == "__main__":
    unittest.main()

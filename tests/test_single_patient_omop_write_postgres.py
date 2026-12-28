"""Opt-in PostgreSQL proof for the guarded single-patient WRITE mode.

Mirrors the disposable-schema pattern of ``tests/test_person_csv_loader_postgres.py``: both
``SINGLE_PATIENT_WRITE_POSTGRES_INTEGRATION=1`` AND a PostgreSQL
``SINGLE_PATIENT_WRITE_TEST_DATABASE_URL`` are required, every test creates and cascades away a
random schema, and the schema may never be ``orbis`` or ``dev_omop``. The point of this module is
the REAL PostgreSQL behaviour the SQLite suite can only approximate:

* transaction-scoped advisory lock serialization (``pg_advisory_xact_lock``);
* read-your-own-uncommitted-inserts inside one transaction (parent-first promotion);
* whole-patient rollback when the LAST stage fails;
* CD-D13 grandfathering and the load-ready-only write set on real PostgreSQL.

The fixture data is the same synthetic patient as the SQLite harness - no real identifiers, no
real schema, nothing from ``dev_omop`` is read or written.
"""

from collections.abc import Iterator
import json
import os
from pathlib import Path
import threading
import uuid

import pytest
from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    select,
    text,
)
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateSchema, DropSchema

import run_single_patient_omop_load as runner
from shared.condition_occurrence_mapping import load_condition_mapping_config
from single_patient_harness import (
    AS_OF,
    CLASSIFICATION_LOSER,
    CLASSIFICATION_WINNER,
    CONDITION_INTEGER,
    CONDITION_NOT_NULL,
    DEPARTMENT_ID,
    DETAIL_ID,
    DETAIL_INTEGER_COLUMNS,
    DETAIL_REQUIRED_COLUMNS,
    FALL_ID,
    PERSON_ID,
    PERSON_INTEGER_COLUMNS,
    PERSON_REQUIRED_COLUMNS,
    STATION_ID,
    SYNTHETIC_DETAIL_APPROVAL,
    TARGET_CONDITION_CONCEPT_ID,
    TARGET_TYPE_CONCEPT_ID,
    VISIT_INTEGER_COLUMNS,
    VISIT_REQUIRED_COLUMNS,
    SinglePatientFixtureMixin,
    _contract_column,
    stub_resolver,
    synthetic_approved_config,
)
from transform.condition_occurrence_transform import OMOP_CONDITION_OCCURRENCE_COLUMNS
from transform.person_transform import OMOP_PERSON_COLUMNS
from transform.visit_detail_transform import OMOP_VISIT_DETAIL_COLUMNS
from transform.visit_occurrence_transform import OMOP_VISIT_OCCURRENCE_COLUMNS
from validation.care_site_validation import OMOP_CARE_SITE_COLUMNS
from synthetic_visit_rules import approved_visit_rules

OPT_IN_VARIABLE = "SINGLE_PATIENT_WRITE_POSTGRES_INTEGRATION"
DATABASE_URL_VARIABLE = "SINGLE_PATIENT_WRITE_TEST_DATABASE_URL"
FORBIDDEN_SCHEMAS = {"orbis", "dev_omop"}

pytestmark = pytest.mark.postgres_integration


@pytest.fixture(scope="session")
def postgres_engine() -> Iterator[Engine]:
    if os.environ.get(OPT_IN_VARIABLE) != "1":
        pytest.skip(f"Set {OPT_IN_VARIABLE}=1 to opt in to PostgreSQL integration tests")
    database_url = os.environ.get(DATABASE_URL_VARIABLE)
    if not database_url:
        pytest.skip(f"Set {DATABASE_URL_VARIABLE} to a disposable PostgreSQL test database URL")
    if make_url(database_url).get_backend_name() != "postgresql":
        pytest.fail(f"{DATABASE_URL_VARIABLE} must use a PostgreSQL SQLAlchemy URL")

    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect():
            pass
    except SQLAlchemyError as exc:
        engine.dispose()
        pytest.skip(f"PostgreSQL test database is unavailable ({type(exc).__name__})")

    yield engine
    engine.dispose()


@pytest.fixture
def write_schema(postgres_engine: Engine) -> Iterator[str]:
    """One disposable schema holding both synthetic ORBIS source and OMOP target tables."""
    schema_name = f"sp_write_test_{uuid.uuid4().hex}"
    assert schema_name not in FORBIDDEN_SCHEMAS
    metadata = MetaData()

    # --- synthetic ORBIS source (column names mirror the production extractors) ---
    Table(
        "patient", metadata,
        Column("persnr", Integer, primary_key=True), schema=schema_name,
    )
    Table(
        "natperson", metadata,
        Column("persnr", Integer, primary_key=True),
        Column("gebdat", DateTime, nullable=False),
        Column("geschlecht", String),
        Column("sex", Integer),
        Column("storno_datum", DateTime),
        schema=schema_name,
    )
    Table(
        "fall", metadata,
        Column("fallid", Integer, primary_key=True),
        Column("persnr", Integer, nullable=False),
        Column("aufndat", DateTime, nullable=False),
        Column("entldat", DateTime),
        Column("falltyp", Integer, nullable=False),
        schema=schema_name,
    )
    Table(
        "fall_status", metadata,
        Column("fallstatusid", Integer, primary_key=True),
        Column("fallid", Integer, nullable=False),
        Column("fallstatus", Integer),
        Column("stornoartid", Integer),
        schema=schema_name,
    )
    Table(
        "fall_aufenthalt", metadata,
        Column("fallaufenthaltid", Integer, primary_key=True),
        Column("fallid", Integer, nullable=False),
        Column("movementtype", Integer, nullable=False),
        Column("staytypeid", Integer, nullable=False),
        Column("beginn", DateTime),
        Column("ende", DateTime),
        Column("oebeneid_station", Integer),
        Column("oebeneid_department", Integer),
        schema=schema_name,
    )
    # --- OMOP target, installed-contract shapes (mirrors the SQLite harness) ---
    for name, columns, integers, required, primary_key in (
        ("person", OMOP_PERSON_COLUMNS, PERSON_INTEGER_COLUMNS, PERSON_REQUIRED_COLUMNS,
         "person_id"),
        ("visit_occurrence", OMOP_VISIT_OCCURRENCE_COLUMNS, VISIT_INTEGER_COLUMNS,
         VISIT_REQUIRED_COLUMNS, "visit_occurrence_id"),
        ("visit_detail", OMOP_VISIT_DETAIL_COLUMNS, DETAIL_INTEGER_COLUMNS,
         DETAIL_REQUIRED_COLUMNS, "visit_detail_id"),
        ("care_site", OMOP_CARE_SITE_COLUMNS,
         {"care_site_id", "place_of_service_concept_id", "location_id"},
         {"care_site_id"}, "care_site_id"),
        ("condition_occurrence", OMOP_CONDITION_OCCURRENCE_COLUMNS, CONDITION_INTEGER,
         CONDITION_NOT_NULL, "condition_occurrence_id"),
    ):
        Table(
            name, metadata,
            *[
                _contract_column(
                    column, integer_columns=integers, required=required, primary_key=primary_key
                )
                for column in columns
            ],
            schema=schema_name,
        )
    Table(
        "concept", metadata,
        Column("concept_id", Integer, primary_key=True),
        Column("concept_name", String, nullable=False),
        Column("domain_id", String, nullable=False),
        Column("vocabulary_id", String, nullable=False),
        Column("concept_class_id", String, nullable=False),
        Column("concept_code", String, nullable=False),
        Column("standard_concept", String),
        Column("valid_start_date", DateTime, nullable=False),
        Column("valid_end_date", DateTime, nullable=False),
        Column("invalid_reason", String),
        schema=schema_name,
    )
    Table(
        "vocabulary", metadata,
        Column("vocabulary_id", String, primary_key=True),
        Column("vocabulary_name", String, nullable=False),
        Column("vocabulary_reference", String),
        Column("vocabulary_version", String),
        schema=schema_name,
    )

    with postgres_engine.begin() as connection:
        connection.execute(CreateSchema(schema_name))
    try:
        metadata.create_all(postgres_engine)
        yield schema_name
    finally:
        with postgres_engine.begin() as connection:
            connection.execute(DropSchema(schema_name, cascade=True))


def _tables(engine: Engine, schema: str) -> dict:
    """Schema-qualified table handles for seeding and assertions (reflect-on-demand)."""
    metadata = MetaData(schema=schema)
    return {
        name: Table(name, metadata, autoload_with=engine)
        for name in (
            "patient", "natperson", "fall", "fall_status", "fall_aufenthalt",
            "person", "visit_occurrence", "visit_detail", "care_site",
            "condition_occurrence", "concept", "vocabulary",
        )
    }


def _concept_row(concept_id: int, domain: str, *, vocabulary_id=None,
                 concept_class_id="Synthetic", concept_name=None):
    from datetime import datetime

    return {
        "concept_id": concept_id,
        "concept_name": concept_name or f"synthetic-{concept_id}",
        "domain_id": domain,
        "vocabulary_id": vocabulary_id or domain,
        "concept_class_id": concept_class_id,
        "concept_code": str(concept_id),
        "standard_concept": "S",
        "valid_start_date": datetime(1970, 1, 1),
        "valid_end_date": datetime(2099, 12, 31),
        "invalid_reason": None,
    }


@pytest.fixture
def seeded(postgres_engine: Engine, write_schema: str, tmp_path: Path) -> dict:
    """Synthetic patient + visit + attendance + vocabulary in the disposable schema."""
    tables = _tables(postgres_engine, write_schema)
    with postgres_engine.begin() as connection:
        connection.execute(
            tables["vocabulary"].insert(),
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
            tables["concept"].insert(),
            [
                _concept_row(9201, "Visit"),
                _concept_row(9202, "Visit"),
                _concept_row(32817, "Type Concept"),
                _concept_row(8507, "Gender", concept_name="MALE"),
                _concept_row(8532, "Gender", concept_name="FEMALE"),
                _concept_row(TARGET_TYPE_CONCEPT_ID, "Type Concept",
                             vocabulary_id="Condition Type", concept_class_id="Condition Type"),
                _concept_row(TARGET_CONDITION_CONCEPT_ID, "Condition",
                             vocabulary_id="SNOMED", concept_class_id="Clinical Finding"),
            ],
        )
        from single_patient_harness import SinglePatientFixtureMixin as _H

        connection.execute(
            tables["care_site"].insert(),
            [_H._care_site_row(STATION_ID), _H._care_site_row(DEPARTMENT_ID)],
        )
        connection.execute(tables["patient"].insert().values(persnr=PERSON_ID))
        from datetime import datetime

        connection.execute(
            tables["natperson"].insert().values(
                persnr=PERSON_ID, gebdat=datetime(1980, 1, 2), geschlecht="M",
                sex=13062, storno_datum=None,
            )
        )
        connection.execute(
            tables["fall"].insert().values(
                fallid=FALL_ID, persnr=PERSON_ID, aufndat=datetime(2024, 3, 1, 8, 0),
                entldat=datetime(2024, 3, 1, 17, 30), falltyp=2,
            )
        )
        connection.execute(
            tables["fall_status"].insert().values(
                fallstatusid=1, fallid=FALL_ID, fallstatus=11, stornoartid=None
            )
        )
        connection.execute(
            tables["fall_aufenthalt"].insert().values(
                fallaufenthaltid=DETAIL_ID, fallid=FALL_ID, movementtype=157114,
                staytypeid=11, beginn=datetime(2024, 3, 1, 9, 0),
                ende=datetime(2024, 3, 1, 12, 0),
                oebeneid_station=STATION_ID, oebeneid_department=DEPARTMENT_ID,
            )
        )
    payload = synthetic_approved_config()
    mapping_path = tmp_path / "condition_occurrence_mapping.json"
    mapping_path.write_text(json.dumps(payload), encoding="utf-8")
    return {
        "engine": postgres_engine,
        "schema": write_schema,
        "tables": tables,
        "condition_config": load_condition_mapping_config(mapping_path),
    }


def _context(seeded: dict, **overrides) -> dict:
    values = {
        "source_schema": seeded["schema"],
        "target_schema": seeded["schema"],
        "batch_size": 100,
        "care_site_rule": "none",
        "visit_rules": approved_visit_rules(),
        "approved_detail_concepts": SYNTHETIC_DETAIL_APPROVAL,
        "as_of": AS_OF,
        "condition_config": seeded["condition_config"],
        "condition_resolver": stub_resolver(),
        "condition_frames": SinglePatientFixtureMixin.condition_frames(None),
        "title_states": {},
        "catalog_years": {43: 2024, 21: 2004},
    }
    values.update(overrides)
    return values


def _seed_target(seeded: dict, *, person=True, visit=True, detail=False, condition=False) -> None:
    from single_patient_harness import SinglePatientFixtureMixin as _H

    tables = seeded["tables"]
    with seeded["engine"].begin() as connection:
        if person:
            connection.execute(tables["person"].insert().values(_H._person_row(PERSON_ID)))
        if visit:
            connection.execute(
                tables["visit_occurrence"].insert().values(_H._visit_row(FALL_ID, PERSON_ID))
            )
        if detail:
            connection.execute(
                tables["visit_detail"].insert().values(
                    _H._detail_row(DETAIL_ID, FALL_ID, PERSON_ID)
                )
            )
        if condition:
            connection.execute(
                tables["condition_occurrence"].insert().values(
                    _H._condition_row(CLASSIFICATION_LOSER, PERSON_ID, FALL_ID)
                )
            )


def _count(seeded: dict, name: str) -> int:
    with seeded["engine"].connect() as connection:
        return len(connection.execute(select(seeded["tables"][name])).all())


def _stored_condition_ids(seeded: dict) -> list[int]:
    with seeded["engine"].connect() as connection:
        return sorted(
            connection.execute(
                select(seeded["tables"]["condition_occurrence"].c.condition_occurrence_id)
            ).scalars()
        )


def test_pg_one_transaction_promotes_parents_and_commits(seeded: dict) -> None:
    """Empty target: PG sees its own uncommitted inserts, so the full chain lands in ONE run."""
    report = runner.run_single_patient_omop_write(
        seeded["engine"], PERSON_ID, authorized=True, **_context(seeded)
    )
    assert report["write"]["status"] == "committed"
    assert report["write"].get("error") is None
    # PERSON -> VISIT_OCCURRENCE -> VISIT_DETAIL -> CONDITION_OCCURRENCE, promoted mid-run:
    assert report["write"]["loaded"] == {
        "person": 1, "visit_occurrence": 1, "visit_detail": 1, "condition_occurrence": 1,
    }
    for name in ("person", "visit_occurrence", "visit_detail", "condition_occurrence"):
        assert _count(seeded, name) == 1, name
    # CD-D13 kept exactly the group winner on real PostgreSQL as well
    assert _stored_condition_ids(seeded) == [CLASSIFICATION_WINNER]
    # a second authorized run finds nothing left to do
    second = runner.run_single_patient_omop_write(
        seeded["engine"], PERSON_ID, authorized=True, **_context(seeded)
    )
    assert second["write"]["status"] == "noop"
    assert second["write"]["loaded"] == {}


def test_pg_final_condition_failure_rolls_back_whole_patient(seeded: dict) -> None:
    """A failure in the LAST stage undoes every earlier insert of the transaction on PG."""
    _seed_target(seeded)  # person + visit exist; detail/condition would be inserted
    hooks = runner._default_load_hooks(None, None)

    def broken_condition_hook(engine, frame, *, connection, target_schema):
        # the detail insert of THIS transaction has already happened at this point
        raise RuntimeError("synthetic condition failure")

    hooks["condition_occurrence"] = broken_condition_hook
    report = runner.run_single_patient_omop_write(
        seeded["engine"], PERSON_ID, authorized=True, load_hooks=hooks, **_context(seeded)
    )
    assert report["write"]["status"] == "rolled_back"
    assert report["write"]["error"] == "RuntimeError"
    assert _count(seeded, "visit_detail") == 0  # the same-transaction insert is gone
    assert _count(seeded, "condition_occurrence") == 0
    assert _count(seeded, "person") == 1  # pre-existing rows were never touched
    assert _count(seeded, "visit_occurrence") == 1


def test_pg_advisory_lock_serializes_parallel_writers(seeded: dict) -> None:
    """A second writer of the same patient blocks on pg_advisory_xact_lock until the first ends."""
    _seed_target(seeded, detail=True)  # only the condition row is writable for this scenario
    done = threading.Event()
    outcome: dict = {}

    def worker() -> None:
        try:
            outcome["report"] = runner.run_single_patient_omop_write(
                seeded["engine"], PERSON_ID, authorized=True, **_context(seeded)
            )
        finally:
            done.set()

    with seeded["engine"].connect() as blocker:
        transaction = blocker.begin()
        blocker.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, :patient_id)"),
            {"namespace": runner.PATIENT_WRITE_LOCK_NAMESPACE, "patient_id": PERSON_ID},
        )
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        blocked = not done.wait(2.0)  # still waiting while the other transaction holds the lock
        transaction.commit()
    try:
        assert done.wait(60)
        assert blocked, "the second writer must block while the advisory lock is held"
        assert outcome["report"]["write"]["status"] == "committed"
        assert _count(seeded, "condition_occurrence") == 1  # it proceeded only after release
    finally:
        thread.join(timeout=30)


def test_pg_grandfathering_buckets_and_only_approved_rows_load(seeded: dict) -> None:
    """Already-loaded group rows bucket honestly; ambiguous codes never load even on PG."""
    import pandas as pd

    _seed_target(seeded, detail=True, condition=True)  # the loser row is already in the target
    diagnoses, classifications, cases, windows = SinglePatientFixtureMixin.condition_frames(None)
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
    context = _context(seeded, condition_frames=(diagnoses, classifications, cases, windows))
    report = runner.run_single_patient_omop_write(
        seeded["engine"], PERSON_ID, authorized=True, **context
    )
    buckets = report["tables"]["condition_occurrence"].buckets
    assert report["deduplication"]["grandfathered"] == 2
    assert buckets["already_in_target"] == 1  # the loaded loser itself, honestly
    assert buckets["excluded"] == 1  # the winner: never re-inserted
    assert buckets["pending"] == 1  # the ambiguous code stays PENDING_REVIEW (CD-D5)
    assert buckets["load_ready"] == 0
    assert report["write"]["status"] == "noop"
    assert report["write"]["loaded"] == {}
    assert _stored_condition_ids(seeded) == [CLASSIFICATION_LOSER]

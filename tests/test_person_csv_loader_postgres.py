"""Opt-in PostgreSQL integration tests using disposable per-test schemas."""

import os
from collections.abc import Iterator
from pathlib import Path
import uuid

import pandas as pd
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
)
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateSchema, DropSchema

from load.person_csv_loader import load_person_csv
from validation.person_validation import REQUIRED_PERSON_COLUMNS


OPT_IN_VARIABLE = "PERSON_LOADER_POSTGRES_INTEGRATION"
DATABASE_URL_VARIABLE = "PERSON_LOADER_TEST_DATABASE_URL"

pytestmark = pytest.mark.postgres_integration
PERSON_COLUMNS = (
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "month_of_birth",
    "day_of_birth",
    "birth_datetime",
    "race_concept_id",
    "ethnicity_concept_id",
    "location_id",
    "provider_id",
    "care_site_id",
    "person_source_value",
    "gender_source_value",
    "gender_source_concept_id",
    "race_source_value",
    "race_source_concept_id",
    "ethnicity_source_value",
    "ethnicity_source_concept_id",
)
INTEGER_COLUMNS = {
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
REQUIRED_COLUMNS = {
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
}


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
def person_schema(postgres_engine: Engine) -> Iterator[tuple[str, Table]]:
    schema_name = f"person_loader_test_{uuid.uuid4().hex}"
    if schema_name == "dev_omop":
        pytest.fail("Integration tests must never use dev_omop")

    with postgres_engine.begin() as connection:
        connection.execute(CreateSchema(schema_name))

    metadata = MetaData()
    person_table = Table(
        "person",
        metadata,
        *[
            Column(
                name,
                Integer if name in INTEGER_COLUMNS else (
                    DateTime if name == "birth_datetime" else String
                ),
                primary_key=name == "person_id",
                nullable=name not in REQUIRED_COLUMNS,
            )
            for name in PERSON_COLUMNS
        ],
        schema=schema_name,
    )
    try:
        metadata.create_all(postgres_engine)
        yield schema_name, person_table
    finally:
        with postgres_engine.begin() as connection:
            connection.execute(DropSchema(schema_name, cascade=True))


def _person_row(person_id: str) -> dict[str, object]:
    return {
        "person_id": person_id,
        "gender_concept_id": 8507,
        "year_of_birth": 1980,
        "month_of_birth": 12,
        "day_of_birth": 31,
        "birth_datetime": None,
        "race_concept_id": 0,
        "ethnicity_concept_id": 0,
        "location_id": None,
        "provider_id": None,
        "care_site_id": None,
        "person_source_value": f"synthetic-{person_id}",
        "gender_source_value": "M",
        "gender_source_concept_id": None,
        "race_source_value": None,
        "race_source_concept_id": None,
        "ethnicity_source_value": None,
        "ethnicity_source_concept_id": None,
    }


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    pd.DataFrame(rows).to_csv(path, index=False)


def test_dry_run_does_not_insert(
    postgres_engine: Engine,
    person_schema: tuple[str, Table],
    tmp_path: Path,
) -> None:
    schema_name, person_table = person_schema
    input_path = tmp_path / "person.csv"
    report_path = tmp_path / "report.csv"
    _write_csv(input_path, [_person_row("1001")])

    result = load_person_csv(
        postgres_engine,
        input_path,
        report_path,
        target_schema=schema_name,
    )

    with postgres_engine.connect() as connection:
        count = connection.execute(select(person_table.c.person_id)).all()
    assert result.dry_run
    assert result.loaded_rows == 0
    assert count == []
    assert pd.read_csv(report_path).loc[0, "load_status"] == "dry_run_ready"


def test_successful_execute_commits_rows(
    postgres_engine: Engine,
    person_schema: tuple[str, Table],
    tmp_path: Path,
) -> None:
    schema_name, person_table = person_schema
    input_path = tmp_path / "person.csv"
    report_path = tmp_path / "report.csv"
    _write_csv(input_path, [_person_row("1002"), _person_row("1003")])

    result = load_person_csv(
        postgres_engine,
        input_path,
        report_path,
        target_schema=schema_name,
        execute=True,
    )

    with postgres_engine.connect() as connection:
        ids = connection.execute(select(person_table.c.person_id)).scalars().all()
    assert result.loaded_rows == 2
    assert sorted(ids) == [1002, 1003]
    assert pd.read_csv(report_path)["load_status"].tolist() == ["loaded", "loaded"]


def test_duplicate_ids_in_csv_are_rejected(
    postgres_engine: Engine,
    person_schema: tuple[str, Table],
    tmp_path: Path,
) -> None:
    schema_name, person_table = person_schema
    input_path = tmp_path / "person.csv"
    report_path = tmp_path / "report.csv"
    _write_csv(input_path, [_person_row("1004"), _person_row("01004")])

    result = load_person_csv(
        postgres_engine,
        input_path,
        report_path,
        target_schema=schema_name,
        execute=True,
    )

    with postgres_engine.connect() as connection:
        ids = connection.execute(select(person_table.c.person_id)).all()
    report = pd.read_csv(report_path)
    assert result.invalid_rows == 2
    assert ids == []
    assert report["load_status"].tolist() == ["invalid", "invalid"]
    assert report["validation_issues"].str.contains("duplicate").all()


def test_existing_target_person_id_is_reported_and_skipped(
    postgres_engine: Engine,
    person_schema: tuple[str, Table],
    tmp_path: Path,
) -> None:
    schema_name, person_table = person_schema
    with postgres_engine.begin() as connection:
        connection.execute(person_table.insert(), _person_row("1005"))

    input_path = tmp_path / "person.csv"
    report_path = tmp_path / "report.csv"
    _write_csv(input_path, [_person_row("01005"), _person_row("1006")])
    result = load_person_csv(
        postgres_engine,
        input_path,
        report_path,
        target_schema=schema_name,
        execute=True,
    )

    with postgres_engine.connect() as connection:
        ids = connection.execute(select(person_table.c.person_id)).scalars().all()
    assert result.existing_rows == 1
    assert result.loaded_rows == 1
    assert sorted(ids) == [1005, 1006]
    assert pd.read_csv(report_path)["load_status"].tolist() == ["already_exists", "loaded"]


def test_failed_insert_rolls_back_the_transaction(
    postgres_engine: Engine,
    person_schema: tuple[str, Table],
    tmp_path: Path,
) -> None:
    schema_name, person_table = person_schema
    with postgres_engine.begin() as connection:
        connection.exec_driver_sql(
            f'ALTER TABLE "{schema_name}".person '
            "ADD CONSTRAINT reject_person_1008 CHECK (person_id <> 1008)"
        )

    input_path = tmp_path / "person.csv"
    report_path = tmp_path / "report.csv"
    _write_csv(input_path, [_person_row("1007"), _person_row("1008")])

    with pytest.raises(SQLAlchemyError):
        load_person_csv(
            postgres_engine,
            input_path,
            report_path,
            target_schema=schema_name,
            execute=True,
        )

    with postgres_engine.connect() as connection:
        ids = connection.execute(select(person_table.c.person_id)).all()
    report = pd.read_csv(report_path)
    assert ids == []
    assert report["load_status"].tolist() == ["database_error", "database_error"]


@pytest.mark.parametrize("missing_column", sorted(REQUIRED_PERSON_COLUMNS))
def test_required_person_columns_are_enforced(
    postgres_engine: Engine,
    person_schema: tuple[str, Table],
    tmp_path: Path,
    missing_column: str,
) -> None:
    schema_name, _ = person_schema
    row = _person_row("1009")
    del row[missing_column]
    input_path = tmp_path / "person.csv"
    report_path = tmp_path / "report.csv"
    _write_csv(input_path, [row])

    with pytest.raises(ValueError, match="missing required PERSON columns"):
        load_person_csv(
            postgres_engine,
            input_path,
            report_path,
            target_schema=schema_name,
        )

    report = pd.read_csv(report_path)
    assert report.loc[0, "load_status"] == "invalid_input"
    assert missing_column in report.loc[0, "validation_issues"]


def test_target_table_must_have_required_person_columns(
    postgres_engine: Engine,
    person_schema: tuple[str, Table],
    tmp_path: Path,
) -> None:
    schema_name, person_table = person_schema
    person_table.drop(postgres_engine)
    incomplete_table = Table(
        "person",
        MetaData(),
        Column("person_id", Integer, primary_key=True),
        Column("gender_concept_id", Integer, nullable=False),
        Column("year_of_birth", Integer),
        Column("race_concept_id", Integer, nullable=False),
        schema=schema_name,
    )
    incomplete_table.create(postgres_engine)
    input_path = tmp_path / "person.csv"
    report_path = tmp_path / "report.csv"
    _write_csv(input_path, [_person_row("1010")])

    with pytest.raises(ValueError, match="Target PERSON table is missing required columns"):
        load_person_csv(
            postgres_engine,
            input_path,
            report_path,
            target_schema=schema_name,
        )

    report = pd.read_csv(report_path)
    assert report.loc[0, "load_status"] == "target_schema_error"
    assert "ethnicity_concept_id" in report.loc[0, "validation_issues"]

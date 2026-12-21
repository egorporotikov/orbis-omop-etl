"""Synthetic ORBIS and OMOP tables for the CONDITION_OCCURRENCE readiness tests.

The module is deliberately not named ``test_*`` so both test runners can import it. It builds an
in-memory SQLite database holding the measured ORBIS diagnosis chain next to a small OMOP
vocabulary, and it never touches a real schema. Column names follow the measured source columns so a
renamed source column breaks the tests instead of passing silently.
"""

from datetime import date, datetime

from sqlalchemy import Column, Date, DateTime, Integer, MetaData, String, Table, create_engine, insert


SOURCE_TABLES = (
    "diagnosen",
    "fall_diagnosen",
    "fall",
    "fall_status",
    "fall_diag_arten",
    "diagnosetyp",
    "diagnoseart",
)

TARGET_TABLES = ("person", "visit_occurrence", "care_site", "concept", "concept_relationship", "vocabulary")

CATALOG_VERSION_CURRENT = 43
CATALOG_VERSION_LEGACY = 21
TARGET_VOCABULARY_VERSION = "ICD10GM 2026"
AS_OF = date(2026, 12, 21)


def build_tables(metadata: MetaData, schema: str = "main") -> dict[str, Table]:
    """Declare the measured source columns and the installed target columns of the diagnosis chain."""
    tables = {}
    tables["diagnosen"] = Table(
        "diagnosen",
        metadata,
        Column("diagnoseid", Integer, primary_key=True),
        Column("diagnr", String, nullable=False),
        Column("diagtypid", Integer, nullable=False),
        Column("diagbez", String),
        Column("diagkurz", String),
        schema=schema,
    )
    tables["fall_diagnosen"] = Table(
        "fall_diagnosen",
        metadata,
        Column("falldiagnosenid", Integer, primary_key=True),
        Column("fallid", Integer, nullable=False),
        Column("diagnoseid", Integer, nullable=False),
        Column("sekdiagnoseid", Integer),
        Column("sekfremddiagid", Integer),
        Column("zuord", Integer),
        Column("hauskatalog", String),
        schema=schema,
    )
    tables["fall"] = Table(
        "fall",
        metadata,
        Column("fallid", Integer, primary_key=True),
        Column("persnr", Integer),
        Column("falltyp", Integer),
        Column("aufndat", DateTime),
        Column("entldat", DateTime),
        schema=schema,
    )
    tables["fall_status"] = Table(
        "fall_status",
        metadata,
        Column("fallstatusid", Integer, primary_key=True),
        Column("fallid", Integer, nullable=False),
        Column("fallstatus", Integer),
        Column("stornoartid", Integer),
        schema=schema,
    )
    tables["fall_diag_arten"] = Table(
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
        Column("fremddiagid", Integer),
        Column("fallid_trans", Integer),
        schema=schema,
    )
    tables["diagnosetyp"] = Table(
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
        schema=schema,
    )
    tables["diagnoseart"] = Table(
        "diagnoseart",
        metadata,
        Column("diagartid", Integer, primary_key=True),
        Column("diagart", String),
        Column("diagartkurz", String),
        Column("diagunter_oberart", Integer),
        Column("diagtypid", Integer),
        schema=schema,
    )
    tables["person"] = Table(
        "person",
        metadata,
        Column("person_id", Integer, primary_key=True),
        Column("person_source_value", String),
        schema=schema,
    )
    tables["visit_occurrence"] = Table(
        "visit_occurrence",
        metadata,
        Column("visit_occurrence_id", Integer, primary_key=True),
        Column("person_id", Integer),
        Column("visit_source_value", String),
        schema=schema,
    )
    tables["care_site"] = Table(
        "care_site",
        metadata,
        Column("care_site_id", Integer, primary_key=True),
        Column("care_site_name", String),
        Column("care_site_source_value", String),
        Column("place_of_service_concept_id", Integer),
        Column("location_id", Integer),
        Column("place_of_service_source_value", String),
        schema=schema,
    )
    tables["concept"] = Table(
        "concept",
        metadata,
        Column("concept_id", Integer, primary_key=True),
        Column("concept_name", String, nullable=False),
        Column("domain_id", String, nullable=False),
        Column("vocabulary_id", String, nullable=False),
        Column("concept_class_id", String, nullable=False),
        Column("standard_concept", String),
        Column("concept_code", String, nullable=False),
        Column("valid_start_date", Date, nullable=False),
        Column("valid_end_date", Date, nullable=False),
        Column("invalid_reason", String),
        schema=schema,
    )
    tables["concept_relationship"] = Table(
        "concept_relationship",
        metadata,
        Column("concept_id_1", Integer, primary_key=True),
        Column("concept_id_2", Integer, primary_key=True),
        Column("relationship_id", String, primary_key=True),
        Column("valid_start_date", Date, nullable=False),
        Column("valid_end_date", Date, nullable=False),
        Column("invalid_reason", String),
        schema=schema,
    )
    tables["vocabulary"] = Table(
        "vocabulary",
        metadata,
        Column("vocabulary_id", String, primary_key=True),
        Column("vocabulary_name", String, nullable=False),
        Column("vocabulary_reference", String),
        Column("vocabulary_version", String),
        Column("vocabulary_concept_id", Integer),
        schema=schema,
    )
    return tables


def concept_row(
    concept_id: int,
    code: str,
    *,
    vocabulary_id: str = "ICD10GM",
    domain_id: str = "Condition",
    standard: str | None = None,
    invalid: str | None = None,
) -> dict[str, object]:
    return {
        "concept_id": concept_id,
        "concept_name": f"synthetic {code}",
        "domain_id": domain_id,
        "vocabulary_id": vocabulary_id,
        "concept_class_id": "Synthetic",
        "standard_concept": standard,
        "concept_code": code,
        "valid_start_date": date(2000, 1, 1),
        "valid_end_date": date(2099, 12, 31),
        "invalid_reason": invalid,
    }


def relationship_row(source_id: int, target_id: int) -> dict[str, object]:
    return {
        "concept_id_1": source_id,
        "concept_id_2": target_id,
        "relationship_id": "Maps to",
        "valid_start_date": date(2000, 1, 1),
        "valid_end_date": date(2099, 12, 31),
        "invalid_reason": None,
    }


def diagnosis_row(
    diagnoseid: int, code: str, catalog_version_id: int, *, bez: str | None = None, kurz: str | None = None
) -> dict[str, object]:
    return {
        "diagnoseid": diagnoseid,
        "diagnr": code,
        "diagtypid": catalog_version_id,
        "diagbez": bez,
        "diagkurz": kurz,
    }


def case_row(
    fallid: int, persnr: int | None, falltyp: int, *, aufndat: object = None, entldat: object = None
) -> dict[str, object]:
    return {"fallid": fallid, "persnr": persnr, "falltyp": falltyp, "aufndat": aufndat, "entldat": entldat}


def assignment_row(
    falldiagnosenid: int,
    fallid: int,
    diagnoseid: int,
    *,
    sekdiagnoseid: int | None = None,
    sekfremddiagid: int | None = None,
    zuord: int | None = None,
    hauskatalog: str | None = "N",
) -> dict[str, object]:
    return {
        "falldiagnosenid": falldiagnosenid,
        "fallid": fallid,
        "diagnoseid": diagnoseid,
        "sekdiagnoseid": sekdiagnoseid,
        "sekfremddiagid": sekfremddiagid,
        "zuord": zuord,
        "hauskatalog": hauskatalog,
    }


def classification_row(
    falldiagartid: int,
    fall_diagnosenid: int,
    *,
    diagartid: int | None = 1,
    diagnosistype: int | None = 1,
    hauptneben: str | None = "N",
    feststdatum: object = None,
    verdacht: str | None = None,
    stornoartid: int | None = None,
    todesursache: str | None = "N",
    gueltig_bis: object = None,
    oebeneid: int | None = None,
    fall_ambuid: int | None = None,
    diacosid: int | None = None,
    fremddiagid: int | None = None,
    fallid_trans: int | None = None,
) -> dict[str, object]:
    return {
        "falldiagartid": falldiagartid,
        "fall_diagnosenid": fall_diagnosenid,
        "diagartid": diagartid,
        "diagnosistype": diagnosistype,
        "hauptneben": hauptneben,
        "feststdatum": feststdatum,
        "verdacht": verdacht,
        "stornoartid": stornoartid,
        "todesursache": todesursache,
        "gueltig_bis": gueltig_bis,
        "oebeneid": oebeneid,
        "fall_ambuid": fall_ambuid,
        "diacosid": diacosid,
        "fremddiagid": fremddiagid,
        "fallid_trans": fallid_trans,
    }


def status_row(fallstatusid: int, fallid: int, fallstatus: int, *, stornoartid: int | None = None) -> dict:
    return {"fallstatusid": fallstatusid, "fallid": fallid, "fallstatus": fallstatus, "stornoartid": stornoartid}


def create_condition_database() -> tuple[object, dict[str, Table]]:
    """Create the synthetic diagnosis database and return it with its table handles."""
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    tables = build_tables(metadata)
    metadata.create_all(engine)
    return engine, tables


def create_scenario_database() -> tuple[object, dict[str, Table]]:
    """Create the diagnosis database with one measured-shaped scenario of seven diagnosed rows."""
    engine, tables = create_condition_database()
    with engine.begin() as connection:
        connection.execute(
            insert(tables["concept"]),
            [
                concept_row(1001, "A01.0"),
                concept_row(1002, "B02.1"),
                concept_row(1003, "C03.2"),
                concept_row(1005, "D04.3", invalid="D"),
                concept_row(1006, "E05.4"),
                concept_row(2001, "S1", vocabulary_id="SNOMED", standard="S"),
                concept_row(2002, "S2", vocabulary_id="SNOMED", standard="S"),
                concept_row(
                    2003, "L1", vocabulary_id="LOINC", domain_id="Measurement", standard="S"
                ),
            ],
        )
        connection.execute(
            insert(tables["concept_relationship"]),
            [
                relationship_row(1001, 2001),
                relationship_row(1002, 2001),
                relationship_row(1002, 2002),
                relationship_row(1006, 2003),
            ],
        )
        connection.execute(
            insert(tables["vocabulary"]),
            [
                {
                    "vocabulary_id": "ICD10GM",
                    "vocabulary_name": "ICD10GM",
                    "vocabulary_reference": None,
                    "vocabulary_version": TARGET_VOCABULARY_VERSION,
                    "vocabulary_concept_id": 4082490,
                }
            ],
        )
        connection.execute(
            insert(tables["diagnosen"]),
            [
                diagnosis_row(7001, "A01.0", CATALOG_VERSION_CURRENT, bez="Beschreibung", kurz="Kurz"),
                diagnosis_row(7002, "B02.1", CATALOG_VERSION_CURRENT, bez="Beschreibung"),
                diagnosis_row(7003, "C03.2", CATALOG_VERSION_CURRENT),
                diagnosis_row(7004, "Z99.9", CATALOG_VERSION_CURRENT),
                diagnosis_row(7005, "D04.3", CATALOG_VERSION_LEGACY),
                diagnosis_row(7006, "E05.4", CATALOG_VERSION_LEGACY),
                diagnosis_row(7007, "A01.0", CATALOG_VERSION_LEGACY),
            ],
        )
        connection.execute(
            insert(tables["fall"]),
            [
                case_row(501, 9001, 2, aufndat=datetime(2024, 4, 30), entldat=datetime(2024, 5, 12)),
                case_row(502, 9002, 1, aufndat=datetime(2024, 6, 1)),
            ],
        )
        connection.execute(
            insert(tables["fall_status"]),
            [status_row(601, 501, 1), status_row(602, 502, 7)],
        )
        connection.execute(
            insert(tables["fall_diagnosen"]),
            [
                assignment_row(8001, 501, 7001, zuord=1),
                assignment_row(8002, 501, 7002),
                assignment_row(8003, 501, 7003, sekdiagnoseid=7004),
                assignment_row(8004, 502, 7004, sekfremddiagid=1),
                assignment_row(8005, 501, 7005),
                assignment_row(8006, 502, 7006),
                assignment_row(8007, 501, 7007),
            ],
        )
        connection.execute(
            insert(tables["fall_diag_arten"]),
            [
                classification_row(
                    9001, 8001, hauptneben="H", feststdatum=datetime(2024, 5, 1), oebeneid=17062,
                    fallid_trans=501,
                ),
                classification_row(9002, 8001, diagartid=5, hauptneben="N", feststdatum=datetime(20, 1, 1)),
                classification_row(9003, 8002, hauptneben="H", feststdatum=datetime(2026, 12, 1), verdacht="V"),
                classification_row(
                    9004, 8002, hauptneben="H", feststdatum=datetime(4000, 1, 1), stornoartid=3,
                    todesursache="J", gueltig_bis=datetime(2026, 1, 1),
                ),
                classification_row(9005, 8003, diagartid=5, hauptneben="N", feststdatum=None),
            ],
        )
        connection.execute(
            insert(tables["person"]),
            [{"person_id": 9001, "person_source_value": "9001"}],
        )
        connection.execute(
            insert(tables["visit_occurrence"]),
            [{"visit_occurrence_id": 501, "person_id": 9001, "visit_source_value": "501"}],
        )
        connection.execute(
            insert(tables["care_site"]),
            [
                {
                    "care_site_id": 17062,
                    "care_site_name": "Station A",
                    "care_site_source_value": "STA",
                    "place_of_service_concept_id": None,
                    "location_id": None,
                    "place_of_service_source_value": None,
                }
            ],
        )
        connection.execute(
            insert(tables["diagnosetyp"]),
            [
                {
                    "diagtypid": CATALOG_VERSION_CURRENT,
                    "diagtyp": "ICD-10-GM Version 2026 (BfArM)",
                    "diagtypkurz": "GM26",
                    "code301": "H26",
                    "hl7kurz": "I10GM26",
                    "cc": "DE",
                    "haus_gesetz": "G",
                    "stichtag_stat": None,
                },
                {
                    "diagtypid": CATALOG_VERSION_LEGACY,
                    "diagtyp": "ICD 10 Version 2004",
                    "diagtypkurz": "I04",
                    "code301": None,
                    "hl7kurz": None,
                    "cc": "DE",
                    "haus_gesetz": "H",
                    "stichtag_stat": None,
                },
            ],
        )
        connection.execute(
            insert(tables["diagnoseart"]),
            [
                {
                    "diagartid": 1,
                    "diagart": "Gesichert",
                    "diagartkurz": "G",
                    "diagunter_oberart": 1,
                    "diagtypid": CATALOG_VERSION_CURRENT,
                },
                {
                    "diagartid": 5,
                    "diagart": "Zusatzdiagnose",
                    "diagartkurz": "Z",
                    "diagunter_oberart": 1,
                    "diagtypid": CATALOG_VERSION_CURRENT,
                },
            ],
        )
    return engine, tables

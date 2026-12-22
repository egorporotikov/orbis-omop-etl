"""Read-only extraction of ORBIS diagnosis sources for the CONDITION_OCCURRENCE readiness check.

Every statement here is a SELECT inside a READ ONLY transaction and every result is bounded.
The extractor never resolves a concept, never selects among ambiguous targets, and never writes.
"""

from collections.abc import Sequence
import re

import pandas as pd
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from extract.postgres_utils import fetch_dataframe


DEFAULT_BATCH_SIZE = 1000
DEFAULT_MAX_DIAGNOSIS_ROWS = 50_000
DEFAULT_MAX_CLASSIFICATION_ROWS = 150_000
DEFAULT_MAX_CASE_ROWS = 20_000
MAX_PERSON_LIMIT = 100

CLASSIFIABLE_CASE_STATUSES = (1, 11)

_SCHEMA_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_CONDITION_SOURCE_TABLES = (
    "diagnosen",
    "fall_diagnosen",
    "fall_diag_arten",
    "diagnosetyp",
    "diagnoseart",
    "fall",
    "fall_status",
)

_CONDITION_TARGET_TABLES = ("person", "visit_occurrence", "care_site")


def _validate_schema(value: str) -> str:
    if not isinstance(value, str) or not _SCHEMA_IDENTIFIER.fullmatch(value):
        raise ValueError("schema must be a valid SQL identifier")
    return value


def _validate_positive(value: int, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def validate_person_limit(person_limit: int) -> int:
    """Reject any person selection above the read-only sample ceiling instead of clamping it."""
    limit = _validate_positive(person_limit, "person_limit")
    if limit > MAX_PERSON_LIMIT:
        raise ValueError(
            f"person_limit must not exceed {MAX_PERSON_LIMIT}; the readiness check is a bounded "
            "read-only sample and never a bulk extraction"
        )
    return limit


def require_source_tables(connection: Connection, source_schema: str, target_schema: str) -> None:
    """Fail before any diagnosis query when a measured source or target table is absent."""
    from sqlalchemy import inspect

    schema = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    inspector = inspect(connection)
    available_source = set(inspector.get_table_names(schema=schema))
    available_target = set(inspector.get_table_names(schema=target))
    missing = sorted(set(_CONDITION_SOURCE_TABLES) - available_source)
    missing_target = sorted(set(_CONDITION_TARGET_TABLES) - available_target)
    if missing or missing_target:
        parts = []
        if missing:
            parts.append(f"{schema}: " + ", ".join(missing))
        if missing_target:
            parts.append(f"{target}: " + ", ".join(missing_target))
        raise ValueError("CONDITION_OCCURRENCE readiness is missing tables: " + "; ".join(parts))


def select_condition_person_ids(
    connection: Connection,
    *,
    source_schema: str,
    person_limit: int,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> list[int]:
    """Return the smallest person numbers that carry case diagnoses, ordered deterministically."""
    schema = _validate_schema(source_schema)
    limit = validate_person_limit(person_limit)
    statement = text(
        f"SELECT fa.persnr AS persnr "
        f"FROM {schema}.fall_diagnosen fd "
        f"JOIN {schema}.fall fa ON fa.fallid = fd.fallid "
        f"WHERE fa.persnr IS NOT NULL "
        f"GROUP BY fa.persnr ORDER BY fa.persnr LIMIT :person_limit"
    )
    frame = fetch_dataframe(
        connection,
        statement.bindparams(person_limit=limit),
        batch_size=batch_size,
        row_limit=limit,
    )
    if frame.empty:
        return []
    return [int(value) for value in frame["persnr"].tolist()]


def extract_condition_cases(
    connection: Connection,
    *,
    source_schema: str,
    target_schema: str,
    person_ids: Sequence[int],
    max_rows: int = DEFAULT_MAX_CASE_ROWS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> pd.DataFrame:
    """Extract the cases of the selected persons with their PERSON and VISIT reference state."""
    schema = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    ids = [int(value) for value in person_ids]
    if not ids:
        return pd.DataFrame()
    statuses = ", ".join(str(int(value)) for value in CLASSIFIABLE_CASE_STATUSES)
    statement = text(
        f"SELECT fa.fallid AS case_id, "
        f"       fa.persnr AS person_source_id, "
        f"       fa.falltyp AS case_type, "
        f"       (fa.aufndat IS NOT NULL) AS case_start_present, "
        f"       (fa.entldat IS NOT NULL) AS case_end_present, "
        f"       (fa.persnr IS NOT NULL) AS person_present, "
        f"       EXISTS (SELECT 1 FROM {target}.person p WHERE p.person_id = fa.persnr) "
        f"           AS person_in_target, "
        f"       EXISTS (SELECT 1 FROM {target}.visit_occurrence v "
        f"                WHERE v.visit_occurrence_id = fa.fallid) AS visit_in_target, "
        f"       EXISTS (SELECT 1 FROM {schema}.fall_status fs "
        f"                WHERE fs.fallid = fa.fallid AND fs.fallstatus IN ({statuses}) "
        f"                  AND fs.stornoartid IS NULL) AS case_status_classifiable "
        f"FROM {schema}.fall fa "
        f"WHERE fa.persnr IN :person_ids ORDER BY fa.fallid"
    ).bindparams(bindparam("person_ids", tuple(ids), expanding=True))
    return _fetch_bounded(connection, statement, max_rows=max_rows, batch_size=batch_size, label="case")


def extract_condition_diagnoses(
    connection: Connection,
    *,
    source_schema: str,
    person_ids: Sequence[int],
    max_rows: int = DEFAULT_MAX_DIAGNOSIS_ROWS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> pd.DataFrame:
    """Extract case-diagnosis rows keyed by the measured pair (diagnr, diagtypid)."""
    schema = _validate_schema(source_schema)
    ids = [int(value) for value in person_ids]
    if not ids:
        return pd.DataFrame()
    statement = text(
        f"SELECT fd.falldiagnosenid AS diagnosis_key, "
        f"       fd.fallid AS case_id, "
        f"       fd.diagnoseid AS diagnosis_master_id, "
        f"       d.diagnr AS diagnosis_code, "
        f"       d.diagtypid AS catalog_version_id, "
        f"       (COALESCE(d.diagbez, '') <> '') AS description_present, "
        f"       (COALESCE(d.diagkurz, '') <> '') AS short_text_present, "
        f"       (d.diagnr LIKE '%*%') AS code_has_star, "
        f"       (d.diagnr LIKE '%-%') AS code_has_dagger, "
        f"       (d.diagnr NOT LIKE '%.%') AS code_has_no_dot, "
        f"       (fd.sekdiagnoseid IS NOT NULL) AS secondary_code_present, "
        f"       (COALESCE(fd.sekfremddiagid, '') <> '') AS external_secondary_present, "
        f"       fd.zuord AS assignment_code, "
        f"       fd.hauskatalog AS house_catalog_flag "
        f"FROM {schema}.fall_diagnosen fd "
        f"JOIN {schema}.diagnosen d ON d.diagnoseid = fd.diagnoseid "
        f"JOIN {schema}.fall fa ON fa.fallid = fd.fallid "
        f"WHERE fa.persnr IN :person_ids ORDER BY fd.falldiagnosenid"
    ).bindparams(bindparam("person_ids", tuple(ids), expanding=True))
    return _fetch_bounded(
        connection, statement, max_rows=max_rows, batch_size=batch_size, label="diagnosis"
    )


def extract_condition_classifications(
    connection: Connection,
    *,
    source_schema: str,
    target_schema: str,
    person_ids: Sequence[int],
    max_rows: int = DEFAULT_MAX_CLASSIFICATION_ROWS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> pd.DataFrame:
    """Extract the classification rows of the selected persons' diagnoses with their flags."""
    schema = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    ids = [int(value) for value in person_ids]
    if not ids:
        return pd.DataFrame()
    statement = text(
        f"SELECT a.falldiagartid AS classification_key, "
        f"       a.fall_diagnosenid AS diagnosis_key, "
        f"       a.diagartid AS diagnosis_kind_id, "
        f"       a.diagnosistype AS diagnosis_type_code, "
        f"       a.hauptneben AS main_or_secondary, "
        f"       a.feststdatum AS determined_at, "
        f"       a.verdacht AS suspicion_code, "
        f"       a.stornoartid AS cancellation_type_id, "
        f"       (a.todesursache = 'J') AS cause_of_death_flag, "
        f"       (a.gueltig_bis IS NOT NULL) AS validity_closed, "
        f"       (a.oebeneid IS NOT NULL) AS orga_unit_present, "
        f"       EXISTS (SELECT 1 FROM {target}.care_site cs WHERE cs.care_site_id = a.oebeneid) "
        f"           AS orga_unit_in_target, "
        f"       (COALESCE(a.fall_ambuid, 0) <> 0) AS outpatient_case_present, "
        f"       (COALESCE(a.diacosid, 0) <> 0) AS diacos_reference_present, "
        f"       (COALESCE(a.fremddiagid, '') <> '') AS external_code_present, "
        f"       (ft.fallid IS NULL) AS case_reference_missing "
        f"FROM {schema}.fall_diag_arten a "
        f"LEFT JOIN {schema}.fall ft ON ft.fallid = a.fallid_trans "
        f"WHERE a.fall_diagnosenid IN ( "
        f"       SELECT fd.falldiagnosenid FROM {schema}.fall_diagnosen fd "
        f"       JOIN {schema}.fall fa ON fa.fallid = fd.fallid "
        f"       WHERE fa.persnr IN :person_ids) "
        f"ORDER BY a.falldiagartid"
    ).bindparams(bindparam("person_ids", tuple(ids), expanding=True))
    return _fetch_bounded(
        connection, statement, max_rows=max_rows, batch_size=batch_size, label="classification"
    )


def extract_condition_case_windows(
    connection: Connection,
    *,
    source_schema: str,
    person_ids: Sequence[int],
    max_rows: int = DEFAULT_MAX_CASE_ROWS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> pd.DataFrame:
    """Extract the admission and discharge timestamps of the selected persons' cases.

    ``extract_condition_cases`` carries only the presence flags of the case window; the CD-D3
    plausibility window needs the timestamps themselves. Read-only, bounded, no concept is touched.
    """
    schema = _validate_schema(source_schema)
    ids = [int(value) for value in person_ids]
    if not ids:
        return pd.DataFrame(columns=["case_id", "case_start_at", "case_end_at"])
    statement = text(
        f"SELECT fa.fallid AS case_id, "
        f"       fa.aufndat AS case_start_at, "
        f"       fa.entldat AS case_end_at "
        f"FROM {schema}.fall fa "
        f"WHERE fa.persnr IN :person_ids ORDER BY fa.fallid"
    ).bindparams(bindparam("person_ids", tuple(ids), expanding=True))
    return _fetch_bounded(
        connection, statement, max_rows=max_rows, batch_size=batch_size, label="case window"
    )


def extract_catalog_dictionary(
    connection: Connection,
    *,
    source_schema: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> pd.DataFrame:
    """Read the diagnosis catalog/version dictionary (measured: 30 rows)."""
    schema = _validate_schema(source_schema)
    statement = text(
        f"SELECT diagtypid AS catalog_version_id, "
        f"       diagtyp AS catalog_name, "
        f"       diagtypkurz AS catalog_short, "
        f"       code301 AS catalog_year_code, "
        f"       hl7kurz AS catalog_hl7_key, "
        f"       cc AS catalog_country, "
        f"       haus_gesetz AS catalog_kind, "
        f"       stichtag_stat AS catalog_cutoff_date "
        f"FROM {schema}.diagnosetyp ORDER BY diagtypid"
    )
    return fetch_dataframe(connection, statement, batch_size=batch_size, row_limit=200)


def catalog_version_years_from_dictionary(catalog: pd.DataFrame) -> dict[int, int]:
    """Map ``catalog_version_id -> catalog year`` from ``extract_catalog_dictionary`` output.

    The dictionary carries ``catalog_year_code`` (often NULL for the old imports) so the year is
    taken from the four-digit code first and from the catalog name second ("ICD 10 Version 2004").
    Entries with no derivable year are omitted - the plausibility guard then stays unevaluated for
    that version instead of guessing. Read-only pure function, no database access.
    """
    years: dict[int, int] = {}
    for record in catalog.to_dict("records"):
        raw_id = record.get("catalog_version_id")
        if raw_id is None or pd.isna(raw_id):
            continue
        version_id = int(raw_id)
        year: int | None = None
        raw_year = record.get("catalog_year_code")
        if raw_year is not None and not pd.isna(raw_year):
            digits = str(raw_year).strip()
            if len(digits) == 4 and digits.isdigit():
                year = int(digits)
        if year is None:
            match = re.search(r"(19|20)\d{2}", str(record.get("catalog_name") or ""))
            if match:
                year = int(match.group(0))
        if year is not None:
            years[version_id] = year
    return years


def extract_diagnosis_kind_dictionary(
    connection: Connection,
    *,
    source_schema: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> pd.DataFrame:
    """Read the diagnosis kind dictionary (measured: 13 rows)."""
    schema = _validate_schema(source_schema)
    statement = text(
        f"SELECT diagartid AS diagnosis_kind_id, "
        f"       diagart AS diagnosis_kind_name, "
        f"       diagartkurz AS diagnosis_kind_short, "
        f"       diagunter_oberart AS kind_hierarchy_level, "
        f"       diagtypid AS kind_default_catalog_version_id "
        f"FROM {schema}.diagnoseart ORDER BY diagartid"
    )
    return fetch_dataframe(connection, statement, batch_size=batch_size, row_limit=200)


def extract_condition_population_summary(
    connection: Connection,
    *,
    source_schema: str,
    target_schema: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, int]:
    """Aggregate the whole diagnosis population without returning a single patient row.

    The code match classes are computed against the installed vocabulary inside the database, so
    the runner only receives counts. The join key to the vocabulary is the source code, and the
    source side is always grouped by the measured pair (diagnr, diagtypid).
    """
    schema = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    statement = text(
        f"WITH used AS ( "
        f"    SELECT d.diagnr AS diagnosis_code, d.diagtypid AS catalog_version_id, "
        f"           count(1) AS diagnosis_rows, count(DISTINCT fd.fallid) AS case_count, "
        f"           max(CASE WHEN d.diagnr LIKE '%*%' OR d.diagnr LIKE '%-%' THEN 1 ELSE 0 END) "
        f"               AS special_char_flag "
        f"    FROM {schema}.fall_diagnosen fd "
        f"    JOIN {schema}.diagnosen d ON d.diagnoseid = fd.diagnoseid "
        f"    GROUP BY d.diagnr, d.diagtypid), "
        f"vocab AS ( "
        f"    SELECT concept_code, "
        f"           bool_or(domain_id = 'Condition' AND invalid_reason IS NULL) AS condition_valid, "
        f"           bool_or(domain_id = 'Condition' AND invalid_reason IS NOT NULL) "
        f"               AS condition_deprecated, "
        f"           bool_or(domain_id <> 'Condition') AS other_domain "
        f"    FROM {target}.concept WHERE vocabulary_id = 'ICD10GM' GROUP BY concept_code), "
        f"mapped AS ( "
        f"    SELECT r.concept_id_1 AS source_concept_id, "
        f"           count(DISTINCT r.concept_id_2) AS target_count "
        f"    FROM {target}.concept_relationship r "
        f"    JOIN {target}.concept t ON t.concept_id = r.concept_id_2 "
        f"         AND t.domain_id = 'Condition' AND t.standard_concept = 'S' "
        f"    WHERE r.relationship_id = 'Maps to' GROUP BY 1), "
        f"target_per_code AS ( "
        f"    SELECT v.concept_code, max(m.target_count) AS target_count "
        f"    FROM vocab v "
        f"    JOIN {target}.concept c ON c.concept_code = v.concept_code "
        f"         AND c.vocabulary_id = 'ICD10GM' AND c.domain_id = 'Condition' "
        f"         AND c.invalid_reason IS NULL "
        f"    LEFT JOIN mapped m ON m.source_concept_id = c.concept_id "
        f"    GROUP BY v.concept_code) "
        f"SELECT sum(used.diagnosis_rows) AS diagnosis_rows, "
        f"       count(1) AS distinct_code_version_pairs, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE vocab.concept_code IS NULL) "
        f"           AS rows_code_absent, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE vocab.condition_valid) "
        f"           AS rows_condition_concept_valid, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE NOT vocab.condition_valid "
        f"                                         AND vocab.condition_deprecated) "
        f"           AS rows_condition_concept_deprecated, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE NOT vocab.condition_valid "
        f"                                         AND NOT vocab.condition_deprecated "
        f"                                         AND vocab.other_domain) "
        f"           AS rows_code_outside_condition_domain, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE target_per_code.target_count = 1) "
        f"           AS rows_unique_standard_target, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE target_per_code.target_count > 1) "
        f"           AS rows_ambiguous_standard_target, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE vocab.condition_valid "
        f"                                         AND target_per_code.target_count IS NULL) "
        f"           AS rows_condition_without_maps_to, "
        f"       sum(used.diagnosis_rows) FILTER (WHERE used.special_char_flag = 1) "
        f"           AS rows_special_character_code "
        f"FROM used LEFT JOIN vocab ON vocab.concept_code = used.diagnosis_code "
        f"LEFT JOIN target_per_code ON target_per_code.concept_code = used.diagnosis_code"
    )
    frame = fetch_dataframe(connection, statement, batch_size=batch_size, row_limit=1)
    if frame.empty:
        return {}
    return {str(key): int(value or 0) for key, value in frame.iloc[0].to_dict().items()}


def extract_condition_population_reference_summary(
    connection: Connection,
    *,
    source_schema: str,
    target_schema: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, int]:
    """Aggregate case, person, and classification reference state for the whole population."""
    schema = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    statuses = ", ".join(str(int(value)) for value in CLASSIFIABLE_CASE_STATUSES)
    statement = text(
        f"SELECT count(1) AS diagnosis_rows, "
        f"       count(DISTINCT fd.fallid) AS distinct_case_count, "
        f"       count(1) FILTER (WHERE fa.fallid IS NULL) AS rows_case_missing, "
        f"       count(1) FILTER (WHERE fa.fallid IS NOT NULL AND fa.persnr IS NULL) "
        f"           AS rows_person_missing, "
        f"       count(1) FILTER (WHERE p.person_id IS NOT NULL) AS rows_person_in_target, "
        f"       count(1) FILTER (WHERE fa.fallid IS NOT NULL AND p.person_id IS NULL) "
        f"           AS rows_person_absent_in_target, "
        f"       count(1) FILTER (WHERE v.visit_occurrence_id IS NOT NULL) AS rows_visit_in_target, "
        f"       count(1) FILTER (WHERE fs.classifiable) AS rows_case_status_classifiable, "
        f"       count(1) FILTER (WHERE fa.falltyp = 2) AS rows_case_completed "
        f"FROM {schema}.fall_diagnosen fd "
        f"LEFT JOIN {schema}.fall fa ON fa.fallid = fd.fallid "
        f"LEFT JOIN {target}.person p ON p.person_id = fa.persnr "
        f"LEFT JOIN {target}.visit_occurrence v ON v.visit_occurrence_id = fa.fallid "
        f"LEFT JOIN ( "
        f"    SELECT fs_inner.fallid AS fallid, "
        f"           bool_or(fs_inner.fallstatus IN ({statuses}) AND fs_inner.stornoartid IS NULL) "
        f"               AS classifiable "
        f"    FROM {schema}.fall_status fs_inner GROUP BY fs_inner.fallid "
        f") fs ON fs.fallid = fd.fallid"
    )
    frame = fetch_dataframe(connection, statement, batch_size=batch_size, row_limit=1)
    if frame.empty:
        return {}
    return {str(key): int(value or 0) for key, value in frame.iloc[0].to_dict().items()}


def extract_condition_population_classification_summary(
    connection: Connection,
    *,
    source_schema: str,
    as_of_year: int,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, int]:
    """Aggregate classification volume, cancellation, and date plausibility for the whole population."""
    schema = _validate_schema(source_schema)
    if not isinstance(as_of_year, int) or isinstance(as_of_year, bool) or as_of_year < 1:
        raise ValueError("as_of_year must be a positive integer")
    statement = text(
        f"SELECT count(1) AS classification_rows, "
        f"       count(DISTINCT a.fall_diagnosenid) AS diagnosed_rows_with_classification, "
        f"       count(1) FILTER (WHERE a.stornoartid IS NOT NULL) AS rows_cancelled, "
        f"       count(1) FILTER (WHERE a.stornoartid IS NULL AND a.hauptneben = 'H') "
        f"           AS rows_active_main, "
        f"       count(1) FILTER (WHERE a.stornoartid IS NULL AND a.hauptneben = 'N') "
        f"           AS rows_active_secondary, "
        f"       count(1) FILTER (WHERE a.feststdatum IS NULL) AS rows_date_missing, "
        f"       count(1) FILTER (WHERE a.feststdatum < CAST(:low_bound AS timestamp)) "
        f"           AS rows_date_implausible_low, "
        f"       count(1) FILTER (WHERE a.feststdatum > CAST(:high_bound AS timestamp)) "
        f"           AS rows_date_beyond_horizon, "
        f"       count(1) FILTER (WHERE a.verdacht IS NOT NULL) AS rows_suspicion_present, "
        f"       count(1) FILTER (WHERE a.todesursache = 'J') AS rows_cause_of_death "
        f"FROM {schema}.fall_diag_arten a"
    ).bindparams(
        low_bound=f"{1_900:04d}-01-01 00:00:00",
        high_bound=f"{as_of_year + 1:04d}-01-01 00:00:00",
    )
    frame = fetch_dataframe(connection, statement, batch_size=batch_size, row_limit=1)
    if frame.empty:
        return {}
    return {str(key): int(value or 0) for key, value in frame.iloc[0].to_dict().items()}


def _fetch_bounded(
    connection: Connection,
    statement,
    *,
    max_rows: int,
    batch_size: int,
    label: str,
) -> pd.DataFrame:
    cap = _validate_positive(max_rows, "max_rows")
    frame = fetch_dataframe(connection, statement, batch_size=batch_size, row_limit=cap + 1)
    if len(frame) > cap:
        raise ValueError(
            f"{label} extraction exceeded the read-only ceiling of {cap} rows; "
            "narrow the person selection instead of raising the limit"
        )
    return frame


_TITLE_STATE_SQL = """
WITH old AS (
    SELECT d.diagnr, d.diagtypid,
           lower(btrim(regexp_replace(COALESCE(d.diagbez, ''), '\\s+', ' ', 'g'))) AS title
    FROM {source}.diagnosen d
    WHERE d.diagtypid IN :versions AND d.diagnr IN :codes
    GROUP BY 1, 2, 3),
ref AS (
    SELECT d.diagnr,
           lower(btrim(regexp_replace(COALESCE(d.diagbez, ''), '\\s+', ' ', 'g'))) AS title
    FROM {source}.diagnosen d
    WHERE d.diagtypid = :reference_id
    GROUP BY 1, 2)
SELECT old.diagtypid AS catalog_version_id, old.diagnr AS diagnosis_code,
       CASE WHEN ref.diagnr IS NULL THEN 'removed'
            WHEN ref.title <> old.title THEN 'changed'
            ELSE 'unchanged' END AS title_state
FROM old
LEFT JOIN ref ON ref.diagnr = old.diagnr
"""

_TITLE_STATE_SEVERITY = {"unchanged": 0, "changed": 1, "removed": 2}


def extract_condition_code_title_states(
    connection: Connection,
    *,
    source_schema: str,
    reference_diagtypid: int,
    codes: Sequence[str],
    versions: Sequence[int],
) -> dict[tuple[str, int], str]:
    """Stage A title-gate states for (code, catalog version) pairs - the §10.1 measurement.

    One SELECT against the ORBIS catalogs only (no target read, aggregate-safe: the result maps
    pairs to the three words ``unchanged``/``changed``/``removed``). A pair the catalogs do not
    list is simply absent from the result and the transformer treats absence as ``unknown``,
    which fails the gate closed.
    """
    schema = _validate_schema(source_schema)
    reference = _validate_positive(reference_diagtypid, "reference_diagtypid")
    code_list = sorted({str(code) for code in codes if str(code)})
    version_list = sorted({int(value) for value in versions})
    if not code_list or not version_list:
        return {}
    if reference in version_list:
        raise ValueError("the reference catalog version is never title-gated")
    statement = text(_TITLE_STATE_SQL.format(source=schema)).bindparams(
        bindparam("versions", version_list, expanding=True),
        bindparam("codes", code_list, expanding=True),
        reference_id=reference,
    )
    frame = fetch_dataframe(connection, statement, batch_size=len(code_list) + 1)
    states: dict[tuple[str, int], str] = {}
    for row in frame.to_dict("records"):
        key = (str(row["diagnosis_code"]), int(row["catalog_version_id"]))
        state = str(row["title_state"])
        previous = states.get(key)
        if previous is None or _TITLE_STATE_SEVERITY[state] > _TITLE_STATE_SEVERITY[previous]:
            states[key] = state
    return states

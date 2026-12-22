"""Read-only extraction for the ICD-10-GM version comparison (dossier §15 tooling).

Two aggregate queries, both inside the caller's ``read_only_connection`` transaction:

* vocabulary classes: every code/version pair in use, classified against the installed
  ``ICD10GM 2026`` with exactly the §12.2 class definitions (the anchors of that table must
  reproduce);
* catalog comparison: every code of a historical catalog version against the reference catalog
  version (default 43 = ``ICD-10-GM Version 2026 (BfArM)``): still present with the same title,
  present with a changed title (redefinition signal), or absent from the reference (removed or
  reworked). The ORBIS catalog is the importer's copy of the official yearly code system
  (measured 22.12.2026: one row per code per version, 15.127 ... 16.905 codes, titles in 100 % of
  the rows) - it stands in for the official historical versions, and the report says so.

Everything returned is aggregate: per catalog version counts and row weights only - never a code,
never a patient, never a target row. No query here can write, and a comparison never confirms a
catalog version: that stays with the named decision-maker in the signed mapping configuration.
"""

import re

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from extract.postgres_utils import fetch_dataframe

DEFAULT_REFERENCE_DIAGTYPID = 43
DEFAULT_COMPARED_DIAGTYPIDS = tuple(range(21, 43))

_SCHEMA_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_schema(value: str) -> str:
    if not isinstance(value, str) or not _SCHEMA_IDENTIFIER.fullmatch(value):
        raise ValueError("schema must be a valid SQL identifier")
    return value


def _validate_version_ids(values, name: str) -> list[int]:
    ids = [int(value) for value in values]
    if not ids:
        raise ValueError(f"{name} must not be empty")
    if len(set(ids)) != len(ids):
        raise ValueError(f"{name} must not contain duplicates")
    if any(value < 1 for value in ids):
        raise ValueError(f"{name} must contain positive catalog version ids")
    return ids


_VOCABULARY_CLASS_SQL = """
WITH maps AS (
    SELECT c.concept_code, count(DISTINCT r.concept_id_2) AS target_count
    FROM {target}.concept c
    JOIN {target}.concept_relationship r
      ON r.concept_id_1 = c.concept_id AND r.relationship_id = 'Maps to'
    JOIN {target}.concept tc
      ON tc.concept_id = r.concept_id_2 AND tc.domain_id = 'Condition' AND tc.standard_concept = 'S'
    WHERE c.vocabulary_id = 'ICD10GM' AND c.domain_id = 'Condition' AND c.invalid_reason IS NULL
    GROUP BY 1),
vocab AS (
    SELECT c.concept_code,
           bool_or(c.domain_id = 'Condition' AND c.invalid_reason IS NULL) AS cond_valid,
           bool_or(c.domain_id = 'Condition' AND c.invalid_reason IS NOT NULL) AS cond_deprecated,
           bool_or(c.domain_id <> 'Condition') AS other_domain
    FROM {target}.concept c WHERE c.vocabulary_id = 'ICD10GM' GROUP BY 1),
code_state AS (
    SELECT v.concept_code, v.cond_valid, v.cond_deprecated, v.other_domain, m.target_count
    FROM vocab v LEFT JOIN maps m ON m.concept_code = v.concept_code),
pair_rows AS (
    SELECT d.diagnr, d.diagtypid, count(1) AS rows
    FROM {source}.fall_diagnosen fd JOIN {source}.diagnosen d ON d.diagnoseid = fd.diagnoseid
    WHERE d.diagtypid IN :compared_ids
    GROUP BY 1, 2)
SELECT p.diagtypid, dt.diagtyp, count(1) AS pairs, sum(p.rows) AS total_rows,
       sum(p.rows) FILTER (WHERE cs.cond_valid AND cs.target_count = 1)     AS unique_target,
       sum(p.rows) FILTER (WHERE cs.cond_valid AND cs.target_count > 1)     AS ambiguous,
       sum(p.rows) FILTER (WHERE cs.cond_valid AND cs.target_count IS NULL) AS valid_without_maps,
       sum(p.rows) FILTER (WHERE NOT cs.cond_valid AND cs.cond_deprecated)  AS deprecated_only,
       sum(p.rows) FILTER (WHERE NOT cs.cond_valid AND cs.other_domain)     AS outside_domain,
       sum(p.rows) FILTER (WHERE cs.concept_code IS NULL)                   AS code_absent
FROM pair_rows p
LEFT JOIN code_state cs ON cs.concept_code = p.diagnr
LEFT JOIN {source}.diagnosetyp dt ON dt.diagtypid = p.diagtypid
GROUP BY 1, 2 ORDER BY 1
"""

_CATALOG_COMPARISON_SQL = """
WITH cat AS (
    SELECT d.diagtypid, d.diagnr,
           lower(btrim(regexp_replace(COALESCE(d.diagbez, ''), '\\s+', ' ', 'g'))) AS title
    FROM {source}.diagnosen d
    WHERE d.diagtypid IN :compared_ids
    GROUP BY 1, 2, 3),
ref AS (
    SELECT d.diagnr AS code,
           lower(btrim(regexp_replace(COALESCE(d.diagbez, ''), '\\s+', ' ', 'g'))) AS title
    FROM {source}.diagnosen d
    WHERE d.diagtypid = :reference_id
    GROUP BY 1, 2),
pair_rows AS (
    SELECT d.diagnr, d.diagtypid, count(1) AS rows
    FROM {source}.fall_diagnosen fd JOIN {source}.diagnosen d ON d.diagnoseid = fd.diagnoseid
    WHERE d.diagtypid IN :compared_ids
    GROUP BY 1, 2)
SELECT c.diagtypid, dt.diagtyp, count(1) AS catalog_codes,
       count(1) FILTER (WHERE r.code IS NOT NULL AND r.title = c.title)  AS codes_unchanged,
       count(1) FILTER (WHERE r.code IS NOT NULL AND r.title <> c.title) AS codes_redefined,
       count(1) FILTER (WHERE r.code IS NULL)                             AS codes_removed,
       sum(COALESCE(pr.rows, 0)) AS used_rows,
       sum(COALESCE(pr.rows, 0)) FILTER (WHERE r.code IS NOT NULL AND r.title = c.title)
           AS rows_unchanged,
       sum(COALESCE(pr.rows, 0)) FILTER (WHERE r.code IS NOT NULL AND r.title <> c.title)
           AS rows_redefined,
       sum(COALESCE(pr.rows, 0)) FILTER (WHERE r.code IS NULL)
           AS rows_removed
FROM cat c
JOIN {source}.diagnosetyp dt ON dt.diagtypid = c.diagtypid
LEFT JOIN ref r ON r.code = c.diagnr
LEFT JOIN pair_rows pr ON pr.diagtypid = c.diagtypid AND pr.diagnr = c.diagnr
GROUP BY 1, 2 ORDER BY 1
"""


def extract_icd_version_vocabulary_classes(
    connection: Connection,
    *,
    source_schema: str,
    target_schema: str,
    compared_diagtypids=DEFAULT_COMPARED_DIAGTYPIDS,
    batch_size: int = 5000,
):
    """Per-version vocabulary classes of every used code (the §12.2 definitions, row-weighted)."""
    source = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    ids = _validate_version_ids(compared_diagtypids, "compared_diagtypids")
    statement = text(_VOCABULARY_CLASS_SQL.format(source=source, target=target))
    statement = statement.bindparams(bindparam("compared_ids", tuple(ids), expanding=True))
    return fetch_dataframe(connection, statement, batch_size=batch_size)


def extract_icd_version_catalog_comparison(
    connection: Connection,
    *,
    source_schema: str,
    reference_diagtypid: int = DEFAULT_REFERENCE_DIAGTYPID,
    compared_diagtypids=DEFAULT_COMPARED_DIAGTYPIDS,
    batch_size: int = 5000,
):
    """Per-version catalog classes against the reference catalog (present/renamed/removed)."""
    source = _validate_schema(source_schema)
    reference = int(reference_diagtypid)
    ids = [value for value in _validate_version_ids(compared_diagtypids, "compared_diagtypids")
           if value != reference]
    if not ids:
        raise ValueError("compared_diagtypids must contain at least one id besides the reference")
    statement = text(_CATALOG_COMPARISON_SQL.format(source=source))
    statement = statement.bindparams(
        bindparam("compared_ids", tuple(ids), expanding=True),
        reference_id=reference,
    )
    return fetch_dataframe(connection, statement, batch_size=batch_size)


_REMOVED_CROSS_SQL = """
WITH ref AS (
    SELECT diagnr AS code FROM {source}.diagnosen WHERE diagtypid = :reference_id GROUP BY 1),
maps AS (
    SELECT c.concept_code, count(DISTINCT r.concept_id_2) AS target_count
    FROM {target}.concept c
    JOIN {target}.concept_relationship r
      ON r.concept_id_1 = c.concept_id AND r.relationship_id = 'Maps to'
    JOIN {target}.concept tc
      ON tc.concept_id = r.concept_id_2 AND tc.domain_id = 'Condition' AND tc.standard_concept = 'S'
    WHERE c.vocabulary_id = 'ICD10GM' AND c.domain_id = 'Condition' AND c.invalid_reason IS NULL
    GROUP BY 1),
vocab AS (
    SELECT c.concept_code,
           bool_or(c.domain_id = 'Condition' AND c.invalid_reason IS NULL) AS cond_valid,
           bool_or(c.domain_id = 'Condition' AND c.invalid_reason IS NOT NULL) AS cond_deprecated
    FROM {target}.concept c WHERE c.vocabulary_id = 'ICD10GM' GROUP BY 1),
used AS (
    SELECT d.diagtypid, d.diagnr, count(1) AS rows
    FROM {source}.fall_diagnosen fd JOIN {source}.diagnosen d ON d.diagnoseid = fd.diagnoseid
    WHERE d.diagtypid IN :compared_ids
    GROUP BY 1, 2)
SELECT u.diagtypid,
       sum(u.rows) FILTER (WHERE cs.concept_code IS NULL)                  AS removed_vocab_absent,
       sum(u.rows) FILTER (WHERE cs.cond_valid AND m.target_count = 1)     AS removed_unique_target,
       sum(u.rows) FILTER (WHERE cs.cond_valid AND m.target_count > 1)     AS removed_ambiguous,
       sum(u.rows) FILTER (WHERE NOT cs.cond_valid AND cs.cond_deprecated) AS removed_deprecated
FROM used u
LEFT JOIN ref r ON r.code = u.diagnr
LEFT JOIN vocab cs ON cs.concept_code = u.diagnr
LEFT JOIN maps m ON m.concept_code = u.diagnr
WHERE r.code IS NULL
GROUP BY 1 ORDER BY 1
"""


def extract_icd_version_removed_cross(
    connection: Connection,
    *,
    source_schema: str,
    target_schema: str,
    reference_diagtypid: int = DEFAULT_REFERENCE_DIAGTYPID,
    compared_diagtypids=DEFAULT_COMPARED_DIAGTYPIDS,
    batch_size: int = 5000,
):
    """How catalog-removed codes behave in the installed vocabulary (per version, aggregate)."""
    source = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    reference = int(reference_diagtypid)
    ids = [value for value in _validate_version_ids(compared_diagtypids, "compared_diagtypids")
           if value != reference]
    statement = text(_REMOVED_CROSS_SQL.format(source=source, target=target))
    statement = statement.bindparams(
        bindparam("compared_ids", tuple(ids), expanding=True),
        reference_id=reference,
    )
    return fetch_dataframe(connection, statement, batch_size=batch_size)


def extract_icd_version_catalog_profile(
    connection: Connection,
    *,
    source_schema: str,
    batch_size: int = 5000,
):
    """Catalog size per version (rows, codes, title fill) - documents the comparison basis."""
    source = _validate_schema(source_schema)
    statement = text(
        f"SELECT d.diagtypid, dt.diagtyp, count(1) AS rows, count(DISTINCT d.diagnr) AS codes, "
        f"       count(1) FILTER (WHERE COALESCE(d.diagbez, '') <> '') AS titled "
        f"FROM {source}.diagnosen d "
        f"LEFT JOIN {source}.diagnosetyp dt ON dt.diagtypid = d.diagtypid "
        f"GROUP BY 1, 2 ORDER BY 1"
    )
    return fetch_dataframe(connection, statement, batch_size=batch_size)

"""Prepared second basis for the ICD-10-GM version comparison: BfArM original catalogs (§15/§16).

The measured comparison so far uses the ORBIS per-version catalog imports as the historical
reference. This module prepares the second basis the decision-maker asked for: the official BfArM
``Systematisches Verzeichnis`` XML (published per year as ``ICD10GM_<year>.xml`` under
``https://www.bfarm.de/DE/Kodiersysteme/Klassifikationen/ICD/ICD-10-GM/_node.html``).

Status (22.12.2026): **prepared, never yet run against an original file** - the files are not in
this repository and nothing here downloads them. Until a real file is delivered and the parser
output reconciles, any result stays labelled "parser output, not verified against the original".
The parser is local-file only: no database, no network, no writes. It never confirms a version -
like every other part of the comparison, a cross-check produces aggregates, nothing else.
"""

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pandas as pd

STAGE_A_YEAR_TO_DIAGTYPID = {2022: 39, 2023: 40, 2024: 41, 2025: 42}

_ICD_CODE_TAG = "ICD-Code"
_WHITESPACE = re.compile(r"\s+")

CATALOG_COLUMNS = ("code", "title")


def normalize_title(value: str | None) -> str:
    """Same normalization the ORBIS-side comparison uses (lower, trimmed, collapsed spaces)."""
    return _WHITESPACE.sub(" ", (value or "").strip()).lower()


def parse_bfarm_icd_catalog(source: str | Path) -> pd.DataFrame:
    """Read one BfArM ``ICD10GM_<year>.xml`` into aggregate-safe (code, title) rows.

    ``source`` is a path or raw XML text. Every ``<ICD-Code code="...">`` element contributes one
    row; the title is the ``<Titel>`` child text (fallback ``<Schluessel>``). A source without any
    parseable code raises - an empty catalog is never silently treated as "no codes changed".
    """
    if isinstance(source, Path):
        root = ET.parse(source).getroot()
    else:
        root = ET.fromstring(source)
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for element in root.iter(_ICD_CODE_TAG):
        code = (element.attrib.get("code") or "").strip()
        if not code:
            continue
        title = element.findtext("Titel") or element.findtext("Schluessel") or ""
        if code in seen:
            continue
        seen.add(code)
        rows.append({"code": code, "title": normalize_title(title)})
    if not rows:
        raise ValueError("BfArM catalog source contains no parseable ICD-Code entries")
    return pd.DataFrame(rows, columns=list(CATALOG_COLUMNS))


def compare_bfarm_to_orbis(bfarm_catalog: pd.DataFrame, orbis_catalog: pd.DataFrame) -> dict[str, Any]:
    """Aggregate-only cross-check of a BfArM catalog against the matching ORBIS catalog version.

    ``orbis_catalog`` carries the same two columns read from ``orbis.diagnosen`` for one
    ``diagtypid`` with the same title normalization. The result is counts only - never a code.
    """
    bfarm = {
        str(row["code"]): str(row["title"])
        for row in bfarm_catalog.to_dict("records")
    }
    orbis = {
        str(row["code"]): str(row["title"])
        for row in orbis_catalog.to_dict("records")
    }
    common = set(bfarm) & set(orbis)
    return {
        "bfarm_codes": len(bfarm),
        "orbis_codes": len(orbis),
        "codes_in_both": len(common),
        "titles_equal": sum(1 for code in common if bfarm[code] == orbis[code]),
        "titles_differ": sum(1 for code in common if bfarm[code] != orbis[code]),
        "codes_only_in_bfarm": len(set(bfarm) - common),
        "codes_only_in_orbis": len(set(orbis) - common),
        "verified_against_original_file": False,
        "writes_performed": 0,
    }


def load_orbis_catalog_frame(
    connection: Any,
    *,
    source_schema: str,
    diagtypid: int,
) -> pd.DataFrame:
    """One ORBIS catalog version as (code, normalized title) - inside a read_only_connection.

    ``connection`` is an open SQLAlchemy connection (imported lazily so this module stays usable
    without a database configuration); the caller is responsible for ``read_only_connection``.
    """
    from sqlalchemy import text

    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", source_schema):
        raise ValueError("schema must be a valid SQL identifier")
    result = connection.execute(
        text(
            f"SELECT d.diagnr AS code, "
            f"       lower(btrim(regexp_replace(COALESCE(d.diagbez, ''), '\\s+', ' ', 'g'))) AS title "
            f"FROM {source_schema}.diagnosen d WHERE d.diagtypid = :diagtypid GROUP BY 1, 2"
        ),
        {"diagtypid": int(diagtypid)},
    )
    rows = [{"code": str(code), "title": str(title)} for code, title in result.fetchall()]
    if not rows:
        raise ValueError(f"catalog version {diagtypid} carries no codes")
    return pd.DataFrame(rows, columns=list(CATALOG_COLUMNS))

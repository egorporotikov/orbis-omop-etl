"""Aggregate report builder for the ICD-10-GM version comparison (dossier §15 tooling).

Pure functions over the two aggregate query results. The report keeps the two comparison
dimensions apart instead of fabricating cross-products:

* vocabulary classes (against the installed ``ICD10GM 2026``): what an approval of this version
  could EVER map automatically (unique standard target) and what stays blocked regardless of any
  version confirmation (deprecated-only, absent, outside the Condition domain, no Maps to);
* catalog classes (against the reference catalog version): still present with the same title,
  present with a changed title (redefinition signal), or absent from the reference.

The recommendation is a derived suggestion with explicit tiers - it is never a confirmation.
Only the named decision-maker sets the confirmed catalog versions in the signed mapping
configuration, and no code path here writes anything at all.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd


RECOMMENDATION_TIER_A_SHARE_MAX = 0.2
RECOMMENDATION_TIER_B_SHARE_MAX = 1.0
REDEFINED_TIER_A_SHARE_MAX = 1.5
REDEFINED_TIER_B_SHARE_MAX = 5.0
REDEFINED_REVIEW_SHARE = 3.0

RECOMMENDATION_NOT_USED = "not_used_no_confirmation_needed"
RECOMMENDATION_TIER_A = "tier_a_staged_confirmation_recommended"
RECOMMENDATION_TIER_B = "tier_b_confirmation_with_measured_caveat"
RECOMMENDATION_TIER_C = "tier_c_per_version_case_review_recommended"

RECOMMENDATION_LABELS = {
    RECOMMENDATION_NOT_USED: "nicht benutzt - keine Bestätigung nötig",
    RECOMMENDATION_TIER_A: "Stufenfreigabe empfohlen (Rest bleibt ohnehin pending)",
    RECOMMENDATION_TIER_B: "Freigabe nur mit dokumentierter Nachmessung empfohlen",
    RECOMMENDATION_TIER_C: "keine Stufenfreigabe - Einzelfallprüfung je Version",
}

RECOMMENDATION_DISCLAIMER = (
    "Empfehlung, keine Freigabe: bestaetigte Katalogversionen setzt ausschliesslich die "
    "Entscheidungstraegerin in dossier section 10 und im signierten Mapping."
)

VERSION_REPORT_COLUMNS = (
    "diagtypid",
    "version",
    "catalog_codes",
    "codes_unchanged",
    "codes_redefined",
    "codes_removed",
    "used_rows",
    "rows_unchanged",
    "rows_redefined",
    "rows_removed",
    "removed_vocab_absent",
    "removed_unique_target",
    "removed_ambiguous",
    "removed_deprecated",
    "pairs",
    "total_rows",
    "unique_target",
    "ambiguous",
    "valid_without_maps",
    "deprecated_only",
    "outside_domain",
    "code_absent",
    "unique_share",
    "blocked_share",
    "attributable_share",
    "structural_share",
    "ambiguous_share",
    "redefined_share",
    "recommendation",
    "recommendation_note",
)


def _share(numerator: Any, denominator: Any) -> float | None:
    try:
        total = float(denominator or 0)
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    return round(float(numerator or 0) / total * 100, 2)


def _as_int(value: Any) -> int:
    try:
        if pd.isna(value):
            return 0
    except (TypeError, ValueError):
        pass
    return int(value)


def recommend_for_version(record: Mapping[str, Any]) -> tuple[str, str]:
    """Derive the tier from the measured shares. Never releases anything.

    The tier only counts what the historical version itself is responsible for: codes that are
    deprecated-only or absent in the installed vocabulary, and the title-drift (redefinition)
    share of the catalog. Shares that stay unmappable identically for the confirmed reference
    version (outside the Condition domain, no Maps to) are reported as structural context and
    are never an argument against confirming a historical version.
    """
    total = _as_int(record.get("total_rows"))
    if total <= 0:
        return RECOMMENDATION_NOT_USED, "keine genutzten Zeilen dieser Katalogversion"
    attributable = _as_int(record.get("deprecated_only")) + _as_int(record.get("code_absent"))
    attributable_share = _share(attributable, total) or 0.0
    structural_share = _share(
        _as_int(record.get("outside_domain")) + _as_int(record.get("valid_without_maps")), total
    )
    redefined_share = _share(_as_int(record.get("rows_redefined")), _as_int(record.get("used_rows")))
    notes: list[str] = []
    if redefined_share is not None and redefined_share > REDEFINED_REVIEW_SHARE:
        notes.append(f"Titeländerungsanteil {redefined_share} % - semantische Stichprobe vor Bestätigung")
    tier_a = (
        attributable_share <= RECOMMENDATION_TIER_A_SHARE_MAX
        and (redefined_share is None or redefined_share <= REDEFINED_TIER_A_SHARE_MAX)
    )
    tier_b = (
        attributable_share <= RECOMMENDATION_TIER_B_SHARE_MAX
        and (redefined_share is None or redefined_share <= REDEFINED_TIER_B_SHARE_MAX)
    )
    if tier_a:
        recommendation = RECOMMENDATION_TIER_A
    elif tier_b:
        recommendation = RECOMMENDATION_TIER_B
    else:
        recommendation = RECOMMENDATION_TIER_C
    notes.append(f"versionsspezifisch nicht mappbar {attributable_share} %")
    if structural_share is not None:
        notes.append(f"strukturell nicht mappbar {structural_share} % (bei 2026 genauso)")
    return recommendation, "; ".join(notes)


def build_version_comparison_report(
    vocabulary_classes: pd.DataFrame,
    catalog_classes: pd.DataFrame,
    *,
    reference_diagtypid: int,
    reference_label: str | None = None,
    removed_cross: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Merge the aggregate dimensions per version into the report rows."""
    vocab_by_id = {
        _as_int(row["diagtypid"]): row
        for row in (vocabulary_classes.to_dict("records") if not vocabulary_classes.empty else [])
    }
    catalog_by_id = {
        _as_int(row["diagtypid"]): row
        for row in (catalog_classes.to_dict("records") if not catalog_classes.empty else [])
    }
    removed_by_id = {
        _as_int(row["diagtypid"]): row
        for row in (
            removed_cross.to_dict("records")
            if removed_cross is not None and not removed_cross.empty
            else []
        )
    }
    version_ids = sorted(set(vocab_by_id) | set(catalog_by_id))
    rows: list[dict[str, Any]] = []
    for version_id in version_ids:
        vocab = vocab_by_id.get(version_id, {})
        catalog = catalog_by_id.get(version_id, {})
        removed = removed_by_id.get(version_id, {})
        total = _as_int(vocab.get("total_rows"))
        record: dict[str, Any] = {
            "diagtypid": version_id,
            "version": str(vocab.get("diagtyp") or catalog.get("diagtyp") or ""),
            "catalog_codes": _as_int(catalog.get("catalog_codes")),
            "codes_unchanged": _as_int(catalog.get("codes_unchanged")),
            "codes_redefined": _as_int(catalog.get("codes_redefined")),
            "codes_removed": _as_int(catalog.get("codes_removed")),
            "used_rows": _as_int(catalog.get("used_rows")),
            "rows_unchanged": _as_int(catalog.get("rows_unchanged")),
            "rows_redefined": _as_int(catalog.get("rows_redefined")),
            "rows_removed": _as_int(catalog.get("rows_removed")),
            "removed_vocab_absent": _as_int(removed.get("removed_vocab_absent")),
            "removed_unique_target": _as_int(removed.get("removed_unique_target")),
            "removed_ambiguous": _as_int(removed.get("removed_ambiguous")),
            "removed_deprecated": _as_int(removed.get("removed_deprecated")),
            "pairs": _as_int(vocab.get("pairs")),
            "total_rows": total,
            "unique_target": _as_int(vocab.get("unique_target")),
            "ambiguous": _as_int(vocab.get("ambiguous")),
            "valid_without_maps": _as_int(vocab.get("valid_without_maps")),
            "deprecated_only": _as_int(vocab.get("deprecated_only")),
            "outside_domain": _as_int(vocab.get("outside_domain")),
            "code_absent": _as_int(vocab.get("code_absent")),
            "unique_share": _share(_as_int(vocab.get("unique_target")), total),
            "blocked_share": _share(
                _as_int(vocab.get("deprecated_only"))
                + _as_int(vocab.get("code_absent"))
                + _as_int(vocab.get("outside_domain"))
                + _as_int(vocab.get("valid_without_maps")),
                total,
            ),
            "attributable_share": _share(
                _as_int(vocab.get("deprecated_only")) + _as_int(vocab.get("code_absent")), total
            ),
            "structural_share": _share(
                _as_int(vocab.get("outside_domain")) + _as_int(vocab.get("valid_without_maps")), total
            ),
            "ambiguous_share": _share(_as_int(vocab.get("ambiguous")), total),
            "redefined_share": _share(
                _as_int(catalog.get("rows_redefined")), _as_int(catalog.get("used_rows"))
            ),
        }
        recommendation, note = recommend_for_version(record)
        record["recommendation"] = recommendation
        record["recommendation_note"] = note
        rows.append(record)
    totals = {
        "versions_compared": len(rows),
        "used_rows_total": sum(row["total_rows"] for row in rows),
        "unique_target_total": sum(row["unique_target"] for row in rows),
        "unique_share_total": _share(
            sum(row["unique_target"] for row in rows), sum(row["total_rows"] for row in rows)
        ),
        "codes_removed_total": sum(row["codes_removed"] for row in rows),
        "codes_redefined_total": sum(row["codes_redefined"] for row in rows),
        "codes_unchanged_total": sum(row["codes_unchanged"] for row in rows),
    }
    return {
        "reference_diagtypid": int(reference_diagtypid),
        "reference_label": reference_label or f"diagtypid {reference_diagtypid}",
        "basis": "ORBIS-Katalogimporte je Version (amtliches Codesystem mit Titeln) "
        "gegen Referenzkatalog; OMOP-Klassen gegen installiertes ICD10GM 2026",
        "versions": rows,
        "totals": totals,
        "disclaimer": RECOMMENDATION_DISCLAIMER,
        "auto_confirmed_versions": [],
        "writes_performed": 0,
    }


def version_report_frame(report: Mapping[str, Any]) -> pd.DataFrame:
    rows = [
        {column: version.get(column) for column in VERSION_REPORT_COLUMNS}
        for version in report["versions"]
    ]
    return pd.DataFrame(rows, columns=list(VERSION_REPORT_COLUMNS))


def format_version_comparison_lines(report: Mapping[str, Any]) -> list[str]:
    lines = [
        f"ICD-10-GM Versionsvergleich (read-only, nur Aggregate); Referenz: {report['reference_label']}",
        f"  Grundlage: {report['basis']}",
    ]
    for version in report["versions"]:
        lines.append(
            f"  [{version['diagtypid']}] {version['version']}: genutzt={version['total_rows']} "
            f"eindeutiges Ziel={_format_share(version['unique_share'])} "
            f"versionsspezifisch blockiert={_format_share(version['attributable_share'])} "
            f"strukturell blockiert={_format_share(version['structural_share'])} "
            f"mehrdeutig={_format_share(version['ambiguous_share'])} "
            f"| Katalog: unverändert={version['codes_unchanged']} "
            f"Titel geändert={version['codes_redefined']} entfernt={version['codes_removed']} "
            f"(entfernte Zeilen mit Ziel={version['removed_unique_target']}/"
            f"{version['rows_removed']}, verworfen={version['removed_deprecated']})"
        )
        lines.append(
            f"      -> {RECOMMENDATION_LABELS[version['recommendation']]} "
            f"({version['recommendation']}); {version['recommendation_note']}"
        )
    totals = report["totals"]
    lines.append(
        f"  Summe: {totals['versions_compared']} Versionen, {totals['used_rows_total']} genutzte "
        f"Zeilen, eindeutiges Ziel insgesamt {_format_share(totals['unique_share_total'])}"
    )
    lines.append(f"  freigegebene Versionen durch diesen Lauf: {report['auto_confirmed_versions']}")
    lines.append(f"  writes performed: {report['writes_performed']}")
    lines.append(f"  Hinweis: {report['disclaimer']}")
    return lines


def _format_share(value: float | None) -> str:
    return "n/a" if value is None else f"{value} %"

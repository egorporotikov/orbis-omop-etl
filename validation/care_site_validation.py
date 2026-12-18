"""Aggregate CARE_SITE reconciliation between ORBIS orga units and the OMOP target.

The installed ``dev_omop.care_site`` table has six columns and no ``organization_id``,
which deviates from the OMOP CDM v5.4 CARE_SITE contract (measured 2026-12-18 and
recorded in docs/README_technical.md). This module describes the installed target so a
future loader validates against the real contract instead of an assumed one.
"""

import pandas as pd

from transform.visit_occurrence_transform import is_omop_integer, parse_integer


OMOP_CARE_SITE_COLUMNS = (
    "care_site_id",
    "care_site_name",
    "place_of_service_concept_id",
    "location_id",
    "care_site_source_value",
    "place_of_service_source_value",
)
CARE_SITE_RECONCILIATION_STATUSES = (
    "aligned",
    "missing_in_target",
    "name_mismatch",
    "source_value_mismatch",
    "negative_id_absent",
    "orphan_target_row",
)
ORG_UNIT_REQUIRED_COLUMNS = ("oebeneid", "oebenename", "oebenekurz")
TARGET_CARE_SITE_REQUIRED_COLUMNS = (
    "care_site_id",
    "care_site_name",
    "care_site_source_value",
)


def _clean_text(value: object) -> str | None:
    if value is None or pd.isna(value):
        return None
    text_value = str(value).strip()
    return text_value or None


def summarize_care_site_reconciliation(
    orga_units: pd.DataFrame,
    care_sites: pd.DataFrame,
) -> tuple[dict[str, int], pd.DataFrame]:
    """Compare organization units with target CARE_SITE rows using aggregates only.

    Returns aggregate metrics plus counts grouped by reconciliation status. Unit
    identifiers and organization names are never part of the returned records.
    """
    for frame_name, frame, required in (
        ("orgaebene", orga_units, ORG_UNIT_REQUIRED_COLUMNS),
        ("CARE_SITE", care_sites, TARGET_CARE_SITE_REQUIRED_COLUMNS),
    ):
        missing = sorted(set(required) - set(frame.columns))
        if missing:
            raise ValueError(
                f"{frame_name} data is missing required columns: " + ", ".join(missing)
            )

    units = orga_units.copy()
    units["_oebeneid_integer"] = [parse_integer(value) for value in units["oebeneid"]]
    unknown_units = int(units["_oebeneid_integer"].isna().sum())
    units = units[units["_oebeneid_integer"].map(is_omop_integer)].copy()

    sites = care_sites.drop_duplicates(subset=["care_site_id"], keep="first")
    duplicate_target_ids = int(
        len(care_sites) - len(care_sites.drop_duplicates(subset=["care_site_id"]))
    )
    site_ids = {
        care_site_id
        for care_site_id in (parse_integer(value) for value in sites["care_site_id"])
        if is_omop_integer(care_site_id)
    }
    orphan_target_rows = int(len(site_ids - set(units["_oebeneid_integer"])))

    merged = units.merge(
        sites,
        left_on="_oebeneid_integer",
        right_on="care_site_id",
        how="left",
        suffixes=("", "_target"),
    )

    statuses: list[str] = []
    for record in merged.to_dict(orient="records"):
        unit_id = record["_oebeneid_integer"]
        if record["care_site_id"] is None or pd.isna(record["care_site_id"]):
            statuses.append(
                "negative_id_absent" if unit_id < 0 else "missing_in_target"
            )
            continue
        if _clean_text(record["care_site_name"]) != _clean_text(record["oebenename"]):
            statuses.append("name_mismatch")
            continue
        if _clean_text(record["care_site_source_value"]) != _clean_text(
            record["oebenekurz"]
        ):
            statuses.append("source_value_mismatch")
            continue
        statuses.append("aligned")

    status_series = pd.Series(statuses, dtype="object")
    negative_units = int((units["_oebeneid_integer"] < 0).sum())
    closed_validity_units = int(
        units["gueltigbis"].notna().sum() if "gueltigbis" in units.columns else 0
    )
    metrics = {
        "orga_units_checked": int(len(units)),
        "orga_units_unparsed": unknown_units,
        "orga_units_with_negative_id": negative_units,
        "orga_units_with_closed_validity": closed_validity_units,
        "target_rows_checked": int(len(care_sites)),
        "target_duplicate_ids": duplicate_target_ids,
        "target_orphan_rows": orphan_target_rows,
        "units_aligned": int(status_series.eq("aligned").sum()),
        "units_missing_in_target": int(status_series.eq("missing_in_target").sum()),
        "units_negative_id_absent": int(status_series.eq("negative_id_absent").sum()),
        "units_name_mismatch": int(status_series.eq("name_mismatch").sum()),
        "units_source_value_mismatch": int(
            status_series.eq("source_value_mismatch").sum()
        ),
    }
    metrics["units_requiring_attention"] = (
        metrics["units_missing_in_target"]
        + metrics["units_name_mismatch"]
        + metrics["units_source_value_mismatch"]
        + metrics["target_duplicate_ids"]
        + metrics["target_orphan_rows"]
    )
    counts = (
        status_series.value_counts()
        .reindex(CARE_SITE_RECONCILIATION_STATUSES, fill_value=0)
        .rename("unit_count")
        .rename_axis("reconciliation_status")
        .reset_index()
    )
    return metrics, counts


def care_site_reconciliation_is_clean(metrics: dict[str, int]) -> bool:
    """Return True when the scope needs no target change and has no orphan rows."""
    return metrics["units_requiring_attention"] == 0

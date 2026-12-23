"""Aggregate data-quality metrics for the CONDITION_OCCURRENCE readiness check.

Every function here is pure: it takes the read-only extracts and returns aggregate counters. No
concept is chosen, no record is transformed towards a target, and no identifier leaves these
functions; only counts, shares, and value-distribution keys are reported.
"""

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

import pandas as pd


DIAGNOSIS_FRAME_COLUMNS = (
    "diagnosis_key",
    "case_id",
    "diagnosis_master_id",
    "diagnosis_code",
    "catalog_version_id",
    "description_present",
    "short_text_present",
    "code_has_star",
    "code_has_dagger",
    "code_has_no_dot",
    "secondary_code_present",
    "external_secondary_present",
    "assignment_code",
    "house_catalog_flag",
)

CLASSIFICATION_FRAME_COLUMNS = (
    "classification_key",
    "diagnosis_key",
    "diagnosis_kind_id",
    "diagnosis_type_code",
    "main_or_secondary",
    "determined_at",
    "suspicion_code",
    "cancellation_type_id",
    "cause_of_death_flag",
    "validity_closed",
    "orga_unit_present",
    "orga_unit_in_target",
    "outpatient_case_present",
    "diacos_reference_present",
    "external_code_present",
    "case_reference_missing",
)

CASE_FRAME_COLUMNS = (
    "case_id",
    "person_source_id",
    "case_type",
    "case_start_present",
    "case_end_present",
    "person_present",
    "person_in_target",
    "visit_in_target",
    "case_status_classifiable",
)

IMPLAUSIBLE_DATE_FLOOR_YEAR = 1900

DATE_CLASS_PLAUSIBLE = "plausible"
DATE_CLASS_MISSING = "missing"
DATE_CLASS_IMPLAUSIBLE_LOW = "implausible_before_1900"
DATE_CLASS_AFTER_AS_OF = "after_data_as_of"
DATE_CLASS_BEYOND_HORIZON = "beyond_one_year_horizon"
DATE_CLASS_UNPARSEABLE = "unparseable"


def validate_frame_columns(frame: pd.DataFrame, columns: tuple[str, ...], label: str) -> None:
    """Refuse to analyse a frame that does not carry the measured columns."""
    if frame is None:
        raise ValueError(f"{label} frame is missing")
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"{label} frame is missing columns: " + ", ".join(missing))


def empty_diagnosis_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=list(DIAGNOSIS_FRAME_COLUMNS))


def empty_classification_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=list(CLASSIFICATION_FRAME_COLUMNS))


def empty_case_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=list(CASE_FRAME_COLUMNS))


def classify_determined_date(value: Any, *, as_of: date) -> str:
    """Place one determination date into a plausibility class without changing it."""
    if value is None or value is pd.NaT or (isinstance(value, float) and pd.isna(value)):
        return DATE_CLASS_MISSING
    moment, parsed = _coerce_date(value)
    if not parsed:
        return DATE_CLASS_UNPARSEABLE
    if moment is None:
        return DATE_CLASS_MISSING
    if moment.year < IMPLAUSIBLE_DATE_FLOOR_YEAR:
        return DATE_CLASS_IMPLAUSIBLE_LOW
    if moment > date(as_of.year + 1, 1, 1):
        return DATE_CLASS_BEYOND_HORIZON
    if moment > as_of:
        return DATE_CLASS_AFTER_AS_OF
    return DATE_CLASS_PLAUSIBLE


def analyse_condition_readiness(
    diagnoses: pd.DataFrame,
    classifications: pd.DataFrame,
    cases: pd.DataFrame,
    *,
    as_of: date,
) -> dict[str, Any]:
    """Compute the aggregate readiness metrics of one bounded read-only sample."""
    validate_frame_columns(diagnoses, DIAGNOSIS_FRAME_COLUMNS, "diagnosis")
    validate_frame_columns(classifications, CLASSIFICATION_FRAME_COLUMNS, "classification")
    validate_frame_columns(cases, CASE_FRAME_COLUMNS, "case")

    diagnosis_rows = int(len(diagnoses))
    classification_rows = int(len(classifications))
    diagnosis_keys = _distinct(diagnoses["diagnosis_key"])
    case_ids = _distinct(diagnoses["case_id"])
    patients = _distinct(cases["person_source_id"])

    per_diagnosis = (
        classifications.groupby("diagnosis_key").size() if classification_rows else pd.Series(dtype="int64")
    )
    classified_diagnoses = int(per_diagnosis.shape[0])
    duplicates = _duplicate_profile(diagnoses, classifications)
    main_secondary = _main_secondary_profile(diagnoses, classifications, cases)
    date_quality = _date_profile(classifications, as_of=as_of)
    references = _reference_profile(diagnoses, classifications, cases, diagnosis_rows)
    coding_profile = _coding_profile(diagnoses)
    kind_profile = _kind_profile(classifications)

    return {
        "data_as_of": as_of.isoformat(),
        "sample_volume": {
            "diagnosis_rows": diagnosis_rows,
            "distinct_diagnosed_cases": len(case_ids),
            "distinct_persons": len(patients),
            "distinct_codes": len(_distinct(diagnoses["diagnosis_code"])),
            "distinct_code_version_pairs": int(
                diagnoses.drop_duplicates(subset=["diagnosis_code", "catalog_version_id"]).shape[0]
            ),
            "distinct_catalog_versions": len(_distinct(diagnoses["catalog_version_id"])),
            "classification_rows": classification_rows,
            "diagnosed_rows_with_classification": classified_diagnoses,
            "diagnosed_rows_without_classification": diagnosis_rows - classified_diagnoses,
            "classification_rows_per_diagnosed_row": _mean(per_diagnosis),
        },
        "duplicate_classification": duplicates,
        "main_secondary": main_secondary,
        "date_quality": date_quality,
        "references": references,
        "coding": coding_profile,
        "diagnosis_kinds": kind_profile,
    }


def _duplicate_profile(diagnoses: pd.DataFrame, classifications: pd.DataFrame) -> dict[str, Any]:
    pair_count = 0
    pairs_with_repeated_rows = 0
    max_repeated_rows = 0
    if len(diagnoses):
        grouped = diagnoses.groupby(["case_id", "diagnosis_code"]).size()
        pair_count = int(grouped.shape[0])
        pairs_with_repeated_rows = int((grouped > 1).sum())
        max_repeated_rows = int(grouped.max()) if pair_count else 0

    max_classifications = 0
    pairs_with_multiple = 0
    if len(classifications):
        per_diagnosis = classifications.groupby("diagnosis_key").size()
        pairs_with_multiple = int((per_diagnosis > 1).sum())
        max_classifications = int(per_diagnosis.max())
    return {
        "case_code_pairs": pair_count,
        "case_code_pairs_with_repeated_diagnosis_rows": pairs_with_repeated_rows,
        "max_diagnosis_rows_per_case_code": max_repeated_rows,
        "diagnosed_rows_with_multiple_classifications": pairs_with_multiple,
        "max_classification_rows_per_diagnosed_row": max_classifications,
    }


def _main_secondary_profile(
    diagnoses: pd.DataFrame,
    classifications: pd.DataFrame,
    cases: pd.DataFrame,
) -> dict[str, Any]:
    values: dict[str, int] = {}
    cancelled = 0
    active_rows = 0
    suspicion: dict[str, int] = {}
    cause_of_death = 0
    validity_closed = 0
    if len(classifications):
        cancelled_mask = _flag(classifications, "cancellation_type_id")
        cancelled = int(cancelled_mask.sum())
        active_rows = int(len(classifications) - cancelled)
        values = _value_counts(classifications["main_or_secondary"])
        suspicion = _value_counts(classifications["suspicion_code"].dropna())
        cause_of_death = int(_flag(classifications, "cause_of_death_flag").sum())
        validity_closed = int(_flag(classifications, "validity_closed").sum())

    per_case_main: dict[str, int] = {}
    if len(classifications) and len(diagnoses):
        active = classifications[~_flag(classifications, "cancellation_type_id")]
        if len(active):
            labels = active["main_or_secondary"].fillna("").astype(str).str.strip().str.upper()
            main_rows = active[labels == "H"]
            if len(main_rows):
                lookup = diagnoses.set_index("diagnosis_key")["case_id"]
                case_ids = main_rows["diagnosis_key"].map(lookup)
                for case_id, count in case_ids.dropna().value_counts().items():
                    per_case_main[str(case_id)] = int(count)

    diagnosed_cases = {_as_text(value) for value in diagnoses["case_id"].tolist()}
    cases_with_main = len(per_case_main)
    exactly_one = sum(1 for count in per_case_main.values() if count == 1)
    more_than_one = sum(1 for count in per_case_main.values() if count > 1)
    return {
        "main_or_secondary_value_counts": dict(sorted(values.items())),
        "classification_rows_cancelled": cancelled,
        "classification_rows_active": active_rows,
        "cancellation_share": _share(cancelled, len(classifications)),
        "validity_closed_rows": validity_closed,
        "suspicion_value_counts": dict(sorted(suspicion.items())),
        "suspicion_rows": sum(suspicion.values()),
        "cause_of_death_rows": cause_of_death,
        "diagnosed_cases": len(diagnosed_cases),
        "diagnosed_cases_with_active_main": cases_with_main,
        "diagnosed_cases_with_exactly_one_active_main": exactly_one,
        "diagnosed_cases_with_multiple_active_main": more_than_one,
        "diagnosed_cases_without_active_main": len(diagnosed_cases) - cases_with_main,
        "max_active_main_rows_per_case": max(per_case_main.values()) if per_case_main else 0,
    }


def _date_profile(classifications: pd.DataFrame, *, as_of: date) -> dict[str, Any]:
    classes: dict[str, int] = {}
    earliest: date | None = None
    latest: date | None = None
    for value in classifications["determined_at"].tolist() if len(classifications) else []:
        moment = _coerce_date(value)[0]
        key = classify_determined_date(value, as_of=as_of)
        classes[key] = classes.get(key, 0) + 1
        if moment is not None:
            earliest = moment if earliest is None else min(earliest, moment)
            latest = moment if latest is None else max(latest, moment)
    total = int(len(classifications))
    for name in (
        DATE_CLASS_PLAUSIBLE,
        DATE_CLASS_MISSING,
        DATE_CLASS_IMPLAUSIBLE_LOW,
        DATE_CLASS_AFTER_AS_OF,
        DATE_CLASS_BEYOND_HORIZON,
        DATE_CLASS_UNPARSEABLE,
    ):
        classes.setdefault(name, 0)
    implausible = (
        classes[DATE_CLASS_IMPLAUSIBLE_LOW]
        + classes[DATE_CLASS_BEYOND_HORIZON]
        + classes[DATE_CLASS_UNPARSEABLE]
    )
    return {
        "determined_at_class_counts": classes,
        "determined_at_missing": classes[DATE_CLASS_MISSING],
        "determined_at_implausible_rows": implausible,
        "determined_at_implausible_share": _share(implausible, total),
        "determined_at_earliest": None if earliest is None else earliest.isoformat(),
        "determined_at_latest": None if latest is None else latest.isoformat(),
        "determined_at_present_rows": total - classes[DATE_CLASS_MISSING],
    }


def _reference_profile(
    diagnoses: pd.DataFrame,
    classifications: pd.DataFrame,
    cases: pd.DataFrame,
    diagnosis_rows: int,
) -> dict[str, Any]:
    case_lookup = cases.set_index("case_id") if len(cases) else pd.DataFrame()
    known_cases = int(diagnoses["case_id"].isin(cases["case_id"]).sum()) if len(cases) else 0
    person_in_target = 0
    person_absent = 0
    visit_in_target = 0
    visit_absent = 0
    status_classifiable = 0
    completed = 0
    case_types: dict[str, int] = {}
    if len(cases):
        person_flags = _flag(cases, "person_in_target")
        visit_flags = _flag(cases, "visit_in_target")
        status_flags = _flag(cases, "case_status_classifiable")
        present_person = _flag(cases, "person_present")
        case_type_values = cases["case_type"].fillna(-1).astype("int64")
        case_types = _value_counts(case_type_values)
        person_in_target = int((person_flags & present_person).sum())
        person_absent = int(((~person_flags) & present_person).sum())
        visit_in_target = int(visit_flags.sum())
        visit_absent = int((~visit_flags).sum())
        status_classifiable = int(status_flags.sum())
        completed = int((case_type_values == 2).sum())

    diagnosis_case_state = {
        "diagnosis_rows": diagnosis_rows,
        "diagnosis_rows_with_case_row": known_cases,
        "diagnosis_rows_without_case_row": diagnosis_rows - known_cases,
    }
    person_state = {
        "cases_with_person_number": person_in_target + person_absent,
        "cases_with_person_in_target_person": person_in_target,
        "cases_with_person_absent_in_target_person": person_absent,
        "cases_without_person_number": int(len(cases) - (person_in_target + person_absent)),
        "person_absent_share": _share(person_absent, person_in_target + person_absent),
    }
    visit_state = {
        "cases": int(len(cases)),
        "cases_with_visit_in_target": visit_in_target,
        "cases_without_visit_in_target": visit_absent,
        "cases_with_classifiable_case_status": status_classifiable,
        "cases_completed_by_source_type": completed,
        "case_type_value_counts": dict(sorted(case_types.items())),
    }
    unit_present = 0
    unit_in_target = 0
    if len(classifications):
        unit_present = int(_flag(classifications, "orga_unit_present").sum())
        unit_in_target = int(_flag(classifications, "orga_unit_in_target").sum())
    orga_state = {
        "classification_rows_with_orga_unit": unit_present,
        "classification_rows_with_orga_unit_in_target": unit_in_target,
        "classification_rows_with_orga_unit_absent_in_target": unit_present - unit_in_target,
    }
    return {
        "diagnosis_case_state": diagnosis_case_state,
        "person_state": person_state,
        "visit_state": visit_state,
        "orga_unit_state": orga_state,
    }


def _coding_profile(diagnoses: pd.DataFrame) -> dict[str, Any]:
    total = int(len(diagnoses))
    if not total:
        return {
            "rows_with_description": 0,
            "rows_without_description": 0,
            "rows_without_short_text": 0,
            "rows_with_star_code": 0,
            "rows_with_dagger_code": 0,
            "rows_without_dot_in_code": 0,
            "rows_with_secondary_code": 0,
            "rows_with_external_secondary_code": 0,
            "assignment_distinct_value_count": 0,
            "house_catalog_value_counts": {},
        }
    house_catalog = _value_counts(diagnoses["house_catalog_flag"])
    assignment = _value_counts(diagnoses["assignment_code"])
    description = _flag(diagnoses, "description_present")
    return {
        "rows_with_description": int(description.sum()),
        "rows_without_description": int((~description).sum()),
        "rows_without_short_text": int((~_flag(diagnoses, "short_text_present")).sum()),
        "rows_with_star_code": int(_flag(diagnoses, "code_has_star").sum()),
        "rows_with_dagger_code": int(_flag(diagnoses, "code_has_dagger").sum()),
        "rows_without_dot_in_code": int(_flag(diagnoses, "code_has_no_dot").sum()),
        "rows_with_secondary_code": int(_flag(diagnoses, "secondary_code_present").sum()),
        "rows_with_external_secondary_code": int(_flag(diagnoses, "external_secondary_present").sum()),
        "assignment_distinct_value_count": len(assignment),
        "assignment_value_counts": dict(sorted(assignment.items())),
        "house_catalog_value_counts": dict(sorted(house_catalog.items())),
    }


def _kind_profile(classifications: pd.DataFrame) -> dict[str, Any]:
    if not len(classifications):
        kinds: dict[str, int] = {}
        types: dict[str, int] = {}
    else:
        kinds = _value_counts(classifications["diagnosis_kind_id"])
        types = _value_counts(classifications["diagnosis_type_code"])
    outpatient = int(_flag(classifications, "outpatient_case_present").sum()) if len(classifications) else 0
    external = int(_flag(classifications, "external_code_present").sum()) if len(classifications) else 0
    diacos = int(_flag(classifications, "diacos_reference_present").sum()) if len(classifications) else 0
    case_missing = int(_flag(classifications, "case_reference_missing").sum()) if len(classifications) else 0
    return {
        "diagnosis_kind_value_counts": dict(sorted(kinds.items())),
        "diagnosis_type_value_counts": dict(sorted(types.items())),
        "classification_rows_with_outpatient_case": outpatient,
        "classification_rows_with_external_code": external,
        "classification_rows_with_diacos_reference": diacos,
        "classification_rows_without_case_reference": case_missing,
    }


def format_condition_readiness_lines(report: Mapping[str, Any]) -> list[str]:
    """Render the report as aggregate log lines; never a row, a name, or a patient identifier."""
    volume = report["sample_volume"]
    duplicates = report["duplicate_classification"]
    main_secondary = report["main_secondary"]
    dates = report["date_quality"]
    references = report["references"]
    coding = report["coding"]
    kinds = report["diagnosis_kinds"]
    lines = [
        (
            "CONDITION_OCCURRENCE sample volume: "
            f"diagnosis_rows={volume['diagnosis_rows']} "
            f"diagnosed_cases={volume['distinct_diagnosed_cases']} "
            f"persons={volume['distinct_persons']} "
            f"distinct_codes={volume['distinct_codes']} "
            f"code_version_pairs={volume['distinct_code_version_pairs']} "
            f"catalog_versions={volume['distinct_catalog_versions']}"
        ),
        (
            "CONDITION_OCCURRENCE classification volume: "
            f"classification_rows={volume['classification_rows']} "
            f"with_classification={volume['diagnosed_rows_with_classification']} "
            f"without_classification={volume['diagnosed_rows_without_classification']} "
            f"mean_rows_per_diagnosed_row={volume['classification_rows_per_diagnosed_row']}"
        ),
        (
            "CONDITION_OCCURRENCE duplicates: "
            f"case_code_pairs={duplicates['case_code_pairs']} "
            f"repeated_case_code_pairs={duplicates['case_code_pairs_with_repeated_diagnosis_rows']} "
            f"max_rows_per_case_code={duplicates['max_diagnosis_rows_per_case_code']} "
            f"multi_classification_rows={duplicates['diagnosed_rows_with_multiple_classifications']} "
            f"max_classifications_per_row={duplicates['max_classification_rows_per_diagnosed_row']}"
        ),
        (
            "CONDITION_OCCURRENCE main/secondary: "
            f"values={main_secondary['main_or_secondary_value_counts']} "
            f"cancelled={main_secondary['classification_rows_cancelled']} "
            f"cancelled_share={main_secondary['cancellation_share']} "
            f"cases_one_main={main_secondary['diagnosed_cases_with_exactly_one_active_main']} "
            f"cases_multi_main={main_secondary['diagnosed_cases_with_multiple_active_main']} "
            f"cases_no_main={main_secondary['diagnosed_cases_without_active_main']} "
            f"max_main_per_case={main_secondary['max_active_main_rows_per_case']}"
        ),
        (
            "CONDITION_OCCURRENCE suspicion and death flags: "
            f"suspicion_values={main_secondary['suspicion_value_counts']} "
            f"suspicion_rows={main_secondary['suspicion_rows']} "
            f"cause_of_death_rows={main_secondary['cause_of_death_rows']}"
        ),
        (
            "CONDITION_OCCURRENCE determined_at quality: "
            f"classes={dates['determined_at_class_counts']} "
            f"implausible_rows={dates['determined_at_implausible_rows']} "
            f"implausible_share={dates['determined_at_implausible_share']} "
            f"earliest={dates['determined_at_earliest']} latest={dates['determined_at_latest']}"
        ),
        (
            "CONDITION_OCCURRENCE case references: "
            f"diagnosis_rows_without_case_row="
            f"{references['diagnosis_case_state']['diagnosis_rows_without_case_row']}"
        ),
        (
            "CONDITION_OCCURRENCE PERSON references (per case): "
            f"{references['person_state']}"
        ),
        (
            "CONDITION_OCCURRENCE VISIT references (per case): "
            f"{references['visit_state']}"
        ),
        (
            "CONDITION_OCCURRENCE orga unit vs target CARE_SITE: "
            f"{references['orga_unit_state']}"
        ),
        (
            "CONDITION_OCCURRENCE coding completeness: "
            f"without_description={coding['rows_without_description']} "
            f"star_codes={coding['rows_with_star_code']} "
            f"dagger_codes={coding['rows_with_dagger_code']} "
            f"secondary_code_rows={coding['rows_with_secondary_code']} "
            f"assignment_distinct_values={coding['assignment_distinct_value_count']} "
            f"house_catalog_values={coding['house_catalog_value_counts']}"
        ),
        (
            "CONDITION_OCCURRENCE diagnosis kinds and types: "
            f"kinds={kinds['diagnosis_kind_value_counts']} "
            f"type_values={len(kinds['diagnosis_type_value_counts'])} "
            f"outpatient_rows={kinds['classification_rows_with_outpatient_case']} "
            f"external_code_rows={kinds['classification_rows_with_external_code']}"
        ),
    ]
    return lines


def _value_key(value: Any) -> str:
    """Name one value for a distribution; whole numbers never appear with a trailing .0."""
    if value is None or value is pd.NaT or (isinstance(value, float) and pd.isna(value)):
        return "(null)"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _value_counts(series: pd.Series) -> dict[str, int]:
    """Count the distinct values of a column as strings; nulls are named, never dropped."""
    keys = (_value_key(value) for value in series.tolist())
    counts: dict[str, int] = {}
    for key in keys:
        counts[key] = counts.get(key, 0) + 1
    return counts


def _flag(frame: pd.DataFrame, column: str) -> pd.Series:
    """Read a presence or cancellation marker as booleans without silent dtype downcasts."""
    series = frame[column]
    return series.notna() & series.ne(0)


def _coerce_date(value: Any) -> tuple[date | None, bool]:
    """Convert a fetched value to a date; the second flag says whether the value was parseable."""
    if value is None or value is pd.NaT:
        return None, True
    if isinstance(value, datetime):
        return value.date(), True
    if isinstance(value, date):
        return value, True
    if isinstance(value, str):
        text_value = value.strip()
        if not text_value:
            return None, True
        candidate = text_value.replace("T", " ", 1) if "T" in text_value[:11] else text_value
        for parse in (
            lambda raw: datetime.fromisoformat(raw),
            lambda raw: datetime.strptime(raw[:10], "%Y-%m-%d"),
            lambda raw: datetime.strptime(raw[:10], "%d.%m.%Y"),
        ):
            try:
                return parse(candidate).date(), True
            except (ValueError, TypeError):
                continue
        return None, False
    try:
        return pd.Timestamp(value).date(), True
    except (ValueError, TypeError, pd.errors.OutOfBoundsDatetime):
        return None, False


def _distinct(values: Any) -> list[Any]:
    if values is None:
        return []
    return [value for value in pd.Series(list(values)).dropna().unique().tolist()]


def _as_text(value: Any) -> str:
    return "(null)" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)


def _mean(series: pd.Series) -> float | None:
    if series is None or series.empty:
        return None
    return round(float(series.mean()), 4)


def _share(numerator: int, denominator: int) -> float | None:
    if not denominator:
        return None
    return round(numerator / denominator * 100, 4)


def summarize_condition_transformation(
    candidates: pd.DataFrame,
    *,
    validation_summary: Mapping[str, Any] | None = None,
    resolver_report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate-only view of a CONDITION candidate frame (no codes, no ids, no row values)."""
    report: dict[str, Any] = {
        "candidate_rows": int(len(candidates)),
        "row_state_counts": _value_counts(candidates["_row_state"])
        if "_row_state" in candidates
        else {},
        "record_state_counts": _value_counts(candidates["_record_state"])
        if "_record_state" in candidates
        else {},
        "concept_state_counts": _value_counts(candidates["_concept_state"])
        if "_concept_state" in candidates
        else {},
        "code_state_counts": _value_counts(candidates["_code_state"])
        if "_code_state" in candidates
        else {},
        "start_state_counts": _value_counts(candidates["_start_state"])
        if "_start_state" in candidates
        else {},
        "main_state_counts": _value_counts(candidates["_main_state"])
        if "_main_state" in candidates
        else {},
        "person_state_counts": _value_counts(candidates["_person_state"])
        if "_person_state" in candidates
        else {},
        "visit_state_counts": _value_counts(candidates["_visit_state"])
        if "_visit_state" in candidates
        else {},
        "id_conflicts": int(
            candidates["_id_conflict"].fillna(False).astype(bool).sum()
        )
        if "_id_conflict" in candidates
        else 0,
        "dagger_stripped_rows": int(
            candidates["_dagger_stripped"].fillna(False).astype(bool).sum()
        )
        if "_dagger_stripped" in candidates
        else 0,
        "auto_selection_performed": False,
    }
    if "_compatibility_state" in candidates:
        report["compatibility_state_counts"] = _value_counts(
            candidates["_compatibility_state"].dropna()
        )
    if "_catalog_date_state" in candidates:
        report["catalog_date_state_counts"] = _value_counts(
            candidates["_catalog_date_state"].dropna()
        )
    if validation_summary is not None:
        report["validation"] = dict(validation_summary)
    if resolver_report is not None:
        report["resolver"] = dict(resolver_report)
    return report


def format_condition_transformation_lines(report: Mapping[str, Any]) -> list[str]:
    lines = [
        "CONDITION transformation report (aggregate only):",
        f"  candidate rows: {report['candidate_rows']}",
    ]
    for key in (
        "row_state_counts",
        "record_state_counts",
        "concept_state_counts",
        "start_state_counts",
        "catalog_date_state_counts",
        "compatibility_state_counts",
        "visit_state_counts",
        "id_conflicts",
    ):
        value = report.get(key)
        if isinstance(value, dict) and value:
            lines.append(
                f"  {key}: " + ", ".join(f"{name}={count}" for name, count in value.items())
            )
        elif isinstance(value, int):
            lines.append(f"  {key}: {value}")
    validation = report.get("validation")
    if isinstance(validation, Mapping):
        lines.append(
            "  validation: "
            + ", ".join(
                f"{name}={validation[name]}"
                for name in ("total_candidates", "load_ready", "pending", "excluded", "rejected")
                if name in validation
            )
        )
        reasons = validation.get("dq_reason_counts")
        if isinstance(reasons, Mapping) and reasons:
            lines.append(
                "  dq reasons: " + ", ".join(f"{name}={count}" for name, count in reasons.items())
            )
    lines.append("  auto selection performed: false")
    return lines


DQ_BUCKET_COLUMNS = ("pending", "excluded", "rejected")

DQ_CANDIDATE_STATE_COLUMNS = (
    ("code_state_counts", "_code_state", False),
    ("concept_state_counts", "_concept_state", False),
    ("compatibility_state_counts", "_compatibility_state", True),
    ("title_gate_state_counts", "_title_gate_state", True),
    ("catalog_date_state_counts", "_catalog_date_state", True),
)


def summarize_condition_dq_diagnostics(
    outcome: Any,
    candidates: pd.DataFrame | None = None,
    *,
    load_result: Any = None,
    resolver_report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate-only DQ view: bucket counts, per-bucket reasons, state breakdowns, load result.

    Purely aggregate: no concept code, no source value, no identifier ever leaves here.
    """
    summary = outcome.summary()
    report: dict[str, Any] = {
        "total_candidates": summary["total_candidates"],
        "load_ready": summary["load_ready"],
        "pending": summary["pending"],
        "excluded": summary["excluded"],
        "rejected": summary["rejected"],
        "concepts_applied": summary["concepts_written"],
        "reason_counts": {
            bucket: _value_counts(getattr(outcome, bucket)["_dq_reason"])
            if len(getattr(outcome, bucket)) and "_dq_reason" in getattr(outcome, bucket)
            else {}
            for bucket in DQ_BUCKET_COLUMNS
        },
        **{key: {} for key, _column, _dropna in DQ_CANDIDATE_STATE_COLUMNS},
        "auto_selection_performed": False,
    }
    if candidates is not None:
        for key, column, dropna in DQ_CANDIDATE_STATE_COLUMNS:
            if column in candidates:
                series = candidates[column].dropna() if dropna else candidates[column]
                report[key] = _value_counts(series)
    if load_result is not None:
        report["load"] = {
            "dry_run": bool(load_result.dry_run),
            "loaded_rows": int(load_result.loaded_rows),
            "existing_id_conflicts": int(load_result.existing_id_conflicts),
        }
    if resolver_report is not None:
        report["resolver"] = {
            "resolutions": resolver_report.get("resolutions"),
            "distinct_pairs": resolver_report.get("distinct_pairs"),
            "cache_hits": resolver_report.get("cache_hits"),
        }
    return report


def log_condition_quality_diagnostics(
    outcome: Any,
    candidates: pd.DataFrame | None = None,
    logger: Any = None,
    *,
    load_result: Any = None,
    resolver_report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Emit unified aggregate CONDITION DQ log lines; never a row, code, or identifier."""
    report = summarize_condition_dq_diagnostics(
        outcome, candidates, load_result=load_result, resolver_report=resolver_report
    )
    log = logger.info if logger is not None else None
    if log is not None:
        log(
            "CONDITION DQ metric total_candidates=%d load_ready=%d pending=%d excluded=%d "
            "rejected=%d concepts_applied=%d",
            report["total_candidates"],
            report["load_ready"],
            report["pending"],
            report["excluded"],
            report["rejected"],
            report["concepts_applied"],
        )
        for bucket in DQ_BUCKET_COLUMNS:
            reasons = report["reason_counts"].get(bucket) or {}
            if reasons:
                log(
                    "CONDITION DQ %s_reason %s",
                    bucket,
                    ", ".join(f"{name}={count}" for name, count in sorted(reasons.items())),
                )
        for key, _column, _dropna in DQ_CANDIDATE_STATE_COLUMNS:
            states = report.get(key)
            if states:
                log(
                    "CONDITION DQ %s %s",
                    key.replace("_counts", ""),
                    ", ".join(f"{name}={count}" for name, count in sorted(states.items())),
                )
        load = report.get("load")
        if load:
            log(
                "CONDITION DQ load dry_run=%s loaded_rows=%d existing_id_conflicts=%d",
                load["dry_run"],
                load["loaded_rows"],
                load["existing_id_conflicts"],
            )
        resolver = report.get("resolver")
        if resolver:
            log(
                "CONDITION DQ resolver resolutions=%s distinct_pairs=%s cache_hits=%s",
                resolver["resolutions"],
                resolver["distinct_pairs"],
                resolver["cache_hits"],
            )
    return report

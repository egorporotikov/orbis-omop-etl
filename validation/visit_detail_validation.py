"""Validation and quality classification for VISIT_DETAIL candidates."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Protocol

import pandas as pd

from shared.vocabulary.models import Concept
from transform.visit_detail_transform import (
    OMOP_VISIT_DETAIL_COLUMNS,
)


SENTINEL_CUTOFF = pd.Timestamp("2100-01-01")
_OMOP_INTEGER_MIN = -(2**31)
_OMOP_INTEGER_MAX = 2**31 - 1
QUALITY_RECORD_COLUMNS = (
    "record_number",
    "record_status",
    "quality_issues",
    "care_site_unit",
)

_REQUIRED_METADATA_COLUMNS = (
    "_source_record_number",
    "_fallid_integer",
    "_falltyp_integer",
    "_fallaufenthaltid_integer",
    "_movementtype_integer",
    "_staytypeid_integer",
    "_person_id_integer",
    "_parent_person_id_integer",
    "_visit_occurrence_id_integer",
    "_parent_status",
    "_start_datetime_raw",
    "_end_datetime_raw",
    "_start_datetime",
    "_end_datetime",
    "_parent_start_datetime",
    "_parent_end_datetime",
    "_care_site_unit",
)


class ConceptLookupProtocol(Protocol):
    def lookup_by_id(
        self,
        concept_id: int,
        vocabulary_id: str | None = None,
    ) -> Concept | None: ...


@dataclass(frozen=True)
class ApprovedVisitDetailConcepts:
    """A reviewed pair of required concept IDs; never populated by default."""

    visit_detail_concept_id: int
    visit_detail_type_concept_id: int
    approved_by: str
    approved_at: str
    provenance: str

    def __post_init__(self) -> None:
        for field_name, value in (
            ("visit_detail_concept_id", self.visit_detail_concept_id),
            ("visit_detail_type_concept_id", self.visit_detail_type_concept_id),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{field_name} must be a positive integer")
            if not _is_omop_integer(value):
                raise ValueError(f"{field_name} is outside the signed 32-bit range")
        if not isinstance(self.approved_by, str) or not self.approved_by.strip():
            raise ValueError("approved_by must not be empty")
        if not isinstance(self.provenance, str) or not self.provenance.strip():
            raise ValueError("provenance must not be empty")
        if not isinstance(self.approved_at, str):
            raise ValueError("approved_at must be an ISO-format date")
        try:
            date.fromisoformat(self.approved_at)
        except ValueError as exc:
            raise ValueError("approved_at must be an ISO-format date") from exc


def _is_blank(value: object) -> bool:
    return value is None or pd.isna(value) or not str(value).strip()


def _is_timezone_aware(value: object) -> bool:
    return value is not None and not pd.isna(value) and value.tzinfo is not None


def _is_omop_integer(value: int | None) -> bool:
    return (
        value is not None
        and _OMOP_INTEGER_MIN <= value <= _OMOP_INTEGER_MAX
    )


def _eligible_for_prototype(candidate: dict[str, object]) -> bool:
    return (
        candidate["_falltyp_integer"] == 2
        and candidate["_movementtype_integer"] == 157114
        and candidate["_staytypeid_integer"] == 11
    )


def _validate_concept(
    concept: Concept | None,
    expected_domain: str,
    concept_name: str,
    as_of_date: date,
) -> str | None:
    if concept is None:
        return f"approved {concept_name} is missing from the OMOP vocabulary"
    if concept.domain_id != expected_domain:
        return f"approved {concept_name} has the wrong domain"
    if concept.standard_concept != "S":
        return f"approved {concept_name} is not a standard concept"
    if concept.invalid_reason is not None:
        return f"approved {concept_name} is invalid"
    if (
        concept.valid_start_date is not None
        and concept.valid_start_date > as_of_date
    ):
        return f"approved {concept_name} is not yet valid"
    if concept.valid_end_date is not None and concept.valid_end_date < as_of_date:
        return f"approved {concept_name} is no longer valid"
    return None


def _approved_concept_issues(
    approvals: ApprovedVisitDetailConcepts | None,
    concept_lookup: ConceptLookupProtocol | None,
    as_of_date: date,
) -> list[str]:
    if approvals is None:
        return ["VISIT_DETAIL concept mappings are not approved"]
    if concept_lookup is None:
        raise ValueError(
            "concept_lookup is required when approved VISIT_DETAIL concepts are supplied"
        )

    issues: list[str] = []
    detail_concept = concept_lookup.lookup_by_id(approvals.visit_detail_concept_id)
    detail_type_concept = concept_lookup.lookup_by_id(
        approvals.visit_detail_type_concept_id
    )
    for issue in (
        _validate_concept(detail_concept, "Visit", "visit_detail_concept_id", as_of_date),
        _validate_concept(
            detail_type_concept,
            "Type Concept",
            "visit_detail_type_concept_id",
            as_of_date,
        ),
    ):
        if issue is not None:
            issues.append(issue)
    return issues


def validate_visit_detail_candidates(
    candidates: pd.DataFrame,
    approved_concepts: ApprovedVisitDetailConcepts | None = None,
    concept_lookup: ConceptLookupProtocol | None = None,
    as_of_date: date | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return load-ready rows, pending rows, and identifier-free quality records."""
    required = {*OMOP_VISIT_DETAIL_COLUMNS, *_REQUIRED_METADATA_COLUMNS}
    missing = sorted(required - set(candidates.columns))
    if missing:
        raise ValueError(
            "Transformed VISIT_DETAIL data is missing columns: " + ", ".join(missing)
        )

    as_of = as_of_date or date.today()
    source_records = candidates.to_dict(orient="records")
    eligible_detail_ids = [
        row["_fallaufenthaltid_integer"]
        for row in source_records
        if _eligible_for_prototype(row)
        and row["_fallaufenthaltid_integer"] is not None
    ]
    detail_id_counts = Counter(eligible_detail_ids)
    duplicate_detail_ids = {
        detail_id for detail_id, count in detail_id_counts.items() if count > 1
    }

    concept_issues = _approved_concept_issues(
        approved_concepts,
        concept_lookup,
        as_of,
    )
    load_ready: list[dict[str, object]] = []
    pending: list[dict[str, object]] = []
    quality_records: list[dict[str, object]] = []

    for candidate in source_records:
        issues: list[str] = []
        pending_reasons: list[str] = []
        fall_type = candidate["_falltyp_integer"]
        movement_type = candidate["_movementtype_integer"]
        stay_type = candidate["_staytypeid_integer"]

        if fall_type is None:
            issues.append("falltyp must be an integer")
        elif not _is_omop_integer(fall_type):
            issues.append("falltyp is outside the signed 32-bit integer range")
        elif fall_type != 2:
            issues.append("falltyp is not 2 (completed case required)")

        if not issues and fall_type == 2:
            if movement_type is None:
                issues.append("movementtype must be an integer")
            elif not _is_omop_integer(movement_type):
                issues.append("movementtype is outside the signed 32-bit integer range")
            elif movement_type != 157114:
                issues.append("movementtype is not 157114 (ATTENDANCE required)")

        if not issues and fall_type == 2 and movement_type == 157114:
            if stay_type is None:
                issues.append("staytypeid must be an integer")
            elif not _is_omop_integer(stay_type):
                issues.append("staytypeid is outside the signed 32-bit integer range")
            elif stay_type != 11:
                issues.append("staytypeid is not 11 (prototype inpatient scope)")

        if issues:
            record_status = "excluded" if any(
                issue.startswith(
                    (
                        "falltyp is not 2",
                        "movementtype is not 157114",
                        "staytypeid is not 11",
                    )
                )
                for issue in issues
            ) else "invalid"
        else:
            fall_id = candidate["_fallid_integer"]
            detail_id = candidate["_fallaufenthaltid_integer"]
            person_id = candidate["_person_id_integer"]
            parent_id = candidate["_visit_occurrence_id_integer"]
            parent_person_id = candidate["_parent_person_id_integer"]

            if fall_id is None or not _is_omop_integer(fall_id):
                issues.append("fallid must be a valid OMOP integer")
            if detail_id is None or not _is_omop_integer(detail_id):
                issues.append("fallaufenthaltid must be a valid OMOP integer")
            elif detail_id in duplicate_detail_ids:
                issues.append("duplicate fallaufenthaltid in selected attendance rows")
            if person_id is None or not _is_omop_integer(person_id):
                issues.append("persnr must be a valid OMOP person_id")

            start_datetime = candidate["_start_datetime"]
            end_datetime = candidate["_end_datetime"]
            if _is_blank(candidate["_start_datetime_raw"]):
                issues.append("missing attendance beginn")
            elif start_datetime is None or pd.isna(start_datetime):
                issues.append("invalid attendance beginn")
            elif _is_timezone_aware(start_datetime):
                issues.append("timezone-aware attendance beginn is not supported")

            if _is_blank(candidate["_end_datetime_raw"]):
                issues.append("missing attendance ende")
            elif end_datetime is None or pd.isna(end_datetime):
                issues.append("invalid attendance ende")
            elif _is_timezone_aware(end_datetime):
                issues.append("timezone-aware attendance ende is not supported")

            valid_source_datetimes = (
                start_datetime is not None
                and end_datetime is not None
                and not pd.isna(start_datetime)
                and not pd.isna(end_datetime)
                and not _is_timezone_aware(start_datetime)
                and not _is_timezone_aware(end_datetime)
            )
            if valid_source_datetimes:
                if end_datetime < start_datetime:
                    issues.append("attendance ende is before beginn")
                if start_datetime >= SENTINEL_CUTOFF or end_datetime >= SENTINEL_CUTOFF:
                    issues.append("attendance interval contains a sentinel datetime")

            parent_status = candidate["_parent_status"]
            if parent_status == "missing":
                issues.append("missing parent VISIT_OCCURRENCE")
            elif parent_status == "invalid":
                issues.append("invalid parent VISIT_OCCURRENCE")
            elif parent_status == "pending":
                pending_reasons.append(
                    "parent VISIT_OCCURRENCE is pending validation"
                )
            elif parent_status != "valid":
                issues.append("parent VISIT_OCCURRENCE status is invalid")
            else:
                if parent_id is None or not _is_omop_integer(parent_id):
                    issues.append(
                        "valid parent VISIT_OCCURRENCE has no valid visit_occurrence_id"
                    )
                elif fall_id is not None and parent_id != fall_id:
                    issues.append("parent VISIT_OCCURRENCE does not match fallid")
                if parent_person_id is None or not _is_omop_integer(parent_person_id):
                    issues.append("valid parent VISIT_OCCURRENCE has no valid person_id")
                elif person_id is not None and parent_person_id != person_id:
                    issues.append(
                        "parent VISIT_OCCURRENCE person_id does not match persnr"
                    )

                parent_start = candidate["_parent_start_datetime"]
                parent_end = candidate["_parent_end_datetime"]
                if (
                    parent_start is None
                    or parent_end is None
                    or pd.isna(parent_start)
                    or pd.isna(parent_end)
                    or _is_timezone_aware(parent_start)
                    or _is_timezone_aware(parent_end)
                    or parent_end < parent_start
                    or parent_start >= SENTINEL_CUTOFF
                    or parent_end >= SENTINEL_CUTOFF
                ):
                    pending_reasons.append(
                        "parent VISIT_OCCURRENCE dates are incomplete, invalid, or sentinel"
                    )
                elif valid_source_datetimes:
                    if start_datetime < parent_start or end_datetime > parent_end:
                        issues.append(
                            "attendance interval is outside parent VISIT_OCCURRENCE bounds"
                        )

            if not issues:
                if concept_issues:
                    if approved_concepts is None:
                        pending_reasons.extend(concept_issues)
                    else:
                        issues.extend(concept_issues)
                if not issues and not pending_reasons and approved_concepts is None:
                    pending_reasons.extend(concept_issues)

            if issues:
                record_status = "invalid"
            elif pending_reasons:
                record_status = "pending_validation"
            else:
                record_status = "load_ready"
                candidate["visit_detail_concept_id"] = (
                    approved_concepts.visit_detail_concept_id
                )
                candidate["visit_detail_type_concept_id"] = (
                    approved_concepts.visit_detail_type_concept_id
                )

        if record_status == "load_ready":
            load_ready.append(
                {column: candidate[column] for column in OMOP_VISIT_DETAIL_COLUMNS}
            )
        elif record_status == "pending_validation":
            pending.append(
                {column: candidate[column] for column in OMOP_VISIT_DETAIL_COLUMNS}
            )
        quality_records.append(
            {
                "record_number": candidate["_source_record_number"],
                "record_status": record_status,
                "quality_issues": "; ".join(issues + pending_reasons),
                "care_site_unit": candidate["_care_site_unit"],
            }
        )

    return (
        pd.DataFrame(load_ready, columns=OMOP_VISIT_DETAIL_COLUMNS),
        pd.DataFrame(pending, columns=OMOP_VISIT_DETAIL_COLUMNS),
        pd.DataFrame(quality_records, columns=QUALITY_RECORD_COLUMNS),
    )

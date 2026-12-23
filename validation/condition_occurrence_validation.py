"""Validation gate for CONDITION_OCCURRENCE candidates. Column contract plus per-record decisions.

The validator never assigns a concept and never repairs a value. It enforces what the installed
table and the approval dossier require:

* the 16-column installed contract (measured 2026-12-22, CDM v5.3 shape, not v5.4);
* the five NOT NULL columns of the installed table - without an approved type concept a row can
  never reach ``load_ready``, because ``condition_type_concept_id`` may only come from the gate
  (CD-D9) and this validator never fills it with a default;
* ``condition_concept_id`` = 0 always keeps a pending-review state (CD-D5), never a silent load;
* the parent visit reference stays pending while the VISIT batch path has not produced the parent
  (CD-D8) - the installed table has zero foreign keys, so this is loader-enforced only;
* a duplicate ``condition_occurrence_id`` is a conflict (CD-D10), never an update;
* ``condition_status_concept_id`` must stay NULL until CD-D7 is signed.
"""

from dataclasses import dataclass
from typing import Any

import pandas as pd

from shared.condition_deduplication import (
    DEDUP_REASON_CONFLICTING,
    DEDUP_REASON_GRANDFATHERED,
    DEDUP_REASON_SUPERSEDED,
    DEDUP_STATE_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SUPERSEDED,
)
from shared.condition_occurrence_mapping import (
    CONCEPT_STATE_TITLE_GATE_HELD,
    NO_MATCHING_CONCEPT_ID,
    TITLE_GATE_PENDING_REASON,
    ApprovedConditionConcepts,
)
from transform.condition_occurrence_transform import (
    OMOP_CONDITION_OCCURRENCE_COLUMNS,
    RECORD_STATE_ELIGIBLE,
    RECORD_STATE_EXCLUDED,
    RECORD_STATE_PENDING_APPROVAL,
    RECORD_STATE_PENDING_REVIEW,
    RECORD_STATE_REJECTED,
    START_STATES_WITH_DATE,
    CATALOG_DATE_STATES_IMPLAUSIBLE,
    PERSON_STATE_IN_TARGET,
    VISIT_STATE_IN_TARGET,
)


CONDITION_TARGET_NOT_NULL_COLUMNS = (
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_start_date",
    "condition_type_concept_id",
)

STATE_LOAD_READY = "load_ready"
STATE_PENDING_APPROVAL = "pending_approval_gate"
STATE_PENDING_REVIEW = "pending_review"
STATE_EXCLUDED = "excluded"
STATE_REJECTED = "rejected"

CONDITION_QUALITY_COLUMNS = OMOP_CONDITION_OCCURRENCE_COLUMNS + (
    "_record_state",
    "_concept_state",
    "_code_state",
    "_start_state",
    "_dq_reason",
)


@dataclass(frozen=True)
class ConditionValidationOutcome:
    load_ready: pd.DataFrame
    pending: pd.DataFrame
    excluded: pd.DataFrame
    rejected: pd.DataFrame

    def summary(self) -> dict[str, Any]:
        reasons: dict[str, int] = {}
        for frame in (self.pending, self.excluded, self.rejected):
            for reason in frame.get("_dq_reason", pd.Series(dtype=object)):
                key = str(reason)
                reasons[key] = reasons.get(key, 0) + 1
        return {
            "total_candidates": len(self.load_ready) + len(self.pending) + len(self.excluded) + len(self.rejected),
            "load_ready": len(self.load_ready),
            "pending": len(self.pending),
            "excluded": len(self.excluded),
            "rejected": len(self.rejected),
            "dq_reason_counts": dict(sorted(reasons.items())),
            "concepts_written": int(
                self.load_ready["condition_concept_id"].notna().sum()
            ) if len(self.load_ready) else 0,
            "auto_selection_performed": False,
        }


def validate_condition_columns(candidates: pd.DataFrame) -> list[str]:
    return [column for column in OMOP_CONDITION_OCCURRENCE_COLUMNS if column not in candidates.columns]


def _is_missing(value: Any) -> bool:
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return value is None


def _verify_standard_concept(concept_id: int, concept_lookup: Any) -> str | None:
    if concept_lookup is None:
        return "concept_lookup_unavailable"
    concept = concept_lookup.lookup_by_id(concept_id)
    if concept is None:
        return "concept_missing_from_vocabulary"
    if concept.domain_id != "Condition":
        return "concept_outside_condition_domain"
    if concept.invalid_reason is not None:
        return "concept_invalid"
    if concept.standard_concept != "S":
        return "concept_not_standard"
    return None


def validate_condition_candidates(
    candidates: pd.DataFrame,
    *,
    approved_concepts: ApprovedConditionConcepts | None = None,
    concept_lookup: Any | None = None,
) -> ConditionValidationOutcome:
    """Split candidates into load-ready, pending, excluded and rejected - never rewriting values."""
    missing = validate_condition_columns(candidates)
    if missing:
        raise ValueError("CONDITION candidates are missing contract columns: " + ", ".join(missing))
    buckets: dict[str, list[dict[str, Any]]] = {
        STATE_LOAD_READY: [],
        STATE_PENDING_APPROVAL: [],
        STATE_PENDING_REVIEW: [],
        STATE_EXCLUDED: [],
        STATE_REJECTED: [],
    }
    seen_ids: set[int] = set()
    for row in candidates.to_dict("records"):
        record = dict(row)
        reason = _dq_reason(row, approved_concepts=approved_concepts, concept_lookup=concept_lookup)
        state, reason = _route(row, reason, seen_ids)
        if state == STATE_LOAD_READY and reason is None:
            seen_ids.add(int(row["condition_occurrence_id"]))
        record["_dq_reason"] = reason or ""
        buckets[state].append(record)
    frames = {
        state: pd.DataFrame(rows, columns=list(CONDITION_QUALITY_COLUMNS))
        if rows
        else pd.DataFrame(columns=list(CONDITION_QUALITY_COLUMNS))
        for state, rows in buckets.items()
    }
    parts = [frames[STATE_PENDING_APPROVAL], frames[STATE_PENDING_REVIEW]]
    parts = [part for part in parts if len(part)]
    pending = (
        pd.concat(parts).reset_index(drop=True)
        if parts
        else pd.DataFrame(columns=list(CONDITION_QUALITY_COLUMNS))
    )
    return ConditionValidationOutcome(
        load_ready=frames[STATE_LOAD_READY],
        pending=pending,
        excluded=frames[STATE_EXCLUDED],
        rejected=frames[STATE_REJECTED],
    )


def _route(
    row: dict[str, Any],
    reason: tuple[str, str] | None,
    seen_ids: set[int],
) -> tuple[str, str | None]:
    """Return (bucket, reason). Pending never degrades into load-ready, rejected never back."""
    record_state = str(row.get("_record_state"))
    if record_state == RECORD_STATE_REJECTED:
        return STATE_REJECTED, (reason[1] if reason else "structural_reject")
    if record_state == RECORD_STATE_EXCLUDED:
        return STATE_EXCLUDED, (reason[1] if reason else "excluded_by_rule")
    if reason is not None and reason[0] == STATE_PENDING_APPROVAL:
        return STATE_PENDING_APPROVAL, reason[1]
    if reason is not None:
        bucket = reason[0]
        if bucket == STATE_REJECTED and row["condition_occurrence_id"] in seen_ids:
            return STATE_REJECTED, "duplicate_condition_occurrence_id_cd_d10"
        return {
            STATE_PENDING_REVIEW: STATE_PENDING_REVIEW,
            STATE_EXCLUDED: STATE_EXCLUDED,
            STATE_REJECTED: STATE_REJECTED,
        }[bucket], reason[1]
    identifier = row["condition_occurrence_id"]
    if identifier is not None and int(identifier) in seen_ids:
        return STATE_REJECTED, "duplicate_condition_occurrence_id_cd_d10"
    return STATE_LOAD_READY, None


def _dq_reason(
    row: dict[str, Any],
    *,
    approved_concepts: ApprovedConditionConcepts | None,
    concept_lookup: Any | None,
) -> tuple[str, str] | None:
    """The first gate that stops this record, or None when everything checks out."""
    if bool(row.get("_id_conflict")):
        return STATE_REJECTED, "duplicate_condition_occurrence_id_cd_d10"
    dedup_state = row.get("_dedup_state")
    if dedup_state is not None and not _is_missing(dedup_state):
        if str(dedup_state) == DEDUP_STATE_CONFLICTING:
            return STATE_PENDING_REVIEW, DEDUP_REASON_CONFLICTING
        if str(dedup_state) == DEDUP_STATE_GRANDFATHERED:
            return STATE_EXCLUDED, DEDUP_REASON_GRANDFATHERED
        if str(dedup_state) == DEDUP_STATE_SUPERSEDED:
            return STATE_EXCLUDED, DEDUP_REASON_SUPERSEDED
    if approved_concepts is None or str(row.get("_record_state")) == RECORD_STATE_PENDING_APPROVAL:
        return STATE_PENDING_APPROVAL, "approval_gate_closed_no_concept_may_be_written"
    if row["condition_occurrence_id"] is None or _is_missing(row["condition_occurrence_id"]):
        return STATE_REJECTED, "missing_condition_occurrence_id"
    if row["person_id"] is None or _is_missing(row["person_id"]):
        return STATE_PENDING_REVIEW, "person_identifier_unresolved"
    if str(row.get("_person_state")) != PERSON_STATE_IN_TARGET:
        return STATE_PENDING_REVIEW, "person_missing_in_target"
    if row["condition_start_date"] is None or _is_missing(row["condition_start_date"]):
        state = str(row.get("_start_state"))
        return STATE_EXCLUDED, f"condition_start_date_not_loadable({state})_cd_d3"
    if str(row.get("_catalog_date_state")) in CATALOG_DATE_STATES_IMPLAUSIBLE:
        return STATE_PENDING_REVIEW, "diagnosed_date_outside_catalog_horizon_plausibility_guard"
    concept = row["condition_concept_id"]
    if concept is None or _is_missing(concept):
        if str(row.get("_concept_state")) == "excluded_by_cd_d4_not_loaded":
            return STATE_EXCLUDED, "excluded_cd_d4_no_valid_condition_concept"
        return STATE_REJECTED, "concept_column_empty_in_open_gate"
    concept = int(concept)
    if concept == NO_MATCHING_CONCEPT_ID:
        if str(row.get("_concept_state")) == CONCEPT_STATE_TITLE_GATE_HELD:
            return STATE_PENDING_REVIEW, TITLE_GATE_PENDING_REASON
        return STATE_PENDING_REVIEW, "no_matching_concept_pending_review_cd_d5"
    issue = _verify_standard_concept(concept, concept_lookup)
    if issue is not None:
        return STATE_PENDING_REVIEW, f"condition_concept_not_verifiable({issue})"
    type_concept = row["condition_type_concept_id"]
    if (
        type_concept is None
        or _is_missing(type_concept)
        or int(type_concept) != approved_concepts.condition_type_concept_id
    ):
        return STATE_REJECTED, "type_concept_not_the_approved_decision_cd_d9"
    if not _is_missing(row["condition_status_concept_id"]):
        return STATE_REJECTED, "status_concept_must_stay_null_cd_d7"
    if str(row.get("_visit_state")) != VISIT_STATE_IN_TARGET:
        return STATE_PENDING_REVIEW, "parent_visit_absent_cd_d8"
    return None

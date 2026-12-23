"""CD-D13 deduplication of CONDITION_OCCURRENCE candidates (signed 2026-12-23, dossier §24).

Egor Porotikov confirmed strategy B by name on 2026-12-23: exactly one OMOP row per
``falldiagnosenid`` diagnosis row, selected only by documentation stage. This module is the single
production home of that rule; ``transform/condition_occurrence_transform.py`` stays dedup-free and
still emits one candidate per classification - the production semantics are changed ONLY by this
explicit, registry-signed pass running after the transform.

The block in ``mappings/condition_occurrence_mapping.json`` is the gate: without it, or while it is
``pending``, this pass is inert and every row keeps the one-row-per-classification behaviour.
An approved block must carry the signed reviewer identity and the exact priority chain of §24.2;
anything else refuses to load. Selection picks a documentation stage inside one diagnosis group -
it never selects a concept against another concept, and a conflicting group is never auto-resolved.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

CD_D13_RULE_ID = "CD-D13"
CD_D13_POLICY = "one_omop_row_per_diagnosis_row"
CD_D13_DOSSIS = ("docs/condition_concept_approval_record.md",)

SIGNED_SELECTION_PRIORITY = (
    "active_only_cd_d1",
    "diagartid_5_discharge_diagnosis",
    "diagartid_4_department_discharge_diagnosis",
    "diagartid_2_admission_diagnosis",
    "other_diagartid_lowest",
    "latest_determined_at",
    "smallest_falldiagartid",
)

DIAGARTID_PRIORITY = {5: 0, 4: 1, 2: 2}
OTHER_DIAGARTID_PRIORITY = 3

DEDUP_STATE_SELECTED = "selected_cd_d13"
DEDUP_STATE_SUPERSEDED = "superseded_by_group_selection_cd_d13"
DEDUP_STATE_GRANDFATHERED = "grandfathered_group_already_loaded_cd_d13"
DEDUP_STATE_CONFLICTING = "conflicting_group_no_selection_cd_d13"

DEDUP_REASON_SUPERSEDED = "superseded_by_cd_d13_group_selection"
DEDUP_REASON_GRANDFATHERED = "grandfathered_group_already_loaded_cd_d13"
DEDUP_REASON_CONFLICTING = "dedup_conflicting_group_no_selection_cd_d13"

DEDUP_COLUMNS = (
    "_diagnosis_key",
    "_diagnosis_kind_id",
    "_determined_at",
    "_row_state",
    "condition_occurrence_id",
    "condition_concept_id",
    "_diagnosis_code",
    "_catalog_version_id",
)

_ROW_STATE_ACTIVE = "active"


class DeduplicationConfigError(ValueError):
    """The registry deduplication block claims a state the engine must never execute."""


@dataclass(frozen=True)
class DeduplicationDecision:
    enabled: bool
    policy: str
    approval_status: str
    approved_by: str | None = None
    approved_at: str | None = None
    selection_priority: tuple[str, ...] = SIGNED_SELECTION_PRIORITY
    dossier_reference: str = ""


def _iso_date_or_none(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    date.fromisoformat(text)
    return text


def deduplication_decision(config: Mapping[str, Any]) -> DeduplicationDecision | None:
    """Validate the registry ``deduplication`` block; absent means the rule is inert.

    An approved block is executable only with the signed reviewer identity, the mandatory
    grandfathering, the pending_review conflict action and the exact §24.2 priority chain - a
    drifted chain or a missing signer refuses the whole configuration at load time.
    """
    block = config.get("deduplication")
    if block is None:
        return None
    if not isinstance(block, Mapping):
        raise DeduplicationConfigError("deduplication block must be an object")
    if str(block.get("rule")) != CD_D13_RULE_ID:
        raise DeduplicationConfigError("deduplication.rule must be CD-D13")
    if str(block.get("policy")) != CD_D13_POLICY:
        raise DeduplicationConfigError(
            f"deduplication.policy must be '{CD_D13_POLICY}' - no other strategy is decided"
        )
    status = str(block.get("approval_status"))
    if status not in ("pending", "approved"):
        raise DeduplicationConfigError("deduplication.approval_status must be pending or approved")
    chain = tuple(block.get("selection_priority") or ())
    if status == "approved":
        if not str(block.get("approved_by") or "").strip():
            raise DeduplicationConfigError(
                "deduplication approved requires the named reviewer identity approved_by"
            )
        approved_at = _iso_date_or_none(block.get("approved_at"))
        if approved_at is None:
            raise DeduplicationConfigError("deduplication approved requires an ISO approved_at")
        if str(block.get("grandfathering")) != "mandatory":
            raise DeduplicationConfigError(
                "deduplication approved requires grandfathering = mandatory (dossier §24.2)"
            )
        if str(block.get("conflicting_group_action")) != "pending_review":
            raise DeduplicationConfigError(
                "deduplication approved requires conflicting_group_action = pending_review"
            )
        if chain != SIGNED_SELECTION_PRIORITY:
            raise DeduplicationConfigError(
                "deduplication approved requires exactly the §24.2 selection_priority chain"
            )
        return DeduplicationDecision(
            enabled=True,
            policy=CD_D13_POLICY,
            approval_status=status,
            approved_by=str(block.get("approved_by")).strip(),
            approved_at=approved_at,
            selection_priority=chain,
            dossier_reference=str(block.get("dossier_reference") or ""),
        )
    if chain and chain != SIGNED_SELECTION_PRIORITY:
        raise DeduplicationConfigError(
            "pending deduplication must not carry a selection_priority that differs from §24.2"
        )
    return DeduplicationDecision(
        enabled=False,
        policy=CD_D13_POLICY,
        approval_status=status,
        selection_priority=chain or SIGNED_SELECTION_PRIORITY,
        dossier_reference=str(block.get("dossier_reference") or ""),
    )


def _sort_rank(row: Mapping[str, Any]) -> tuple:
    kind = row.get("_diagnosis_kind_id")
    try:
        priority = DIAGARTID_PRIORITY.get(int(kind), OTHER_DIAGARTID_PRIORITY)
    except (TypeError, ValueError):
        priority = OTHER_DIAGARTID_PRIORITY
    moment = row.get("_determined_at")
    has_date = moment is not None and not (isinstance(moment, float) and pd.isna(moment))
    if has_date and not isinstance(moment, date):
        has_date = False
    latest = -moment.toordinal() if has_date else 0
    return (priority, (not has_date), latest, int(row["condition_occurrence_id"]))


def apply_cd_d13_selection(
    candidates: pd.DataFrame,
    *,
    decision: DeduplicationDecision | None,
    already_loaded_keys: Iterable[int] = (),
) -> pd.DataFrame:
    """Tag one resolved candidate frame per CD-D13; returns a copy, never mutates the input.

    Without an enabled decision every row is returned untouched (production semantics stay
    one row per classification). Loaded ids grandfather their whole diagnosis group: no row of
    that group may ever be inserted again and the loaded row itself is never modified.
    """
    frame = candidates.copy()
    if "_dedup_state" not in frame.columns:
        frame["_dedup_state"] = None
    if decision is None or not decision.enabled or frame.empty:
        return frame
    missing = [column for column in DEDUP_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError("CD-D13 needs frame columns: " + ", ".join(missing))

    loaded = {int(value) for value in already_loaded_keys}
    rows = frame.to_dict("records")
    group_members: dict[Any, list[dict]] = {}
    groups: dict[Any, list[dict]] = {}
    for row in rows:
        identifier = row.get("condition_occurrence_id")
        if identifier is None or (isinstance(identifier, float) and pd.isna(identifier)):
            continue
        group_members.setdefault(row.get("_diagnosis_key"), []).append(row)
        if str(row.get("_row_state")) != _ROW_STATE_ACTIVE:
            continue
        groups.setdefault(row.get("_diagnosis_key"), []).append(row)

    decisions: dict[int, str] = {}
    for diagnosis_key, group in groups.items():
        members = group_members.get(diagnosis_key, group)
        if any(
            int(member["condition_occurrence_id"]) in loaded for member in members
        ):
            # Grandfathering sees every row of the group - a loaded classification blocks the
            # group even when a later source change cancelled or added rows around it.
            for row in group:
                decisions[int(row["condition_occurrence_id"])] = DEDUP_STATE_GRANDFATHERED
            continue
        codes = {str(row.get("_diagnosis_code")) for row in group}
        versions = {
            "null" if (row.get("_catalog_version_id") is None
                       or (isinstance(row.get("_catalog_version_id"), float)
                           and pd.isna(row.get("_catalog_version_id"))))
            else str(row.get("_catalog_version_id"))
            for row in group
        }
        concepts = {
            int(row["condition_concept_id"])
            for row in group
            if row.get("condition_concept_id") is not None
            and not (isinstance(row.get("condition_concept_id"), float)
                     and pd.isna(row.get("condition_concept_id")))
        }
        if len(codes) > 1 or len(versions) > 1 or len(concepts) > 1:
            for row in group:
                decisions[int(row["condition_occurrence_id"])] = DEDUP_STATE_CONFLICTING
            continue
        ordered = sorted(group, key=_sort_rank)
        winner = int(ordered[0]["condition_occurrence_id"])
        for row in group:
            identifier = int(row["condition_occurrence_id"])
            decisions[identifier] = (
                DEDUP_STATE_SELECTED if identifier == winner else DEDUP_STATE_SUPERSEDED
            )

    if not decisions:
        return frame
    ids = frame["condition_occurrence_id"]
    valid = ids.notna() & ids.ne(0)
    mapped = [
        decisions.get(int(identifier)) if ok else None
        for identifier, ok in zip(ids, valid)
    ]
    frame["_dedup_state"] = [
        current if current is not None else new
        for current, new in zip(frame["_dedup_state"], mapped)
    ]
    return frame

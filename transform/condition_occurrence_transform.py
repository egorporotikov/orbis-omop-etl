"""Candidate transformation for the (analysis-only so far) CONDITION_OCCURRENCE pipeline.

Every rule applied here is one of the twelve proposals CD-D1 ... CD-D12 of
``docs/condition_concept_approval_record.md`` section 8, and each is only effective in the shape the
proposal describes:

* CD-D1 keeps cancelled classifications (``stornoartid`` set) in the frame and marks them excluded;
* CD-D2 never ranks ``hauptneben`` - multiple-H cases are annotated, not reduced;
* CD-D3 derives ``condition_start_date`` from ``feststdatum`` with plausibility bounds and the
  completed-case ``[aufndat, entldat]`` window; open cases get the lower bound only; a failed date
  yields NULL plus a pending-review flag, never a bent date;
* CD-D6 resolution stays on the installed ``ICD10GM`` vocabulary via the adapter and an identical
  code string never proves historical version compatibility;
* CD-D6 Stage A title gate (dossier section 10.1, confirmed 2026-12-22): for a confirmed
  historical catalog version a concept is applied only when the code's catalog title is unchanged
  against the reference catalog (43); title-changed, removed or unmeasured pairs are held at
  concept 0 with pending_review - the gate binds whenever ``rules`` carry bound versions and
  fails closed on an unknown pair;
* CD-D9 the type concept comes only from the approval gate - with ``rules=None`` no concept id is
  written anywhere in the candidate frame.

The installed target column ``condition_start_date`` is NOT NULL (dossier section 12.4), so a
NULL-date candidate is never load-eligible even though the transformer keeps it visible.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from shared.condition_occurrence_mapping import (
    CONCEPT_STATE_APPLIED,
    CONCEPT_STATE_GATE_CLOSED,
    CONCEPT_STATE_TITLE_GATE_HELD,
    DAGGER_ACTIVATION_ENABLED,
    NO_MATCHING_CONCEPT_ID,
    TITLE_GATE_MODE,
    TITLE_STATE_UNKNOWN,
    TITLE_STATE_UNCHANGED,
    ApprovedConditionConcepts,
    ConditionCodeResolver,
    active_historical_pair_confirmations,
)
from shared.person_identifier import normalize_person_integer


# Measured 2026-12-22 against the installed dev_omop.condition_occurrence (16 columns). The
# installed shape follows CDM v5.3, not v5.4: it has no stop_code, no verified_status and no
# verify_source, but carries condition_status_source_value, and every id column is INTEGER, not
# BIGINT. The contract mirrors the installed shape (same discipline as CARE_SITE); a v5.4-only
# column may never be added by this pipeline.
OMOP_CONDITION_OCCURRENCE_COLUMNS = (
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_start_date",
    "condition_start_datetime",
    "condition_end_date",
    "condition_end_datetime",
    "condition_type_concept_id",
    "condition_status_concept_id",
    "stop_reason",
    "provider_id",
    "visit_occurrence_id",
    "visit_detail_id",
    "condition_source_value",
    "condition_source_concept_id",
    "condition_status_source_value",
)

CONDITION_METADATA_COLUMNS = (
    "_row_state",
    "_record_state",
    "_concept_state",
    "_code_state",
    "_compatibility_state",
    "_title_gate_state",
    "_start_state",
    "_catalog_date_state",
    "_main_state",
    "_person_state",
    "_visit_state",
    "_id_conflict",
    "_dagger_stripped",
    "_diagnosis_code",
    "_catalog_version_id",
    "_diagnosis_key",
    "_diagnosis_kind_id",
    "_determined_at",
)

PLAUSIBLE_MIN_DATE = date(1900, 1, 1)

ROW_STATE_ACTIVE = "active"
ROW_STATE_CANCELLED = "cancelled_cd_d1_excluded"
ROW_STATE_LINK_MISSING = "diagnosis_link_missing"
ROW_STATE_ID_INVALID = "identifier_invalid_cd_d10"

RECORD_STATE_REJECTED = "rejected"
RECORD_STATE_EXCLUDED = "excluded"
RECORD_STATE_PENDING_REVIEW = "pending_review"
RECORD_STATE_PENDING_APPROVAL = "pending_approval_gate"
RECORD_STATE_ELIGIBLE = "load_eligible_candidate"

START_STATE_OK_WINDOW = "ok_inside_case_window"
START_STATE_OK_OPEN = "ok_open_case_lower_bound"
START_STATE_REJECTED_WINDOW = "outside_case_window_date_dropped"
START_STATE_REJECTED_IMPLAUSIBLE = "implausible_date_dropped"
START_STATE_REJECTED_FUTURE = "future_date_dropped"
START_STATE_MISSING = "feststdatum_missing"
START_STATE_UNPARSEABLE = "feststdatum_unparseable"
START_STATES_WITH_DATE = (START_STATE_OK_WINDOW, START_STATE_OK_OPEN)

CATALOG_DATE_STATE_OK = "ok_within_catalog_horizon"
CATALOG_DATE_STATE_PRECATALOG = "date_before_catalog_introduction"
CATALOG_DATE_STATE_BEYOND = "date_more_than_three_years_after_catalog_year"
CATALOG_DATE_STATE_UNKNOWN = "catalog_year_unknown"
CATALOG_DATE_STATE_NO_DATE = "no_determined_date"
CATALOG_DATE_STATES_IMPLAUSIBLE = (CATALOG_DATE_STATE_PRECATALOG, CATALOG_DATE_STATE_BEYOND)
CATALOG_DATE_HORIZON_YEARS = 3

MAIN_STATE_SINGLE = "single_main"
MAIN_STATE_MULTIPLE = "multiple_main_cd_d2_annotated"
MAIN_STATE_NONE = "no_main_marked"
MAIN_STATE_NOT_APPLICABLE = "not_applicable"

PERSON_STATE_IN_TARGET = "person_in_target"
PERSON_STATE_ABSENT = "person_missing_in_target"
PERSON_STATE_UNRESOLVED = "person_identifier_unresolved"

VISIT_STATE_IN_TARGET = "parent_visit_in_target"
VISIT_STATE_ABSENT = "parent_visit_absent_cd_d8"
VISIT_STATE_UNKNOWN = "parent_visit_state_unknown"


@dataclass(frozen=True)
class ApprovedConditionRules:
    """The only source of concept ids for a CONDITION candidate row."""

    concepts: ApprovedConditionConcepts
    source_value_format: str
    dagger_rule_approved: bool = False
    title_gate_reference_id: int | None = None
    title_gate_bound_versions: frozenset[int] = frozenset()
    pair_confirmed_pairs: frozenset[tuple[str, int]] = frozenset()

    @property
    def title_gate_enabled(self) -> bool:
        return bool(self.title_gate_bound_versions)

    def title_gate_binds(self, catalog_version_id: int | None) -> bool:
        """True when this row's confirmed historical version requires the title gate (§10.1)."""
        if catalog_version_id is None or not self.title_gate_bound_versions:
            return False
        return int(catalog_version_id) in self.title_gate_bound_versions

    def pair_confirmed(self, diagnosis_code: str, catalog_version_id: int | None) -> bool:
        """True for a section 17.5 code-pair confirmation: the title gate binds this pair too."""
        if catalog_version_id is None or not self.pair_confirmed_pairs:
            return False
        return (str(diagnosis_code), int(catalog_version_id)) in self.pair_confirmed_pairs

    def source_value(self, diagnosis_code: str, catalog_version_id: int | None) -> str:
        return self.source_value_format.format(
            diagnosis_code=str(diagnosis_code),
            catalog_version_id="" if catalog_version_id is None else int(catalog_version_id),
        )

    @classmethod
    def from_config(cls, config: Any, concepts: ApprovedConditionConcepts) -> "ApprovedConditionRules":
        activation = config.get("dagger_strip_activation") or {}
        dagger = (
            config["approval"].get("status") == "approved"
            and str(config["proposed_rule_by_cd"]["CD-D12"].get("approval_status")) == "approved"
            and str(activation.get("status")) == DAGGER_ACTIVATION_ENABLED
        )
        version_block = config["version_compatibility"]
        gate = version_block.get("title_gate")
        gate_view = gate if isinstance(gate, dict) else {}
        raw_reference = gate_view.get("reference_catalog_version_id")
        reference_id = (
            raw_reference if isinstance(raw_reference, int) and not isinstance(raw_reference, bool) else None
        )
        confirmed = {
            int(value) for value in (version_block.get("confirmed_catalog_version_ids") or [])
        }
        bound = frozenset(value for value in confirmed if value != reference_id)
        if bound and str(gate_view.get("mode")) != TITLE_GATE_MODE:
            raise ValueError(
                "confirmed historical catalog versions require the mandatory title gate "
                "(dossier section 10.1); the gate is never switchable off"
            )
        pair_confirmations = active_historical_pair_confirmations(config)
        crossed = sorted(
            version
            for _, version in pair_confirmations
            if version in confirmed
        )
        if crossed:
            raise ValueError(
                "historical_code_confirmations must not cover a globally confirmed catalog "
                "version: " + ", ".join(str(v) for v in crossed)
            )
        return cls(
            concepts=concepts,
            source_value_format=str(config["condition_source_value_format"]),
            dagger_rule_approved=dagger,
            title_gate_reference_id=reference_id,
            title_gate_bound_versions=bound,
            pair_confirmed_pairs=frozenset(pair_confirmations),
        )


def _is_missing(value: Any) -> bool:
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return value is None


def _to_date(value: Any) -> date | None:
    if _is_missing(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, date) and not isinstance(value, str):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return pd.Timestamp(text).date()
    except (ValueError, TypeError):
        return None


def _index_frame(frame: pd.DataFrame, key: str) -> dict[Any, pd.Series]:
    if frame is None or frame.empty or key not in frame.columns:
        return {}
    return {row[key]: row for row in frame.to_dict("records")}


def _main_state_per_case(classifications: pd.DataFrame, diagnoses_by_key: dict) -> dict[Any, str]:
    mains: dict[Any, int] = {}
    seen: set[Any] = set()
    for row in classifications.to_dict("records"):
        if not _is_missing(row.get("cancellation_type_id")):
            continue
        diagnosis = diagnoses_by_key.get(row.get("diagnosis_key"))
        if diagnosis is None:
            continue
        case_id = diagnosis.get("case_id")
        if case_id is None or case_id in seen:
            continue
        seen.add(case_id)
        marks = [
            other
            for other in classifications.to_dict("records")
            if _is_missing(other.get("cancellation_type_id"))
            and diagnoses_by_key.get(other.get("diagnosis_key")) is not None
            and diagnoses_by_key[other["diagnosis_key"]].get("case_id") == case_id
        ]
        mains[case_id] = sum(
            1
            for mark in marks
            if str(mark.get("main_or_secondary") or "").strip().upper() == "H"
        )
    return {
        case_id: (
            MAIN_STATE_SINGLE
            if count == 1
            else MAIN_STATE_MULTIPLE if count > 1 else MAIN_STATE_NONE
        )
        for case_id, count in mains.items()
    }


def _resolve_start_state(
    determined: date | None,
    case: Any,
    window: Any,
    as_of: date,
) -> tuple[date | None, str]:
    if determined is None:
        return None, START_STATE_MISSING
    if determined < PLAUSIBLE_MIN_DATE:
        return None, START_STATE_REJECTED_IMPLAUSIBLE
    if determined > as_of:
        return None, START_STATE_REJECTED_FUTURE
    case_start = _to_date(window.get("case_start_at")) if window else None
    case_end = _to_date(window.get("case_end_at")) if window else None
    if case_start is not None and case_end is not None:
        if case_start <= determined <= case_end:
            return determined, START_STATE_OK_WINDOW
        return None, START_STATE_REJECTED_WINDOW
    return determined, START_STATE_OK_OPEN


def transform_condition_occurrence(
    classifications: pd.DataFrame,
    diagnoses: pd.DataFrame,
    cases: pd.DataFrame,
    case_windows: pd.DataFrame,
    resolver: ConditionCodeResolver | None,
    *,
    rules: ApprovedConditionRules | None = None,
    title_states: Mapping[tuple[str, int], str] | None = None,
    catalog_years: Mapping[int, int] | None = None,
    as_of: date | None = None,
) -> pd.DataFrame:
    """Build one candidate row per classification row; concepts only when the gate approved.

    ``rules=None`` (the shipped state) applies **no** concept id at all - every candidate keeps a
    null concept column and the ``approval_gate_closed`` state. A resolver is optional so the
    structural pass can run over 100 persons without per-code vocabulary reads; without a resolver
    the code state stays ``not_resolved`` and no concept is applied either.
    """
    as_of = as_of or date.today()
    if classifications is None:
        raise ValueError("classifications frame is required")
    diagnoses_by_key = _index_frame(diagnoses, "diagnosis_key")
    cases_by_id = _index_frame(cases, "case_id")
    windows_by_case = _index_frame(case_windows, "case_id")
    main_states = _main_state_per_case(classifications, diagnoses_by_key) if not classifications.empty else {}

    identifier_counts: dict[int, int] = {}
    for row in classifications.to_dict("records"):
        try:
            identifier = normalize_person_integer(row.get("classification_key"), "condition_occurrence_id")
        except ValueError:
            continue
        if identifier is not None:
            identifier_counts[identifier] = identifier_counts.get(identifier, 0) + 1

    rows: list[dict[str, Any]] = []
    for position, row in enumerate(classifications.to_dict("records")):
        candidate: dict[str, Any] = {column: None for column in OMOP_CONDITION_OCCURRENCE_COLUMNS}
        for column in CONDITION_METADATA_COLUMNS:
            candidate[column] = None
        candidate["_source_record_number"] = position

        cancelled = not _is_missing(row.get("cancellation_type_id"))
        candidate["_row_state"] = ROW_STATE_CANCELLED if cancelled else ROW_STATE_ACTIVE
        candidate["_record_state"] = RECORD_STATE_PENDING_APPROVAL
        candidate["_concept_state"] = CONCEPT_STATE_GATE_CLOSED
        candidate["_compatibility_state"] = None
        candidate["_title_gate_state"] = None
        candidate["_dagger_stripped"] = False

        try:
            candidate["condition_occurrence_id"] = normalize_person_integer(
                row.get("classification_key"), "condition_occurrence_id"
            )
        except ValueError:
            candidate["_row_state"] = ROW_STATE_ID_INVALID
            candidate["_record_state"] = RECORD_STATE_REJECTED
        identifier = candidate["condition_occurrence_id"]
        candidate["_id_conflict"] = bool(identifier is not None and identifier_counts.get(identifier, 0) > 1)

        diagnosis = diagnoses_by_key.get(row.get("diagnosis_key"))
        if diagnosis is None:
            candidate["_row_state"] = ROW_STATE_LINK_MISSING
            candidate["_record_state"] = RECORD_STATE_REJECTED
            rows.append(candidate)
            continue
        code = str(diagnosis.get("diagnosis_code"))
        version = diagnosis.get("catalog_version_id")
        version = None if _is_missing(version) else int(version)
        candidate["_diagnosis_code"] = code
        candidate["_catalog_version_id"] = version
        candidate["_diagnosis_key"] = row.get("diagnosis_key")
        kind = row.get("diagnosis_kind_id")
        candidate["_diagnosis_kind_id"] = None if _is_missing(kind) else int(kind)

        case = cases_by_id.get(diagnosis.get("case_id"))
        window = windows_by_case.get(diagnosis.get("case_id"))
        candidate["_start_state"] = START_STATE_UNPARSEABLE
        determined = _to_date(row.get("determined_at"))
        candidate["_determined_at"] = determined
        if determined is None and not _is_missing(row.get("determined_at")):
            candidate["_start_state"] = START_STATE_UNPARSEABLE
        start_date, start_state = _resolve_start_state(determined, case, window, as_of)
        candidate["condition_start_date"] = start_date
        candidate["_start_state"] = start_state

        candidate["_catalog_date_state"] = CATALOG_DATE_STATE_NO_DATE
        if determined is not None:
            catalog_year = (
                catalog_years.get(version) if catalog_years and version is not None else None
            )
            if catalog_year is None:
                candidate["_catalog_date_state"] = CATALOG_DATE_STATE_UNKNOWN
            elif determined.year < catalog_year:
                candidate["_catalog_date_state"] = CATALOG_DATE_STATE_PRECATALOG
            elif determined.year > catalog_year + CATALOG_DATE_HORIZON_YEARS:
                candidate["_catalog_date_state"] = CATALOG_DATE_STATE_BEYOND
            else:
                candidate["_catalog_date_state"] = CATALOG_DATE_STATE_OK

        if case is None:
            candidate["_person_state"] = PERSON_STATE_UNRESOLVED
            candidate["_visit_state"] = VISIT_STATE_UNKNOWN
            candidate["_main_state"] = MAIN_STATE_NOT_APPLICABLE
        else:
            try:
                candidate["person_id"] = normalize_person_integer(
                    case.get("person_source_id"), "person_id"
                )
            except ValueError:
                candidate["person_id"] = None
            if candidate["person_id"] is None:
                candidate["_person_state"] = PERSON_STATE_UNRESOLVED
            elif bool(case.get("person_in_target")):
                candidate["_person_state"] = PERSON_STATE_IN_TARGET
            else:
                candidate["_person_state"] = PERSON_STATE_ABSENT
            if bool(case.get("visit_in_target")):
                candidate["_visit_state"] = VISIT_STATE_IN_TARGET
                try:
                    candidate["visit_occurrence_id"] = normalize_person_integer(
                        diagnosis.get("case_id"), "visit_occurrence_id"
                    )
                except ValueError:
                    candidate["visit_occurrence_id"] = None
            else:
                candidate["_visit_state"] = VISIT_STATE_ABSENT
            candidate["_main_state"] = main_states.get(diagnosis.get("case_id"), MAIN_STATE_NOT_APPLICABLE)

        if resolver is None:
            candidate["_code_state"] = "not_resolved_structural_pass"
        else:
            resolution = resolver.resolve_with_dagger_strip(
                code,
                version,
                enabled=bool(rules is not None and rules.dagger_rule_approved),
            )
            candidate["_code_state"] = resolution.classification.state
            candidate["_compatibility_state"] = resolution.compatibility
            candidate["_dagger_stripped"] = resolution.dagger_stripped
            if rules is not None:
                candidate["condition_concept_id"] = resolution.target_concept_id
                candidate["_concept_state"] = resolution.concept_state
                if (
                    candidate["_concept_state"] == CONCEPT_STATE_APPLIED
                    and (
                        rules.title_gate_binds(version)
                        or rules.pair_confirmed(code, version)
                    )
                ):
                    gate_state = TITLE_STATE_UNKNOWN
                    if title_states:
                        gate_state = title_states.get((code, int(version)), TITLE_STATE_UNKNOWN)
                    candidate["_title_gate_state"] = gate_state
                    if gate_state != TITLE_STATE_UNCHANGED:
                        candidate["condition_concept_id"] = NO_MATCHING_CONCEPT_ID
                        candidate["_concept_state"] = CONCEPT_STATE_TITLE_GATE_HELD
            if resolution.concept_state == "excluded_by_cd_d4_not_loaded":
                candidate["_record_state"] = RECORD_STATE_EXCLUDED

        if rules is not None:
            candidate["condition_source_value"] = rules.source_value(code, version)
            candidate["condition_type_concept_id"] = rules.concepts.condition_type_concept_id

        if cancelled:
            candidate["_record_state"] = RECORD_STATE_EXCLUDED
        elif candidate["_record_state"] not in (RECORD_STATE_REJECTED, RECORD_STATE_EXCLUDED):
            if rules is None or resolver is None:
                candidate["_record_state"] = RECORD_STATE_PENDING_APPROVAL
            else:
                candidate["_record_state"] = RECORD_STATE_PENDING_REVIEW

        rows.append(candidate)

    columns = OMOP_CONDITION_OCCURRENCE_COLUMNS + CONDITION_METADATA_COLUMNS + ("_source_record_number",)
    frame = pd.DataFrame(rows, columns=list(columns))
    return frame


def condition_candidate_state_counts(candidates: pd.DataFrame) -> dict[str, int]:
    counts: dict[str, int] = {}
    for state in candidates.get("_record_state", pd.Series(dtype=object)):
        counts[str(state)] = counts.get(str(state), 0) + 1
    return dict(sorted(counts.items()))

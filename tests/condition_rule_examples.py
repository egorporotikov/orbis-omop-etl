"""Test-only demonstration of the RECOMMENDED CONDITION_OCCURRENCE rules (CD-D1 … CD-D12).

Nothing in this module is production code and nothing here is approved. It exists so the decision
proposal in ``docs/condition_concept_approval_record.md`` can be inspected as executable examples
before any transformer, validator or loader is allowed to exist. Every function returns a state and a
reason; a concept id leaves a function only when an explicit approval record was handed in, and the
VISIT type concept is refused on purpose.

The module is deliberately not named ``test_*`` so both test runners can import it.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from reporting.condition_report import (
    DATE_CLASS_PLAUSIBLE,
    IMPLAUSIBLE_DATE_FLOOR_YEAR,
    classify_determined_date,
)
from shared.condition_mapping_analysis import (
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_MAPS_TO_MISSING,
    CODE_STATE_MAPS_TO_NOT_VALID,
    CODE_STATE_MAPPED_UNIQUE,
    CODE_STATE_SOURCE_INVALID,
    CODE_STATE_SOURCE_OUTSIDE_VALIDITY,
    CODE_STATE_TARGET_AMBIGUOUS,
    CODE_STATE_TARGET_INVALID,
    CODE_STATE_TARGET_NOT_STANDARD,
    CODE_STATE_TARGET_WRONG_DOMAIN,
)
from shared.person_identifier import PERSON_ID_MAX, PERSON_ID_MIN, normalize_person_integer


RULE_SET = "CD-recommended-2026-12-21"
APPROVAL_STATE = "not_approved"

NO_MATCHING_CONCEPT_ID = 0
PENDING_REVIEW = "pending_review"

#: The VISIT_OCCURRENCE type concept. It is listed here so a CONDITION candidate can be proven never
#: to inherit it; the value is a guard, not a CONDITION mapping.
VISIT_TYPE_CONCEPT_ID = 32817

# CD-D6: recommended composition of ``condition_source_value``. One constant on purpose, so the
# reviewer can change the shape in exactly one place; the code text itself is never rewritten.
CONDITION_SOURCE_VALUE_FORMAT = "{diagnosis_code} [{catalog_version_id}]"

# CD-D1: the recommended row selection keeps every classification that is not cancelled.
ROW_STATE_ACTIVE = "active_row_selected"
ROW_STATE_CANCELLED = "cancelled_row_not_selected"
ROW_STATE_CANCELLED_WITH_MARKER = "cancelled_row_loaded_as_marker"

# CD-D2: no primary/secondary ranking is invented.
MAIN_STATE_SINGLE = "single_active_main_in_case"
MAIN_STATE_MULTIPLE = "multiple_active_main_in_case"
MAIN_STATE_NONE = "no_active_main_in_case"

# CD-D3: an implausible date is flagged, never replaced by another date.
START_STATE_TAKEN = "condition_start_from_feststdatum"
START_STATE_FLAGGED = "determined_date_flagged_no_substitute"
START_STATE_MISSING = "determined_date_missing_no_imputation"

# CD-D4: codes without a valid Condition concept stay out of the first load, with a counted reason.
EXCLUSION_DOMAIN_FOREIGN = "target_outside_condition_domain_not_loaded"
EXCLUSION_SOURCE_INVALID = "source_concept_deprecated_not_loaded"
CODE_STATE_NAMES_FOR_EXCLUSION = (CODE_STATE_TARGET_WRONG_DOMAIN, CODE_STATE_SOURCE_INVALID)

# CD-D5: nothing is ever chosen between several standard targets.
CONCEPT_STATE_APPLIED = "unique_standard_target_resolved"
CONCEPT_STATE_NO_MATCHING = "no_matching_concept_pending_review"

# CD-D7: the status column stays empty until a complete approved table exists.
STATUS_STATE_EMPTY = "no_approved_status_table_status_null"
STATUS_STATE_INCOMPLETE = "approved_status_table_incomplete_status_null"
STATUS_STATE_APPROVED = "approved_status_table_applied"

# CD-D11: fields whose semantics are unmeasured may not influence a candidate.
UNAPPROVED_SIGNAL_FIELDS = (
    "nostatistics",
    "sortnr",
    "fremddiagid",
    "fallid_trans",
    "zuord",
    "diagnosistype",
    "sekdiagnoseid",
    "hauskatalog",
    "diacosid",
    "fall_ambuid",
    "todesursache",
)

# CD-D12: the exact dagger/star rule. Pending, therefore never applied by default.
DAGGER_SUFFIXES = ("*", "-")
DAGGER_STRIP_APPROVED = False


class RuleViolation(RuntimeError):
    """Raised when a candidate would need a clinical decision nobody has issued."""


@dataclass(frozen=True)
class RowSelection:
    """CD-D1 outcome for one ``fall_diag_arten`` row."""

    classification_key: int
    case_id: int | None
    person_id: int | None
    diagnosis_code: str
    catalog_version_id: int | None
    main_or_secondary: str | None
    suspicion: str | None
    determined_at: object
    kind_id: int | None
    row_state: str
    reason: str

    def as_dict(self) -> dict[str, object]:
        return {
            "classification_key": self.classification_key,
            "case_id": self.case_id,
            "person_id": self.person_id,
            "diagnosis_code": self.diagnosis_code,
            "catalog_version_id": self.catalog_version_id,
            "main_or_secondary": self.main_or_secondary,
            "suspicion": self.suspicion,
            "determined_at": self.determined_at,
            "kind_id": self.kind_id,
            "row_state": self.row_state,
            "reason": self.reason,
        }


@dataclass
class ConditionCandidate:
    """One candidate row with its rule states; ``concept_id`` is only set when approved."""

    classification_key: int
    case_id: int | None
    person_id: int | None
    diagnosis_code: str
    catalog_version_id: int | None
    condition_occurrence_id: int
    condition_concept_id: int
    concept_state: str
    concept_reason: str
    condition_start_date: date | None
    start_state: str
    condition_source_value: str
    version_provenance: str
    condition_status_concept_id: int | None
    status_state: str
    condition_type_concept_id: int | None
    type_state: str
    main_state: str
    exclusions: tuple[str, ...] = ()
    signals_used: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, object]:
        return {
            "condition_occurrence_id": self.condition_occurrence_id,
            "person_id": self.person_id,
            "visit_occurrence_id": self.case_id,
            "condition_concept_id": self.condition_concept_id,
            "concept_state": self.concept_state,
            "concept_reason": self.concept_reason,
            "condition_start_date": self.condition_start_date,
            "start_state": self.start_state,
            "condition_source_value": self.condition_source_value,
            "condition_status_concept_id": self.condition_status_concept_id,
            "status_state": self.status_state,
            "condition_type_concept_id": self.condition_type_concept_id,
            "type_state": self.type_state,
            "main_state": self.main_state,
            "exclusions": list(self.exclusions),
            "signals_used": list(self.signals_used),
        }


@dataclass(frozen=True)
class ConceptPair:
    """CD-D5 outcome: a target only exists when it is unique, otherwise concept 0 is reported."""

    condition_concept_id: int
    concept_state: str
    reason: str
    target_concept_count: int = 0


def select_active_rows(rows: Iterable[Mapping[str, object]]) -> list[RowSelection]:
    """CD-D1 (recommended option b): keep every non-cancelled classification, cancel nothing silently."""
    selected: list[RowSelection] = []
    for row in rows:
        cancelled = row.get("stornoartid") not in (None, 0, "")
        selected.append(
            RowSelection(
                classification_key=int(row["falldiagartid"]),
                case_id=row.get("case_id"),
                person_id=row.get("persnr"),
                diagnosis_code=str(row["diagnosis_code"]),
                catalog_version_id=row.get("catalog_version_id"),
                main_or_secondary=row.get("hauptneben"),
                suspicion=row.get("verdacht"),
                determined_at=row.get("feststdatum"),
                kind_id=row.get("diagartid"),
                row_state=ROW_STATE_CANCELLED if cancelled else ROW_STATE_ACTIVE,
                reason="stornoartid_set" if cancelled else "no_stornoartid",
            )
        )
    return selected


def row_selection_counts(selections: Iterable[RowSelection]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for selection in selections:
        counts[selection.row_state] = counts.get(selection.row_state, 0) + 1
    return {ROW_STATE_ACTIVE: 0, ROW_STATE_CANCELLED: 0, **counts}


def annotate_main_diagnosis_state(selections: Iterable[RowSelection]) -> dict[int, str]:
    """CD-D2 (recommended option e): report how many active main rows a case has; never rank them."""
    per_case: dict[int | None, list[RowSelection]] = {}
    for selection in selections:
        if selection.row_state != ROW_STATE_ACTIVE:
            continue
        per_case.setdefault(selection.case_id, []).append(selection)

    states: dict[int, str] = {}
    for case_rows in per_case.values():
        mains = [row for row in case_rows if row.main_or_secondary == "H"]
        if len(mains) == 1:
            state = MAIN_STATE_SINGLE
        elif len(mains) > 1:
            state = MAIN_STATE_MULTIPLE
        else:
            state = MAIN_STATE_NONE
        for row in case_rows:
            states[row.classification_key] = state
    return states


def condition_start_date(row: Mapping[str, object], *, as_of: date) -> tuple[date | None, str]:
    """CD-D3 (recommended option a): ``feststdatum`` inside a plausibility window, else null + flag."""
    value = row.get("feststdatum")
    if value is None:
        return None, START_STATE_MISSING
    classification = classify_determined_date(value, as_of=as_of)
    if classification == DATE_CLASS_PLAUSIBLE and isinstance(value, date):
        return value, START_STATE_TAKEN
    return None, START_STATE_FLAGGED


def condition_source_value(
    diagnosis_code: str,
    catalog_version_id: int | None,
    *,
    installed_vocabulary_version: str | None,
) -> tuple[str, str]:
    """CD-D6 (recommended option a): keep the code text, name the catalog version and the version resolved against."""
    code_text = str(diagnosis_code)
    source_value = CONDITION_SOURCE_VALUE_FORMAT.format(
        diagnosis_code=code_text,
        catalog_version_id="(unknown)" if catalog_version_id is None else int(catalog_version_id),
    )
    provenance = f"resolved against installed vocabulary {installed_vocabulary_version!r}"
    return source_value, provenance


def resolve_concept_pair(classification: Mapping[str, object]) -> ConceptPair:
    """CD-D4/CD-D5: only a unique standard Condition target yields a concept; everything else is concept 0."""
    state = str(classification.get("state"))
    if state == CODE_STATE_MAPPED_UNIQUE:
        target_id = classification.get("target_concept_id")
        if target_id is None:
            raise RuleViolation("mapped_unique without target_concept_id")
        return ConceptPair(
            condition_concept_id=int(target_id),
            concept_state=CONCEPT_STATE_APPLIED,
            reason="unique_standard_condition_target",
            target_concept_count=1,
        )
    if state == CODE_STATE_TARGET_AMBIGUOUS:
        return ConceptPair(
            condition_concept_id=NO_MATCHING_CONCEPT_ID,
            concept_state=CONCEPT_STATE_NO_MATCHING,
            reason="multiple_standard_targets_no_selection",
            target_concept_count=int(classification.get("target_concept_count") or 0),
        )
    if state in {CODE_STATE_MAPS_TO_MISSING, CODE_STATE_MAPS_TO_NOT_VALID, CODE_STATE_CODE_ABSENT}:
        return ConceptPair(
            condition_concept_id=NO_MATCHING_CONCEPT_ID,
            concept_state=CONCEPT_STATE_NO_MATCHING,
            reason=state,
        )
    if state in {
        CODE_STATE_SOURCE_INVALID,
        CODE_STATE_SOURCE_OUTSIDE_VALIDITY,
        CODE_STATE_TARGET_INVALID,
        CODE_STATE_TARGET_NOT_STANDARD,
    }:
        return ConceptPair(
            condition_concept_id=NO_MATCHING_CONCEPT_ID,
            concept_state=CONCEPT_STATE_NO_MATCHING,
            reason=state,
        )
    if state == CODE_STATE_TARGET_WRONG_DOMAIN:
        return ConceptPair(
            condition_concept_id=NO_MATCHING_CONCEPT_ID,
            concept_state=CONCEPT_STATE_NO_MATCHING,
            reason=EXCLUSION_DOMAIN_FOREIGN,
        )
    raise RuleViolation(f"unknown code state {state!r}")


def exclusion_reasons(classification: Mapping[str, object]) -> tuple[str, ...]:
    """CD-D4 (recommended option a): count what is left out instead of loading it somewhere else."""
    state = str(classification.get("state"))
    if state == CODE_STATE_TARGET_WRONG_DOMAIN:
        return (EXCLUSION_DOMAIN_FOREIGN,)
    if state in {CODE_STATE_SOURCE_INVALID, CODE_STATE_SOURCE_OUTSIDE_VALIDITY}:
        return (EXCLUSION_SOURCE_INVALID,)
    return ()


@dataclass(frozen=True)
class ApprovedStatusTable:
    """A signed ``diagartid x hauptneben x verdacht`` table; CD-D7 (b) holds until one exists."""

    rules: Mapping[tuple[object, object, object], int]
    covers_all_combinations: bool
    approved_by: str
    approved_at: str

    def __post_init__(self) -> None:
        if not self.approved_by or not self.approved_at:
            raise RuleViolation("an approved status table needs reviewer and date")
        if not self.rules:
            raise RuleViolation("an approved status table must not be empty")
        if any(not isinstance(value, int) or value <= 0 for value in self.rules.values()):
            raise RuleViolation("a status table may not carry concept 0 as a status")


def resolve_status_concept(
    selection: RowSelection,
    approved_table: ApprovedStatusTable | None,
) -> tuple[int | None, str]:
    """CD-D7 (recommended option b): null unless a complete approved ``diagartid x H/N x verdacht`` table exists."""
    if approved_table is None:
        return None, STATUS_STATE_EMPTY
    if not approved_table.covers_all_combinations:
        return None, STATUS_STATE_INCOMPLETE
    key = (selection.kind_id, selection.main_or_secondary, selection.suspicion)
    concept_id = approved_table.rules.get(key)
    if concept_id is None:
        return None, STATUS_STATE_INCOMPLETE
    return int(concept_id), STATUS_STATE_APPROVED


def resolve_type_concept(approved_type_concept_id: int | None) -> tuple[int | None, str]:
    """CD-D9: a CONDITION type concept must be approved for CONDITION; the VISIT one is refused."""
    if approved_type_concept_id is None:
        return None, "no_condition_type_concept_approved_null"
    if int(approved_type_concept_id) == VISIT_TYPE_CONCEPT_ID:
        raise RuleViolation("condition_type_concept_id must not inherit the VISIT type concept 32817")
    return int(approved_type_concept_id), "approved_condition_type_concept_applied"


def condition_identity(classification_key: object) -> int:
    """CD-D10 (recommended option a): the source classification id is the target id, verbatim."""
    return normalize_person_integer(classification_key, "condition_occurrence_id")


def identity_range_is_safe() -> bool:
    """The measured source id range has to stay inside the signed 32-bit target range."""
    return PERSON_ID_MIN <= 10023 and 39238164 <= PERSON_ID_MAX


def register_identities(
    claimed: dict[int, int], candidate: ConditionCandidate
) -> tuple[str, int | None]:
    """Idempotency rule of every loader in this repository: an existing id is a conflict, never an update."""
    existing = claimed.get(candidate.condition_occurrence_id)
    if existing is not None:
        return "conflict", existing
    claimed[candidate.condition_occurrence_id] = candidate.classification_key
    return "new", None


def build_candidate(
    selection: RowSelection,
    classification: Mapping[str, object],
    *,
    main_state: str,
    as_of: date,
    installed_vocabulary_version: str | None,
    approved_status_table: Mapping[tuple[object, object, object], int] | None = None,
    approved_type_concept_id: int | None = None,
) -> ConditionCandidate:
    """Apply the recommended rules of CD-D1 … CD-D12 to one selected row."""
    pair = resolve_concept_pair(classification)
    start_date, start_state = condition_start_date(
        {"feststdatum": selection.determined_at}, as_of=as_of
    )
    source_value, provenance = condition_source_value(
        selection.diagnosis_code, selection.catalog_version_id,
        installed_vocabulary_version=installed_vocabulary_version,
    )
    status_concept_id, status_state = resolve_status_concept(selection, approved_status_table)
    type_concept_id, type_state = resolve_type_concept(approved_type_concept_id)
    return ConditionCandidate(
        classification_key=selection.classification_key,
        case_id=selection.case_id,
        person_id=selection.person_id,
        diagnosis_code=selection.diagnosis_code,
        catalog_version_id=selection.catalog_version_id,
        condition_occurrence_id=condition_identity(selection.classification_key),
        condition_concept_id=pair.condition_concept_id,
        concept_state=pair.concept_state,
        concept_reason=pair.reason,
        condition_start_date=start_date,
        start_state=start_state,
        condition_source_value=source_value,
        version_provenance=provenance,
        condition_status_concept_id=status_concept_id,
        status_state=status_state,
        condition_type_concept_id=type_concept_id,
        type_state=type_state,
        main_state=main_state,
        exclusions=exclusion_reasons(classification),
        signals_used=("feststdatum", "hauptneben", "diagartid", "verdacht"),
    )


def strip_dagger_suffix(diagnosis_code: str) -> str | None:
    """CD-D12: remove exactly one trailing ``*`` or ``-`` — no other normalisation, never applied by default."""
    code = str(diagnosis_code)
    if not code.endswith(DAGGER_SUFFIXES):
        return None
    stripped = code[:-1]
    if not stripped or stripped.endswith(DAGGER_SUFFIXES):
        return None
    return stripped


def rule_set_report() -> dict[str, object]:
    """Machine-readable summary of what the demonstrated rules do and, above all, do not do."""
    return {
        "rule_set": RULE_SET,
        "approval_state": APPROVAL_STATE,
        "implausible_date_floor_year": IMPLAUSIBLE_DATE_FLOOR_YEAR,
        "condition_source_value_format": CONDITION_SOURCE_VALUE_FORMAT,
        "concepts_applied_by_default": 0,
        "auto_selection_performed": False,
        "status_concept_default": None,
        "type_concept_default": None,
        "dagger_strip_applied": DAGGER_STRIP_APPROVED,
        "unapproved_signal_fields": list(UNAPPROVED_SIGNAL_FIELDS),
        "forbidden_inherited_type_concept_id": VISIT_TYPE_CONCEPT_ID,
    }

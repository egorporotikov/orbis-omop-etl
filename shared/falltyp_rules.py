"""Configurable ORBIS falltyp decisions, separate from ETL validation."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pandas as pd
import yaml


DEFAULT_FALLTYP_RULES_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "falltyp_rules.yaml"
)
FALLTYP_ACTIONS = (
    "INCLUDE",
    "EXCLUDE",
    "DEFER",
    "PENDING_REVIEW",
    "OUT_OF_SCOPE",
)
_REQUIRED_FALLTYP_CODES = {0, 1, 2, 3, 5, 7}
_APPROVAL_STATUSES = {"PENDING_REVIEW", "APPROVED", "REJECTED"}


@dataclass(frozen=True)
class FalltypRule:
    action: str
    reason: str


@dataclass(frozen=True)
class FalltypRuleSet:
    source_system: str
    source_reference: str
    rule_version: str
    decision_status: str
    approval_status: str
    reviewer: str | None
    reviewed_at: str | None
    rules: Mapping[int, FalltypRule]
    unknown_rule: FalltypRule
    missing_rule: FalltypRule
    proposed_future_actions: Mapping[int, str]


@dataclass(frozen=True)
class FalltypDecision:
    source_system: str
    source_reference: str
    rule_version: str
    falltyp: int | None
    falltyp_label: str
    action: str
    decision_status: str
    reason: str
    reviewer: str | None
    approval_status: str
    reviewed_at: str | None
    proposed_future_action: str | None


def _require_mapping(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be a YAML mapping")
    return value


def _require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _parse_rule(value: Any, field: str) -> FalltypRule:
    mapping = _require_mapping(value, field)
    action = _require_text(mapping.get("action"), f"{field}.action")
    if action not in FALLTYP_ACTIONS:
        raise ValueError(f"{field}.action must be one of {', '.join(FALLTYP_ACTIONS)}")
    reason = _require_text(mapping.get("reason"), f"{field}.reason")
    return FalltypRule(action=action, reason=reason)


def load_falltyp_rules(
    config_path: str | Path = DEFAULT_FALLTYP_RULES_PATH,
) -> FalltypRuleSet:
    """Load and validate the rules and separate governance metadata from YAML."""
    with Path(config_path).open(encoding="utf-8") as file:
        try:
            config = yaml.safe_load(file)
        except yaml.YAMLError as exc:
            raise ValueError("falltyp rule configuration is invalid YAML") from exc

    root = _require_mapping(config, "configuration")
    source = _require_mapping(root.get("source_metadata"), "source_metadata")
    governance = _require_mapping(
        root.get("decision_metadata"),
        "decision_metadata",
    )
    raw_rules = _require_mapping(root.get("rules"), "rules")
    approval_status = _require_text(
        governance.get("approval_status"),
        "decision_metadata.approval_status",
    )
    if approval_status not in _APPROVAL_STATUSES:
        raise ValueError(
            "decision_metadata.approval_status must be "
            + ", ".join(sorted(_APPROVAL_STATUSES))
        )

    reviewer_value = governance.get("reviewer")
    reviewer = None if reviewer_value is None else _require_text(
        reviewer_value,
        "decision_metadata.reviewer",
    )
    reviewed_at_value = governance.get("reviewed_at")
    reviewed_at = None if reviewed_at_value is None else _require_text(
        reviewed_at_value,
        "decision_metadata.reviewed_at",
    )
    if approval_status == "APPROVED" and (reviewer is None or reviewed_at is None):
        raise ValueError("approved rules require reviewer and reviewed_at metadata")
    if reviewed_at is not None:
        try:
            date.fromisoformat(reviewed_at)
        except ValueError as exc:
            raise ValueError(
                "decision_metadata.reviewed_at must be an ISO-format date"
            ) from exc

    rules: dict[int, FalltypRule] = {}
    for raw_code, raw_rule in raw_rules.items():
        if isinstance(raw_code, bool):
            raise ValueError(f"rules contains invalid falltyp key: {raw_code}")
        try:
            code = int(raw_code)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"rules contains invalid falltyp key: {raw_code}") from exc
        if code in rules:
            raise ValueError(f"rules contains duplicate falltyp code: {code}")
        rules[code] = _parse_rule(raw_rule, f"rules.{code}")
    missing_codes = sorted(_REQUIRED_FALLTYP_CODES - set(rules))
    if missing_codes:
        raise ValueError(
            "rules is missing falltyp codes: "
            + ", ".join(str(code) for code in missing_codes)
        )
    if any(rules[code].action == "INCLUDE" for code in (0, 1, 5)):
        raise ValueError("falltyp 0, 1, and 5 cannot be configured as INCLUDE in ETL v1")
    unknown_rule = _parse_rule(root.get("unknown_rule"), "unknown_rule")
    missing_rule = _parse_rule(root.get("missing_rule"), "missing_rule")
    if unknown_rule.action != "PENDING_REVIEW":
        raise ValueError("unknown falltyp values must remain PENDING_REVIEW")
    if missing_rule.action != "PENDING_REVIEW":
        raise ValueError("missing falltyp values must remain PENDING_REVIEW")

    raw_proposals = _require_mapping(
        root.get("proposed_future_actions", {}),
        "proposed_future_actions",
    )
    proposals: dict[int, str] = {}
    for raw_code, proposal in raw_proposals.items():
        if isinstance(raw_code, bool):
            raise ValueError(
                f"proposed_future_actions contains invalid falltyp key: {raw_code}"
            )
        try:
            code = int(raw_code)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"proposed_future_actions contains invalid falltyp key: {raw_code}"
            ) from exc
        if code in proposals:
            raise ValueError(
                f"proposed_future_actions contains duplicate falltyp code: {code}"
            )
        proposals[code] = _require_text(
            proposal,
            f"proposed_future_actions.{code}",
        )

    return FalltypRuleSet(
        source_system=_require_text(
            source.get("source_system"),
            "source_metadata.source_system",
        ),
        source_reference=_require_text(
            source.get("source_reference"),
            "source_metadata.source_reference",
        ),
        rule_version=_require_text(
            source.get("rule_version"),
            "source_metadata.rule_version",
        ),
        decision_status=_require_text(
            governance.get("decision_status"),
            "decision_metadata.decision_status",
        ),
        approval_status=approval_status,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
        rules=rules,
        unknown_rule=unknown_rule,
        missing_rule=missing_rule,
        proposed_future_actions=proposals,
    )


def _is_missing(value: Any) -> bool:
    if value is None or (isinstance(value, str) and not value.strip()):
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _parse_falltyp(value: Any) -> int | None:
    if _is_missing(value) or isinstance(value, bool):
        return None
    try:
        numeric_value = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not numeric_value.is_finite() or numeric_value != numeric_value.to_integral_value():
        return None
    return int(numeric_value)


class FalltypRuleEvaluator:
    """Evaluate only falltyp policy; it does not perform visit validation."""

    def __init__(self, rules: FalltypRuleSet) -> None:
        self.rules = rules

    def evaluate(self, value: Any) -> FalltypDecision:
        if _is_missing(value):
            falltyp = None
            label = "MISSING"
            rule = self.rules.missing_rule
        else:
            falltyp = _parse_falltyp(value)
            if falltyp is None:
                label = "UNKNOWN"
                rule = self.rules.unknown_rule
            else:
                label = str(falltyp)
                rule = self.rules.rules.get(falltyp, self.rules.unknown_rule)

        return FalltypDecision(
            source_system=self.rules.source_system,
            source_reference=self.rules.source_reference,
            rule_version=self.rules.rule_version,
            falltyp=falltyp,
            falltyp_label=label,
            action=rule.action,
            decision_status=self.rules.decision_status,
            reason=rule.reason,
            reviewer=self.rules.reviewer,
            approval_status=self.rules.approval_status,
            reviewed_at=self.rules.reviewed_at,
            proposed_future_action=self.rules.proposed_future_actions.get(falltyp),
        )

    def evaluate_many(self, values: Iterable[Any]) -> tuple[FalltypDecision, ...]:
        return tuple(self.evaluate(value) for value in values)


def create_falltyp_rule_evaluator(
    config_path: str | Path = DEFAULT_FALLTYP_RULES_PATH,
) -> FalltypRuleEvaluator:
    """Load the project rule configuration and return its evaluator."""
    return FalltypRuleEvaluator(load_falltyp_rules(config_path))

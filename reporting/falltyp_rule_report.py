"""Aggregate reporting for the separate falltyp policy decision layer."""

import logging
from collections.abc import Iterable

import pandas as pd

from shared.falltyp_rules import FALLTYP_ACTIONS, FalltypDecision


def summarize_falltyp_decisions(
    decisions: Iterable[FalltypDecision],
) -> tuple[dict[str, int], pd.DataFrame]:
    """Count policy decisions by action and falltyp without row-level data."""
    decisions = tuple(decisions)
    metrics = {
        "total_decisions": len(decisions),
        **{
            action: sum(decision.action == action for decision in decisions)
            for action in FALLTYP_ACTIONS
        },
    }
    if not decisions:
        return metrics, pd.DataFrame(
            columns=("falltyp", *FALLTYP_ACTIONS, "total")
        )

    detail = pd.DataFrame(
        [
            {"falltyp": decision.falltyp_label, "action": decision.action}
            for decision in decisions
        ]
    )
    counts = (
        detail.groupby(["falltyp", "action"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=FALLTYP_ACTIONS, fill_value=0)
    )
    labels = sorted(
        counts.index,
        key=lambda label: (
            0 if label.isdigit() else 1,
            int(label) if label.isdigit() else (0 if label == "UNKNOWN" else 1),
        ),
    )
    counts = counts.reindex(labels)
    counts["total"] = counts.sum(axis=1)
    return metrics, counts.rename_axis("falltyp").reset_index()


def log_falltyp_decision_summary(
    decisions: Iterable[FalltypDecision],
    logger: logging.Logger,
) -> tuple[dict[str, int], pd.DataFrame]:
    """Log aggregate decision counts only."""
    metrics, grouped_counts = summarize_falltyp_decisions(decisions)
    for action in FALLTYP_ACTIONS:
        logger.info("FALLTYP decision metric %s=%d", action, metrics[action])
    for row in grouped_counts.to_dict(orient="records"):
        logger.info(
            "FALLTYP decision group falltyp=%s INCLUDE=%d EXCLUDE=%d DEFER=%d "
            "PENDING_REVIEW=%d OUT_OF_SCOPE=%d total=%d",
            row["falltyp"],
            row["INCLUDE"],
            row["EXCLUDE"],
            row["DEFER"],
            row["PENDING_REVIEW"],
            row["OUT_OF_SCOPE"],
            row["total"],
        )
    return metrics, grouped_counts

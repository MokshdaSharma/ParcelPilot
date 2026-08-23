"""Conflict detector — identifies when historical resolutions contradict current rules.

Works alongside the precedence engine to provide transparency about
known-incorrect past guidance without using it as a rule source.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from src.reliability.precedence import ResolvedRule


@dataclass
class ConflictReport:
    """Report of conflicts between resolved rules and historical context."""
    topic: str
    account_id: str
    resolved_source: str
    conflicts_found: bool
    details: List[Dict[str, Any]]
    recommendation: str


def detect_conflicts(
    resolved: ResolvedRule,
    account_id: str,
) -> ConflictReport:
    """Analyze a resolved rule for conflicts with historical resolutions.

    The precedence engine already attaches historical conflicts to the
    resolved rule. This function formats them into a structured report
    suitable for the agent to explain to the user.
    """
    has_conflicts = len(resolved.conflicts) > 0

    if has_conflicts:
        recommendation = (
            "Historical ticket resolutions exist that differ from current policy. "
            "The current answer is based on the authoritative source "
            f"({resolved.source_document}). Historical resolutions are shown "
            "for context only and should not be followed."
        )
    else:
        recommendation = "No conflicts found with historical records."

    return ConflictReport(
        topic=resolved.topic,
        account_id=account_id,
        resolved_source=resolved.source_document,
        conflicts_found=has_conflicts,
        details=resolved.conflicts,
        recommendation=recommendation,
    )

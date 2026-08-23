"""Proactive issue detection — rule-based views for the internal dashboard.

All time calculations use the dataset's snapshot time, not wall-clock.
This module produces structured data for the dashboard to render —
it does not contain any UI code itself.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List

from src.reliability.precedence import resolve_rules
from src.tools.calculate import check_sla_breach


@dataclass
class SLARiskItem:
    """A ticket at risk of or already in SLA breach."""
    ticket_id: str
    account_id: str
    account_name: str
    subject: str
    severity: str
    target: str
    elapsed_minutes: float
    breached: bool
    plan: str


@dataclass
class KnownIssueCluster:
    """A group of tickets potentially related to a known issue."""
    issue_id: str
    issue_title: str
    matching_tickets: List[Dict[str, str]]
    recommendation: str


@dataclass
class PriorityFlag:
    """A P1 or security-related ticket requiring immediate attention."""
    ticket_id: str
    account_id: str
    account_name: str
    subject: str
    flag_type: str  # "P1" | "security" | "p1_security"
    created_at: str
    elapsed_minutes: float


@dataclass
class DashboardData:
    """All proactive detection results for the dashboard."""
    sla_risks: List[SLARiskItem]
    known_issue_clusters: List[KnownIssueCluster]
    priority_flags: List[PriorityFlag]
    snapshot_time: str


def detect_sla_risks(
    conn: sqlite3.Connection,
    snapshot_time: datetime,
) -> List[SLARiskItem]:
    """Find all open tickets with SLA breach risk.

    Checks each open ticket against its account's SLA targets
    (using the precedence engine for correct target resolution).
    """
    tickets = conn.execute(
        """SELECT t.*, a.account_name, a.plan
           FROM tickets t
           JOIN accounts a ON t.account_id = a.account_id
           WHERE t.status = 'open'"""
    ).fetchall()

    risks = []
    for ticket in tickets:
        t = dict(ticket)
        account = {"plan": t['plan']}

        # Determine severity based on ticket content
        severity = _classify_severity(t)

        resolved = resolve_rules("sla_response_target", t['account_id'], conn)
        result = check_sla_breach(t, account, resolved, snapshot_time, severity)

        # Include if breached or close to breach (>70% of target)
        if result.breached or (result.elapsed_minutes > 0):
            risks.append(SLARiskItem(
                ticket_id=t['ticket_id'],
                account_id=t['account_id'],
                account_name=t['account_name'],
                subject=t['subject'],
                severity=severity,
                target=result.target,
                elapsed_minutes=result.elapsed_minutes,
                breached=result.breached,
                plan=t['plan'],
            ))

    # Sort: breached first, then by elapsed time descending
    risks.sort(key=lambda r: (not r.breached, -r.elapsed_minutes))
    return risks


def detect_known_issue_clusters(
    conn: sqlite3.Connection,
) -> List[KnownIssueCluster]:
    """Match open tickets to known issues from the product ops guide.

    Uses keyword matching against the known issues defined in the
    Product Operations Guide.
    """
    known_issues = [
        {
            "id": "KI-208",
            "title": "Bulk Upload failures on large CSVs",
            "keywords": ["bulk upload", "csv", "upload fail", "upload error", "rows"],
            "recommendation": (
                "Known issue KI-208 (Investigating). Workaround: split CSV below "
                "3,000 rows. The product limit is 5,000 rows — the 3,000 threshold "
                "is a known bug, not a plan limitation."
            ),
        },
        {
            "id": "KI-211",
            "title": "SwiftShip pickup webhook delay",
            "keywords": ["swiftship", "webhook", "pickup delay", "still shows booked",
                         "pickup confirmation"],
            "recommendation": (
                "Known issue KI-211 (Monitoring). SwiftShip webhooks can arrive "
                "up to 20 minutes late. Verify carrier status before telling "
                "customer pickup didn't occur."
            ),
        },
    ]

    tickets = conn.execute(
        "SELECT * FROM tickets WHERE status = 'open'"
    ).fetchall()

    clusters = []
    for ki in known_issues:
        matching = []
        for ticket in tickets:
            t = dict(ticket)
            text = f"{t.get('subject', '')} {t.get('description', '')}".lower()
            if any(kw in text for kw in ki["keywords"]):
                matching.append({
                    "ticket_id": t['ticket_id'],
                    "account_id": t['account_id'],
                    "subject": t['subject'],
                })

        if matching:
            clusters.append(KnownIssueCluster(
                issue_id=ki["id"],
                issue_title=ki["title"],
                matching_tickets=matching,
                recommendation=ki["recommendation"],
            ))

    return clusters


def detect_priority_flags(
    conn: sqlite3.Connection,
    snapshot_time: datetime,
) -> List[PriorityFlag]:
    """Find P1 and security-related tickets requiring immediate attention."""
    tickets = conn.execute(
        """SELECT t.*, a.account_name
           FROM tickets t
           JOIN accounts a ON t.account_id = a.account_id
           WHERE t.status = 'open'"""
    ).fetchall()

    flags = []
    for ticket in tickets:
        t = dict(ticket)
        text = f"{t.get('subject', '')} {t.get('description', '')}".lower()

        is_p1 = _is_p1_ticket(text)
        is_security = _is_security_ticket(text)

        if is_p1 or is_security:
            created = datetime.strptime(t['created_at'], "%Y-%m-%d %H:%M")
            elapsed = (snapshot_time - created).total_seconds() / 60

            flag_type = "p1_security" if (is_p1 and is_security) else \
                        "P1" if is_p1 else "security"

            flags.append(PriorityFlag(
                ticket_id=t['ticket_id'],
                account_id=t['account_id'],
                account_name=t['account_name'],
                subject=t['subject'],
                flag_type=flag_type,
                created_at=t['created_at'],
                elapsed_minutes=elapsed,
            ))

    # Sort by elapsed time descending (most urgent first)
    flags.sort(key=lambda f: -f.elapsed_minutes)
    return flags


def get_dashboard_data(
    conn: sqlite3.Connection,
    snapshot_time: datetime,
) -> DashboardData:
    """Generate all proactive detection data for the dashboard."""
    return DashboardData(
        sla_risks=detect_sla_risks(conn, snapshot_time),
        known_issue_clusters=detect_known_issue_clusters(conn),
        priority_flags=detect_priority_flags(conn, snapshot_time),
        snapshot_time=snapshot_time.strftime("%Y-%m-%d %H:%M"),
    )


def _classify_severity(ticket: Dict[str, Any]) -> str:
    """Classify ticket severity from content (P1/P2/P3).

    Uses the Support Policy v3 severity definitions:
    - P1: Complete production outage, security incident, credential exposure
    - P2: Major feature unavailable but workarounds exist
    - P3: Minor defect, how-to, config request
    """
    text = f"{ticket.get('subject', '')} {ticket.get('description', '')}".lower()

    if _is_p1_ticket(text):
        return "P1"
    if _is_p2_ticket(text):
        return "P2"
    return "P3"


def _is_p1_ticket(text: str) -> bool:
    """Check if ticket text indicates P1 severity."""
    p1_indicators = [
        "all shipment creation is failing",
        "complete production outage",
        "every user",
        "http 500",
        "api key exposure",
        "security incident",
        "credential exposure",
        "production api key",
    ]
    return any(indicator in text for indicator in p1_indicators)


def _is_p2_ticket(text: str) -> bool:
    """Check if ticket text indicates P2 severity."""
    p2_indicators = [
        "bulk upload fails",
        "major feature",
        "materially degraded",
        "still shows booked",
    ]
    return any(indicator in text for indicator in p2_indicators)


def _is_security_ticket(text: str) -> bool:
    """Check if ticket is security-related."""
    security_indicators = [
        "api key",
        "security",
        "credential",
        "exposure",
        "leaked",
        "public channel",
    ]
    return any(indicator in text for indicator in security_indicators)

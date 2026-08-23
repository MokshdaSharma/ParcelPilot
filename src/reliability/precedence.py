"""Precedence engine — determines which document source wins for a given topic.

This is the core "trust and reliability" module. It is pure deterministic
Python — the LLM never decides which document wins a conflict.

Precedence order (clause-level, not whole-document):
1. Active customer agreement clause (if it explicitly addresses this topic)
2. Current policy / SOP
3. Current product documentation
4. Historical tickets are NEVER returned as winning rules — only surfaced
   separately with a conflict warning label.
5. Deprecated documents are excluded entirely.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ResolvedRule:
    """The winning rule for a given topic + account combination."""
    topic: str
    source_type: str        # "agreement" | "sop" | "policy" | "product_doc"
    source_document: str    # File name of the winning document
    rule_values: Dict[str, Any] = field(default_factory=dict)
    explanation: str = ""
    conflicts: List[Dict[str, Any]] = field(default_factory=list)


# ── Topic rule definitions ──────────────────────────────────────────────
# Each topic maps to: what to look for in agreements, and what the SOP/policy defaults are.
# These are structured data representations of the PDF content, enabling
# deterministic resolution without re-parsing PDFs at query time.

TOPIC_DEFINITIONS = {
    "cancellation_fee": {
        "description": "Whether a cancellation fee applies and its amount",
        "sop_defaults": {
            "source_document": "03_Cancellation_and_Service_Credit_SOP_v4.pdf",
            "source_type": "sop",
            "rules": {
                "draft_fee": 0,
                "booked_within_30min_fee": 0,
                "booked_after_30min_fee": 250,
                "picked_up_cancellable": False,
                "delivered_cancellable": False,
                "fee_waiver_by_agreement": True,  # agreement CAN waive
            },
        },
        "agreement_clauses": {
            # Keyed by account_id — only populated if the agreement
            # explicitly addresses this topic
            "ACCT-001": {
                "source_document": "05_Northstar_Logistics_Enterprise_Agreement.pdf",
                "rules": {
                    "booked_fee_waived": True,  # "no cancellation fee" for BOOKED
                    "explanation": "Northstar may cancel any BOOKED shipment before pickup with no cancellation fee",
                },
            },
            # ACCT-002 LumenWorks: "No special cancellation-fee waiver applies.
            # Use the current ParcelPilot Cancellation & Service Credit SOP."
            # → agreement is SILENT on overriding, so SOP defaults apply
        },
    },

    "failed_pickup_credit": {
        "description": "Service credit eligibility and amount for failed pickups",
        "sop_defaults": {
            "source_document": "03_Cancellation_and_Service_Credit_SOP_v4.pdf",
            "source_type": "sop",
            "rules": {
                "delay_threshold_hours": 2,
                "credit_amount_fixed": None,  # not fixed — formula-based
                "credit_formula": "min(500, shipment_fee * 0.10)",
                "credit_max_inr": 500,
                "credit_pct": 0.10,
                "requires_carrier_fault": True,
                "requires_no_customer_fault": True,
                "manager_approval_threshold_inr": 1000,
            },
        },
        "agreement_clauses": {
            # ACCT-001 Northstar: agreement caps monthly credits at INR 5000
            # but does NOT override per-incident amount or threshold.
            # → SOP defaults apply for amount/threshold; only monthly cap is from agreement
            "ACCT-001": {
                "source_document": "05_Northstar_Logistics_Enterprise_Agreement.pdf",
                "rules": {
                    "monthly_credit_cap_inr": 5000,
                    "uses_sop_defaults_for_amount": True,
                    "explanation": "Monthly aggregate capped at INR 5,000; per-incident uses SOP defaults",
                },
            },
            # ACCT-002 LumenWorks: explicit override of threshold AND amount
            "ACCT-002": {
                "source_document": "06_LumenWorks_Service_Agreement.pdf",
                "rules": {
                    "delay_threshold_hours": 4,
                    "credit_amount_fixed": 300,
                    "credit_formula": None,  # fixed, not formula
                    "requires_carrier_fault": True,
                    "requires_no_customer_fault": True,
                    "explanation": "LumenWorks: 4h threshold, fixed INR 300 credit",
                },
            },
        },
    },

    "sla_response_target": {
        "description": "First-response SLA targets by severity and plan",
        "sop_defaults": {
            "source_document": "01_Support_Policy_v3_CURRENT.pdf",
            "source_type": "policy",
            "rules": {
                "Enterprise": {"P1": "30 minutes, 24x7", "P2": "2 hours", "P3": "1 business day"},
                "Growth": {"P1": "2 business hours", "P2": "4 business hours", "P3": "2 business days"},
                "Standard": {"P1": "4 business hours", "P2": "1 business day", "P3": "2 business days"},
            },
        },
        "agreement_clauses": {
            "ACCT-001": {
                "source_document": "05_Northstar_Logistics_Enterprise_Agreement.pdf",
                "rules": {
                    "P1": "15 minutes, 24x7",
                    "P2": "1 hour",
                    "P3": "8 business hours",
                    "explanation": "Northstar has custom SLA targets per agreement",
                },
            },
            "ACCT-002": {
                "source_document": "06_LumenWorks_Service_Agreement.pdf",
                "rules": {
                    "P1": "2 business hours",
                    "P2": "4 business hours",
                    "P3": "2 business days",
                    "no_weekend_support": True,
                    "explanation": "LumenWorks matches Growth defaults with no weekend/after-hours coverage",
                },
            },
        },
    },

    "bulk_upload_limit": {
        "description": "Maximum rows per CSV for bulk upload",
        "sop_defaults": {
            "source_document": "04_Product_Operations_Guide_and_Known_Issues.pdf",
            "source_type": "product_doc",
            "rules": {
                "max_rows": 5000,
                "available_plans": ["Growth", "Enterprise"],
                "known_issue": "KI-208: intermittent failures above ~3000 rows",
                "workaround": "Split uploads below 3000 rows",
            },
        },
        "agreement_clauses": {},  # No agreements override this
    },
}


def resolve_rules(
    topic: str,
    account_id: Optional[str],
    conn: sqlite3.Connection,
) -> ResolvedRule:
    """Resolve which rule source wins for a given topic and account.

    Implements clause-level precedence:
    - If the account has an active agreement that EXPLICITLY addresses
      this topic, the agreement clause wins for that specific aspect.
    - Otherwise, the current SOP/policy default applies.
    - Deprecated documents are never considered.
    - Historical ticket resolutions are surfaced as conflicts, not rules.

    This function is pure deterministic Python — no LLM involved.
    """
    if topic not in TOPIC_DEFINITIONS:
        return ResolvedRule(
            topic=topic,
            source_type="unknown",
            source_document="",
            explanation=f"Unknown topic: {topic}",
        )

    defn = TOPIC_DEFINITIONS[topic]
    sop = defn["sop_defaults"]
    agreements = defn.get("agreement_clauses", {})

    # Check if this account has an agreement clause for this topic
    if account_id and account_id in agreements:
        agreement_clause = agreements[account_id]
        # Agreement clause exists and explicitly addresses this topic
        # For failed_pickup_credit + ACCT-001: agreement only caps monthly total,
        # per-incident rules come from SOP
        if topic == "failed_pickup_credit" and account_id == "ACCT-001":
            # Clause-level override: Northstar's agreement only sets monthly cap,
            # the per-incident amount/threshold comes from SOP defaults
            merged_rules = dict(sop["rules"])
            merged_rules.update(agreement_clause["rules"])
            return ResolvedRule(
                topic=topic,
                source_type="sop+agreement",
                source_document=sop["source_document"],
                rule_values=merged_rules,
                explanation=(
                    f"Per-incident rules from SOP ({sop['source_document']}); "
                    f"monthly cap from agreement ({agreement_clause['source_document']})"
                ),
                conflicts=_find_historical_conflicts(topic, account_id, conn),
            )
        else:
            # Full agreement override for this topic
            return ResolvedRule(
                topic=topic,
                source_type="agreement",
                source_document=agreement_clause["source_document"],
                rule_values=agreement_clause["rules"],
                explanation=agreement_clause["rules"].get(
                    "explanation",
                    f"Agreement clause overrides default for {topic}"
                ),
                conflicts=_find_historical_conflicts(topic, account_id, conn),
            )

    # No agreement clause → SOP/policy defaults apply
    return ResolvedRule(
        topic=topic,
        source_type=sop["source_type"],
        source_document=sop["source_document"],
        rule_values=sop["rules"],
        explanation=f"Default {sop['source_type']} rules apply ({sop['source_document']})",
        conflicts=_find_historical_conflicts(topic, account_id, conn),
    )


def _find_historical_conflicts(
    topic: str,
    account_id: Optional[str],
    conn: sqlite3.Connection,
) -> List[Dict[str, Any]]:
    """Find closed tickets with historical resolutions that may conflict.

    These are surfaced for transparency but NEVER used as rule sources.
    The historical resolutions in the dataset contain known errors.
    """
    if not account_id:
        return []

    rows = conn.execute(
        """SELECT ticket_id, subject, historical_resolution
           FROM tickets
           WHERE account_id = ?
             AND status = 'closed'
             AND historical_resolution IS NOT NULL
             AND historical_resolution != ''""",
        (account_id,),
    ).fetchall()

    conflicts = []
    for row in rows:
        resolution = row['historical_resolution']
        # Check if this historical resolution relates to the current topic
        topic_keywords = {
            "cancellation_fee": ["cancellation", "cancel", "fee"],
            "failed_pickup_credit": ["pickup", "credit", "service credit"],
            "sla_response_target": ["sla", "response", "target"],
            "bulk_upload_limit": ["bulk", "upload", "csv", "rows"],
        }
        keywords = topic_keywords.get(topic, [])
        if any(kw in resolution.lower() for kw in keywords):
            conflicts.append({
                "ticket_id": row['ticket_id'],
                "subject": row['subject'],
                "historical_resolution": resolution,
                "warning": "This historical resolution may be INCORRECT. "
                           "It is provided as context only — do not use it as policy authority.",
            })

    return conflicts


def get_all_topics() -> List[str]:
    """Return all available topic names."""
    return list(TOPIC_DEFINITIONS.keys())

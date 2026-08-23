"""Phase D tests — Precedence engine correctness.

These tests verify the CORE reliability requirement: that the precedence
engine returns the correct winning rule source for each topic/account
combination, implementing clause-level (not whole-document) overrides.
"""

from __future__ import annotations

import pytest

from src.reliability.precedence import resolve_rules
from src.reliability.conflict_detector import detect_conflicts


class TestCancellationPrecedence:
    """Cancellation fee rule resolution."""

    def test_northstar_cancellation_uses_agreement(self, db_conn):
        """Northstar cancellation fee → agreement wins (explicit waiver)."""
        resolved = resolve_rules("cancellation_fee", "ACCT-001", db_conn)
        assert resolved.source_type == "agreement"
        assert "Northstar" in resolved.source_document
        assert resolved.rule_values.get('booked_fee_waived') is True

    def test_lumenworks_cancellation_uses_sop(self, db_conn):
        """LumenWorks cancellation → SOP default (agreement says 'use SOP')."""
        resolved = resolve_rules("cancellation_fee", "ACCT-002", db_conn)
        assert resolved.source_type == "sop"
        assert "SOP" in resolved.source_document or "Cancellation" in resolved.source_document

    def test_beacon_cancellation_uses_sop(self, db_conn):
        """Beacon (no agreement) → SOP default."""
        resolved = resolve_rules("cancellation_fee", "ACCT-003", db_conn)
        assert resolved.source_type == "sop"


class TestFailedPickupPrecedence:
    """Failed-pickup credit rule resolution — clause-level override tests."""

    def test_northstar_credit_amount_from_sop(self, db_conn):
        """Northstar failed-pickup credit AMOUNT → SOP default wins.
        Agreement only caps monthly total, is silent on per-incident amount/threshold."""
        resolved = resolve_rules("failed_pickup_credit", "ACCT-001", db_conn)
        # Source should indicate both SOP and agreement contribute
        assert "sop" in resolved.source_type.lower()
        # Per-incident rules from SOP
        assert resolved.rule_values.get('delay_threshold_hours') == 2
        # Monthly cap from agreement
        assert resolved.rule_values.get('monthly_credit_cap_inr') == 5000

    def test_lumenworks_credit_from_agreement(self, db_conn):
        """LumenWorks failed-pickup credit → agreement wins
        (explicit 4h threshold, fixed INR 300)."""
        resolved = resolve_rules("failed_pickup_credit", "ACCT-002", db_conn)
        assert resolved.source_type == "agreement"
        assert resolved.rule_values.get('delay_threshold_hours') == 4
        assert resolved.rule_values.get('credit_amount_fixed') == 300


class TestSLAPrecedence:
    """SLA target resolution."""

    def test_northstar_sla_from_agreement(self, db_conn):
        """Northstar SLA targets → agreement (custom P1=15min)."""
        resolved = resolve_rules("sla_response_target", "ACCT-001", db_conn)
        assert resolved.source_type == "agreement"
        assert resolved.rule_values.get('P1') == "15 minutes, 24x7"

    def test_axis_sla_from_policy(self, db_conn):
        """Axis Labs (no agreement) → policy defaults for Enterprise."""
        resolved = resolve_rules("sla_response_target", "ACCT-004", db_conn)
        assert resolved.source_type == "policy"


class TestHistoricalConflicts:
    """Historical ticket resolution conflict detection."""

    def test_tkt_450_northstar_cancellation_conflict(self, db_conn):
        """TKT-450 told Northstar INR 250 fee — this CONTRADICTS the agreement
        which waives fees. Must be flagged as a conflict."""
        resolved = resolve_rules("cancellation_fee", "ACCT-001", db_conn)
        assert len(resolved.conflicts) > 0
        conflict_tickets = [c['ticket_id'] for c in resolved.conflicts]
        assert 'TKT-450' in conflict_tickets

    def test_conflict_report_has_warning(self, db_conn):
        """Conflict report must include a warning about historical inaccuracy."""
        resolved = resolve_rules("cancellation_fee", "ACCT-001", db_conn)
        report = detect_conflicts(resolved, "ACCT-001")
        assert report.conflicts_found is True
        assert "INCORRECT" in report.details[0]['warning'] or \
               "incorrect" in report.details[0]['warning'].lower()

    def test_no_conflict_for_beacon(self, db_conn):
        """Beacon has no closed tickets with historical resolutions for cancellation."""
        resolved = resolve_rules("cancellation_fee", "ACCT-003", db_conn)
        assert len(resolved.conflicts) == 0

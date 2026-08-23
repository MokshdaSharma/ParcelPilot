"""Phase F tests — Action tool with confirmation enforcement.

Validates:
- confirm_action without valid token raises error
- Credit > INR 1,000 requires manager approval
- Full propose → confirm flow works
- Cancel draft works
"""

from __future__ import annotations

from datetime import datetime

import pytest

from src.access_control.session import create_customer_session, create_internal_session
from src.tools.actions import (
    propose_action, confirm_action, cancel_draft,
    clear_all_drafts, get_pending_drafts,
)

SNAPSHOT = datetime(2026, 8, 16, 11, 0)


@pytest.fixture(autouse=True)
def clean_drafts():
    """Clear drafts before/after each test."""
    clear_all_drafts()
    yield
    clear_all_drafts()


class TestConfirmationEnforcement:
    """Confirmation token must be valid to execute actions."""

    def test_confirm_without_token_fails(self, db_conn):
        """Calling confirm_action with wrong token must fail."""
        session = create_internal_session()
        result = propose_action(session, "cancel_order",
                                {"order_id": "ORD-TEST"}, SNAPSHOT)
        draft_id = result['draft']['draft_id']

        # Try to confirm with wrong token
        confirm_result = confirm_action(draft_id, "wrong-token", db_conn, SNAPSHOT)
        assert confirm_result['success'] is False
        assert 'error' in confirm_result

    def test_confirm_nonexistent_draft_fails(self, db_conn):
        """Confirming a draft that doesn't exist must fail."""
        result = confirm_action("nonexistent-draft", "any-token", db_conn, SNAPSHOT)
        assert result['success'] is False

    def test_confirm_with_valid_token_succeeds(self, db_conn):
        """Valid token from propose_action must work."""
        session = create_internal_session()
        result = propose_action(session, "cancel_order",
                                {"order_id": "ORD-TEST"}, SNAPSHOT)
        draft_id = result['draft']['draft_id']
        token = result['ui_token']

        confirm_result = confirm_action(draft_id, token, db_conn, SNAPSHOT)
        assert confirm_result['success'] is True
        assert 'action_id' in confirm_result


class TestManagerApproval:
    """Credits over INR 1,000 must flag manager approval."""

    def test_credit_over_1000_requires_approval(self):
        session = create_internal_session()
        result = propose_action(
            session, "issue_credit",
            {"credit_amount_inr": 1500, "reason": "test"}, SNAPSHOT,
        )
        assert result['draft']['requires_manager_approval'] is True

    def test_credit_under_1000_no_approval(self):
        session = create_internal_session()
        result = propose_action(
            session, "issue_credit",
            {"credit_amount_inr": 300, "reason": "test"}, SNAPSHOT,
        )
        assert result['draft']['requires_manager_approval'] is False

    def test_credit_exactly_1000_no_approval(self):
        """Exactly INR 1000 should NOT require approval (> 1000 required)."""
        session = create_internal_session()
        result = propose_action(
            session, "issue_credit",
            {"credit_amount_inr": 1000, "reason": "test"}, SNAPSHOT,
        )
        assert result['draft']['requires_manager_approval'] is False


class TestDraftLifecycle:
    """Draft creation, listing, and cancellation."""

    def test_draft_appears_in_pending(self):
        session = create_internal_session()
        propose_action(session, "cancel_order", {"order_id": "ORD-TEST"}, SNAPSHOT)
        pending = get_pending_drafts()
        assert len(pending) == 1

    def test_cancel_removes_draft(self):
        session = create_internal_session()
        result = propose_action(session, "cancel_order",
                                {"order_id": "ORD-TEST"}, SNAPSHOT)
        draft_id = result['draft']['draft_id']
        cancel_draft(draft_id)
        assert len(get_pending_drafts()) == 0

    def test_draft_token_not_in_agent_view(self):
        """The confirmation token must NOT be in the agent-visible draft."""
        session = create_internal_session()
        result = propose_action(session, "cancel_order",
                                {"order_id": "ORD-TEST"}, SNAPSHOT)
        assert 'confirmation_token' not in result['draft']
        # But it must be in the UI token field
        assert 'ui_token' in result

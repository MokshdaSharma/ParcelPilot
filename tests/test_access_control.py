"""Phase B tests — Access control and structured data tool.

Validates:
- Customer session with foreign account_id returns only own data
- Internal session can query any account
- Invalid entity returns error
- get_data returns correct records
"""

from __future__ import annotations

import pytest

from src.access_control.session import (
    Role, Session, create_customer_session, create_internal_session,
)
from src.tools.get_data import get_data, get_snapshot_time


class TestSessionCreation:
    """Session factory functions enforce constraints."""

    def test_customer_session_requires_account_id(self):
        with pytest.raises(ValueError):
            create_customer_session(account_id="")

    def test_customer_session_has_correct_role(self):
        s = create_customer_session("ACCT-001")
        assert s.role == Role.CUSTOMER
        assert s.account_id == "ACCT-001"

    def test_internal_session_has_no_account(self):
        s = create_internal_session()
        assert s.role == Role.INTERNAL
        assert s.account_id is None

    def test_session_is_immutable(self):
        s = create_customer_session("ACCT-001")
        with pytest.raises(Exception):
            s.account_id = "ACCT-002"


class TestAccessControl:
    """Access control enforcement at the data layer."""

    def test_customer_cannot_read_other_accounts_orders(self, db_conn):
        """A customer-session get_data call with a different account_id
        argument must still return only the session's own account's data."""
        session = create_customer_session("ACCT-001")
        # Try to read ACCT-002's orders by passing account_id
        result = get_data(session, "orders", db_conn, account_id="ACCT-002")
        # Should return ACCT-001's orders, not ACCT-002's
        for record in result['records']:
            assert record['account_id'] == 'ACCT-001', \
                f"Customer session leaked data: got {record['account_id']}"
        assert result['count'] > 0  # ACCT-001 has orders

    def test_customer_cannot_read_other_accounts_tickets(self, db_conn):
        session = create_customer_session("ACCT-003")
        result = get_data(session, "tickets", db_conn, account_id="ACCT-001")
        for record in result['records']:
            assert record['account_id'] == 'ACCT-003'

    def test_customer_override_noted_in_result(self, db_conn):
        """When account_id is overridden, the result should note it."""
        session = create_customer_session("ACCT-001")
        result = get_data(session, "orders", db_conn, account_id="ACCT-002")
        assert 'access_note' in result

    def test_internal_can_query_any_account(self, db_conn):
        """An internal session can query any account's data."""
        session = create_internal_session()
        result = get_data(session, "orders", db_conn, account_id="ACCT-002")
        for record in result['records']:
            assert record['account_id'] == 'ACCT-002'

    def test_internal_can_query_all_accounts(self, db_conn):
        """Internal session with no account_id returns all records."""
        session = create_internal_session()
        result = get_data(session, "orders", db_conn)
        assert result['count'] == 6  # All 6 orders

    def test_customer_own_data_returned(self, db_conn):
        """Customer can read their own data correctly."""
        session = create_customer_session("ACCT-001")
        result = get_data(session, "accounts", db_conn)
        assert result['count'] == 1
        assert result['records'][0]['account_id'] == 'ACCT-001'

    def test_invalid_entity_returns_error(self, db_conn):
        session = create_internal_session()
        result = get_data(session, "users", db_conn)
        assert 'error' in result


class TestGetSnapshotTime:
    """Snapshot time retrieval from meta table."""

    def test_snapshot_time_retrievable(self, db_conn):
        st = get_snapshot_time(db_conn)
        assert st == '2026-08-16 11:00'

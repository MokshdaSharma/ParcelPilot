"""Structured data tool — reads accounts, orders, tickets from SQLite.

Access control is enforced HERE, at the data layer, not via prompting.
If the session role is 'customer', any account_id argument is silently
overwritten with session.account_id. This is intentional — it ensures
a customer can never read another account's data regardless of what
the LLM tries to pass as account_id.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from src.access_control.session import Role, Session


# Valid entity names for querying
VALID_ENTITIES = {"accounts", "orders", "tickets"}


def _enforce_access_control(
    session: Session,
    account_id: Optional[str],
) -> Optional[str]:
    """Resolve the effective account_id based on session scope.

    INTENTIONAL OVERRIDE: For customer sessions, we always use the
    session's own account_id, ignoring any account_id argument. This
    is not a bug — it's the core access control enforcement point.
    A customer-role caller cannot read another account's data even if
    the LLM supplies a different account_id.
    """
    if session.role == Role.CUSTOMER:
        # Customer: always scope to their own account, ignore argument
        return session.account_id
    # Internal: use the provided account_id (or None for all)
    return account_id


def get_data(
    session: Session,
    entity: str,
    conn: sqlite3.Connection,
    record_id: Optional[str] = None,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Query structured data with access control enforcement.

    Args:
        session: The caller's session identity (source of truth for access).
        entity: Table to query — 'accounts', 'orders', or 'tickets'.
        conn: SQLite connection.
        record_id: Optional specific record ID to fetch.
        account_id: Optional account scope (overridden for customers).

    Returns:
        Dict with 'entity', 'records' (list of dicts), 'count',
        and 'access_note' if account_id was overridden.
    """
    if entity not in VALID_ENTITIES:
        return {
            "error": f"Invalid entity '{entity}'. Must be one of: {VALID_ENTITIES}",
            "records": [],
            "count": 0,
        }

    # Enforce access control — this is the critical security boundary
    effective_account_id = _enforce_access_control(session, account_id)

    # Build query
    id_column = {
        "accounts": "account_id",
        "orders": "order_id",
        "tickets": "ticket_id",
    }[entity]

    conditions = []
    params = []

    if record_id:
        conditions.append(f"{id_column} = ?")
        params.append(record_id)

    if effective_account_id:
        conditions.append("account_id = ?")
        params.append(effective_account_id)

    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"SELECT * FROM {entity}{where}"

    rows = conn.execute(query, params).fetchall()
    records = [dict(row) for row in rows]

    result: Dict[str, Any] = {
        "entity": entity,
        "records": records,
        "count": len(records),
    }

    # Note if account_id was overridden (for transparency in tool trace)
    if session.role == Role.CUSTOMER and account_id and account_id != session.account_id:
        result["access_note"] = (
            f"account_id argument '{account_id}' was overridden with "
            f"session account '{session.account_id}' (customer access control)"
        )

    return result


def get_snapshot_time(conn: sqlite3.Connection) -> str:
    """Retrieve the snapshot timestamp from the meta table.

    This is the canonical 'now' for all time-based calculations.
    """
    row = conn.execute(
        "SELECT value FROM meta WHERE key = 'snapshot_time'"
    ).fetchone()
    if row is None:
        raise ValueError("snapshot_time not found in meta table")
    return row['value']

"""SQLite schema for ParcelPilot structured data.

Defines table creation SQL. Column names match the Excel workbook
headers exactly so downstream code can use them interchangeably.
"""

from __future__ import annotations

# ── Table creation statements ────────────────────────────────────────────

CREATE_META = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

CREATE_ACCOUNTS = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id      TEXT PRIMARY KEY,
    account_name    TEXT NOT NULL,
    plan            TEXT NOT NULL,
    status          TEXT NOT NULL,
    csm             TEXT,
    contract_file   TEXT,
    premium_support INTEGER NOT NULL DEFAULT 0,
    notes           TEXT
);
"""

CREATE_ORDERS = """
CREATE TABLE IF NOT EXISTS orders (
    order_id                TEXT PRIMARY KEY,
    account_id              TEXT NOT NULL,
    carrier                 TEXT,
    status                  TEXT NOT NULL,
    booked_at               TEXT,
    pickup_window_start     TEXT,
    pickup_window_end       TEXT,
    pickup_actual_at        TEXT,
    shipment_fee_inr        REAL,
    carrier_fault           INTEGER NOT NULL DEFAULT 0,
    customer_fault          INTEGER NOT NULL DEFAULT 0,
    cancellation_requested_at TEXT,
    notes                   TEXT,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);
"""

CREATE_TICKETS = """
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id                TEXT PRIMARY KEY,
    account_id               TEXT NOT NULL,
    created_at               TEXT,
    status                   TEXT NOT NULL,
    subject                  TEXT,
    description              TEXT,
    channel                  TEXT,
    assigned_to              TEXT,
    last_customer_message_at TEXT,
    historical_resolution    TEXT,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);
"""

CREATE_DOCUMENT_CHUNKS = """
CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id        TEXT PRIMARY KEY,
    file_name       TEXT NOT NULL,
    document_name   TEXT NOT NULL,
    document_type   TEXT NOT NULL,
    status          TEXT NOT NULL,
    customer_scope  TEXT NOT NULL DEFAULT 'all',
    effective_date  TEXT,
    supersedes      TEXT,
    chunk_index     INTEGER NOT NULL,
    section_header  TEXT,
    text            TEXT NOT NULL
);
"""

CREATE_ACTIONS = """
CREATE TABLE IF NOT EXISTS actions (
    action_id           TEXT PRIMARY KEY,
    draft_id            TEXT NOT NULL,
    action_type         TEXT NOT NULL,
    account_id          TEXT,
    details             TEXT,
    proposed_at         TEXT,
    confirmed_at        TEXT,
    status              TEXT NOT NULL DEFAULT 'executed',
    requires_manager_approval INTEGER NOT NULL DEFAULT 0
);
"""

ALL_CREATE_STATEMENTS = [
    CREATE_META,
    CREATE_ACCOUNTS,
    CREATE_ORDERS,
    CREATE_TICKETS,
    CREATE_DOCUMENT_CHUNKS,
    CREATE_ACTIONS,
]

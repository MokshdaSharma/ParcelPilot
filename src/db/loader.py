"""Database loader — creates tables and populates SQLite from parsed data.

Reads parsed Excel data and PDF chunks, writes them into the SQLite
database at data/processed/parcelpilot.db.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any, Dict, List, Optional

from src.db.schema import ALL_CREATE_STATEMENTS
from src.ingest.pdf_parser import DocumentChunk


def get_db_path(processed_dir: str = None) -> str:
    """Return the path to the SQLite database file."""
    if processed_dir is None:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        processed_dir = os.path.join(base, "data", "processed")
    os.makedirs(processed_dir, exist_ok=True)
    return os.path.join(processed_dir, "parcelpilot.db")


def get_connection(db_path: str = None) -> sqlite3.Connection:
    """Get a SQLite connection with row_factory set for dict-like access."""
    if db_path is None:
        db_path = get_db_path()
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_tables(conn: sqlite3.Connection) -> None:
    """Create all tables if they don't exist."""
    for stmt in ALL_CREATE_STATEMENTS:
        conn.execute(stmt)
    conn.commit()


def load_meta(conn: sqlite3.Connection, meta: Dict[str, str]) -> None:
    """Insert key-value metadata (e.g., snapshot_time) into the meta table."""
    for key, value in meta.items():
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
    conn.commit()


def load_accounts(conn: sqlite3.Connection, accounts: List[Dict[str, Any]]) -> int:
    """Insert account records. Returns count inserted."""
    count = 0
    for acct in accounts:
        conn.execute(
            """INSERT OR REPLACE INTO accounts 
               (account_id, account_name, plan, status, csm, 
                contract_file, premium_support, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                acct['account_id'],
                acct['account_name'],
                acct['plan'],
                acct['status'],
                acct.get('csm'),
                acct.get('contract_file'),
                1 if acct.get('premium_support') else 0,
                acct.get('notes'),
            ),
        )
        count += 1
    conn.commit()
    return count


def load_orders(conn: sqlite3.Connection, orders: List[Dict[str, Any]]) -> int:
    """Insert order records. Returns count inserted."""
    count = 0
    for order in orders:
        conn.execute(
            """INSERT OR REPLACE INTO orders 
               (order_id, account_id, carrier, status, booked_at,
                pickup_window_start, pickup_window_end, pickup_actual_at,
                shipment_fee_inr, carrier_fault, customer_fault,
                cancellation_requested_at, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                order['order_id'],
                order['account_id'],
                order.get('carrier'),
                order['status'],
                order.get('booked_at'),
                order.get('pickup_window_start'),
                order.get('pickup_window_end'),
                order.get('pickup_actual_at'),
                order.get('shipment_fee_inr'),
                1 if order.get('carrier_fault') else 0,
                1 if order.get('customer_fault') else 0,
                order.get('cancellation_requested_at'),
                order.get('notes'),
            ),
        )
        count += 1
    conn.commit()
    return count


def load_tickets(conn: sqlite3.Connection, tickets: List[Dict[str, Any]]) -> int:
    """Insert ticket records. Returns count inserted."""
    count = 0
    for ticket in tickets:
        conn.execute(
            """INSERT OR REPLACE INTO tickets 
               (ticket_id, account_id, created_at, status, subject,
                description, channel, assigned_to, 
                last_customer_message_at, historical_resolution)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                ticket['ticket_id'],
                ticket['account_id'],
                ticket.get('created_at'),
                ticket['status'],
                ticket.get('subject'),
                ticket.get('description'),
                ticket.get('channel'),
                ticket.get('assigned_to'),
                ticket.get('last_customer_message_at'),
                ticket.get('historical_resolution'),
            ),
        )
        count += 1
    conn.commit()
    return count


def load_document_chunks(
    conn: sqlite3.Connection,
    chunks: List[DocumentChunk],
) -> int:
    """Insert document chunks for retrieval. Returns count inserted."""
    count = 0
    for chunk in chunks:
        conn.execute(
            """INSERT OR REPLACE INTO document_chunks 
               (chunk_id, file_name, document_name, document_type,
                status, customer_scope, effective_date, supersedes,
                chunk_index, section_header, text)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                chunk.chunk_id,
                chunk.metadata.file_name,
                chunk.metadata.document_name,
                chunk.metadata.document_type,
                chunk.metadata.status,
                chunk.metadata.customer_scope,
                chunk.metadata.effective_date,
                chunk.metadata.supersedes,
                chunk.chunk_index,
                chunk.section_header,
                chunk.text,
            ),
        )
        count += 1
    conn.commit()
    return count


def initialize_database(
    workbook_data: Dict[str, Any],
    all_chunks: List[DocumentChunk],
    db_path: str = None,
) -> sqlite3.Connection:
    """Full database initialization: create tables, load all data.

    This is the single entry point for building the database from
    parsed Excel + PDF data. Idempotent (uses INSERT OR REPLACE).
    """
    conn = get_connection(db_path)
    create_tables(conn)

    # Store snapshot metadata — the source of truth for "now"
    load_meta(conn, {
        'snapshot_time': workbook_data['snapshot_time'].strftime("%Y-%m-%d %H:%M"),
        'snapshot_time_raw': workbook_data['snapshot_time_raw'],
        'snapshot_tz': workbook_data.get('snapshot_tz', ''),
        'currency': workbook_data.get('currency', 'INR'),
    })

    load_accounts(conn, workbook_data['accounts'])
    load_orders(conn, workbook_data['orders'])
    load_tickets(conn, workbook_data['tickets'])
    load_document_chunks(conn, all_chunks)

    return conn

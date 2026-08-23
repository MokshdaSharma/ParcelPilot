"""Phase A tests — Data ingestion correctness.

Validates:
- Row counts match the workbook exactly
- Contract file references resolve to real ingested PDFs
- Snapshot time round-trips correctly from the meta table
- PDF metadata extraction is correct for all 6 documents
"""

from __future__ import annotations

from datetime import datetime

import pytest


class TestExcelRowCounts:
    """Row counts must match the workbook exactly."""

    def test_accounts_count(self, workbook_data):
        assert len(workbook_data['accounts']) == 4

    def test_orders_count(self, workbook_data):
        assert len(workbook_data['orders']) == 6

    def test_tickets_count(self, workbook_data):
        assert len(workbook_data['tickets']) == 7


class TestDatabaseRowCounts:
    """Database row counts must match after loading."""

    def test_accounts_in_db(self, db_conn):
        row = db_conn.execute("SELECT COUNT(*) as cnt FROM accounts").fetchone()
        assert row['cnt'] == 4

    def test_orders_in_db(self, db_conn):
        row = db_conn.execute("SELECT COUNT(*) as cnt FROM orders").fetchone()
        assert row['cnt'] == 6

    def test_tickets_in_db(self, db_conn):
        row = db_conn.execute("SELECT COUNT(*) as cnt FROM tickets").fetchone()
        assert row['cnt'] == 7


class TestSnapshotTime:
    """Snapshot time must be stored and retrievable correctly."""

    def test_snapshot_time_parsed(self, workbook_data):
        st = workbook_data['snapshot_time']
        assert isinstance(st, datetime)
        assert st.year == 2026
        assert st.month == 8
        assert st.day == 16
        assert st.hour == 11
        assert st.minute == 0

    def test_snapshot_time_in_meta(self, db_conn):
        row = db_conn.execute(
            "SELECT value FROM meta WHERE key = 'snapshot_time'"
        ).fetchone()
        assert row is not None
        assert row['value'] == '2026-08-16 11:00'

    def test_snapshot_time_roundtrip(self, db_conn):
        """The stored snapshot time must parse back to the same datetime."""
        row = db_conn.execute(
            "SELECT value FROM meta WHERE key = 'snapshot_time'"
        ).fetchone()
        dt = datetime.strptime(row['value'], "%Y-%m-%d %H:%M")
        assert dt == datetime(2026, 8, 16, 11, 0)


class TestContractFileReferences:
    """Each account's contract_file (if set) must resolve to an ingested PDF."""

    def test_contract_files_valid(self, workbook_data, parsed_pdfs):
        available = [meta.file_name for _, meta, _ in parsed_pdfs]
        from src.ingest.excel_loader import validate_contract_references
        errors = validate_contract_references(workbook_data['accounts'], available)
        assert errors == [], f"Contract file validation errors: {errors}"

    def test_northstar_has_contract(self, workbook_data):
        acct = next(a for a in workbook_data['accounts']
                    if a['account_name'] == 'Northstar Logistics')
        assert acct['contract_file'] is not None
        assert 'Northstar' in acct['contract_file']

    def test_beacon_no_contract(self, workbook_data):
        acct = next(a for a in workbook_data['accounts']
                    if a['account_name'] == 'Beacon Retail')
        assert not acct.get('contract_file')


class TestPDFMetadata:
    """PDF metadata must be extracted correctly from headers."""

    def test_six_pdfs_parsed(self, parsed_pdfs):
        assert len(parsed_pdfs) == 6

    def test_support_policy_v3(self, parsed_pdfs):
        meta = next(m for _, m, _ in parsed_pdfs
                    if 'v3' in m.file_name.lower() and 'support' in m.file_name.lower())
        assert meta.status == 'CURRENT'
        assert meta.document_type == 'policy'
        assert meta.customer_scope == 'all'

    def test_support_policy_v2_deprecated(self, parsed_pdfs):
        meta = next(m for _, m, _ in parsed_pdfs
                    if 'v2' in m.file_name.lower() and 'support' in m.file_name.lower())
        assert meta.status == 'DEPRECATED'
        assert meta.document_type == 'policy'

    def test_cancellation_sop(self, parsed_pdfs):
        meta = next(m for _, m, _ in parsed_pdfs
                    if 'cancellation' in m.file_name.lower())
        assert meta.status == 'CURRENT'
        assert meta.document_type == 'sop'

    def test_northstar_agreement(self, parsed_pdfs):
        meta = next(m for _, m, _ in parsed_pdfs
                    if 'northstar' in m.file_name.lower())
        assert meta.status == 'ACTIVE'
        assert meta.document_type == 'agreement'
        assert meta.customer_scope == 'ACCT-001'

    def test_lumenworks_agreement(self, parsed_pdfs):
        meta = next(m for _, m, _ in parsed_pdfs
                    if 'lumenworks' in m.file_name.lower())
        assert meta.status == 'ACTIVE'
        assert meta.document_type == 'agreement'
        assert meta.customer_scope == 'ACCT-002'

    def test_chunks_stored_in_db(self, db_conn, all_chunks):
        row = db_conn.execute("SELECT COUNT(*) as cnt FROM document_chunks").fetchone()
        assert row['cnt'] == len(all_chunks)
        assert row['cnt'] > 0

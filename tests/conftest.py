"""Shared pytest fixtures for all ParcelPilot tests.

Provides a temporary database and parsed data fixtures so each
test module doesn't repeat the ingestion logic.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from typing import Any, Dict, List

import pytest

from src.ingest.pdf_parser import DocumentChunk, parse_all_pdfs
from src.ingest.excel_loader import load_workbook, validate_contract_references
from src.db.loader import initialize_database, get_connection


def _get_raw_dir() -> str:
    """Locate the data/raw directory relative to project root."""
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "data", "raw")


def _get_xlsx_path() -> str:
    return os.path.join(_get_raw_dir(), "ParcelPilot_Assessment_Data.xlsx")


@pytest.fixture(scope="session")
def raw_dir() -> str:
    """Path to data/raw directory."""
    return _get_raw_dir()


@pytest.fixture(scope="session")
def workbook_data() -> Dict[str, Any]:
    """Parsed Excel workbook data (loaded once per test session)."""
    return load_workbook(_get_xlsx_path())


@pytest.fixture(scope="session")
def parsed_pdfs(raw_dir):
    """All parsed PDFs as (text, metadata, chunks) tuples."""
    return parse_all_pdfs(raw_dir)


@pytest.fixture(scope="session")
def all_chunks(parsed_pdfs) -> List[DocumentChunk]:
    """Flat list of all document chunks from all PDFs."""
    chunks = []
    for _, _, doc_chunks in parsed_pdfs:
        chunks.extend(doc_chunks)
    return chunks


@pytest.fixture(scope="session")
def db_path(workbook_data, all_chunks, tmp_path_factory) -> str:
    """Path to a temporary SQLite database populated with all data."""
    tmp_dir = tmp_path_factory.mktemp("parcelpilot_test")
    path = str(tmp_dir / "test_parcelpilot.db")
    conn = initialize_database(workbook_data, all_chunks, db_path=path)
    conn.close()
    return path


@pytest.fixture
def db_conn(db_path) -> sqlite3.Connection:
    """Fresh connection to the test database (per-test)."""
    conn = get_connection(db_path)
    yield conn
    conn.close()

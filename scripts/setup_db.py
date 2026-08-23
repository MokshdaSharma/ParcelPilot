"""Setup script to initialize the SQLite database and build the FAISS vector index.

This script parses all raw files (Excel + PDFs), populates the SQLite schema,
generates embeddings, and builds the FAISS index for document retrieval.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from src.db.loader import initialize_database, get_db_path
from src.ingest.excel_loader import load_workbook
from src.ingest.pdf_parser import parse_all_pdfs
from src.retrieval.embedder import build_index


def main():
    print("=" * 60)
    print("ParcelPilot Database & FAISS Index Setup")
    print("=" * 60)

    raw_dir = os.path.join(PROJECT_ROOT, "data", "raw")
    processed_dir = os.path.join(PROJECT_ROOT, "data", "processed")
    xlsx_path = os.path.join(raw_dir, "ParcelPilot_Assessment_Data.xlsx")

    print(f"Checking raw data files in: {raw_dir}")
    if not os.path.exists(xlsx_path):
        print(f"Error: Excel file not found at {xlsx_path}")
        sys.exit(1)

    print("\n1. Parsing Excel workbook...")
    wb_data = load_workbook(xlsx_path)
    print(f"   Snapshot Time: {wb_data['snapshot_time_raw']}")
    print(f"   Accounts: {len(wb_data['accounts'])}")
    print(f"   Orders: {len(wb_data['orders'])}")
    print(f"   Tickets: {len(wb_data['tickets'])}")

    print("\n2. Parsing PDF documents...")
    parsed_pdfs = parse_all_pdfs(raw_dir)
    print(f"   Parsed {len(parsed_pdfs)} PDF files.")

    all_chunks = []
    for f_name, meta, chunks in parsed_pdfs:
        print(f"   - {meta.file_name}: {len(chunks)} chunks (Type: {meta.document_type}, Scope: {meta.customer_scope})")
        all_chunks.extend(chunks)
    print(f"   Total chunks created: {len(all_chunks)}")

    print("\n3. Initializing SQLite Database...")
    db_path = get_db_path(processed_dir)
    conn = initialize_database(wb_data, all_chunks, db_path=db_path)
    print(f"   Database successfully created and loaded at: {db_path}")

    print("\n4. Generating embeddings & building FAISS index...")
    index_path = build_index(conn, processed_dir)
    print(f"   FAISS index built and saved to: {index_path}")
    conn.close()

    print("\n" + "=" * 60)
    print("SETUP COMPLETED SUCCESSFULLY!")
    print("=" * 60)


if __name__ == "__main__":
    main()

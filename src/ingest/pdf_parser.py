"""PDF parser for ParcelPilot knowledge base documents.

Extracts text from PDFs, reads metadata from each document's header,
and chunks text for downstream embedding and retrieval.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class DocumentMetadata:
    """Metadata extracted directly from a PDF's header text."""
    document_name: str
    file_name: str
    document_type: str          # policy | sop | agreement | product_doc
    status: str                 # CURRENT | DEPRECATED | ACTIVE
    customer_scope: str         # "all" or an account_id like "ACCT-001"
    effective_date: str         # ISO-ish date string from header
    supersedes: Optional[str] = None


@dataclass
class DocumentChunk:
    """A chunk of document text with its source metadata."""
    chunk_id: str
    text: str
    metadata: DocumentMetadata
    chunk_index: int
    section_header: str = ""


def _infer_document_type(text: str, file_name: str) -> str:
    """Infer document type from the document's title line and header keywords.

    Checks the first line (title) specifically before falling through to
    broader keyword matches, preventing false 'agreement' matches when
    that word appears in body text of SOPs or policies.
    """
    # Use first few lines for high-confidence title-based detection
    # (PDF titles can wrap across lines, e.g. "...Enterprise \n Agreement")
    title_lines = text.strip().split('\n')[:3]
    first_lines = ' '.join(line.strip().lower() for line in title_lines)
    # Then broader header for fallback
    header = text[:500].lower()

    # SOP check — title contains "SOP" or "Cancellation & Service Credit"
    if "sop" in first_lines or ("cancellation" in first_lines and "service credit" in first_lines):
        return "sop"
    # Policy check — title says "policy"
    if "policy" in first_lines:
        return "policy"
    # Product/ops guide
    if "operations guide" in first_lines or ("product" in first_lines and "guide" in first_lines):
        return "product_doc"
    # Agreement — title says "agreement"
    if "agreement" in first_lines:
        return "agreement"

    # Fallback to broader header search
    if "sop" in header:
        return "sop"
    if "policy" in header:
        return "policy"
    if "operations guide" in header or "known issues" in header:
        return "product_doc"
    if "agreement" in header:
        return "agreement"
    return "unknown"


def _extract_status(text: str) -> str:
    """Extract status from the document header text."""
    # Look for Status: line in the first ~500 chars
    header = text[:500]
    status_match = re.search(r'Status:\s*(\S+)', header, re.IGNORECASE)
    if status_match:
        raw = status_match.group(1).strip().rstrip('.')
        # Normalize: "CURRENT", "DEPRECATED", "ACTIVE"
        upper = raw.upper()
        if "DEPRECATED" in upper:
            return "DEPRECATED"
        if "ACTIVE" in upper:
            return "ACTIVE"
        if "CURRENT" in upper:
            return "CURRENT"
        return upper
    return "UNKNOWN"


def _extract_effective_date(text: str) -> str:
    """Extract effective/updated date from the header text."""
    header = text[:600]
    # Try "Effective: ...", "Updated: ...", "Term: ..."
    for pattern in [
        r'Effective:\s*(.+?)(?:\n|$)',
        r'Updated:\s*(.+?)(?:\n|$)',
        r'Term:\s*(.+?)(?:\n|$)',
    ]:
        m = re.search(pattern, header, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return ""


def _extract_customer_scope(text: str) -> str:
    """Extract customer scope — 'all' for general docs, account_id for agreements."""
    header = text[:600]
    acct_match = re.search(r'Account:\s*(ACCT-\d+)', header, re.IGNORECASE)
    if acct_match:
        return acct_match.group(1).upper()
    return "all"


def _extract_document_name(text: str) -> str:
    """Extract document name from the first line of text."""
    first_line = text.strip().split('\n')[0].strip()
    return first_line


def _extract_supersedes(text: str) -> Optional[str]:
    """Extract what this document supersedes, if mentioned."""
    header = text[:600]
    m = re.search(r'Supersedes:\s*(.+?)(?:\n|$)', header, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m = re.search(r'Superseded by:\s*(.+?)(?:\n|$)', header, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return None


def extract_metadata(text: str, file_name: str) -> DocumentMetadata:
    """Extract metadata from a PDF's header text.

    All fields are read directly from the document header — not inferred
    from external sources or hard-coded per file name.
    """
    return DocumentMetadata(
        document_name=_extract_document_name(text),
        file_name=file_name,
        document_type=_infer_document_type(text, file_name),
        status=_extract_status(text),
        customer_scope=_extract_customer_scope(text),
        effective_date=_extract_effective_date(text),
        supersedes=_extract_supersedes(text),
    )


def chunk_text(
    text: str,
    metadata: DocumentMetadata,
    chunk_size: int = 500,
    overlap: int = 100,
) -> List[DocumentChunk]:
    """Split document text into overlapping chunks, preserving section headers.

    Rationale: ~500-char chunks with 100-char overlap balance retrieval
    precision (small enough to be specific) with context retention
    (overlap prevents losing cross-boundary info).
    """
    chunks: List[DocumentChunk] = []
    # Split by sections (numbered headings like "1. ...", "2. ...")
    sections = re.split(r'(?=\n\d+\.\s)', text)

    current_section = ""
    chunk_idx = 0

    for section in sections:
        # Try to extract section header
        header_match = re.match(r'(\d+\.\s+[^\n]+)', section.strip())
        if header_match:
            current_section = header_match.group(1).strip()

        # Chunk this section
        section_text = section.strip()
        if not section_text:
            continue

        start = 0
        while start < len(section_text):
            end = start + chunk_size
            chunk_text_content = section_text[start:end]

            if chunk_text_content.strip():
                chunk = DocumentChunk(
                    chunk_id=f"{metadata.file_name}::chunk_{chunk_idx}",
                    text=chunk_text_content.strip(),
                    metadata=metadata,
                    chunk_index=chunk_idx,
                    section_header=current_section,
                )
                chunks.append(chunk)
                chunk_idx += 1

            start = end - overlap if end < len(section_text) else end

    return chunks


def parse_pdf(file_path: str) -> tuple[str, DocumentMetadata, List[DocumentChunk]]:
    """Parse a single PDF: extract text, metadata, and chunks.

    Returns (full_text, metadata, chunks).
    """
    import pymupdf

    doc = pymupdf.open(file_path)
    full_text = ""
    for page in doc:
        full_text += page.get_text()
    doc.close()

    file_name = os.path.basename(file_path)
    metadata = extract_metadata(full_text, file_name)
    chunks = chunk_text(full_text, metadata)

    return full_text, metadata, chunks


def parse_all_pdfs(raw_dir: str) -> List[tuple[str, DocumentMetadata, List[DocumentChunk]]]:
    """Parse all PDFs in the raw data directory.

    Returns list of (full_text, metadata, chunks) tuples.
    """
    results = []
    for f in sorted(os.listdir(raw_dir)):
        if f.lower().endswith('.pdf'):
            path = os.path.join(raw_dir, f)
            results.append(parse_pdf(path))
    return results

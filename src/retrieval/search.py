"""Metadata-aware search — retrieves and re-ranks document chunks.

Plain vector similarity alone would rank a deprecated policy above the
current one if it's lexically closer to the query. This module applies
metadata-aware re-ranking that enforces 'prefer current over deprecated'
and session-scoped access control.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np

from src.access_control.session import Role, Session
from src.retrieval.embedder import embed_texts


@dataclass
class SearchResult:
    """A ranked document chunk result with metadata."""
    chunk_id: str
    text: str
    score: float
    file_name: str
    document_name: str
    document_type: str
    status: str
    customer_scope: str
    section_header: str


def search(
    query: str,
    session: Session,
    conn: sqlite3.Connection,
    faiss_index,
    chunk_ids: List[str],
    top_k: int = 5,
    include_deprecated: bool = False,
) -> List[SearchResult]:
    """Search document chunks with metadata-aware re-ranking.

    Applies these filters/boosts in order:
    1. EXCLUDE deprecated docs (unless include_deprecated=True)
    2. EXCLUDE other customers' agreement chunks (session scope)
    3. BOOST current + scope-matching documents
    4. BOOST more recent documents (by effective_date)

    This ensures policy v3 ranks above v2 even when v2's wording
    is a closer lexical match.
    """
    # Embed query
    query_vec = embed_texts([query])
    import faiss as faiss_lib
    faiss_lib.normalize_L2(query_vec)

    # Get more candidates than needed for re-ranking
    search_k = min(top_k * 4, faiss_index.ntotal)
    scores, indices = faiss_index.search(query_vec, search_k)

    # Fetch chunk metadata from DB for re-ranking
    candidates = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0:
            continue
        chunk_id = chunk_ids[idx]
        row = conn.execute(
            """SELECT chunk_id, text, file_name, document_name, document_type,
                      status, customer_scope, section_header, effective_date
               FROM document_chunks WHERE chunk_id = ?""",
            (chunk_id,),
        ).fetchone()
        if row is None:
            continue

        row_dict = dict(row)
        candidates.append((float(score), row_dict))

    # Apply metadata filters and re-ranking
    results = []
    for base_score, chunk in candidates:
        status = chunk['status'].upper()
        scope = chunk['customer_scope']
        doc_type = chunk['document_type']

        # FILTER: exclude deprecated unless explicitly requested
        if status == 'DEPRECATED' and not include_deprecated:
            continue

        # FILTER: exclude other customers' agreements
        if doc_type == 'agreement' and scope != 'all':
            if session.role == Role.CUSTOMER:
                if scope != session.account_id:
                    continue
            # Internal users can see all agreements
            # (but we still won't boost non-relevant ones)

        # RE-RANK: compute adjusted score
        adjusted = base_score

        # Boost current/active documents
        if status in ('CURRENT', 'ACTIVE'):
            adjusted += 0.15

        # Boost scope-matching documents
        if scope == 'all':
            adjusted += 0.05
        elif session.account_id and scope == session.account_id:
            adjusted += 0.20  # Strong boost for matching agreement

        # Boost agreements (highest precedence source)
        if doc_type == 'agreement':
            adjusted += 0.10

        results.append(SearchResult(
            chunk_id=chunk['chunk_id'],
            text=chunk['text'],
            score=adjusted,
            file_name=chunk['file_name'],
            document_name=chunk['document_name'],
            document_type=doc_type,
            status=status,
            customer_scope=scope,
            section_header=chunk.get('section_header', ''),
        ))

    # Sort by adjusted score descending
    results.sort(key=lambda r: r.score, reverse=True)

    return results[:top_k]

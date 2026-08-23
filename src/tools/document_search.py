"""Document search tool — wraps retrieval with session enforcement.

This is the tool the agent calls to search policy/agreement documents.
Access control and metadata-aware re-ranking are handled by the
underlying search module.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from src.access_control.session import Session
from src.retrieval.search import SearchResult, search


def document_search(
    query: str,
    session: Session,
    conn: sqlite3.Connection,
    faiss_index,
    chunk_ids: List[str],
    top_k: int = 5,
    include_deprecated: bool = False,
) -> Dict[str, Any]:
    """Search knowledge base documents with access control.

    Args:
        query: Natural language search query.
        session: Caller's session (enforces scope).
        conn: SQLite connection.
        faiss_index: Pre-built FAISS index.
        chunk_ids: Ordered list of chunk IDs matching the index.
        top_k: Number of results to return.
        include_deprecated: If True, include deprecated docs (for historical queries).

    Returns:
        Dict with 'results' (list of result dicts), 'count', 'query'.
    """
    results = search(
        query=query,
        session=session,
        conn=conn,
        faiss_index=faiss_index,
        chunk_ids=chunk_ids,
        top_k=top_k,
        include_deprecated=include_deprecated,
    )

    return {
        "query": query,
        "count": len(results),
        "results": [
            {
                "text": r.text,
                "score": round(r.score, 4),
                "source": r.file_name,
                "document_type": r.document_type,
                "status": r.status,
                "section": r.section_header,
            }
            for r in results
        ],
    }

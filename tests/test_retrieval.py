"""Phase E tests — Document retrieval correctness.

Tests that metadata-aware re-ranking correctly prefers current over
deprecated documents and enforces session scope on agreements.
"""

from __future__ import annotations

import os
import pytest

from src.access_control.session import create_customer_session, create_internal_session
from src.retrieval.embedder import build_index, load_index
from src.retrieval.search import search
from src.tools.document_search import document_search


@pytest.fixture(scope="session")
def faiss_artifacts(db_path, all_chunks):
    """Build FAISS index once for all retrieval tests."""
    from src.db.loader import get_connection
    conn = get_connection(db_path)
    processed_dir = os.path.join(os.path.dirname(db_path), "faiss_test")
    build_index(conn, processed_dir)
    conn.close()
    return load_index(processed_dir)


class TestMetadataReranking:
    """Re-ranking must prefer current over deprecated."""

    def test_p1_response_returns_v3_above_v2(self, db_conn, faiss_artifacts):
        """Query about P1 response times must return v3 above v2."""
        index, chunk_ids = faiss_artifacts
        session = create_internal_session()

        results = search(
            query="What is the P1 response time target?",
            session=session,
            conn=db_conn,
            faiss_index=index,
            chunk_ids=chunk_ids,
            top_k=10,
            include_deprecated=True,  # Allow both to appear for comparison
        )

        # Find positions of v3 and v2 results
        v3_positions = [i for i, r in enumerate(results) if 'v3' in r.file_name.lower()]
        v2_positions = [i for i, r in enumerate(results) if 'v2' in r.file_name.lower()]

        assert len(v3_positions) > 0, "v3 document not found in results"
        if v2_positions:
            assert min(v3_positions) < min(v2_positions), \
                f"v3 (pos {min(v3_positions)}) should rank above v2 (pos {min(v2_positions)})"

    def test_deprecated_excluded_by_default(self, db_conn, faiss_artifacts):
        """By default, deprecated docs should not appear."""
        index, chunk_ids = faiss_artifacts
        session = create_internal_session()

        results = search(
            query="What are the SLA response targets?",
            session=session,
            conn=db_conn,
            faiss_index=index,
            chunk_ids=chunk_ids,
            top_k=10,
            include_deprecated=False,
        )

        for r in results:
            assert r.status != 'DEPRECATED', \
                f"Deprecated doc '{r.file_name}' should not appear in default results"


class TestSessionScope:
    """Customer sessions must not see other accounts' agreements."""

    def test_customer_cannot_see_other_agreement(self, db_conn, faiss_artifacts):
        """A customer session should never return another account's agreement chunks."""
        index, chunk_ids = faiss_artifacts
        session = create_customer_session("ACCT-001")  # Northstar

        results = search(
            query="What are my service credit terms?",
            session=session,
            conn=db_conn,
            faiss_index=index,
            chunk_ids=chunk_ids,
            top_k=10,
        )

        for r in results:
            if r.document_type == 'agreement':
                assert r.customer_scope in ('all', 'ACCT-001'), \
                    f"Customer ACCT-001 should not see agreement for {r.customer_scope}"

    def test_internal_can_see_all_agreements(self, db_conn, faiss_artifacts):
        """Internal session can see all agreements."""
        index, chunk_ids = faiss_artifacts
        session = create_internal_session()

        results = search(
            query="customer agreement terms",
            session=session,
            conn=db_conn,
            faiss_index=index,
            chunk_ids=chunk_ids,
            top_k=10,
        )

        # Should be able to find results — internal sees everything
        assert len(results) > 0


class TestDocumentSearchTool:
    """Test the tool wrapper."""

    def test_tool_returns_structured_results(self, db_conn, faiss_artifacts):
        index, chunk_ids = faiss_artifacts
        session = create_internal_session()

        result = document_search(
            query="cancellation policy",
            session=session,
            conn=db_conn,
            faiss_index=index,
            chunk_ids=chunk_ids,
        )

        assert 'results' in result
        assert 'count' in result
        assert result['count'] > 0
        assert 'source' in result['results'][0]

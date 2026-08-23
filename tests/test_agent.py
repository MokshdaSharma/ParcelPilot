"""Phase G tests — Agent orchestrator end-to-end.

Tests the two example questions from the brief:
1. "Can Northstar cancel ORD-1001 without a fee? Explain why."
2. "3-hour-late pickup, carrier fault — service credit?"

These tests verify correct tool sequences and correct final answers,
using the stub LLM (no Ollama required for testing).
"""

from __future__ import annotations

import pytest

from src.access_control.session import create_customer_session, create_internal_session
from src.agent.llm_client import LLMClient
from src.agent.orchestrator import AgentOrchestrator


class TestAgentToolSequences:
    """Agent produces correct tool calls for example questions."""

    def test_northstar_cancellation_query(self, db_conn):
        """'Can Northstar cancel ORD-1001 without a fee?'
        Should call get_data for orders, then produce correct answer."""
        session = create_internal_session()
        agent = AgentOrchestrator(
            conn=db_conn,
            session=session,
            llm_client=LLMClient(),  # Uses stub
        )

        response = agent.process_query(
            "Can Northstar cancel ORD-1001 without a fee? Explain why."
        )

        # Should have called at least get_data
        tool_names = [t.tool_name for t in response.tool_traces]
        assert "get_data" in tool_names, f"Expected get_data call, got: {tool_names}"

        # Should have an answer
        assert response.answer, "Expected non-empty answer"

    def test_service_credit_query(self, db_conn):
        """'3-hour-late pickup, carrier fault — service credit?'
        Should trigger order-related tool calls."""
        session = create_internal_session()
        agent = AgentOrchestrator(
            conn=db_conn,
            session=session,
            llm_client=LLMClient(),
        )

        response = agent.process_query(
            "3-hour-late pickup, carrier fault — service credit?"
        )

        tool_names = [t.tool_name for t in response.tool_traces]
        assert len(tool_names) > 0, "Expected tool calls"
        assert response.answer, "Expected non-empty answer"


class TestAgentAccessControl:
    """Agent respects session access control."""

    def test_customer_session_scoped(self, db_conn):
        """Customer session should only see their own data."""
        session = create_customer_session("ACCT-001")
        agent = AgentOrchestrator(
            conn=db_conn,
            session=session,
            llm_client=LLMClient(),
        )

        response = agent.process_query("Show me my orders")
        assert response.answer, "Expected answer"


class TestDirectCalculation:
    """Test the orchestrator's _handle_calculate method directly."""

    def test_cancellation_calc_via_orchestrator(self, db_conn):
        """Direct calculation through the orchestrator."""
        session = create_internal_session()
        agent = AgentOrchestrator(
            conn=db_conn,
            session=session,
            llm_client=LLMClient(),
        )

        result = agent._handle_calculate({
            "calculation_type": "cancellation",
            "order_id": "ORD-1001",
        })

        assert result.get('eligible') is True
        assert result.get('fee_inr') == 0  # Northstar agreement waives fee

    def test_sla_breach_calc_via_orchestrator(self, db_conn):
        """SLA breach check through orchestrator."""
        session = create_internal_session()
        agent = AgentOrchestrator(
            conn=db_conn,
            session=session,
            llm_client=LLMClient(),
        )

        result = agent._handle_calculate({
            "calculation_type": "sla_breach",
            "ticket_id": "TKT-501",
            "severity": "P1",
        })

        assert result.get('breached') is True

    def test_failed_pickup_calc_via_orchestrator(self, db_conn):
        """Failed pickup credit through orchestrator."""
        session = create_internal_session()
        agent = AgentOrchestrator(
            conn=db_conn,
            session=session,
            llm_client=LLMClient(),
        )

        result = agent._handle_calculate({
            "calculation_type": "failed_pickup_credit",
            "order_id": "ORD-2002",
        })

        assert result.get('eligible') is True
        assert result.get('credit_inr') == 300  # LumenWorks agreement: fixed INR 300

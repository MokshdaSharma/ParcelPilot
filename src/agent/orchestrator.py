"""Agent orchestrator — tool-calling loop that ties everything together.

The agent's job is narrowly: call the right tools and phrase the answer.
All business logic correctness lives in the deterministic tools and
precedence engine. The LLM drafts language; it does not decide rules.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.access_control.session import Session
from src.agent.llm_client import LLMClient
from src.reliability.precedence import resolve_rules
from src.reliability.conflict_detector import detect_conflicts
from src.tools.get_data import get_data, get_snapshot_time
from src.tools.calculate import (
    check_cancellation, check_failed_pickup_credit, check_sla_breach,
)
from src.tools.actions import propose_action
from src.tools.document_search import document_search


@dataclass
class ToolTrace:
    """Record of a tool call for UI transparency."""
    tool_name: str
    arguments: Dict[str, Any]
    result_summary: str


@dataclass
class AgentResponse:
    """Complete agent response including answer, citations, and tool trace."""
    answer: str
    tool_traces: List[ToolTrace] = field(default_factory=list)
    citations: List[str] = field(default_factory=list)
    pending_action: Optional[Dict[str, Any]] = None


class AgentOrchestrator:
    """Orchestrates the tool-calling loop for the ParcelPilot AI agent.

    The orchestrator:
    1. Receives user queries
    2. Calls the LLM to decide which tools to use
    3. Executes tools with proper access control
    4. Feeds results back to the LLM for response generation
    5. Returns a structured response with citations and tool trace
    """

    SYSTEM_PROMPT = """You are ParcelPilot's AI customer support agent. You help customers and internal agents with order management, cancellation policies, service credits, and SLA tracking.

RULES:
- Always use tools to look up data — never make up order IDs, amounts, or policy details.
- When answering about cancellation fees, service credits, or SLA targets, the tool results already contain the correct, precedence-resolved answer. Present them clearly.
- If tool results mention a conflict with historical resolutions, explain the conflict transparently.
- For any state-changing action (cancellation, credit), use the propose_action tool and tell the user to confirm via the UI button.
- Always cite the source document for policy/rule answers.
- If you're unsure, say so — don't guess.

Available tools:
- get_data: Look up accounts, orders, or tickets from the database
- calculate: Check cancellation eligibility/fees, failed-pickup credits, SLA breaches
- document_search: Search policy/agreement documents
- propose_action: Propose a state-changing action (requires user confirmation)"""

    def __init__(
        self,
        conn: sqlite3.Connection,
        session: Session,
        llm_client: Optional[LLMClient] = None,
        faiss_index=None,
        chunk_ids: List[str] = None,
    ):
        self.conn = conn
        self.session = session
        self.llm = llm_client or LLMClient()
        self.faiss_index = faiss_index
        self.chunk_ids = chunk_ids or []

        # Load snapshot time once
        st_str = get_snapshot_time(conn)
        self.snapshot_time = datetime.strptime(st_str, "%Y-%m-%d %H:%M")

    def process_query(self, user_query: str) -> AgentResponse:
        """Process a user query through the tool-calling loop.

        Returns an AgentResponse with answer, tool traces, and citations.
        """
        tool_traces: List[ToolTrace] = []
        citations: List[str] = []
        pending_action = None

        # Build initial messages
        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": user_query},
        ]

        # Tool-calling loop (max 5 iterations to prevent infinite loops)
        for _ in range(5):
            response = self.llm.chat(messages, tools=self._tool_definitions())

            # Check for tool calls
            tool_calls = response.get("tool_calls", [])
            if not tool_calls:
                # LLM is done — return final response
                break

            # Execute each tool call
            for tc in tool_calls:
                func_name = tc["function"]["name"]
                func_args = tc["function"].get("arguments", {})

                result, trace = self._execute_tool(func_name, func_args)
                tool_traces.append(trace)

                # Collect citations from results
                if isinstance(result, dict):
                    src = result.get("source_document") or result.get("source")
                    if src and src not in citations:
                        citations.append(src)
                    # Check for pending action
                    if 'draft' in result:
                        pending_action = result

                # Add tool result to messages
                messages.append({
                    "role": "tool",
                    "content": json.dumps(result, default=str),
                })

        # Get final response
        answer = response.get("content", "")

        # If answer is empty but we have tool results, ask LLM to synthesize
        if not answer and tool_traces:
            response = self.llm.chat(messages)
            answer = response.get("content", "")

        return AgentResponse(
            answer=answer,
            tool_traces=tool_traces,
            citations=citations,
            pending_action=pending_action,
        )

    def _execute_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
    ) -> tuple[Any, ToolTrace]:
        """Execute a tool call and return (result, trace)."""
        try:
            if tool_name == "get_data":
                result = get_data(
                    session=self.session,
                    entity=arguments.get("entity", ""),
                    conn=self.conn,
                    record_id=arguments.get("id"),
                    account_id=arguments.get("account_id"),
                )
                summary = f"{result.get('count', 0)} {arguments.get('entity', '')} records"

            elif tool_name == "calculate":
                result = self._handle_calculate(arguments)
                summary = f"Calculation: {arguments.get('calculation_type', 'unknown')}"

            elif tool_name == "document_search":
                if self.faiss_index is not None:
                    result = document_search(
                        query=arguments.get("query", ""),
                        session=self.session,
                        conn=self.conn,
                        faiss_index=self.faiss_index,
                        chunk_ids=self.chunk_ids,
                    )
                else:
                    result = {"error": "Document search index not built yet", "results": []}
                summary = f"{result.get('count', 0)} document chunks found"

            elif tool_name == "propose_action":
                result = propose_action(
                    session=self.session,
                    action_type=arguments.get("action_type", ""),
                    details=arguments.get("details", {}),
                    snapshot_time=self.snapshot_time,
                )
                summary = f"Action proposed: {arguments.get('action_type', '')}"

            else:
                result = {"error": f"Unknown tool: {tool_name}"}
                summary = "Error: unknown tool"

        except Exception as e:
            result = {"error": str(e), "tool": tool_name}
            summary = f"Error: {str(e)[:50]}"

        trace = ToolTrace(
            tool_name=tool_name,
            arguments=arguments,
            result_summary=summary,
        )

        return result, trace

    def _handle_calculate(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Route calculation requests to the appropriate function.

        The precedence engine is called FIRST, then the calculation
        function receives the resolved rules — not raw data.
        """
        calc_type = arguments.get("calculation_type", "")
        order_id = arguments.get("order_id")
        ticket_id = arguments.get("ticket_id")

        if calc_type == "cancellation" and order_id:
            # Fetch order
            order_data = get_data(self.session, "orders", self.conn, record_id=order_id)
            if not order_data['records']:
                return {"error": f"Order not found"}
            order = order_data['records'][0]

            # Resolve rules via precedence engine
            resolved = resolve_rules("cancellation_fee", order['account_id'], self.conn)
            conflicts = detect_conflicts(resolved, order['account_id'])

            # Calculate
            result = check_cancellation(order, resolved, self.snapshot_time)
            return {
                **result.__dict__,
                "conflicts": [c.__dict__ if hasattr(c, '__dict__') else c
                              for c in [conflicts] if conflicts.conflicts_found],
            }

        elif calc_type == "failed_pickup_credit" and order_id:
            order_data = get_data(self.session, "orders", self.conn, record_id=order_id)
            if not order_data['records']:
                return {"error": f"Order not found"}
            order = order_data['records'][0]

            resolved = resolve_rules("failed_pickup_credit", order['account_id'], self.conn)
            result = check_failed_pickup_credit(order, resolved, self.snapshot_time)
            return result.__dict__

        elif calc_type == "sla_breach" and ticket_id:
            ticket_data = get_data(self.session, "tickets", self.conn, record_id=ticket_id)
            if not ticket_data['records']:
                return {"error": f"Ticket not found"}
            ticket = ticket_data['records'][0]

            acct_data = get_data(self.session, "accounts", self.conn,
                                record_id=ticket['account_id'])
            account = acct_data['records'][0] if acct_data['records'] else {}

            resolved = resolve_rules("sla_response_target", ticket['account_id'], self.conn)
            severity = arguments.get("severity", "P3")
            result = check_sla_breach(ticket, account, resolved, self.snapshot_time, severity)
            return result.__dict__

        return {"error": f"Unknown calculation type: {calc_type}"}

    def _tool_definitions(self) -> List[Dict]:
        """Tool definitions for the LLM."""
        return [
            {
                "type": "function",
                "function": {
                    "name": "get_data",
                    "description": "Look up accounts, orders, or tickets from the database",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "entity": {"type": "string", "enum": ["accounts", "orders", "tickets"]},
                            "id": {"type": "string", "description": "Optional specific record ID"},
                            "account_id": {"type": "string", "description": "Optional account filter"},
                        },
                        "required": ["entity"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "calculate",
                    "description": "Check cancellation eligibility/fees, failed-pickup credits, or SLA breaches",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "calculation_type": {
                                "type": "string",
                                "enum": ["cancellation", "failed_pickup_credit", "sla_breach"],
                            },
                            "order_id": {"type": "string"},
                            "ticket_id": {"type": "string"},
                            "severity": {"type": "string", "enum": ["P1", "P2", "P3"]},
                        },
                        "required": ["calculation_type"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "document_search",
                    "description": "Search policy and agreement documents",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Search query"},
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_action",
                    "description": "Propose a state-changing action (cancellation, credit). Requires user confirmation.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "action_type": {
                                "type": "string",
                                "enum": ["cancel_order", "issue_credit", "escalate"],
                            },
                            "details": {"type": "object", "description": "Action details"},
                        },
                        "required": ["action_type", "details"],
                    },
                },
            },
        ]

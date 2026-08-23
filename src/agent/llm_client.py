"""LLM client — interface for local Ollama model calls.

If Ollama is not available, falls back to a deterministic stub that
still exercises the full tool-calling pipeline. This ensures the
system is provably LLM-agnostic and free-tier-only.

HARD CONSTRAINT: No paid APIs. No OpenAI/Anthropic/Gemini keys.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class LLMClient:
    """Interface for LLM calls — Ollama implementation with stub fallback."""

    def __init__(self, model_name: str = "qwen2.5:7b"):
        self.model_name = model_name
        self._ollama_available = False
        self._client = None
        self._try_connect()

    def _try_connect(self) -> None:
        """Attempt to connect to local Ollama server."""
        try:
            import ollama
            # Test connection
            ollama.list()
            self._client = ollama
            self._ollama_available = True
            logger.info(f"Connected to Ollama. Using model: {self.model_name}")
        except Exception as e:
            self._ollama_available = False
            logger.warning(
                f"Ollama not available ({e}). Using deterministic stub. "
                f"Install Ollama and pull '{self.model_name}' for full LLM support."
            )

    @property
    def is_available(self) -> bool:
        """Whether a real LLM is available."""
        return self._ollama_available

    def chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """Send a chat request to the LLM.

        Args:
            messages: Chat history in OpenAI-compatible format.
            tools: Tool definitions for function calling.

        Returns:
            Dict with 'content' (text response) and optionally 'tool_calls'.
        """
        if self._ollama_available:
            return self._ollama_chat(messages, tools)
        return self._stub_chat(messages, tools)

    def _ollama_chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """Real Ollama call."""
        try:
            kwargs = {
                "model": self.model_name,
                "messages": messages,
            }
            if tools:
                kwargs["tools"] = tools

            response = self._client.chat(**kwargs)

            result = {"content": response.message.content or ""}

            # Extract tool calls if present
            if hasattr(response.message, 'tool_calls') and response.message.tool_calls:
                result["tool_calls"] = [
                    {
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        }
                    }
                    for tc in response.message.tool_calls
                ]

            return result

        except Exception as e:
            logger.error(f"Ollama call failed: {e}")
            return self._stub_chat(messages, tools)

    def _stub_chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """Deterministic stub that generates tool calls based on keyword matching.

        This stub exercises the full tool-calling pipeline without a real LLM.
        It produces reasonable tool call sequences based on the user's query.

        NOTE: This is clearly labeled as a stub. In production, replace with
        a running Ollama instance (see docs/architecture_note.md).
        """
        # Get the last user message
        user_msg = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                user_msg = msg.get("content", "").lower()
                break

        # Check if this is a follow-up after tool results
        has_tool_results = any(msg.get("role") == "tool" for msg in messages)

        if has_tool_results:
            # Synthesize a response from tool results
            return self._synthesize_response(messages)

        # Generate tool calls based on query keywords
        tool_calls = self._match_tools(user_msg)

        if tool_calls:
            return {"content": "", "tool_calls": tool_calls}

        return {
            "content": (
                "[Stub LLM] I understand your question. To provide accurate answers, "
                "I use ParcelPilot's tools to look up account data, check policies, "
                "and calculate fees. Please install Ollama with qwen2.5:7b for "
                "full conversational support."
            ),
        }

    def _match_tools(self, query: str) -> List[Dict]:
        """Match query keywords to appropriate tool calls."""
        calls = []

        if any(kw in query for kw in ["cancel", "cancellation", "fee"]):
            calls.append({
                "function": {
                    "name": "get_data",
                    "arguments": {"entity": "orders"},
                }
            })

        if any(kw in query for kw in ["credit", "pickup", "failed", "service credit"]):
            calls.append({
                "function": {
                    "name": "get_data",
                    "arguments": {"entity": "orders"},
                }
            })

        if any(kw in query for kw in ["sla", "response time", "breach", "ticket"]):
            calls.append({
                "function": {
                    "name": "get_data",
                    "arguments": {"entity": "tickets"},
                }
            })

        if any(kw in query for kw in ["policy", "agreement", "document", "rule"]):
            calls.append({
                "function": {
                    "name": "document_search",
                    "arguments": {"query": query},
                }
            })

        if any(kw in query for kw in ["account", "customer", "plan"]):
            calls.append({
                "function": {
                    "name": "get_data",
                    "arguments": {"entity": "accounts"},
                }
            })

        return calls

    def _synthesize_response(self, messages: List[Dict]) -> Dict[str, Any]:
        """Synthesize a response from tool results (stub mode)."""
        # Collect tool results
        tool_results = []
        for msg in messages:
            if msg.get("role") == "tool":
                tool_results.append(msg.get("content", ""))

        combined = "\n".join(tool_results)

        return {
            "content": (
                f"[Stub LLM] Based on the tool results:\n\n{combined[:1000]}\n\n"
                "Note: Install Ollama with qwen2.5:7b for natural language responses."
            ),
        }

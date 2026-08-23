# ParcelPilot AI Agent — AI Tool Usage & Integration Note

This document explains how the local LLM interacts with the deterministic tool suite, details tool parameters, and describes security boundaries.

## 1. Security & Session Binding

The LLM is treated as an untrusted client. It is **never** given access to or asked to supply the `session` identity object directly.
1. The **Streamlit UI** maintains the user's logged-in persona/session.
2. The **Agent Orchestrator** ([orchestrator.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/agent/orchestrator.py)) wraps all tool calls.
3. When the LLM decides to call a tool, the orchestrator intercepts the call and **implicitly binds the session object** server-side:
   ```python
   # The orchestrator injects self.session into get_data, document_search, and propose_action
   result = get_data(session=self.session, entity=arguments["entity"], ...)
   ```
4. If a customer-role session attempts to pass an explicit `account_id` argument to target another account's records, `get_data` silently overrides it with `session.account_id`.

---

## 2. Tool Directory & Schemas

The agent has access to 4 distinct tools:

### `get_data`
Queries the SQLite database for structured data.
* **Arguments:**
  * `entity` (string, required): one of `["accounts", "orders", "tickets"]`
  * `id` (string, optional): specific record ID (e.g., `ORD-1001`)
  * `account_id` (string, optional): filter by account ID (ignored for customer roles)

### `calculate`
Performs business computations using resolved rules.
* **Arguments:**
  * `calculation_type` (string, required): one of `["cancellation", "failed_pickup_credit", "sla_breach"]`
  * `order_id` (string, optional): required for `cancellation` and `failed_pickup_credit`
  * `ticket_id` (string, optional): required for `sla_breach`
  * `severity` (string, optional): severity level `["P1", "P2", "P3"]` for `sla_breach`

### `document_search`
Performs vector search over knowledge base PDF chunks.
* **Arguments:**
  * `query` (string, required): natural language search query.
* **Metadata Re-ranking:** Excludes deprecated docs and matching-scope agreements. Boosts active and scope-specific contracts.

### `propose_action`
Proposes a write action, returning a draft and a confirmation token.
* **Arguments:**
  * `action_type` (string, required): one of `["cancel_order", "issue_credit", "escalate"]`
  * `details` (object, required): action-specific fields (e.g., `{"order_id": "ORD-1001"}` or `{"credit_amount_inr": 300}`)

---

## 3. Two-Phase Write Safety

No action is allowed to write directly to the database during LLM execution:
1. `propose_action` creates a pending draft stored in memory and generates a cryptographically secure, random `confirmation_token` and `draft_id`.
2. The orchestrator returns only the draft metadata (minus the token) to the LLM.
3. The `confirmation_token` is routed directly to the **Streamlit UI state**.
4. The write is executed *only* when the user clicks the UI's **Confirm** button, passing the token back to `confirm_action(draft_id, token)`.
5. This prevents prompt injections or lexical parsing of chat text (like "yes") from triggering writes.

---

## 4. Robust Error Handling

All tools wrap exceptions and return structured JSON error responses rather than throwing uncaught exceptions. Example:
```json
{
  "error": "Order 'ORD-9999' not found",
  "records": [],
  "count": 0
}
```
This enables the LLM to gracefully report issues to the user (e.g., "I couldn't locate that order number in our records") rather than crashing the interface.

# ParcelPilot Support AI Agent — Prompt & Review Notes

This file contains the instructions for the ParcelPilot AI Agent implementation and the audit trail of Phase-by-Phase Review Notes.

---

## 1. Project Instructions Summary

Senior AI engineer task: Implement the ParcelPilot Customer Support AI Agent assessment bottom-up (ingestion -> tools -> reliability -> agent -> UI -> docs) with hard constraints:
* No paid APIs/services. Local Ollama or deterministic stubs.
* No hard-coded example IDs in `src/` (all logic driven by fields).
* Access control enforced at the tool/data layer, not prompting.
* No state changes without explicit UI confirmation token.
* Precedence logic is deterministic Python, not LLM judgment.
* All time calculations use snapshot time (2026-08-16 11:00), not real wall-clock.

---

## 2. Review Notes

### ## Review Notes — Phase A
* **What was checked:**
  * Row counts for Excel ingestion: accounts (4), orders (6), tickets (7) matches source workbook.
  * PDF parser metadata extraction: Document names, types, statuses,scopes, and effective dates correctly extracted from first 3 lines/headers of the 6 PDFs.
  * Snapshot timestamp parsed and round-tripped from the database.
  * Correctness of contract file references.
* **Issues fixed:**
  * Fixed document type inference ordering to prevent false `agreement` matches in `cancellation_sop` and `support_policy_v3` when those files contained the word "agreement" in their body text. Checked first 3 lines specifically.
* **Result:** All Phase A tests passed.

### ## Review Notes — Phase B
* **What was checked:**
  * Session object pydantic schema for immutability and role/account constraints.
  * Access control enforcement inside `get_data`.
  * Silently overriding external `account_id` with `session.account_id` when the session role is `customer`.
* **Issues fixed:** None. Access control logic worked correctly in the first pass.
* **Result:** All Phase B tests passed.

### ## Review Notes — Phase C
* **What was checked:**
  * Pure functions inside `calculate.py` for order cancellation eligibility, failed pickup credit eligibility/amount, and SLA breach targets.
  * Hand-computed calculations matching every order in the Excel dataset (e.g., ORD-1001, ORD-1002, ORD-2001, ORD-2002, ORD-3001, ORD-4001).
* **Issues fixed:** Corrected target parsing to accurately represent business days and business hours in minutes.
* **Result:** All Phase C tests passed.

### ## Review Notes — Phase D
* **What was checked:**
  * Clause-level override logic inside `precedence.py` (e.g. Northstar cancellation overrides SOP defaults, but Northstar failed pickup credit amount reverts to SOP defaults with a monthly cap).
  * Conflict detection flagging incorrect historical resolutions (TKT-450 and TKT-451).
* **Issues fixed:** Verified that historical resolutions are returned only as context warnings, not as policy authority.
* **Result:** All Phase D tests passed.

### ## Review Notes — Phase E
* **What was checked:**
  * Embeddings generation via `all-MiniLM-L6-v2`.
  * Cosine similarity scoring via L2-normalized FAISS Inner Product index.
  * Metadata re-ranking preferring v3 over v2 and enforcing customer scope boundaries.
* **Issues fixed:** Resolved numpy deprecation warnings during FAISS module loading.
* **Result:** All Phase E tests passed.

### ## Review Notes — Phase F
* **What was checked:**
  * Two-phase cancel order and credit actions.
  * Cryptographic random confirmation token generation restricted to the UI context.
  * Manager approval required flag for credits > INR 1,000.
* **Issues fixed:** Ensured that the token is omitted from the agent's response draft block so the LLM cannot guess or confirm actions.
* **Result:** All Phase F tests passed.

### ## Review Notes — Phase G
* **What was checked:**
  * Tool-calling orchestrator loop and system prompt behavior.
  * real/stub LLM client connection and fallback mode.
  * Retrieval search tool trace logging for visual display.
* **Issues fixed:** Bound database connection and session parameter inside the loop to ensure customer-scoped execution.
* **Result:** All Phase G tests passed.

### ## Review Notes — Phase H
* **What was checked:**
  * Streamlit app persona selection and chat UI layout.
  * Expanded tool traces and citation blocks.
  * Confirmation/cancel action control state rendering.
  * Separate internal dashboard containing rule-based views (SLA breaches, P1/security flags, known issue clusters).
* **Issues fixed:** 
  * Added `check_same_thread=False` to `sqlite3.connect` to resolve Streamlit's multi-threaded session access issues.
  * Wrapped `st.set_page_config` in a try-except block to handle StreamlitAPIException crashes during page navigation.
  * Renamed subpage to `internal_dashboard.py` to prevent module namespace conflicts with `src/dashboard`.
* **Result:** UI verified and working successfully.

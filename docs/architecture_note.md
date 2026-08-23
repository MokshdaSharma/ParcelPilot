# ParcelPilot AI Agent — Technical Architecture Note

This document outlines the technical design, data flow, and components of the ParcelPilot Customer Support AI Agent.

## System Architecture

The system is designed bottom-up with a strict separation of concerns, dividing deterministic business rules and security policies from the LLM’s text generation.

```mermaid
graph TD
    A[Excel + PDF Source Data] -->|setup_db.py| B[(SQLite Database)]
    A -->|setup_db.py| C[FAISS Index]
    UI[Streamlit App] -->|Session Identity| AC[Access Control Layer]
    UI -->|Query| Agent[Agent Orchestrator]
    Agent -->|1. Decide Tool Calls| LLM[LLM Client / Ollama]
    Agent -->|2. Run Tool| Tools[Tools API]
    Tools -->|Query with Session| AC
    AC -->|Filter/Override| B
    AC -->|Search & Re-rank| C
    Tools -->|Resolve Rules| Precedence[Precedence Engine]
    Tools -->|Pure Calculation| Calc[Calculation Tools]
    Tools -->|Propose Action| Actions[Action Manager]
    Actions -.->|Token| UI
    UI -->|Confirm Button with Token| Actions
    Actions -->|Mock Write| B
```

## Core Components

### 1. Ingestion Layer
* **Excel Loader** ([excel_loader.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/ingest/excel_loader.py)): Parses accounts, orders, tickets, and reads the canonical dataset snapshot time from the `README` sheet into memory.
* **PDF Parser** ([pdf_parser.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/ingest/pdf_parser.py)): Extracts text using PyMuPDF and parses metadata (document type, customer scope, status, effective date) directly from the headers.
* **DB Loader** ([loader.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/db/loader.py)): Populates SQLite tables (`accounts`, `orders`, `tickets`, `document_chunks`, `meta`, `actions`) in an idempotent manner.

### 2. Retrieval Layer
* **Embedder** ([embedder.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/retrieval/embedder.py)): Embeds text chunks via `all-MiniLM-L6-v2` locally and constructs a FAISS L2-normalized Inner Product index for cosine similarity.
* **Search & Re-Rank** ([search.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/retrieval/search.py)): Filters and boosts retrieved chunks. It automatically excludes deprecated documents and other customers' agreements. It also boosts active contracts and scope-matching files to prefer current over deprecated content.

### 3. Access Control & Session Layer
* **Session Model** ([session.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/access_control/session.py)): Holds the `Session` identity (role: `customer` or `internal`, and `account_id`).
* **Enforcement** ([get_data.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/tools/get_data.py)): Silence-overwrites any LLM-supplied `account_id` with `session.account_id` if the session role is `customer`. Security is enforced at the tool boundary, not by prompts.

### 4. Reliability & Precedence Engine
* **Precedence Engine** ([precedence.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/reliability/precedence.py)): Uses deterministic Python rules to select the winning policy: `agreement` -> `SOP/policy` -> `product_doc`. Clause-level resolution is implemented (e.g. Northstar uses agreement for cancellation, but SOP defaults for credit amount).
* **Conflict Detector** ([conflict_detector.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/reliability/conflict_detector.py)): Identifies when closed ticket historical resolutions contradict current rules (e.g., TKT-450 and TKT-451) and flags them for warning annotations.

### 5. Calculation Layer
* **Calculation Tools** ([calculate.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/tools/calculate.py)): Pure Python functions for cancellation eligibility/fees, failed-pickup credit amounts, and SLA response targets. Time calculations thread the snapshot time (retrieved from `meta` table) and never use `datetime.now()`.

### 6. Action Safety Layer
* **Two-Phase Action manager** ([actions.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/tools/actions.py)): Proposing an action generates a cryptographically random token returned only to the UI context. Write operations require presenting the correct token.

### 7. Orchestration & LLM Client
* **LLM Client** ([llm_client.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/agent/llm_client.py)): Integrates with local Ollama (`qwen2.5:7b` or `llama3.1:8b`). Falls back to a deterministic keyword-based stub when Ollama is offline.
* **Orchestrator** ([orchestrator.py](file:///c:/Users/Mokshda%20Sharma/Desktop/My%20Projects/ParcelPilot/ParcelPilot/parcelpilot-ai-agent/src/agent/orchestrator.py)): Drives the tool calling loop. The LLM only maps user intents to tool calls and phrases response drafts, keeping business logic strictly decoupled.

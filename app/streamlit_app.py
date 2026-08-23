"""ParcelPilot AI Agent — Streamlit Chat UI.

Main application with persona picker, chat interface with tool traces,
and confirm/cancel buttons for pending action drafts.
"""

import os
import sys
import json
import sqlite3
from datetime import datetime

import streamlit as st

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from src.access_control.session import (
    Session, Role, create_customer_session, create_internal_session,
)
from src.agent.llm_client import LLMClient
from src.agent.orchestrator import AgentOrchestrator
from src.db.loader import get_db_path, get_connection
from src.tools.actions import confirm_action, cancel_draft, get_pending_drafts, clear_all_drafts
from src.tools.get_data import get_snapshot_time


# ── Page Config ──────────────────────────────────────────────────────────
try:
    st.set_page_config(
        page_title="ParcelPilot AI Agent",
        page_icon="📦",
        layout="wide",
        initial_sidebar_state="expanded",
    )
except st.errors.StreamlitAPIException:
    pass

# ── Custom CSS ───────────────────────────────────────────────────────────
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

    * { font-family: 'Inter', sans-serif; }

    .stApp {
        background: linear-gradient(135deg, #0f0f23 0%, #1a1a3e 50%, #0f0f23 100%);
    }

    .main-header {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        font-size: 2rem;
        font-weight: 700;
        margin-bottom: 0;
    }

    .sub-header {
        color: #a0a0c0;
        font-size: 0.9rem;
        margin-top: -10px;
    }

    .tool-trace {
        background: rgba(102, 126, 234, 0.1);
        border-left: 3px solid #667eea;
        padding: 8px 12px;
        margin: 4px 0;
        border-radius: 0 6px 6px 0;
        font-size: 0.85rem;
    }

    .tool-name { color: #667eea; font-weight: 600; }
    .tool-result { color: #a0a0c0; }

    .citation {
        background: rgba(118, 75, 162, 0.15);
        border: 1px solid rgba(118, 75, 162, 0.3);
        padding: 4px 8px;
        border-radius: 4px;
        font-size: 0.8rem;
        display: inline-block;
        margin: 2px;
    }

    .pending-action {
        background: rgba(255, 193, 7, 0.1);
        border: 1px solid rgba(255, 193, 7, 0.4);
        padding: 12px;
        border-radius: 8px;
        margin: 8px 0;
    }

    .status-badge {
        padding: 2px 8px;
        border-radius: 12px;
        font-size: 0.75rem;
        font-weight: 600;
    }

    .badge-breach { background: #ff4757; color: white; }
    .badge-ok { background: #2ed573; color: white; }
    .badge-warning { background: #ffa502; color: white; }

    div[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #1a1a3e 0%, #0f0f23 100%);
    }

    .snapshot-info {
        background: rgba(46, 213, 115, 0.1);
        border: 1px solid rgba(46, 213, 115, 0.3);
        padding: 8px 12px;
        border-radius: 6px;
        font-size: 0.8rem;
        color: #2ed573;
    }
</style>
""", unsafe_allow_html=True)


def init_session_state():
    """Initialize Streamlit session state."""
    if 'messages' not in st.session_state:
        st.session_state.messages = []
    if 'session' not in st.session_state:
        st.session_state.session = None
    if 'agent' not in st.session_state:
        st.session_state.agent = None
    if 'pending_tokens' not in st.session_state:
        st.session_state.pending_tokens = {}  # draft_id → token


def get_db():
    """Get database connection (cached)."""
    db_path = get_db_path(os.path.join(PROJECT_ROOT, "data", "processed"))
    return get_connection(db_path)


def setup_agent(session: Session):
    """Set up the agent orchestrator for the given session."""
    conn = get_db()
    llm = LLMClient()

    # Try to load FAISS index
    faiss_index = None
    chunk_ids = []
    processed_dir = os.path.join(PROJECT_ROOT, "data", "processed")
    try:
        from src.retrieval.embedder import load_index
        faiss_index, chunk_ids = load_index(processed_dir)
    except Exception:
        pass  # Index not built yet — search will be unavailable

    return AgentOrchestrator(
        conn=conn,
        session=session,
        llm_client=llm,
        faiss_index=faiss_index,
        chunk_ids=chunk_ids,
    )


def render_sidebar():
    """Render the sidebar with persona picker and info."""
    with st.sidebar:
        st.markdown('<p class="main-header">📦 ParcelPilot</p>', unsafe_allow_html=True)
        st.markdown('<p class="sub-header">AI Customer Support Agent</p>', unsafe_allow_html=True)

        st.divider()

        # Persona picker
        st.markdown("### 👤 Select Persona")

        persona = st.selectbox(
            "Login as:",
            options=[
                "Internal Agent",
                "Northstar Logistics (ACCT-001)",
                "LumenWorks (ACCT-002)",
                "Beacon Retail (ACCT-003)",
                "Axis Labs (ACCT-004)",
            ],
            key="persona_select",
        )

        if st.button("🔑 Start Session", use_container_width=True, type="primary"):
            if persona == "Internal Agent":
                st.session_state.session = create_internal_session("support_agent")
            elif "ACCT-001" in persona:
                st.session_state.session = create_customer_session("ACCT-001", "Northstar User")
            elif "ACCT-002" in persona:
                st.session_state.session = create_customer_session("ACCT-002", "LumenWorks User")
            elif "ACCT-003" in persona:
                st.session_state.session = create_customer_session("ACCT-003", "Beacon User")
            elif "ACCT-004" in persona:
                st.session_state.session = create_customer_session("ACCT-004", "Axis User")

            st.session_state.agent = setup_agent(st.session_state.session)
            st.session_state.messages = []
            st.session_state.pending_tokens = {}
            st.rerun()

        if st.session_state.session:
            st.divider()
            s = st.session_state.session
            st.markdown(f"**Role:** `{s.role.value}`")
            if s.account_id:
                st.markdown(f"**Account:** `{s.account_id}`")
            st.markdown(f"**User:** {s.user_name}")

            # Snapshot time
            try:
                conn = get_db()
                snap = get_snapshot_time(conn)
                st.markdown(
                    f'<div class="snapshot-info">🕐 Dataset snapshot: {snap}</div>',
                    unsafe_allow_html=True,
                )
            except Exception:
                pass

            st.divider()
            if st.button("🔄 Reset Chat", use_container_width=True):
                st.session_state.messages = []
                st.session_state.pending_tokens = {}
                clear_all_drafts()
                st.rerun()

        # LLM Status
        st.divider()
        llm = LLMClient()
        if llm.is_available:
            st.success(f"🟢 Ollama: {llm.model_name}")
        else:
            st.warning("🟡 Ollama offline — using stub LLM")


def render_tool_traces(traces):
    """Render tool traces in an expandable section."""
    if not traces:
        return

    with st.expander("🔧 Tool Trace", expanded=False):
        for trace in traces:
            st.markdown(
                f'<div class="tool-trace">'
                f'<span class="tool-name">⚡ {trace.tool_name}</span> '
                f'<span class="tool-result">→ {trace.result_summary}</span>'
                f'</div>',
                unsafe_allow_html=True,
            )
            if trace.arguments:
                st.json(trace.arguments)


def render_citations(citations):
    """Render source citations."""
    if not citations:
        return

    html = "📚 Sources: "
    for c in citations:
        html += f'<span class="citation">{c}</span> '
    st.markdown(html, unsafe_allow_html=True)


def render_pending_actions():
    """Render confirm/cancel buttons for pending action drafts."""
    pending = get_pending_drafts()
    if not pending:
        return

    for draft in pending:
        draft_id = draft['draft_id']
        token = st.session_state.pending_tokens.get(draft_id)

        if not token:
            continue

        st.markdown(
            f'<div class="pending-action">'
            f'⚠️ <strong>Pending Action:</strong> {draft["action_type"]}<br>'
            f'Details: {json.dumps(draft.get("details", {}))}<br>'
            f'{"🔒 Requires Manager Approval" if draft.get("requires_manager_approval") else ""}'
            f'</div>',
            unsafe_allow_html=True,
        )

        col1, col2 = st.columns(2)
        with col1:
            if st.button("✅ Confirm", key=f"confirm_{draft_id}", type="primary"):
                conn = get_db()
                snap_str = get_snapshot_time(conn)
                snap_dt = datetime.strptime(snap_str, "%Y-%m-%d %H:%M")
                result = confirm_action(draft_id, token, conn, snap_dt)
                if result['success']:
                    st.success(f"Action executed: {result.get('action_id', '')}")
                    del st.session_state.pending_tokens[draft_id]
                    st.rerun()
                else:
                    st.error(result.get('error', 'Failed'))

        with col2:
            if st.button("❌ Cancel", key=f"cancel_{draft_id}"):
                cancel_draft(draft_id)
                if draft_id in st.session_state.pending_tokens:
                    del st.session_state.pending_tokens[draft_id]
                st.info("Action cancelled.")
                st.rerun()


def main():
    """Main application entry point."""
    init_session_state()
    render_sidebar()

    # Main content area
    if not st.session_state.session:
        # Welcome screen
        st.markdown('<h1 class="main-header">Welcome to ParcelPilot AI Agent</h1>',
                    unsafe_allow_html=True)
        st.markdown(
            '<p class="sub-header">'
            'Select a persona from the sidebar to start a support session.'
            '</p>',
            unsafe_allow_html=True,
        )

        # Feature cards
        cols = st.columns(3)
        with cols[0]:
            st.markdown("### 🔍 Smart Lookup")
            st.markdown("Query orders, tickets, and account data with automatic access control.")
        with cols[1]:
            st.markdown("### 📋 Policy Engine")
            st.markdown("Deterministic precedence resolution across agreements, SOPs, and policies.")
        with cols[2]:
            st.markdown("### 🛡️ Safe Actions")
            st.markdown("Two-phase confirm/cancel for all state-changing operations.")
        return

    # Chat interface
    st.markdown(
        f'<h2 class="main-header">💬 Support Chat — {st.session_state.session.user_name}</h2>',
        unsafe_allow_html=True,
    )

    # Display chat history
    for msg in st.session_state.messages:
        role = msg["role"]
        with st.chat_message(role):
            st.markdown(msg["content"])
            if 'tool_traces' in msg:
                render_tool_traces(msg['tool_traces'])
            if 'citations' in msg:
                render_citations(msg['citations'])

    # Render pending actions
    render_pending_actions()

    # Chat input
    if prompt := st.chat_input("Ask a question about orders, policies, or tickets..."):
        # Display user message
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        # Get agent response
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                agent = st.session_state.agent
                response = agent.process_query(prompt)

            st.markdown(response.answer)
            render_tool_traces(response.tool_traces)
            render_citations(response.citations)

            # Handle pending action
            if response.pending_action:
                draft = response.pending_action.get('draft', {})
                token = response.pending_action.get('ui_token')
                if draft and token:
                    st.session_state.pending_tokens[draft['draft_id']] = token

        # Save to history
        st.session_state.messages.append({
            "role": "assistant",
            "content": response.answer,
            "tool_traces": response.tool_traces,
            "citations": response.citations,
        })

        st.rerun()


if __name__ == "__main__":
    main()

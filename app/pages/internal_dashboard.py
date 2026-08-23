"""Internal Dashboard — proactive issue detection views.

This is a separate Streamlit page (internal-only) that shows:
- SLA risk detection
- Known-issue clustering
- P1/security flags
"""

import os
import sys
from datetime import datetime

import streamlit as st

PROJECT_ROOT = os.getcwd()
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.db.loader import get_db_path, get_connection
from src.tools.get_data import get_snapshot_time
from src.dashboard.proactive_detection import get_dashboard_data
from src.access_control.session import Role


try:
    st.set_page_config(
        page_title="ParcelPilot Internal Dashboard",
        page_icon="📊",
        layout="wide",
    )
except st.errors.StreamlitAPIException:
    pass

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');
    * { font-family: 'Inter', sans-serif; }
    .stApp {
        background: linear-gradient(135deg, #0f0f23 0%, #1a1a3e 50%, #0f0f23 100%);
    }
    .metric-card {
        background: rgba(255,255,255,0.05);
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 12px;
        padding: 20px;
        text-align: center;
    }
    .metric-value {
        font-size: 2.5rem;
        font-weight: 700;
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }
    .metric-label { color: #a0a0c0; font-size: 0.9rem; }
    .risk-high { border-left: 4px solid #ff4757; }
    .risk-medium { border-left: 4px solid #ffa502; }
    .risk-low { border-left: 4px solid #2ed573; }
</style>
""", unsafe_allow_html=True)


def main():
    # Enforce role access control: Internal support agent only
    if 'session' not in st.session_state or st.session_state.session is None:
        st.error("🔒 Access Denied: Please log in first by selecting a persona on the home page.")
        return

    session = st.session_state.session
    if session.role != Role.INTERNAL:
        st.error("🔒 Access Denied: This dashboard is reserved for internal support staff only.")
        return

    st.markdown("# 📊 Internal Dashboard — Proactive Issue Detection")
    st.markdown("*Internal use only. All times reference the dataset snapshot.*")

    # Connect and load data
    try:
        processed_dir = os.path.join(PROJECT_ROOT, "data", "processed")
        db_path = get_db_path(processed_dir)
        conn = get_connection(db_path)
        snap_str = get_snapshot_time(conn)
        snapshot_time = datetime.strptime(snap_str, "%Y-%m-%d %H:%M")

        st.info(f"🕐 Dataset snapshot: **{snap_str}** (Asia/Kolkata)")

        data = get_dashboard_data(conn, snapshot_time)
    except Exception as e:
        st.error(f"Database not initialized. Run the setup script first. Error: {e}")
        return

    # ── Metrics ────────────────────────────────────────────────────
    cols = st.columns(4)
    breached = sum(1 for r in data.sla_risks if r.breached)
    with cols[0]:
        st.metric("🚨 SLA Breaches", breached)
    with cols[1]:
        st.metric("⚠️ SLA At Risk", len(data.sla_risks) - breached)
    with cols[2]:
        st.metric("🔗 Known Issue Matches", sum(len(c.matching_tickets) for c in data.known_issue_clusters))
    with cols[3]:
        st.metric("🔴 P1/Security Flags", len(data.priority_flags))

    st.divider()

    # ── P1 / Security Flags ───────────────────────────────────────
    st.markdown("## 🔴 Priority Flags (P1 / Security)")
    if data.priority_flags:
        for flag in data.priority_flags:
            severity_color = "🔴" if "security" in flag.flag_type else "🟠"
            with st.container():
                col1, col2, col3 = st.columns([1, 3, 1])
                with col1:
                    st.markdown(f"**{flag.ticket_id}**")
                    st.markdown(f"{severity_color} `{flag.flag_type.upper()}`")
                with col2:
                    st.markdown(f"**{flag.subject}**")
                    st.markdown(f"Account: {flag.account_name} ({flag.account_id})")
                with col3:
                    elapsed_h = flag.elapsed_minutes / 60
                    st.markdown(f"**{elapsed_h:.1f}h** elapsed")
                    st.markdown(f"Created: {flag.created_at}")
                st.divider()
    else:
        st.success("No P1/security flags currently active.")

    # ── SLA Risk ──────────────────────────────────────────────────
    st.markdown("## ⏰ SLA Risk Monitor")
    if data.sla_risks:
        for risk in data.sla_risks:
            status_emoji = "🔴" if risk.breached else "🟡"
            status_text = "BREACHED" if risk.breached else "AT RISK"

            with st.container():
                col1, col2, col3, col4 = st.columns([1, 2, 1, 1])
                with col1:
                    st.markdown(f"**{risk.ticket_id}**")
                    st.markdown(f"{status_emoji} {status_text}")
                with col2:
                    st.markdown(f"**{risk.subject}**")
                    st.markdown(f"{risk.account_name} ({risk.plan})")
                with col3:
                    st.markdown(f"**{risk.severity}** target: {risk.target}")
                with col4:
                    st.markdown(f"**{risk.elapsed_minutes:.0f} min** elapsed")
                st.divider()
    else:
        st.success("No SLA risks detected.")

    # ── Known Issue Clusters ──────────────────────────────────────
    st.markdown("## 🔗 Known Issue Clusters")
    if data.known_issue_clusters:
        for cluster in data.known_issue_clusters:
            with st.expander(
                f"📌 {cluster.issue_id}: {cluster.issue_title} "
                f"({len(cluster.matching_tickets)} tickets)",
                expanded=True,
            ):
                st.info(cluster.recommendation)
                for ticket in cluster.matching_tickets:
                    st.markdown(
                        f"- **{ticket['ticket_id']}** ({ticket['account_id']}): "
                        f"{ticket['subject']}"
                    )
    else:
        st.success("No tickets matching known issues.")

    conn.close()


if __name__ == "__main__":
    main()

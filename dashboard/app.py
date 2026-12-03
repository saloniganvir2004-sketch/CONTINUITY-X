"""CONTINUITY-X Enterprise Operational Continuity Dashboard (12 Modules)."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.models import EntityType, PriorityLevel
from dashboard.client import DashboardBackend
from dashboard.styles import CUSTOM_CSS
from simulations.scenarios import SCENARIO_CATALOG

st.set_page_config(
    page_title="CONTINUITY-X | Operational Continuity Command Center",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


@st.cache_resource
def get_backend() -> DashboardBackend:
    return DashboardBackend()


backend = get_backend()

PAGES = [
    "1. Operational Command Center",
    "2. Infrastructure Health",
    "3. Edge Continuity Monitor",
    "4. Transaction Synchronization",
    "5. Failure Detection",
    "6. Failover Control",
    "7. Disaster Recovery Center",
    "8. Backup & Restore Management",
    "9. Terraform Infrastructure Explorer",
    "10. Security & IAM Observatory",
    "11. Failure Simulation Laboratory",
    "12. Performance & Reliability Analytics",
]

with st.sidebar:
    st.markdown("### 🛡️ CONTINUITY-X")
    st.caption("Autonomous Cloud Continuity & DR v1.0")
    selected_page = st.radio("Navigation", PAGES, label_visibility="collapsed")
    st.divider()
    overview_sidebar = backend.get_system_overview()
    mode_label = overview_sidebar["edge_summary"]["operational_mode"]
    st.markdown(f"**Facility:** `{overview_sidebar['facility_id']}`")
    st.markdown(f"**Failover State:** `{overview_sidebar['failover_state']}`")
    st.markdown(f"**Edge Mode:** `{mode_label}`")
    st.markdown(f"**Cloud Mode:** `{overview_sidebar['aws_configuration']['cloud_mode']}`")
    if st.button("🔄 Refresh Telemetry", use_container_width=True):
        st.rerun()

overview = overview_sidebar
health = overview["health"]
edge = overview["edge_summary"]
obs = overview["observability"]
consistency = overview["consistency"]
decision = overview["intelligent_recovery"]
faults = overview["fault_state"]
aws_cfg = overview["aws_configuration"]

st.markdown(
    f"""
<div class="cx-header">
  <div class="cx-title">CONTINUITY-X — {selected_page}</div>
  <div class="cx-subtitle">{overview["facility_name"]} ({overview["facility_id"]}) · Real Local Persistence & Reproducible Fault Engineering</div>
</div>
""",
    unsafe_allow_html=True,
)

if aws_cfg["cloud_mode"] == "local_emulated":
    st.markdown(
        '<div class="cx-banner-local">ℹ️ <strong>Local-First Emulated Cloud Plane:</strong> '
        "Operating against persistent SQLite WAL stores, local encrypted backup vault, and simulated S3/SQS directories. "
        "AWS Terraform templates are validated locally; no live AWS resources are claimed or billed.</div>",
        unsafe_allow_html=True,
    )


def render_kpi(col, label: str, value: str) -> None:
    col.markdown(
        f'<div class="cx-kpi"><div class="cx-kpi-label">{label}</div>'
        f'<div class="cx-kpi-value">{value}</div></div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# PAGE 1: Operational Command Center
# ---------------------------------------------------------------------------
if selected_page == PAGES[0]:
    c1, c2, c3, c4, c5 = st.columns(5)
    render_kpi(c1, "System Health", health["overall_status"])
    render_kpi(c2, "Availability", f"{obs['availability_pct']}%")
    render_kpi(c3, "Total Transactions", str(edge["total_transactions"]))
    render_kpi(c4, "Pending Sync Queue", str(edge["pending_sync_queue"]))
    render_kpi(c5, "Consistency", "VERIFIED" if consistency["consistent"] else "MISMATCH")

    st.markdown("#### Quick Operational Actions")
    ac1, ac2, ac3, ac4 = st.columns(4)
    if ac1.button("➕ Submit Synthetic Patient Intake", use_container_width=True):
        idx = edge["total_transactions"] + 1
        res = backend.create_transaction(
            "patient_intake",
            f"SYN-PAT-{idx:04d}",
            {"synthetic": True, "patient_alias": f"DEMO-{idx:04d}", "triage": "urgent"},
            priority="high",
        )
        st.success(
            f"Accepted {res['transaction_id']} ({'OFFLINE' if res['accepted_offline'] else 'ONLINE'})"
        )
        st.rerun()

    if ac2.button("🔁 Synchronize Pending Queue", use_container_width=True):
        res = backend.run_sync()
        st.info(res["message"])
        st.rerun()

    if ac3.button("💾 Create Encrypted Backup", use_container_width=True):
        bkp = backend.create_backup(encrypt=True)
        st.success(f"Created {bkp['backup_id']} ({bkp['size_bytes']} bytes)")
        st.rerun()

    if ac4.button("🧹 Clear All Injected Faults", use_container_width=True):
        backend.reset_faults()
        st.success("All fault flags cleared.")
        st.rerun()

    col_left, col_right = st.columns([1.3, 1.0])
    with col_left:
        st.markdown("#### Component Readiness Matrix")
        comp_df = pd.DataFrame(health["components"])
        st.dataframe(
            comp_df[["component", "status", "latency_ms", "consecutive_failures", "detail"]],
            use_container_width=True,
            hide_index=True,
        )
    with col_right:
        st.markdown("#### Intelligent Recovery Recommendation")
        st.info(
            f"**Action:** `{decision['recommended_action']}`\n\n"
            f"**Category:** `{decision['failure_category']}` | **Data Loss Risk:** `{decision['data_loss_risk']}` | "
            f"**Human Approval Needed:** `{decision['requires_human_approval']}` | "
            f"**Anomaly Trend Score:** `{decision['anomaly_trend_score']}`"
        )
        for r in decision["reasoning"]:
            st.markdown(f"- {r}")

# ---------------------------------------------------------------------------
# PAGE 2: Infrastructure Health
# ---------------------------------------------------------------------------
elif selected_page == PAGES[1]:
    c1, c2, c3, c4 = st.columns(4)
    render_kpi(c1, "Cloud Reachable", str(health["cloud_reachable"]))
    render_kpi(c2, "Edge Operational", str(health["edge_operational"]))
    render_kpi(c3, "API Latency", f"{health['api_latency_ms']} ms")
    render_kpi(c4, "Sync Lag", f"{health['sync_lag_seconds']} s")

    history = backend.container.observability.get_health_history(limit=40)
    if history:
        hdf = pd.DataFrame(history)
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=hdf["recorded_at"],
                y=hdf["api_latency_ms"],
                name="API Latency (ms)",
                line={"color": "#38BDF8"},
            )
        )
        fig.add_trace(
            go.Bar(
                x=hdf["recorded_at"],
                y=hdf["queue_depth"],
                name="Queue Depth",
                marker_color="#F59E0B",
                opacity=0.5,
            )
        )
        fig.update_layout(
            template="plotly_dark",
            paper_bgcolor="#0F172A",
            plot_bgcolor="#0F172A",
            height=360,
            title="Live Telemetry Timeline",
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No historical snapshots yet.")

    st.markdown("#### Active Fault Flags")
    st.json(faults)

# ---------------------------------------------------------------------------
# PAGE 3: Edge Continuity Monitor
# ---------------------------------------------------------------------------
elif selected_page == PAGES[2]:
    c1, c2, c3, c4 = st.columns(4)
    render_kpi(c1, "Edge DB Healthy", str(edge["edge_db_healthy"]))
    render_kpi(c2, "Operational Mode", edge["operational_mode"])
    render_kpi(c3, "Offline Accepted", str(edge["offline_accepted_transactions"]))
    render_kpi(c4, "Synced to Cloud", str(edge["synced_transactions"]))

    with st.form("edge_tx_form"):
        st.markdown("#### Submit Synthetic Clinical Transaction (Works Online or Offline)")
        fc1, fc2, fc3 = st.columns(3)
        etype = fc1.selectbox("Entity Type", [e.value for e in EntityType])
        eid = fc2.text_input("Entity ID", value=f"SYN-CLINIC-{edge['total_transactions'] + 1:03d}")
        prio = fc3.selectbox("Priority", [p.value for p in PriorityLevel], index=1)
        fc4, fc5, fc6 = st.columns(3)
        idem = fc4.text_input("Optional Idempotency Key", value="")
        version = fc5.number_input("Version", min_value=1, value=1)
        emerg = fc6.checkbox("Emergency Clinical Override")
        notes = st.text_input("Synthetic Clinical Payload Notes", value="Diagnostic triage record")
        submitted = st.form_submit_button("Accept Transaction at Edge")
        if submitted:
            res = backend.create_transaction(
                etype,
                eid,
                {"synthetic": True, "notes": notes},
                priority=prio,
                emergency_override=emerg,
                idempotency_key=idem,
                version=int(version),
            )
            st.success(
                f"Stored locally: `{res['transaction_id']}` (seq={res['sequence_number']}, offline={res['accepted_offline']})"
            )
            st.rerun()

    st.markdown("#### Edge Transaction Ledger")
    txs = backend.list_transactions(limit=50)
    if txs:
        st.dataframe(pd.DataFrame(txs), use_container_width=True, hide_index=True)

    st.markdown("#### Edge Event Audit Log")
    evts = backend.list_edge_events(limit=30)
    if evts:
        st.dataframe(pd.DataFrame(evts), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# PAGE 4: Transaction Synchronization
# ---------------------------------------------------------------------------
elif selected_page == PAGES[3]:
    c1, c2, c3, c4 = st.columns(4)
    render_kpi(c1, "Pending Queue", str(edge["pending_sync_queue"]))
    render_kpi(c2, "DLQ / Isolated", str(edge["failed_or_dlq_count"]))
    render_kpi(c3, "Duplicates Suppressed", str(consistency["duplicate_replays_suppressed"]))
    render_kpi(c4, "Unresolved Conflicts", str(edge["unresolved_conflicts"]))

    sc1, sc2 = st.columns(2)
    if sc1.button("▶️ Run Synchronization Batch", use_container_width=True):
        res = backend.run_sync()
        st.json(res)
    if sc2.button("🔍 Verify Edge-to-Cloud Consistency", use_container_width=True):
        st.json(backend.container.integrity.verify_consistency())

    st.markdown("#### Synchronization Checkpoints")
    cps = backend.list_checkpoints()
    if cps:
        st.dataframe(pd.DataFrame(cps), use_container_width=True, hide_index=True)
    else:
        st.info("No sync checkpoints recorded yet.")

    st.markdown("#### Conflict Resolution Audit")
    conflicts = backend.list_conflicts()
    if conflicts:
        st.dataframe(pd.DataFrame(conflicts), use_container_width=True, hide_index=True)
    else:
        st.info("No data conflicts detected.")

# ---------------------------------------------------------------------------
# PAGE 5: Failure Detection
# ---------------------------------------------------------------------------
elif selected_page == PAGES[4]:
    st.markdown("#### Probe Sensitivity & Transient-vs-Persistent Detection")
    pc1, pc2 = st.columns([1, 2])
    with pc1:
        st.write(
            f"Failure Threshold: **{backend.container.settings.failure_threshold}** consecutive probes"
        )
        st.write(f"Latency Threshold: **{backend.container.settings.latency_threshold_ms} ms**")
        probes_n = st.slider("Consecutive Health Probes to Execute", 1, 5, 3)
        if st.button("🩺 Execute Health Probes", use_container_width=True):
            res = backend.run_probes(probes_n)
            st.success(
                f"Probe complete: {res['overall_status']} (persistent={res['persistent_failures']})"
            )
            st.rerun()
    with pc2:
        st.markdown("#### Live Fault Injection Controls (For Testing Detection)")
        f1, f2, f3 = st.columns(3)
        net_fault = f1.checkbox("Internet Outage", value=faults["internet_outage"])
        db_fault = f2.checkbox("Primary DB Down", value=faults["primary_db_down"])
        api_fault = f3.checkbox("Primary API Down", value=faults["primary_api_down"])
        f4, f5, f6 = st.columns(3)
        s3_fault = f4.checkbox("Cloud Storage (S3) Down", value=faults["cloud_storage_down"])
        sqs_fault = f5.checkbox("Message Queue (SQS) Down", value=faults["message_queue_down"])
        lat_val = f6.number_input(
            "Injected Latency (ms)",
            min_value=0.0,
            max_value=3000.0,
            value=float(faults["injected_latency_ms"]),
        )
        if st.button("Apply Fault State"):
            backend.inject_faults(
                internet_outage=net_fault,
                primary_db_down=db_fault,
                primary_api_down=api_fault,
                cloud_storage_down=s3_fault,
                message_queue_down=sqs_fault,
                injected_latency_ms=lat_val,
            )
            st.rerun()

    st.dataframe(pd.DataFrame(health["components"]), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# PAGE 6: Failover Control
# ---------------------------------------------------------------------------
elif selected_page == PAGES[5]:
    readiness = backend.container.failover.check_secondary_readiness()
    c1, c2, c3 = st.columns(3)
    render_kpi(c1, "Current State", overview["failover_state"])
    render_kpi(c2, "Edge Node Ready", str(readiness["edge_node_ready"]))
    render_kpi(c3, "Standby DB Ready", str(readiness["standby_db_ready"]))

    st.markdown("#### Controlled Failover Transition")
    with st.form("failover_form"):
        target = st.selectbox(
            "Target Mode",
            ["DEGRADED_EDGE_AUTONOMOUS", "FAILOVER_STANDBY_ACTIVE", "PRIMARY_ACTIVE"],
        )
        reason = st.text_input(
            "Operational Reason", value="Scheduled resilience test or persistent primary outage"
        )
        approved = st.checkbox(
            "Human Operator Approval Confirmed (Mandatory for Standby Promotion)"
        )
        approver = st.text_input("Approving Engineer", value="sre-oncall")
        if st.form_submit_button("Execute Verified Transition"):
            try:
                res = backend.failover_transition(target, reason, approved, approver)
                st.success(
                    f"Transitioned {res['from_state']} -> {res['to_state']} in {res['duration_ms']} ms"
                )
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"Failover Blocked: {exc}")

    st.markdown("#### Failover Event History")
    fo_hist = backend.list_failover_history()
    if fo_hist:
        st.dataframe(pd.DataFrame(fo_hist), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# PAGE 7: Disaster Recovery Center
# ---------------------------------------------------------------------------
elif selected_page == PAGES[6]:
    s = backend.container.settings
    c1, c2, c3, c4 = st.columns(4)
    render_kpi(c1, "Target RTO", f"{s.target_rto_seconds} s")
    render_kpi(c2, "Target RPO", f"{s.target_rpo_seconds} s")
    render_kpi(c3, "Backups Created", str(obs["backup_count"]))
    render_kpi(c4, "Avg Measured RTO", f"{obs['avg_recovery_duration_seconds']} s")

    st.markdown("#### Intelligent Recovery Decision Matrix")
    st.json(decision)

    st.markdown("#### Measured Recovery Audits (RTO / RPO Verification)")
    audits = backend.list_recovery_audits()
    if audits:
        st.dataframe(pd.DataFrame(audits), use_container_width=True, hide_index=True)
    else:
        st.info("No restoration audits executed yet.")

# ---------------------------------------------------------------------------
# PAGE 8: Backup & Restore Management
# ---------------------------------------------------------------------------
elif selected_page == PAGES[7]:
    bc1, bc2 = st.columns(2)
    enc_flag = bc1.checkbox("Encrypt Backup (Fernet PBKDF2-HMAC-SHA256)", value=True)
    if bc2.button("💾 Create & Verify Backup Snapshot", use_container_width=True):
        res = backend.create_backup(encrypt=enc_flag)
        st.success(f"Backup `{res['backup_id']}` created ({res['size_bytes']} bytes)")
        st.rerun()

    backups = backend.list_backups()
    if backups:
        st.dataframe(pd.DataFrame(backups), use_container_width=True, hide_index=True)
        selected_bkp = st.selectbox("Select Backup ID", [b["backup_id"] for b in backups])
        rc1, rc2, rc3 = st.columns(3)
        if rc1.button("🔍 Verify Integrity Checksum", use_container_width=True):
            st.json(backend.verify_backup(selected_bkp))
        if rc2.button("🧪 Dry-Run Verify Restore", use_container_width=True):
            st.json(backend.restore_backup(selected_bkp, verify_only=True))
        if rc3.button("♻️ Restore into Standby DB", use_container_width=True):
            st.json(backend.restore_backup(selected_bkp, verify_only=False))
    else:
        st.info("No backups created yet.")

# ---------------------------------------------------------------------------
# PAGE 9: Terraform Infrastructure Explorer
# ---------------------------------------------------------------------------
elif selected_page == PAGES[8]:
    tf_files = backend.list_terraform_files()
    c1, c2, c3 = st.columns(3)
    render_kpi(c1, "Terraform Files", str(len(tf_files)))
    render_kpi(c2, "Total HCL Lines", str(sum(f["lines"] for f in tf_files)))
    render_kpi(c3, "Live AWS Provisioned", "NO (Templates Only)")

    chosen = st.selectbox("Inspect Terraform File", [f["path"] for f in tf_files])
    match = next(f for f in tf_files if f["path"] == chosen)
    st.code(match["content"], language="hcl")

# ---------------------------------------------------------------------------
# PAGE 10: Security & IAM Observatory
# ---------------------------------------------------------------------------
elif selected_page == PAGES[9]:
    scan = backend.scan_terraform()
    c1, c2, c3, c4 = st.columns(4)
    render_kpi(c1, "TF Files Scanned", str(scan["terraform_files_scanned"]))
    render_kpi(c2, "Rules Passed", str(scan["passed"]))
    render_kpi(c3, "Rules Failed", str(scan["failed"]))
    render_kpi(c4, "Compliance Score", f"{scan['pass_rate_pct']}%")

    st.markdown("#### Terraform Static Security Policy Checks")
    st.dataframe(pd.DataFrame(scan["findings"]), use_container_width=True, hide_index=True)
    st.markdown("#### Checkov Integration Status")
    st.json(scan["checkov"])

# ---------------------------------------------------------------------------
# PAGE 11: Failure Simulation Laboratory
# ---------------------------------------------------------------------------
elif selected_page == PAGES[10]:
    st.markdown("#### Reproducible Failure Simulation Scenarios")
    st.dataframe(pd.DataFrame(SCENARIO_CATALOG), use_container_width=True, hide_index=True)

    sc_col1, sc_col2 = st.columns([2, 1])
    chosen_scen = sc_col1.selectbox(
        "Select Scenario",
        [f"{s['scenario_id']} — {s['name']}" for s in SCENARIO_CATALOG],
    )
    scen_id = chosen_scen.split(" — ")[0]
    if sc_col1.button("🚀 Run Selected Scenario", use_container_width=True):
        with st.spinner(f"Executing {scen_id}..."):
            out = backend.run_simulation(scen_id)
        st.success(
            f"{out['scenario_id']} outcome: {out['outcome']} (RTO={out['rto_seconds']}s, Lost={out['lost_transactions']})"
        )
        st.json(out)

    if sc_col2.button("⚡ Run Full 8-Scenario Lab Suite", use_container_width=True):
        with st.spinner("Running all 8 reproducible failure scenarios..."):
            results = backend.run_all_simulations()
        passed = sum(1 for r in results if r["outcome"] == "PASSED")
        st.success(f"Completed {len(results)} scenarios: {passed}/{len(results)} PASSED")

    st.markdown("#### Recorded Simulation Runs")
    runs = backend.list_simulations()
    if runs:
        st.dataframe(pd.DataFrame(runs), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# PAGE 12: Performance & Reliability Analytics
# ---------------------------------------------------------------------------
elif selected_page == PAGES[11]:
    if st.button("📊 Execute Fresh Benchmark Suite (Baseline + 8 Failure Scenarios)"):
        with st.spinner("Running isolated benchmark suite..."):
            bench = backend.run_benchmark_suite()
        st.success("Benchmark completed and saved to benchmarks/latest_benchmark.json")

    bench = backend.load_latest_benchmark()
    if bench:
        rel = bench["reliability_summary"]
        base = bench["baseline"]
        c1, c2, c3, c4, c5 = st.columns(5)
        render_kpi(c1, "Recovery Success", f"{rel['recovery_success_rate_pct']}%")
        render_kpi(c2, "Mean MTTD", f"{rel['mean_time_to_detect_seconds']} s")
        render_kpi(c3, "Mean MTTR / RTO", f"{rel['mean_time_to_recover_seconds']} s")
        render_kpi(c4, "Sync Throughput", f"{base['sync_throughput_tx_per_sec']} tx/s")
        render_kpi(c5, "Tx Recovery Rate", f"{rel['transaction_recovery_rate_pct']}%")

        scen_df = pd.DataFrame(bench["scenarios"])
        fig = px.bar(
            scen_df,
            x="scenario_id",
            y=["mttd_seconds", "rto_seconds"],
            barmode="group",
            title="Measured MTTD & RTO per Failure Scenario (Seconds)",
            template="plotly_dark",
        )
        fig.update_layout(paper_bgcolor="#0F172A", plot_bgcolor="#0F172A")
        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(
            scen_df[
                [
                    "scenario_id",
                    "scenario_name",
                    "mttd_seconds",
                    "rto_seconds",
                    "rpo_seconds",
                    "transactions_affected",
                    "transactions_recovered",
                    "duplicate_transactions",
                    "lost_transactions",
                    "consistency_verified",
                    "outcome",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info(
            "No benchmark report found yet. Click the button above to generate real measurements."
        )

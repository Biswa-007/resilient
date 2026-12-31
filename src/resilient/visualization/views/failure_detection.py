"""Page 6: Failure Detection monitoring, evidence, uncertainty, and transition timeline."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from resilient.visualization.charts import plot_failure_transition_timeline
from resilient.visualization.state_manager import SimulationSessionManager
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    render_kpi_strip,
    render_note,
    render_page_header,
)


def render_failure_detection(session: SimulationSessionManager) -> None:
    frame = session.current_frame()
    cfg = session.config
    metrics = session.live_metrics()
    render_page_header(
        "Failure Detection",
        f"Detector: {cfg.failure_detection.detector.value} · HB interval: {cfg.failure_detection.heartbeat_interval}t · "
        f"Tick {frame.tick if frame else '—'}",
        status=session.status.value,
    )
    if frame is None:
        st.info("No failure-detection frame available.")
        return

    render_note(
        "Unreachability does not imply physical failure. Ambiguity between temporary communication isolation "
        "and permanent robot failure is represented explicitly via SUSPECTED / UNREACHABLE states and uncertainty."
    )

    if metrics is not None:
        fpr = f"{metrics['fd_fpr']:.4f}" if metrics["fd_fpr"] is not None else "—"
        fdr = f"{metrics['fd_fdr']:.4f}" if metrics["fd_fdr"] is not None else "—"
        fnr = f"{metrics['fd_fnr']:.4f}" if metrics["fd_fnr"] is not None else "—"
        det_d = f"{metrics['detection_delay_mean']:.1f}t" if metrics["detection_delay_mean"] is not None else "—"
        rec_d = f"{metrics['recovery_detection_time_mean']:.1f}t" if metrics["recovery_detection_time_mean"] is not None else "—"
        ff = str(metrics["false_failure_declaration_count"])
    else:
        fpr = fdr = fnr = det_d = rec_d = ff = "—"

    render_kpi_strip(
        [
            ("FPR", fpr, "FP / (FP + TN)", ACCENT_AMBER if (metrics and (metrics["fd_fpr"] or 0) > 0) else ACCENT_GREEN),
            ("FDR", fdr, "FP / (TP + FP)", ACCENT_AMBER if (metrics and (metrics["fd_fdr"] or 0) > 0) else ACCENT_CYAN),
            ("FNR", fnr, "FN / (TP + FN)", ACCENT_CYAN),
            ("False Declarations", ff, "wrong CONFIRMED_FAILED", ACCENT_RED if (metrics and metrics["false_failure_declaration_count"] > 0) else ACCENT_GREEN),
            ("Detect Delay", det_d, "mean ticks to confirm", ACCENT_CYAN),
            ("Recovery Delay", rec_d, "mean ticks to RECOVERED", ACCENT_GREEN),
        ]
    )

    # Pairwise suspicion matrix
    st.markdown("#### Pairwise Suspicion Matrix (Observer Rows × Target Columns)")
    mat_rows = []
    for obs in frame.robots:
        row: dict[str, str] = {"Observer": obs.robot_id}
        for tgt in frame.robots:
            row[tgt.robot_id] = "SELF" if obs.robot_id == tgt.robot_id else obs.suspicion_states.get(tgt.robot_id, "—")
        mat_rows.append(row)
    st.dataframe(pd.DataFrame(mat_rows), width="stretch", hide_index=True)

    # Live per-pair evidence & missing-evidence detail when live engine is available
    col_left, col_right = st.columns(2)
    with col_left:
        st.markdown("#### Detector Evidence & Uncertainty")
        if session.engine is not None:
            obs_id = st.selectbox("Observer Robot", session.engine.robot_ids)
            fm = session.engine.robots[obs_id].failure_monitor
            ev_rows = []
            for pid in sorted(fm.assessments):
                a = fm.assessments[pid]
                hb_stats = fm.heartbeats.get(pid)
                ev_rows.append(
                    {
                        "Target": pid,
                        "State": a.state.value,
                        "Uncertainty": round(a.uncertainty, 3),
                        "Gap (t)": fm.heartbeats.elapsed_since(pid, session.engine.current_tick),
                        "Est Loss": round(hb_stats.estimated_loss_rate, 3) if hb_stats and hb_stats.received_count else None,
                        "OOO Count": hb_stats.out_of_order_count if hb_stats else 0,
                        "Missing Evidence": ", ".join(a.evidence_missing) or "none",
                        "Reason": a.reason,
                    }
                )
            st.dataframe(pd.DataFrame(ev_rows), width="stretch", hide_index=True, height=280)
        else:
            # Replay mode: show compact snapshot uncertainty & reasons
            obs_opts = [r.robot_id for r in frame.robots]
            obs_id = st.selectbox("Observer Robot (replay)", obs_opts)
            r_obs = next(r for r in frame.robots if r.robot_id == obs_id)
            ev_rows = [
                {
                    "Target": pid,
                    "State": r_obs.suspicion_states.get(pid, "—"),
                    "Uncertainty": r_obs.suspicion_uncertainty.get(pid, None),
                    "HB Gap (t)": (frame.tick - r_obs.last_hb_rx[pid]) if pid in r_obs.last_hb_rx else None,
                    "Reason": r_obs.suspicion_reasons.get(pid, ""),
                }
                for pid in sorted(r_obs.suspicion_states)
            ]
            st.dataframe(pd.DataFrame(ev_rows), width="stretch", hide_index=True, height=280)
            st.caption("Full missing-evidence channel flags require live engine inspection; replay stores state, uncertainty, gap, and reason.")

    with col_right:
        st.plotly_chart(
            plot_failure_transition_timeline(
                [e for e in session.replay.events if int(e["tick"]) <= frame.tick],
                height=340,
            ),
            width="stretch",
        )


"""Page 1: Mission Control landing view."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from resilient.visualization.charts import plot_replay_progress_timeline
from resilient.visualization.state_manager import SimulationSessionManager, SimulationStatus
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    ACCENT_VIOLET,
    render_kpi_strip,
    render_note,
    render_page_header,
)


def render_mission_control(session: SimulationSessionManager) -> None:
    frame = session.current_frame()
    cfg = session.config
    status = session.status
    metrics = session.live_metrics()

    render_page_header(
        "Mission Control",
        f"Scenario: {cfg.scenario_name} · Allocator: {cfg.coordination.algorithm.value.upper()} · "
        f"Detector: {cfg.failure_detection.detector.value} · Seed: {cfg.seed} · Source: {session.data_source}",
        status=status.value,
    )

    if status == SimulationStatus.FAILED and session.last_error:
        render_note(f"Simulation Error: {session.last_error}", warn=True)

    # Prominent control strip (distinguishes unstarted READY vs running vs completed)
    c1, c2, c3, c4, c5, c6 = st.columns([1.0, 1.0, 1.0, 1.0, 1.35, 1.0])
    if c1.button(
        "Start" if status == SimulationStatus.READY else "Resume",
        type="primary",
        width="stretch",
        disabled=not session.is_live() or status == SimulationStatus.COMPLETED,
    ):
        session.start()
        st.rerun()
    if c2.button(
        "Pause",
        width="stretch",
        disabled=status != SimulationStatus.RUNNING,
    ):
        session.pause()
        st.rerun()
    if c3.button(
        "Step +1",
        width="stretch",
        disabled=not session.is_live() or status == SimulationStatus.COMPLETED,
    ):
        session.pause()
        session.advance_ticks(1)
        st.rerun()
    if c4.button(
        "Step +10",
        width="stretch",
        disabled=not session.is_live() or status == SimulationStatus.COMPLETED,
    ):
        session.pause()
        session.advance_ticks(10)
        st.rerun()
    if c5.button(
        "Run to Completion",
        width="stretch",
        disabled=not session.is_live() or status == SimulationStatus.COMPLETED,
    ):
        with st.spinner("Executing simulation to completion..."):
            session.run_to_completion()
        st.rerun()
    if c6.button("Reset", width="stretch", disabled=not session.is_live()):
        session.reset()
        st.rerun()

    if status == SimulationStatus.READY:
        render_note(
            "Simulation is initialized at Tick 0 (READY) and has not executed yet. "
            "Use Start, Step +1, or Run to Completion to generate real telemetry — unavailable ratios show '—'."
        )
    elif status == SimulationStatus.COMPLETED:
        render_note(
            f"Run completed ({session.current_tick()} / {cfg.duration_ticks} ticks, "
            f"{len(session.replay.frames)} snapshot frames recorded). Inspect Replay under Simulation or open System Diagnostics."
        )

    if frame is None:
        st.warning("No snapshot frame available.")
        return

    total_tasks = len(frame.tasks)
    pending = max(0, total_tasks - frame.completed_count - frame.expired_count)
    pct_done = (100.0 * frame.completed_count / total_tasks) if total_tasks > 0 else None
    sent = frame.network.total_sent
    comm_health = (100.0 * frame.network.total_delivered / sent) if sent > 0 else None
    cons = frame.assignment_consistency
    runtime_txt = f"{session.cumulative_runtime_s:.2f}s" if session.is_live() else "—"

    render_kpi_strip(
        [
            ("Tick", f"{frame.tick} / {cfg.duration_ticks}", f"frame {session.playback_index + 1}/{len(session.replay.frames)}", ACCENT_CYAN),
            ("Mission", f"{pct_done:.1f}%" if pct_done is not None else "—", f"{frame.completed_count} done · {pending} pending", ACCENT_GREEN),
            ("Robots", str(len(frame.robots)), f"{frame.failed_robot_count} failed · {frame.isolated_robot_count} isolated", ACCENT_RED if frame.failed_robot_count else (ACCENT_VIOLET if frame.isolated_robot_count else ACCENT_CYAN)),
            ("Comm Health", f"{comm_health:.1f}%" if comm_health is not None else "—", f"{frame.network.total_delivered}/{sent} hops", ACCENT_CYAN if (comm_health is None or comm_health >= 85) else ACCENT_AMBER),
            ("Consistency", f"{cons * 100:.1f}%" if cons is not None else "—", f"dup now: {frame.duplicate_assignment_now}", ACCENT_GREEN if (cons is not None and cons >= 0.95) else ACCENT_AMBER),
            ("Runtime", runtime_txt, f"policy: {cfg.recovery.reallocation_policy}", ACCENT_CYAN),
        ]
    )

    col_left, col_right = st.columns([1.65, 1.0])
    with col_left:
        st.plotly_chart(plot_replay_progress_timeline(session.replay.frames, height=280), width="stretch")

    with col_right:
        st.markdown('<div class="res-panel"><div class="res-panel-title">Active Mission Parameters</div>', unsafe_allow_html=True)
        param_rows = [
            ("Scenario", cfg.scenario_name),
            ("Allocator", cfg.coordination.algorithm.value.upper()),
            ("Failure Detector", cfg.failure_detection.detector.value),
            ("Loss Model", cfg.communication.loss_model),
            ("Topology", cfg.communication.topology),
            ("World", f"{cfg.world.width:.0f} × {cfg.world.height:.0f} m (2D)"),
            ("Snapshot Interval", f"every {session.snapshot_interval} tick(s)"),
            ("False Fail Decls", str(metrics["false_failure_declaration_count"]) if metrics is not None else "—"),
            ("Reassignments", str(metrics["reassignment_count"]) if metrics is not None else "—"),
            ("Events Logged", str(len(session.replay.events))),
        ]
        st.dataframe(
            pd.DataFrame(param_rows, columns=["Parameter", "Value"]),
            width="stretch",
            hide_index=True,
            height=245,
        )
        st.markdown("</div>", unsafe_allow_html=True)

    # Compact recent significant events preview
    sig_events = [
        e for e in session.replay.events
        if e.get("event_type") in {
            "SIM_START", "SIM_END", "ROBOT_FAILED", "ROBOT_RECOVERED", "ROBOT_ISOLATED",
            "ROBOT_RECONNECTED", "PARTITION_CREATED", "PARTITION_HEALED",
            "DUPLICATE_COMPLETION", "TASK_RELEASED", "STALE_ASSIGNMENT_YIELDED",
            "SUSPICION_CHANGED",
        }
    ]
    st.markdown("#### Significant Event Feed")
    if not sig_events:
        st.caption("No significant fault, connectivity, or coordination events recorded yet.")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Tick": e["tick"],
                        "Type": e["event_type"],
                        "Entity": e.get("entity_id") or "—",
                        "Details": str(e.get("data", {})),
                    }
                    for e in reversed(sig_events[-12:])
                ]
            ),
            width="stretch",
            hide_index=True,
            height=220,
        )


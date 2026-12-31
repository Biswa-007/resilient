"""Page 3: Robot Fleet telemetry table and detailed robot inspector."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from resilient.visualization.state_manager import SimulationSessionManager
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    ACCENT_VIOLET,
    render_kpi_strip,
    render_page_header,
)


def render_robot_fleet(session: SimulationSessionManager) -> None:
    frame = session.current_frame()
    render_page_header(
        "Robot Fleet",
        f"Per-agent local state inspection · Tick {frame.tick if frame else '—'} · Source: {session.data_source}",
        status=session.status.value,
    )
    if frame is None or not frame.robots:
        st.info("No robot telemetry available.")
        return

    counts: dict[str, int] = {}
    for r in frame.robots:
        counts[r.state] = counts.get(r.state, 0) + 1
    render_kpi_strip(
        [
            ("Active", str(counts.get("ACTIVE", 0)), "executing / moving", ACCENT_CYAN),
            ("Idle", str(counts.get("IDLE", 0)), "awaiting assignment", ACCENT_CYAN),
            ("Degraded", str(counts.get("DEGRADED", 0)), "low battery", ACCENT_AMBER),
            ("Isolated", str(counts.get("COMMUNICATION_ISOLATED", 0)), "self-detected blackout", ACCENT_VIOLET),
            ("Failed", str(counts.get("FAILED", 0)), "stopped", ACCENT_RED),
            ("Recovering", str(counts.get("RECOVERING", 0)), "reconnecting", ACCENT_GREEN),
        ]
    )

    state_filter = st.multiselect(
        "Filter Operational State",
        sorted({r.state for r in frame.robots}),
        default=sorted({r.state for r in frame.robots}),
    )
    rows = [
        {
            "Robot": r.robot_id,
            "State": r.state,
            "X (m)": r.x,
            "Y (m)": r.y,
            "Battery %": r.battery_pct,
            "Active Task": r.active_task_id or "—",
            "Queue": ", ".join(r.assigned_tasks) or "—",
            "Completed": r.completed_count,
            "Neighbors": len(r.known_neighbors),
            "Stale Yields": r.stale_yields,
        }
        for r in frame.robots
        if r.state in state_filter
    ]
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    st.markdown("#### Selected Robot Deep Inspector")
    rids = [r.robot_id for r in frame.robots]
    idx = rids.index(session.selected_robot_id) if session.selected_robot_id in rids else 0
    picked = st.selectbox("Robot ID", rids, index=idx)
    session.selected_robot_id = picked
    robot = next(r for r in frame.robots if r.robot_id == picked)

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown('<div class="res-panel-title">Heartbeat & Suspicion Beliefs</div>', unsafe_allow_html=True)
        peer_rows = [
            {
                "Peer": pid,
                "Suspicion": robot.suspicion_states.get(pid, "—"),
                "Uncertainty": robot.suspicion_uncertainty.get(pid, None),
                "Last HB Tick": robot.last_hb_rx.get(pid, None),
                "Gap (ticks)": (frame.tick - robot.last_hb_rx[pid]) if pid in robot.last_hb_rx else None,
                "Reason": robot.suspicion_reasons.get(pid, ""),
            }
            for pid in sorted(robot.suspicion_states)
        ]
        if peer_rows:
            st.dataframe(pd.DataFrame(peer_rows), width="stretch", hide_index=True)
        else:
            st.caption("No peers tracked yet.")

    with col_b:
        st.markdown('<div class="res-panel-title">Robot Event History</div>', unsafe_allow_html=True)
        evs = [
            e for e in session.replay.events
            if int(e["tick"]) <= frame.tick
            and (
                e.get("entity_id") == picked
                or e.get("data", {}).get("observer") == picked
                or e.get("data", {}).get("robot_id") == picked
                or e.get("data", {}).get("from") == picked
                or e.get("data", {}).get("to") == picked
            )
        ]
        if evs:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Tick": e["tick"],
                            "Event": e["event_type"],
                            "Entity": e.get("entity_id") or "—",
                            "Details": str(e.get("data", {})),
                        }
                        for e in reversed(evs[-30:])
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("No events involving this robot up to current tick.")


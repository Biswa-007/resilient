"""Page 4: Task Management and assignment ownership history."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from resilient.visualization.state_manager import SimulationSessionManager
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    ACCENT_SLATE,
    ACCENT_VIOLET,
    render_kpi_strip,
    render_page_header,
)


def render_task_management(session: SimulationSessionManager) -> None:
    frame = session.current_frame()
    render_page_header(
        "Task Management",
        f"Lifecycle states, ownership epochs & assignment change ledger · Tick {frame.tick if frame else '—'}",
        status=session.status.value,
    )
    if frame is None or not frame.tasks:
        st.info("No task data available.")
        return

    counts: dict[str, int] = {}
    for t in frame.tasks:
        counts[t.state] = counts.get(t.state, 0) + 1
    render_kpi_strip(
        [
            ("Unassigned", str(counts.get("UNASSIGNED", 0)), "awaiting claim", ACCENT_SLATE),
            ("Assigned", str(counts.get("ASSIGNED", 0)), "owned / en route", ACCENT_AMBER),
            ("In Progress", str(counts.get("IN_PROGRESS", 0)), "executing", ACCENT_CYAN),
            ("Completed", str(counts.get("COMPLETED", 0)), "terminal", ACCENT_GREEN),
            ("Blocked", str(counts.get("BLOCKED", 0)), "held", ACCENT_VIOLET),
            ("Expired", str(counts.get("EXPIRED", 0)), "missed deadline", ACCENT_RED),
        ]
    )

    f1, f2 = st.columns([2, 1])
    states_present = sorted({t.state for t in frame.tasks})
    sel_states = f1.multiselect("Filter Task State", states_present, default=states_present)
    sel_task = f2.selectbox("Filter History by Task", ["ALL"] + [t.task_id for t in frame.tasks])

    tdf = pd.DataFrame(
        [
            {
                "Task": t.task_id,
                "State": t.state,
                "Owner": t.owner_id or "—",
                "Completed By": t.completed_by or "—",
                "Progress %": t.progress_pct,
                "Priority": t.priority,
                "Epoch": t.epoch,
                "Deadline": t.deadline if t.deadline is not None else "—",
                "Capabilities": ", ".join(t.required_capabilities) or "any",
                "Position": f"({t.x:.1f}, {t.y:.1f})",
            }
            for t in frame.tasks
            if t.state in sel_states
        ]
    )
    st.dataframe(tdf, width="stretch", hide_index=True)

    st.markdown("#### Assignment & Ownership History")
    assign_types = {
        "TASK_ASSIGNED",
        "TASK_REASSIGNED",
        "TASK_RELEASED",
        "TASK_STARTED",
        "TASK_COMPLETED",
        "TASK_EXPIRED",
        "DUPLICATE_ASSIGNMENT",
        "DUPLICATE_COMPLETION",
        "HANDOFF_COMPLETED",
        "STALE_ASSIGNMENT_YIELDED",
    }
    history = [
        e for e in session.replay.events
        if int(e["tick"]) <= frame.tick
        and e.get("event_type") in assign_types
        and (sel_task == "ALL" or e.get("entity_id") == sel_task)
    ]
    if not history:
        st.caption("No assignment transitions recorded yet (advance simulation or adjust filter).")
    else:
        rows = []
        for e in reversed(history[-120:]):
            d = e.get("data", {})
            rows.append(
                {
                    "Tick": e["tick"],
                    "Task": e.get("entity_id") or "—",
                    "Event": e["event_type"],
                    "Prev Owner": d.get("from") or d.get("prev_owner") or "—",
                    "New Owner": d.get("to") or d.get("owner") or d.get("robot_id") or d.get("winner") or "—",
                    "Reason / Detail": d.get("reason") or str({k: v for k, v in d.items() if k not in {"from", "to", "prev_owner", "owner", "robot_id"}}),
                }
            )
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True, height=300)


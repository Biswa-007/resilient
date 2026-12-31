"""Page 7: Recovery Operations timeline with robot/task filtering and context inspector."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from resilient.visualization.state_manager import SimulationSessionManager
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    render_kpi_strip,
    render_page_header,
)

RECOVERY_EVENT_TYPES = (
    "ROBOT_ISOLATED",
    "ROBOT_RECONNECTED",
    "PARTITION_CREATED",
    "PARTITION_HEALED",
    "ROBOT_FAILED",
    "ROBOT_RECOVERED",
    "SUSPICION_CHANGED",
    "TASK_RELEASED",
    "TASK_REASSIGNED",
    "LEASE_EXPIRED",
    "HANDOFF_REQUESTED",
    "HANDOFF_COMPLETED",
    "STALE_ASSIGNMENT_YIELDED",
    "RECONCILIATION_EVENT",
    "DUPLICATE_COMPLETION",
)


def render_recovery_ops(session: SimulationSessionManager) -> None:
    frame = session.current_frame()
    metrics = session.live_metrics()
    cfg = session.config
    render_page_header(
        "Recovery Operations",
        f"Policy: {cfg.recovery.reallocation_policy} · Lease: {'on' if cfg.recovery.lease_enabled else 'off'} "
        f"({cfg.recovery.lease_duration}t) · Reconcile: {'on' if cfg.recovery.reconciliation_enabled else 'off'}",
        status=session.status.value,
    )
    if frame is None:
        st.info("No recovery telemetry available.")
        return

    render_kpi_strip(
        [
            ("Task Releases", str(metrics["task_release_events"]) if metrics else "—", "epoch bumped", ACCENT_AMBER),
            ("Lease Expiries", str(metrics["lease_expired_events"]) if metrics else "—", f"grace {cfg.recovery.lease_grace_period}t", ACCENT_AMBER),
            ("Stale Yields", str(metrics["stale_yield_events"]) if metrics else "—", "incl. same-epoch reconcile", ACCENT_CYAN),
            ("Reconciliations", str(metrics["reconciliation_events"]) if metrics else "—", "sync outcomes", ACCENT_GREEN),
            ("Handoffs", str(metrics["handoff_completed_events"]) if metrics else "—", "2-phase transfers", ACCENT_GREEN),
            ("Dup Completions", str(metrics["duplicate_completion_count"]) if metrics else "—", "explicitly audited", ACCENT_RED if (metrics and metrics["duplicate_completion_count"] > 0) else ACCENT_GREEN),
        ]
    )

    events = [
        e for e in session.replay.events
        if int(e["tick"]) <= frame.tick and e.get("event_type") in RECOVERY_EVENT_TYPES
    ]

    f1, f2, f3 = st.columns(3)
    robot_filter = f1.selectbox("Filter by Robot", ["ALL"] + [r.robot_id for r in frame.robots])
    task_filter = f2.selectbox("Filter by Task", ["ALL"] + [t.task_id for t in frame.tasks])
    type_filter = f3.multiselect("Event Types", list(RECOVERY_EVENT_TYPES), default=list(RECOVERY_EVENT_TYPES))

    filtered = []
    for e in events:
        if e["event_type"] not in type_filter:
            continue
        d = e.get("data", {})
        ent = str(e.get("entity_id") or "")
        if robot_filter != "ALL":
            involved = {ent, str(d.get("observer", "")), str(d.get("robot_id", "")), str(d.get("from", "")), str(d.get("to", "")), str(d.get("prev_owner", "")), str(d.get("winner", ""))}
            if robot_filter not in involved:
                continue
        if task_filter != "ALL" and ent != task_filter:
            continue
        filtered.append(e)

    st.markdown(f"#### Recovery Event Timeline ({len(filtered)} event(s))")
    if not filtered:
        st.caption("No matching recovery, fault, or reconciliation events recorded up to current tick.")
        return

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Tick": e["tick"],
                    "Event": e["event_type"],
                    "Entity": e.get("entity_id") or "—",
                    "Details": str(e.get("data", {})),
                }
                for e in reversed(filtered[-200:])
            ]
        ),
        width="stretch",
        hide_index=True,
        height=310,
    )

    # Sequence window inspector around a chosen event index
    st.markdown("#### Event Sequence Window Inspector")
    fault_indices = [
        (i, f"t={e['tick']} | {e['event_type']} | {e.get('entity_id') or 'team'}")
        for i, e in enumerate(filtered)
    ]
    chosen_label = st.selectbox("Anchor event", [lbl for _, lbl in fault_indices], index=max(0, len(fault_indices) - 1))
    anchor_pos = next(i for i, lbl in fault_indices if lbl == chosen_label)
    win = st.slider("Context window (± events)", 2, 20, 6)
    lo = max(0, anchor_pos - win)
    hi = min(len(filtered), anchor_pos + win + 1)
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Rel": "▶ ANCHOR" if i == anchor_pos else f"{i - anchor_pos:+d}",
                    "Tick": filtered[i]["tick"],
                    "Event": filtered[i]["event_type"],
                    "Entity": filtered[i].get("entity_id") or "—",
                    "Details": str(filtered[i].get("data", {})),
                }
                for i in range(lo, hi)
            ]
        ),
        width="stretch",
        hide_index=True,
    )


"""Page 5: Communication Network topology, partitions, drops, and event timeline."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from resilient.visualization.network_view import (
    build_network_event_timeline,
    build_replay_network_figure,
)
from resilient.visualization.state_manager import SimulationSessionManager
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


def render_comm_network(session: SimulationSessionManager) -> None:
    frame = session.current_frame()
    cfg = session.config
    render_page_header(
        "Communication Network",
        f"Topology: {cfg.communication.topology} · Loss: {cfg.communication.loss_model} · "
        f"Latency: {cfg.communication.latency_model} · Tick {frame.tick if frame else '—'}",
        status=session.status.value,
    )
    if frame is None:
        st.info("No network snapshot available.")
        return

    ns = frame.network
    dr = (100.0 * ns.total_delivered / ns.total_sent) if ns.total_sent > 0 else None
    lost_total = ns.lost_channel + ns.lost_partition + ns.lost_bandwidth + ns.lost_range + ns.lost_ttl
    render_kpi_strip(
        [
            ("Attempted Hops", str(ns.total_sent), f"{ns.total_delivered} delivered", ACCENT_CYAN),
            ("Delivery Ratio", f"{dr:.1f}%" if dr is not None else "—", f"{lost_total} dropped (excl. failed)", ACCENT_GREEN if (dr is None or dr >= 85) else ACCENT_AMBER),
            ("Partition Drops", str(ns.lost_partition), "active" if ns.partition_active else "no partition", ACCENT_RED if ns.lost_partition else ACCENT_CYAN),
            ("Channel Drops", str(ns.lost_channel), cfg.communication.loss_model, ACCENT_AMBER if ns.lost_channel else ACCENT_CYAN),
            ("Avg Latency", f"{ns.avg_latency:.2f}t" if ns.avg_latency is not None else "—", f"components: {len(ns.connected_components)}", ACCENT_CYAN),
            ("Isolated Nodes", str(len(ns.isolated_robots)), ", ".join(ns.isolated_robots) or "none", ACCENT_VIOLET if ns.isolated_robots else ACCENT_GREEN),
        ]
    )

    if ns.partition_active or ns.isolated_robots:
        grp_txt = " | ".join("[" + ", ".join(c) + "]" for c in ns.connected_components)
        render_note(
            f"Connectivity disrupted — active reachable groups: {grp_txt or 'none'}; "
            f"isolated: {', '.join(ns.isolated_robots) or 'none'}. Severed links appear as dashed red lines.",
            warn=True,
        )

    c_ctrl1, c_ctrl2 = st.columns([1.2, 2.0])
    robot_opts = ["ALL"] + [r.robot_id for r in frame.robots]
    focus = c_ctrl1.selectbox("Highlight Robot Neighborhood", robot_opts)
    show_lost = c_ctrl2.checkbox("Show severed partition / isolation links", value=True)
    focus_id = None if focus == "ALL" else focus

    col_g, col_t = st.columns([2.0, 1.0])
    with col_g:
        st.plotly_chart(
            build_replay_network_figure(frame, focus_robot_id=focus_id, show_lost_edges=show_lost, height=460),
            width="stretch",
        )
    with col_t:
        st.markdown('<div class="res-panel-title">Drop-Cause Breakdown</div>', unsafe_allow_html=True)
        drops = pd.DataFrame(
            [
                {"Category": "Channel (stochastic)", "Count": ns.lost_channel},
                {"Category": "Partition / Isolation", "Count": ns.lost_partition},
                {"Category": "Out of Range / Occluded", "Count": ns.lost_range},
                {"Category": "Bandwidth Limit", "Count": ns.lost_bandwidth},
                {"Category": "TTL Expired", "Count": ns.lost_ttl},
            ]
        )
        st.dataframe(drops, width="stretch", hide_index=True)

        if focus_id:
            can_reach = sorted(
                v if u == focus_id else u
                for u, v, _ in ns.active_edges
                if focus_id in {u, v}
            )
            cannot_reach = sorted(
                {r.robot_id for r in frame.robots if r.robot_id != focus_id} - set(can_reach)
            )
            st.markdown(f"**{focus_id} reachable:** {', '.join(can_reach) or 'none'}")
            st.markdown(f"**{focus_id} unreachable:** {', '.join(cannot_reach) or 'none'}")
        else:
            st.markdown('<div class="res-panel-title">Connected Groups</div>', unsafe_allow_html=True)
            for idx, comp in enumerate(ns.connected_components):
                st.text(f"G{idx + 1}: {', '.join(comp)}")

    st.plotly_chart(
        build_network_event_timeline([e for e in session.replay.events if int(e["tick"]) <= frame.tick]),
        width="stretch",
    )


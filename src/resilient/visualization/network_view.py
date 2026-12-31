"""Dark-graphite communication topology, partition, and event-timeline views."""

from __future__ import annotations

from typing import Any

import networkx as nx
import plotly.graph_objects as go

from resilient.core.state import SimulationSnapshot
from resilient.visualization.replay import ReplayFrame
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    ACCENT_VIOLET,
    CHART_PALETTE,
    TEXT_PRIMARY,
    apply_dark_plotly_layout,
)


def build_replay_network_figure(
    frame: ReplayFrame,
    *,
    focus_robot_id: str | None = None,
    show_lost_edges: bool = True,
    height: int = 490,
) -> go.Figure:
    """Render network graph showing active links, severed partition links, and component groups."""
    g = nx.Graph()
    state_by_id = {r.robot_id: r.state for r in frame.robots}
    pos = {r.robot_id: (r.x, r.y) for r in frame.robots}
    for r in frame.robots:
        g.add_node(r.robot_id)
    for u, v, d in frame.network.active_edges:
        g.add_edge(u, v, distance=d)

    components = [sorted(c) for c in frame.network.connected_components]
    comp_map: dict[str, int] = {}
    for cid, comp in enumerate(components):
        for rid in comp:
            comp_map[rid] = cid

    fig = go.Figure()

    # Severed links due to partition/isolation
    if show_lost_edges and frame.network.lost_partition_edges:
        lx: list[float | None] = []
        ly: list[float | None] = []
        for u, v in frame.network.lost_partition_edges:
            if focus_robot_id and focus_robot_id not in {u, v}:
                continue
            pu, pv = pos.get(u), pos.get(v)
            if pu and pv:
                lx.extend([pu[0], pv[0], None])
                ly.extend([pu[1], pv[1], None])
        if lx:
            fig.add_trace(
                go.Scatter(
                    x=lx,
                    y=ly,
                    mode="lines",
                    name="Severed (Partition / Isolated)",
                    line={"color": "rgba(224, 93, 86, 0.45)", "width": 1.3, "dash": "dot"},
                    hoverinfo="skip",
                )
            )

    # Active links (highlight links incident to focused robot if selected)
    ex_bg: list[float | None] = []
    ey_bg: list[float | None] = []
    ex_hi: list[float | None] = []
    ey_hi: list[float | None] = []
    for u, v in g.edges():
        pu, pv = pos[u], pos[v]
        if focus_robot_id and focus_robot_id in {u, v}:
            ex_hi.extend([pu[0], pv[0], None])
            ey_hi.extend([pu[1], pv[1], None])
        else:
            ex_bg.extend([pu[0], pv[0], None])
            ey_bg.extend([pu[1], pv[1], None])

    if ex_bg:
        fig.add_trace(
            go.Scatter(
                x=ex_bg,
                y=ey_bg,
                mode="lines",
                name="Active Link",
                line={"color": "rgba(57, 197, 207, 0.25)", "width": 1.3},
                hoverinfo="skip",
            )
        )
    if ex_hi:
        fig.add_trace(
            go.Scatter(
                x=ex_hi,
                y=ey_hi,
                mode="lines",
                name=f"Links ({focus_robot_id})",
                line={"color": ACCENT_CYAN, "width": 2.4},
                hoverinfo="skip",
            )
        )

    isolated = set(frame.network.isolated_robots)
    for cid in sorted(set(comp_map.values()) | {99}):
        nodes = [
            rid
            for rid in state_by_id
            if (99 if (state_by_id[rid] == "FAILED" or rid in isolated) else comp_map.get(rid, 99)) == cid
        ]
        if not nodes:
            continue
        label = "Isolated / Failed" if cid == 99 else f"Group {cid + 1} ({len(nodes)})"
        color = ACCENT_RED if cid == 99 else CHART_PALETTE[cid % len(CHART_PALETTE)]
        fig.add_trace(
            go.Scatter(
                x=[pos[n][0] for n in nodes],
                y=[pos[n][1] for n in nodes],
                mode="markers+text",
                name=label,
                marker={
                    "size": [22 if n == focus_robot_id else 16 for n in nodes],
                    "color": [
                        ACCENT_VIOLET if (n in isolated and state_by_id[n] != "FAILED") else color
                        for n in nodes
                    ],
                    "symbol": ["x" if state_by_id[n] == "FAILED" else "circle" for n in nodes],
                    "line": {"width": 1.6, "color": TEXT_PRIMARY},
                },
                text=nodes,
                textposition="top center",
                textfont={"size": 10, "color": TEXT_PRIMARY, "family": "IBM Plex Mono, monospace"},
                hovertext=[
                    f"{n}<br>state={state_by_id[n]}<br>isolated={n in isolated}<br>"
                    f"active_degree={g.degree(n)}<br>group={comp_map.get(n, 'none')}"
                    for n in nodes
                ],
                hoverinfo="text",
            )
        )

    part_label = "PARTITION ACTIVE" if frame.network.partition_active else "NOMINAL"
    apply_dark_plotly_layout(
        fig,
        title=f"Topology · Tick {frame.tick} · {part_label} · {len(components)} Active Component(s)",
        height=height,
        x_title="X (m)",
        y_title="Y (m)",
        legend_horizontal=True,
        margin={"l": 46, "r": 18, "t": 42, "b": 80},
    )
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return fig


def build_network_event_timeline(events: list[dict[str, Any]], *, height: int = 230) -> go.Figure:
    """Plot discrete network & connectivity fault/heal events along simulation ticks."""
    net_types = {
        "ROBOT_ISOLATED": (ACCENT_VIOLET, "Isolation"),
        "ROBOT_RECONNECTED": (ACCENT_GREEN, "Reconnect"),
        "PARTITION_CREATED": (ACCENT_RED, "Partition"),
        "PARTITION_HEALED": (ACCENT_CYAN, "Heal"),
        "ROBOT_FAILED": (ACCENT_RED, "Node Fail"),
        "ROBOT_RECOVERED": (ACCENT_GREEN, "Node Recover"),
    }
    fig = go.Figure()
    found = False
    for ev_type, (color, label) in net_types.items():
        pts = [e for e in events if e.get("event_type") == ev_type]
        if not pts:
            continue
        found = True
        fig.add_trace(
            go.Scatter(
                x=[int(e["tick"]) for e in pts],
                y=[label for _ in pts],
                mode="markers",
                name=label,
                marker={"size": 10, "color": color, "symbol": "diamond", "line": {"width": 1, "color": TEXT_PRIMARY}},
                hovertext=[f"tick={e['tick']} | {e['event_type']} | {e.get('entity_id') or 'team'} | {e.get('data', {})}" for e in pts],
                hoverinfo="text",
            )
        )
    if not found:
        fig.add_annotation(
            text="No connectivity / partition / failure events recorded yet.",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font={"color": "#8B98A5", "size": 11},
        )
    apply_dark_plotly_layout(
        fig,
        title="Network & Fault Event Timeline",
        height=height,
        x_title="Simulation Tick",
        legend_horizontal=True,
        margin={"l": 90, "r": 18, "t": 40, "b": 62},
    )
    _ = ACCENT_AMBER
    return fig


def build_network_graph_figure(snapshot: SimulationSnapshot) -> go.Figure:
    """Backwards-compatible wrapper accepting a ``SimulationSnapshot``."""
    g = nx.Graph()
    state_by_id = {r.robot_id: r.operational_state for r in snapshot.robots}
    for r in snapshot.robots:
        g.add_node(r.robot_id, pos=r.position)
    for u, v, d in snapshot.network.active_edges:
        g.add_edge(u, v, distance=d)
    pos = {r.robot_id: r.position for r in snapshot.robots}
    components = [sorted(c) for c in snapshot.network.connected_components]
    comp_map = {rid: cid for cid, comp in enumerate(components) for rid in comp}

    fig = go.Figure()
    ex: list[float | None] = []
    ey: list[float | None] = []
    for u, v in g.edges():
        ex.extend([pos[u][0], pos[v][0], None])
        ey.extend([pos[u][1], pos[v][1], None])
    if ex:
        fig.add_trace(
            go.Scatter(x=ex, y=ey, mode="lines", line={"color": "rgba(57, 197, 207, 0.30)", "width": 1.4}, name="Active Link", hoverinfo="skip")
        )
    isolated = set(snapshot.network.isolated_robots)
    for cid in sorted(set(comp_map.values()) | {99}):
        nodes = [
            rid for rid in state_by_id
            if (99 if (state_by_id[rid] == "FAILED" or rid in isolated) else comp_map.get(rid, 99)) == cid
        ]
        if not nodes:
            continue
        fig.add_trace(
            go.Scatter(
                x=[pos[n][0] for n in nodes],
                y=[pos[n][1] for n in nodes],
                mode="markers+text",
                name="Isolated / Failed" if cid == 99 else f"Group {cid + 1} ({len(nodes)})",
                marker={"size": 16, "color": ACCENT_RED if cid == 99 else CHART_PALETTE[cid % len(CHART_PALETTE)]},
                text=nodes,
                textposition="top center",
            )
        )
    apply_dark_plotly_layout(
        fig,
        title=f"Communication Topology — Tick {snapshot.tick}",
        height=490,
        x_title="X (m)",
        y_title="Y (m)",
    )
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return fig

"""High-precision dark-graphite 2D tactical arena map for live & replay frames."""

from __future__ import annotations

import math
from typing import Any

import plotly.graph_objects as go

from resilient.core.state import SimulationSnapshot
from resilient.environment.obstacles import CircleObstacle, Point2D, RectObstacle
from resilient.environment.world import World
from resilient.visualization.replay import ReplayFrame
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_RED,
    BORDER,
    ROBOT_STATE_COLORS,
    TASK_STATE_COLORS,
    TEXT_PRIMARY,
    apply_dark_plotly_layout,
)

ROBOT_STATE_SYMBOLS: dict[str, str] = {
    "ACTIVE": "circle",
    "IDLE": "circle-open",
    "DEGRADED": "triangle-up",
    "COMMUNICATION_ISOLATED": "hexagon",
    "FAILED": "x",
    "RECOVERING": "diamond",
}


def _extract_world_geometry(world_or_dict: World | dict[str, Any]) -> tuple[float, float, list[dict[str, Any]], list[dict[str, Any]]]:
    d: dict[str, Any] = world_or_dict.to_dict() if isinstance(world_or_dict, World) else world_or_dict
    return (
        float(d["width"]),
        float(d["height"]),
        list(d.get("obstacles", [])),  # type: ignore[arg-type]
        list(d.get("zones", [])),  # type: ignore[arg-type]
    )


def build_replay_map_figure(
    frame: ReplayFrame,
    world: World | dict[str, Any],
    *,
    show_links: bool = True,
    show_partition_links: bool = True,
    show_assignments: bool = True,
    show_headings: bool = True,
    show_labels: bool = True,
    selected_robot_id: str | None = None,
    trajectories: dict[str, list[Point2D]] | None = None,
    height: int = 560,
) -> go.Figure:
    """Render a dark-graphite 2D tactical map from a ``ReplayFrame``."""
    w, h, obstacles, zones = _extract_world_geometry(world)
    fig = go.Figure()

    # World boundary frame
    fig.add_shape(
        type="rect",
        x0=0,
        y0=0,
        x1=w,
        y1=h,
        line={"color": BORDER, "width": 1.5},
        fillcolor="rgba(0,0,0,0)",
        layer="below",
    )

    # Zones & Obstacles
    for z in zones:
        ztype = str(z.get("zone_type", ""))
        fill = "rgba(210, 153, 34, 0.10)" if "comm" in ztype else "rgba(57, 197, 207, 0.06)"
        line_col = "rgba(210, 153, 34, 0.45)" if "comm" in ztype else "rgba(57, 197, 207, 0.30)"
        fig.add_shape(
            type="rect",
            x0=z["x_min"],
            y0=z["y_min"],
            x1=z["x_max"],
            y1=z["y_max"],
            fillcolor=fill,
            line={"width": 1, "dash": "dot", "color": line_col},
            layer="below",
        )
    for obs in obstacles:
        if obs.get("type") == "circle":
            cx, cy, rad = float(obs["cx"]), float(obs["cy"]), float(obs["radius"])
            fig.add_shape(
                type="circle",
                x0=cx - rad,
                y0=cy - rad,
                x1=cx + rad,
                y1=cy + rad,
                fillcolor="rgba(62, 74, 86, 0.65)",
                line={"color": "#4F6070", "width": 1.2},
            )
        else:
            fig.add_shape(
                type="rect",
                x0=obs["x_min"],
                y0=obs["y_min"],
                x1=obs["x_max"],
                y1=obs["y_max"],
                fillcolor="rgba(62, 74, 86, 0.65)",
                line={"color": "#4F6070", "width": 1.2},
            )

    pos_by_robot = {r.robot_id: (r.x, r.y) for r in frame.robots}
    pos_by_task = {t.task_id: (t.x, t.y) for t in frame.tasks}

    # Trajectories
    if trajectories:
        for rid, pts in trajectories.items():
            if len(pts) >= 2:
                is_sel = rid == selected_robot_id
                fig.add_trace(
                    go.Scatter(
                        x=[p[0] for p in pts],
                        y=[p[1] for p in pts],
                        mode="lines",
                        line={
                            "color": "rgba(57, 197, 207, 0.65)" if is_sel else "rgba(139, 152, 165, 0.22)",
                            "width": 2.0 if is_sel else 1.0,
                        },
                        hoverinfo="skip",
                        showlegend=False,
                    )
                )

    # Severed partition/isolation links
    if show_partition_links and frame.network.lost_partition_edges:
        px: list[float | None] = []
        py: list[float | None] = []
        for u, v in frame.network.lost_partition_edges[:60]:
            pu = pos_by_robot.get(u)
            pv = pos_by_robot.get(v)
            if pu and pv:
                px.extend([pu[0], pv[0], None])
                py.extend([pu[1], pv[1], None])
        if px:
            fig.add_trace(
                go.Scatter(
                    x=px,
                    y=py,
                    mode="lines",
                    name="Severed (Partition)",
                    line={"color": "rgba(224, 93, 86, 0.28)", "width": 1.0, "dash": "dot"},
                    hoverinfo="skip",
                )
            )

    # Active communication links
    if show_links and frame.network.active_edges:
        lx: list[float | None] = []
        ly: list[float | None] = []
        for u, v, _ in frame.network.active_edges:
            pu = pos_by_robot.get(u)
            pv = pos_by_robot.get(v)
            if pu and pv:
                lx.extend([pu[0], pv[0], None])
                ly.extend([pu[1], pv[1], None])
        if lx:
            fig.add_trace(
                go.Scatter(
                    x=lx,
                    y=ly,
                    mode="lines",
                    name="Active Links",
                    line={"color": "rgba(57, 197, 207, 0.16)", "width": 1.0},
                    hoverinfo="skip",
                )
            )

    # Assignment ownership vectors
    if show_assignments:
        ax: list[float | None] = []
        ay: list[float | None] = []
        for r in frame.robots:
            if r.active_task_id and r.active_task_id in pos_by_task and r.state != "FAILED":
                pt = pos_by_task[r.active_task_id]
                ax.extend([r.x, pt[0], None])
                ay.extend([r.y, pt[1], None])
        if ax:
            fig.add_trace(
                go.Scatter(
                    x=ax,
                    y=ay,
                    mode="lines",
                    name="Assignment Vector",
                    line={"color": "rgba(210, 153, 34, 0.52)", "width": 1.4, "dash": "dash"},
                    hoverinfo="skip",
                )
            )

    # Movement heading segments derived directly from velocity (vx, vy)
    if show_headings:
        hx: list[float | None] = []
        hy: list[float | None] = []
        for r in frame.robots:
            speed = math.hypot(r.vx, r.vy)
            if speed > 0.05 and r.state != "FAILED":
                scale = max(w, h) * 0.032 / speed
                hx.extend([r.x, r.x + r.vx * scale, None])
                hy.extend([r.y, r.y + r.vy * scale, None])
        if hx:
            fig.add_trace(
                go.Scatter(
                    x=hx,
                    y=hy,
                    mode="lines",
                    name="Heading",
                    line={"color": "rgba(230, 237, 243, 0.72)", "width": 1.6},
                    hoverinfo="skip",
                )
            )

    # Tasks grouped by state
    for state, color in TASK_STATE_COLORS.items():
        t_grp = [t for t in frame.tasks if t.state == state]
        if not t_grp:
            continue
        symbol = "square" if state == "COMPLETED" else ("x-thin" if state == "EXPIRED" else "diamond")
        fig.add_trace(
            go.Scatter(
                x=[t.x for t in t_grp],
                y=[t.y for t in t_grp],
                mode="markers+text" if show_labels else "markers",
                name=f"Task:{state}",
                marker={
                    "symbol": symbol,
                    "size": [7 + 1.6 * t.priority for t in t_grp],
                    "color": color,
                    "line": {"width": 0.9, "color": "#0D1114"},
                    "opacity": 0.75 if state == "COMPLETED" else 0.95,
                },
                text=[t.task_id for t in t_grp] if show_labels else None,
                textposition="bottom center",
                textfont={"size": 8, "color": "#8B98A5", "family": "IBM Plex Mono, monospace"},
                hovertext=[
                    f"TASK {t.task_id}<br>state={t.state}<br>owner={t.owner_id or '—'}<br>"
                    f"progress={t.progress_pct:.0f}%<br>prio={t.priority:.1f} | epoch={t.epoch}<br>"
                    f"caps={','.join(t.required_capabilities) or 'any'}"
                    for t in t_grp
                ],
                hoverinfo="text",
            )
        )

    # Selected robot highlight reticle
    if selected_robot_id and selected_robot_id in pos_by_robot:
        sx, sy = pos_by_robot[selected_robot_id]
        fig.add_trace(
            go.Scatter(
                x=[sx],
                y=[sy],
                mode="markers",
                name=f"Selected:{selected_robot_id}",
                marker={
                    "symbol": "circle-open",
                    "size": 28,
                    "color": ACCENT_CYAN,
                    "line": {"width": 2.0, "color": ACCENT_CYAN},
                },
                hoverinfo="skip",
                showlegend=False,
            )
        )

    # Robots grouped by operational state (customdata carries robot_id for click selection!)
    for state, color in ROBOT_STATE_COLORS.items():
        r_grp = [r for r in frame.robots if r.state == state]
        if not r_grp:
            continue
        fig.add_trace(
            go.Scatter(
                x=[r.x for r in r_grp],
                y=[r.y for r in r_grp],
                customdata=[[r.robot_id] for r in r_grp],
                mode="markers+text" if show_labels else "markers",
                name=f"Robot:{state}",
                marker={
                    "symbol": ROBOT_STATE_SYMBOLS.get(state, "circle"),
                    "size": 14,
                    "color": color,
                    "line": {"width": 1.6, "color": TEXT_PRIMARY if state != "IDLE" else color},
                },
                text=[r.robot_id for r in r_grp] if show_labels else None,
                textposition="top center",
                textfont={"size": 10, "color": TEXT_PRIMARY, "family": "IBM Plex Mono, monospace"},
                hovertext=[
                    f"ROBOT {r.robot_id}<br>state={r.state}<br>pos=({r.x:.1f}, {r.y:.1f})<br>"
                    f"battery={r.battery_pct:.1f}%<br>active={r.active_task_id or '—'}<br>"
                    f"done={r.completed_count} | yields={r.stale_yields}"
                    for r in r_grp
                ],
                hoverinfo="text",
            )
        )

    part_tag = " · PARTITION ACTIVE" if frame.network.partition_active else ""
    dup_tag = f" · DUP={frame.duplicate_assignment_now}" if frame.duplicate_assignment_now else ""
    title = (
        f"2D Tactical Arena · Tick {frame.tick} · "
        f"Completed {frame.completed_count}/{len(frame.tasks)}"
        f"{part_tag}{dup_tag}"
    )
    apply_dark_plotly_layout(
        fig,
        title=title,
        height=height,
        x_title="X (m)",
        y_title="Y (m)",
        legend_horizontal=True,
        margin={"l": 46, "r": 18, "t": 42, "b": 88},
    )
    fig.update_xaxes(range=[0, w], constrain="domain")
    fig.update_yaxes(range=[0, h], scaleanchor="x", scaleratio=1)
    fig.update_layout(clickmode="event+select")
    # Quiet unused warning on imported accents reserved for consistency
    _ = (ACCENT_AMBER, ACCENT_RED)
    return fig


def build_simulation_map_figure(
    snapshot: SimulationSnapshot,
    world: World,
    *,
    show_links: bool = True,
    show_assignments: bool = True,
    show_labels: bool = True,
    trajectories: dict[str, list[Point2D]] | None = None,
) -> go.Figure:
    """Backwards-compatible wrapper accepting a ``SimulationSnapshot``."""
    fig = go.Figure()
    for z in world.zones:
        fill = "rgba(210, 153, 34, 0.10)" if "comm" in z.zone_type.value else "rgba(57, 197, 207, 0.06)"
        fig.add_shape(
            type="rect",
            x0=z.x_min,
            y0=z.y_min,
            x1=z.x_max,
            y1=z.y_max,
            fillcolor=fill,
            line={"width": 1, "dash": "dot", "color": "#4F6070"},
        )
    for obs in world.obstacles:
        if isinstance(obs, CircleObstacle):
            fig.add_shape(
                type="circle",
                x0=obs.cx - obs.radius,
                y0=obs.cy - obs.radius,
                x1=obs.cx + obs.radius,
                y1=obs.cy + obs.radius,
                fillcolor="rgba(62, 74, 86, 0.65)",
                line={"color": "#4F6070"},
            )
        elif isinstance(obs, RectObstacle):
            fig.add_shape(
                type="rect",
                x0=obs.x_min,
                y0=obs.y_min,
                x1=obs.x_max,
                y1=obs.y_max,
                fillcolor="rgba(62, 74, 86, 0.65)",
                line={"color": "#4F6070"},
            )
    pos_by_robot = {r.robot_id: r.position for r in snapshot.robots}
    pos_by_task = {t.task_id: t.position for t in snapshot.tasks}

    if trajectories:
        for _rid, pts in trajectories.items():
            if len(pts) >= 2:
                tail = pts[-60:]
                fig.add_trace(
                    go.Scatter(
                        x=[p[0] for p in tail],
                        y=[p[1] for p in tail],
                        mode="lines",
                        line={"color": "rgba(139, 152, 165, 0.25)", "width": 1.2},
                        hoverinfo="skip",
                        showlegend=False,
                    )
                )
    if show_links and snapshot.network.active_edges:
        lx: list[float | None] = []
        ly: list[float | None] = []
        for u, v, _ in snapshot.network.active_edges:
            pu = pos_by_robot.get(u)
            pv = pos_by_robot.get(v)
            if pu and pv:
                lx.extend([pu[0], pv[0], None])
                ly.extend([pu[1], pv[1], None])
        fig.add_trace(
            go.Scatter(
                x=lx,
                y=ly,
                mode="lines",
                name="Active Links",
                line={"color": "rgba(57, 197, 207, 0.18)", "width": 1.0},
                hoverinfo="skip",
            )
        )
    if show_assignments:
        ax: list[float | None] = []
        ay: list[float | None] = []
        for r in snapshot.robots:
            if r.active_task_id and r.active_task_id in pos_by_task and r.operational_state != "FAILED":
                pt = pos_by_task[r.active_task_id]
                ax.extend([r.position[0], pt[0], None])
                ay.extend([r.position[1], pt[1], None])
        if ax:
            fig.add_trace(
                go.Scatter(
                    x=ax,
                    y=ay,
                    mode="lines",
                    name="Assignment Vector",
                    line={"color": "rgba(210, 153, 34, 0.55)", "width": 1.4, "dash": "dash"},
                    hoverinfo="skip",
                )
            )
    for state, color in TASK_STATE_COLORS.items():
        t_grp = [t for t in snapshot.tasks if t.state == state]
        if t_grp:
            fig.add_trace(
                go.Scatter(
                    x=[t.position[0] for t in t_grp],
                    y=[t.position[1] for t in t_grp],
                    mode="markers+text" if show_labels else "markers",
                    name=f"Task:{state}",
                    marker={"symbol": "diamond" if state != "COMPLETED" else "square", "size": 9, "color": color},
                    text=[t.task_id for t in t_grp] if show_labels else None,
                    textposition="bottom center",
                )
            )
    for state, color in ROBOT_STATE_COLORS.items():
        r_grp = [r for r in snapshot.robots if r.operational_state == state]
        if r_grp:
            fig.add_trace(
                go.Scatter(
                    x=[r.position[0] for r in r_grp],
                    y=[r.position[1] for r in r_grp],
                    mode="markers+text" if show_labels else "markers",
                    name=f"Robot:{state}",
                    marker={"symbol": ROBOT_STATE_SYMBOLS.get(state, "circle"), "size": 14, "color": color},
                    text=[r.robot_id for r in r_grp] if show_labels else None,
                    textposition="top center",
                )
            )
    apply_dark_plotly_layout(
        fig,
        title=f"Arena State — Tick {snapshot.tick} ({snapshot.completed_count}/{len(snapshot.tasks)})",
        height=560,
        x_title="X (m)",
        y_title="Y (m)",
        legend_horizontal=True,
    )
    fig.update_xaxes(range=[0, world.width])
    fig.update_yaxes(range=[0, world.height], scaleanchor="x", scaleratio=1)
    return fig

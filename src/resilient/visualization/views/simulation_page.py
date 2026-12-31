"""Page 2: Simulation execution, configuration, replay timeline, and interactive 2D map."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from resilient.core.configuration import CoordinationAlgorithm, FailureDetectorType
from resilient.experiments.scenarios import SCENARIO_NAMES, build_scenario
from resilient.visualization.replay import RobotFrame
from resilient.visualization.simulation_view import build_replay_map_figure
from resilient.visualization.state_manager import SimulationSessionManager, SimulationStatus
from resilient.visualization.theme import (
    ACCENT_CYAN,
    ACCENT_GREEN,
    ROBOT_STATE_COLORS,
    render_note,
    render_page_header,
)

REPLAY_DIR = Path("experiments/results/replays")


def _render_robot_quick_inspector(robot: RobotFrame, session: SimulationSessionManager, frame_tick: int) -> None:
    color = ROBOT_STATE_COLORS.get(robot.state, ACCENT_CYAN)
    st.markdown(
        f'<div class="res-panel">'
        f'<div class="res-panel-title">Robot Inspector · {robot.robot_id}</div>'
        f'<div class="res-mono" style="color:{color};font-weight:600;margin-bottom:6px;">{robot.state}</div>'
        f'<div class="res-mono" style="font-size:0.74rem;line-height:1.55;">'
        f'Pos: ({robot.x:.1f}, {robot.y:.1f}) m<br>'
        f'Vel: ({robot.vx:.2f}, {robot.vy:.2f}) m/tick<br>'
        f'Battery: {robot.battery_pct:.1f}%<br>'
        f'Active Task: {robot.active_task_id or "—"}<br>'
        f'Assigned Queue: {", ".join(robot.assigned_tasks) or "—"}<br>'
        f'Completed: {robot.completed_count}<br>'
        f'Stale Yields: {robot.stale_yields}<br>'
        f'Known Neighbors: {", ".join(robot.known_neighbors) or "none"}'
        f'</div></div>',
        unsafe_allow_html=True,
    )
    if robot.last_hb_rx:
        hb_items = [
            f"{pid}: t={t} (gap {max(0, frame_tick - t)})"
            for pid, t in sorted(robot.last_hb_rx.items())
        ]
        st.caption("Last Heartbeats: " + " · ".join(hb_items[:6]))
    sus_flagged = {pid: st_v for pid, st_v in robot.suspicion_states.items() if st_v != "HEALTHY"}
    if sus_flagged:
        st.caption("Non-healthy suspicion: " + ", ".join(f"{k}={v}" for k, v in sorted(sus_flagged.items())))

    recent = [
        e for e in session.replay.events
        if int(e["tick"]) <= frame_tick
        and (e.get("entity_id") == robot.robot_id or e.get("data", {}).get("observer") == robot.robot_id or e.get("data", {}).get("robot_id") == robot.robot_id)
    ][-5:]
    if recent:
        st.caption("Recent events:")
        for e in reversed(recent):
            st.text(f"t={e['tick']:>4} {e['event_type']} {e.get('entity_id') or ''}")


def render_simulation_page(session: SimulationSessionManager) -> None:
    cfg = session.config
    render_page_header(
        "Simulation & Replay",
        f"2D Point-Mass Arena · {cfg.world.width:.0f}×{cfg.world.height:.0f} m · "
        f"{len(session.replay.frames)} frame(s) captured (interval={session.snapshot_interval}t)",
        status=session.status.value,
    )

    if session.replay.truncated:
        render_note(
            f"Replay buffer reached max_frames={session.replay.max_frames}. Earlier or intermediate frames were omitted to bound RAM.",
            warn=True,
        )

    # Collapsible configuration drawer (avoids dominating vertical screen space)
    with st.expander("Configure & Launch Simulation / Load Saved Replay", expanded=False):
        tab_cfg, tab_load = st.tabs(["Configure Live Simulation", "Load / Save Replay"])
        with tab_cfg:
            c1, c2, c3, c4 = st.columns(4)
            scen = c1.selectbox("Scenario", list(SCENARIO_NAMES), index=SCENARIO_NAMES.index(cfg.scenario_name) if cfg.scenario_name in SCENARIO_NAMES else 0)
            alg = c2.selectbox("Allocator", ["cbba", "greedy"], index=0 if cfg.coordination.algorithm.value == "cbba" else 1)
            det_list = ["fixed", "immediate", "adaptive_ewma", "phi_accrual", "consensus", "classifier"]
            det = c3.selectbox("Detector", det_list, index=det_list.index(cfg.failure_detection.detector.value))
            pol_list = ["wait_until_confirmed", "immediate_on_suspect", "lease_expiry", "conservative_hold"]
            pol = c4.selectbox("Policy", pol_list, index=pol_list.index(cfg.recovery.reallocation_policy))

            d1, d2, d3, d4, d5 = st.columns(5)
            topo_list = ["full", "range", "k_nearest", "ring"]
            topo = d1.selectbox("Topology", topo_list, index=topo_list.index(cfg.communication.topology))
            loss_list = ["scenario_default", "none", "bernoulli", "gilbert_elliott", "distance"]
            loss_ovr = d2.selectbox("Loss Model", loss_list, index=0)
            loss_p = d3.slider("Bernoulli p", 0.0, 0.9, float(cfg.communication.bernoulli_loss or 0.2), 0.05)
            n_robots = d4.slider("Robots", 3, 30, int(cfg.robots.count))
            n_tasks = d5.slider("Tasks", 5, 80, int(cfg.tasks.count))

            e1, e2, e3, e4 = st.columns(4)
            ticks = int(e1.number_input("Horizon (ticks)", 50, 5000, int(cfg.duration_ticks), 50))
            seed = int(e2.number_input("Seed", 0, 999999, int(cfg.seed), 1))
            snap_int = int(e3.number_input("Snapshot interval", 1, 25, int(session.snapshot_interval), 1))
            play_spd = int(e4.slider("Ticks/live step", 1, 40, int(session.ticks_per_live_step)))

            if st.button("Apply Configuration & Reset Engine", type="primary", width="stretch"):
                new_cfg = build_scenario(
                    scen,
                    seed=seed,
                    algorithm=CoordinationAlgorithm(alg),
                    detector=FailureDetectorType(det),
                    duration_ticks=ticks,
                    num_robots=n_robots,
                    num_tasks=n_tasks,
                    packet_loss=loss_p,
                    reallocation_policy=pol,
                )
                new_cfg.world.width = 120.0
                new_cfg.world.height = 120.0
                new_cfg.tasks.cost_min = 12.0
                new_cfg.tasks.cost_max = 24.0
                new_cfg.communication.topology = topo  # type: ignore[assignment]
                if loss_ovr == "bernoulli":
                    new_cfg.communication.loss_model = "bernoulli"
                    new_cfg.communication.bernoulli_loss = loss_p
                elif loss_ovr == "gilbert_elliott":
                    new_cfg.communication.loss_model = "gilbert_elliott"
                elif loss_ovr == "distance":
                    new_cfg.communication.loss_model = "distance"
                elif loss_ovr == "none":
                    new_cfg.communication.loss_model = "none"
                session.ticks_per_live_step = play_spd
                session.configure(new_cfg, snapshot_interval=snap_int)
                st.rerun()

        with tab_load:
            col_save, col_load = st.columns(2)
            with col_save:
                save_name = st.text_input("Save filename", value=f"{cfg.scenario_name}_s{cfg.seed}.replay.json.gz")
                if st.button("Save Current Replay (.json.gz)", width="stretch"):
                    out_path = session.save_replay(REPLAY_DIR / save_name)
                    st.success(f"Saved {len(session.replay.frames)} frame(s) to {out_path}")
            with col_load:
                saved = sorted(REPLAY_DIR.glob("*.replay.json.gz")) if REPLAY_DIR.exists() else []
                if not saved:
                    st.caption("No saved replays found in `experiments/results/replays/`.")
                else:
                    pick = st.selectbox("Saved replay", [str(p) for p in saved])
                    if st.button("Load Selected Replay", width="stretch"):
                        session.load_replay(Path(pick))
                        st.rerun()

    # Live controls + Replay playback controls
    l_cols = st.columns([0.9, 0.9, 0.9, 1.25, 0.9, 0.7, 0.7, 0.7, 0.7, 0.7, 1.1])
    if l_cols[0].button("Run/Res", type="primary", width="stretch", disabled=not session.is_live() or session.status == SimulationStatus.COMPLETED):
        session.start()
        st.rerun()
    if l_cols[1].button("Pause", width="stretch"):
        session.pause()
        st.rerun()
    if l_cols[2].button("Step +1", width="stretch", disabled=not session.is_live() or session.status == SimulationStatus.COMPLETED):
        session.pause()
        session.advance_ticks(1)
        st.rerun()
    if l_cols[3].button("Run All", width="stretch", disabled=not session.is_live() or session.status == SimulationStatus.COMPLETED):
        with st.spinner("Running simulation..."):
            session.run_to_completion()
        st.rerun()
    if l_cols[4].button("Reset", width="stretch", disabled=not session.is_live()):
        session.reset()
        st.rerun()

    n_frames = len(session.replay.frames)
    if l_cols[5].button("⏮", help="Jump to beginning", width="stretch", disabled=n_frames <= 1):
        session.jump_to_start()
        st.rerun()
    if l_cols[6].button("◀", help="Step backward one snapshot", width="stretch", disabled=n_frames <= 1):
        session.step_playback_backward(1)
        st.rerun()
    play_label = "⏸" if session.playback_playing else "▶"
    if l_cols[7].button(play_label, help="Play/pause recorded replay", width="stretch", disabled=n_frames <= 1):
        session.pause()
        session.playback_playing = not session.playback_playing
        st.rerun()
    if l_cols[8].button("▶|", help="Step forward one snapshot", width="stretch", disabled=n_frames <= 1):
        session.step_playback_forward(1)
        st.rerun()
    if l_cols[9].button("⏭", help="Jump to end", width="stretch", disabled=n_frames <= 1):
        session.jump_to_end()
        st.rerun()
    session.playback_speed = int(l_cols[10].selectbox("Replay spd", [1, 2, 4, 8], index=[1, 2, 4, 8].index(session.playback_speed) if session.playback_speed in [1, 2, 4, 8] else 1, label_visibility="collapsed"))

    if n_frames > 1:
        new_idx = st.slider(
            "Replay Timeline (Snapshot Index)",
            min_value=0,
            max_value=n_frames - 1,
            value=min(session.playback_index, n_frames - 1),
            format="Frame %d",
        )
        if new_idx != session.playback_index:
            session.playback_playing = False
            session.seek(new_idx)

    frame = session.current_frame()
    if frame is None:
        st.warning("No frame recorded.")
        return

    # Toggle layers + honest 2D-only notice
    t1, t2, t3, t4, t5, t6 = st.columns(6)
    show_links = t1.checkbox("Links", value=True)
    show_part = t2.checkbox("Severed Links", value=True)
    show_assign = t3.checkbox("Assignments", value=True)
    show_head = t4.checkbox("Headings", value=True)
    show_labels = t5.checkbox("Labels", value=True)
    show_trails = t6.checkbox("Trails", value=True)

    col_map, col_insp = st.columns([2.6, 1.0])
    with col_map:
        trajs = session.replay.trajectory_until(frame.tick, tail=80) if show_trails else None
        fig = build_replay_map_figure(
            frame,
            session.replay.world_dict,
            show_links=show_links,
            show_partition_links=show_part,
            show_assignments=show_assign,
            show_headings=show_head,
            show_labels=show_labels,
            selected_robot_id=session.selected_robot_id,
            trajectories=trajs,
            height=560,
        )
        event: Any = st.plotly_chart(
            fig,
            width="stretch",
            on_select="rerun",
            selection_mode="points",
            key="arena_map_chart",
        )
        # Click-to-inspect handling via Plotly customdata
        if event is not None:
            sel = getattr(event, "selection", None)
            pts = sel.get("points", []) if isinstance(sel, dict) else getattr(sel, "points", [])
            for pt in pts:
                cd = pt.get("customdata") if isinstance(pt, dict) else None
                if isinstance(cd, list) and cd and isinstance(cd[0], str):
                    session.selected_robot_id = cd[0]
                    break

    with col_insp:
        rids = [r.robot_id for r in frame.robots]
        if rids:
            idx = rids.index(session.selected_robot_id) if session.selected_robot_id in rids else 0
            picked = st.selectbox("Inspect Robot (or click map)", rids, index=idx)
            session.selected_robot_id = picked
            robot = next(r for r in frame.robots if r.robot_id == picked)
            _render_robot_quick_inspector(robot, session, frame.tick)
        st.markdown(
            f'<div class="res-note" style="border-left-color:{ACCENT_GREEN};">'
            f'2D-only model: validated simulation uses 2D point-mass kinematics with no Z coordinate. '
            f'3D visualization is intentionally omitted rather than fabricating altitude or physics.'
            f'</div>',
            unsafe_allow_html=True,
        )


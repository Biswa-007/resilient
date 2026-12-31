"""RESILIENT V2 — Dark-graphite multi-agent robotics research control dashboard.

Thin Streamlit router delegating execution/state to ``SimulationSessionManager``
and UI sections to ``resilient.visualization.views``.
"""

from __future__ import annotations

import time

import streamlit as st

from resilient.visualization.state_manager import (
    SimulationSessionManager,
    SimulationStatus,
    create_default_session,
)
from resilient.visualization.theme import inject_theme, status_badge_html
from resilient.visualization.views import (
    render_comm_network,
    render_diagnostics,
    render_experiments_page,
    render_failure_detection,
    render_mission_control,
    render_recovery_ops,
    render_research_analytics,
    render_robot_fleet,
    render_simulation_page,
    render_task_management,
)

PAGES = (
    "Mission Control",
    "Simulation",
    "Robot Fleet",
    "Task Management",
    "Communication Network",
    "Failure Detection",
    "Recovery Operations",
    "Experiments",
    "Research Analytics",
    "System Diagnostics",
)


def _get_session() -> SimulationSessionManager:
    if "resilient_session" not in st.session_state:
        st.session_state.resilient_session = create_default_session()
    return st.session_state.resilient_session  # type: ignore[no-any-return]


def main() -> None:
    st.set_page_config(
        page_title="RESILIENT V2 · Robotics Lab",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_theme()
    session = _get_session()

    # Crisp dark sidebar navigation rail
    st.sidebar.markdown(
        '<div class="res-brand">RESILIENT V2</div>'
        '<div class="res-brand-sub">Multi-Agent Research Control</div>',
        unsafe_allow_html=True,
    )
    st.sidebar.markdown(status_badge_html(session.status.value), unsafe_allow_html=True)
    st.sidebar.caption(
        f"Tick `{session.current_tick()}/{session.config.duration_ticks}` · "
        f"`{session.config.coordination.algorithm.value.upper()}` · "
        f"`{session.config.failure_detection.detector.value}`"
    )
    st.sidebar.divider()
    page = st.sidebar.radio("Navigation", PAGES, label_visibility="collapsed")
    st.sidebar.divider()
    st.sidebar.caption(
        f"Source: `{session.data_source}`  \n"
        f"Frames: `{len(session.replay.frames)}`  \n"
        f"Seed: `{session.config.seed}` · Hash: `{session.config.config_hash()}`"
    )

    # Advance live simulation when RUNNING
    if session.status == SimulationStatus.RUNNING and session.is_live():
        session.advance_ticks(session.ticks_per_live_step, force_capture=False)

    # Advance replay playback when playing recorded frames
    if session.playback_playing and session.replay.frames:
        nxt = session.playback_index + session.playback_speed
        if nxt >= len(session.replay.frames) - 1:
            session.seek(len(session.replay.frames) - 1)
            session.playback_playing = False
        else:
            session.seek(nxt)

    # Route to selected page
    if page == PAGES[0]:
        render_mission_control(session)
    elif page == PAGES[1]:
        render_simulation_page(session)
    elif page == PAGES[2]:
        render_robot_fleet(session)
    elif page == PAGES[3]:
        render_task_management(session)
    elif page == PAGES[4]:
        render_comm_network(session)
    elif page == PAGES[5]:
        render_failure_detection(session)
    elif page == PAGES[6]:
        render_recovery_ops(session)
    elif page == PAGES[7]:
        render_experiments_page()
    elif page == PAGES[8]:
        render_research_analytics()
    elif page == PAGES[9]:
        render_diagnostics(session)

    # Lightweight auto-rerun loop while live running or playing replay
    if (session.status == SimulationStatus.RUNNING and session.is_live()) or session.playback_playing:
        time.sleep(0.12)
        st.rerun()


if __name__ == "__main__":
    main()

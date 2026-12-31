"""Page 10: System Diagnostics — runtime, memory, snapshots, messages, config, and errors."""

from __future__ import annotations

import json
import platform

import pandas as pd
import streamlit as st

from resilient import __version__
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


def render_diagnostics(session: SimulationSessionManager) -> None:
    frame = session.current_frame()
    cfg = session.config
    rss_mb = session.process_rss_mb()
    snap_bytes = session.replay.estimated_memory_bytes()
    render_page_header(
        "System Diagnostics",
        f"RESILIENT v{__version__} · Python {platform.python_version()} · Data Source: {session.data_source}",
        status=session.status.value,
    )

    if session.last_error:
        st.error(session.last_error)
        if session.last_traceback:
            with st.expander("Traceback Details"):
                st.code(session.last_traceback)

    if session.replay.truncated:
        render_note(
            f"Replay buffer hit max_frames={session.replay.max_frames}. Some intermediate frames were dropped to protect 8 GB host RAM.",
            warn=True,
        )

    render_kpi_strip(
        [
            ("Runtime", f"{session.cumulative_runtime_s:.3f}s" if session.is_live() else "—", "live CPU time", ACCENT_CYAN),
            ("Process RSS", f"{rss_mb:.1f} MB", "peak maxrss", ACCENT_AMBER if rss_mb > 600 else ACCENT_GREEN),
            ("Snapshots", str(len(session.replay.frames)), f"~{snap_bytes / 1024.0:.1f} KB est.", ACCENT_CYAN),
            ("Events Logged", str(len(session.replay.events)), f"interval={session.snapshot_interval}t", ACCENT_CYAN),
            ("Msgs Sent", str(frame.network.total_sent) if frame else "—", f"{frame.network.total_delivered if frame else '—'} delivered", ACCENT_CYAN),
            ("Config Hash", cfg.config_hash(), f"seed={cfg.seed}", ACCENT_GREEN),
        ]
    )

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Runtime & Completion Metadata")
        meta = [
            ("Status", session.status.value),
            ("Data Source", session.data_source),
            ("Live Engine Attached", str(session.engine is not None)),
            ("Engine Finished", str(session.engine.finished) if session.engine is not None else "N/A (file replay)"),
            ("Current Tick", f"{session.current_tick()} / {cfg.duration_ticks}"),
            ("Replay Cursor", f"Frame {session.playback_index + 1} / {len(session.replay.frames)}"),
            ("Replay Truncated", str(session.replay.truncated)),
            ("Platform", platform.platform()),
            ("Last Error", session.last_error or "None"),
        ]
        st.dataframe(pd.DataFrame(meta, columns=["Field", "Value"]), width="stretch", hide_index=True)

    with c2:
        st.markdown("#### Network Drop Counters (Latest Frame)")
        if frame is not None:
            ns = frame.network
            st.dataframe(
                pd.DataFrame(
                    [
                        ("total_sent (attempted hops)", ns.total_sent),
                        ("total_delivered", ns.total_delivered),
                        ("lost_channel", ns.lost_channel),
                        ("lost_partition", ns.lost_partition),
                        ("lost_range", ns.lost_range),
                        ("lost_bandwidth", ns.lost_bandwidth),
                        ("lost_ttl", ns.lost_ttl),
                        ("avg_latency (ticks)", ns.avg_latency if ns.avg_latency is not None else "—"),
                    ],
                    columns=["Counter", "Value"],
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("No frame data available.")

    with st.expander("Full Validated Configuration Snapshot (JSON)", expanded=False):
        st.code(json.dumps(cfg.model_dump(mode="json"), indent=2), language="json")
    _ = ACCENT_RED


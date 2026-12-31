"""Dark-graphite robotics laboratory design system for RESILIENT V2."""

from __future__ import annotations

import html
from typing import Any

import plotly.graph_objects as go
import streamlit as st

# Restrained high-contrast laboratory palette
BG_PRIMARY = "#0D1114"
BG_PANEL = "#141A1F"
BG_ELEVATED = "#1B232A"
BORDER = "#26313A"
TEXT_PRIMARY = "#E6EDF3"
TEXT_SECONDARY = "#8B98A5"
TEXT_MUTED = "#5F6E7C"

ACCENT_GREEN = "#3FB950"
ACCENT_CYAN = "#39C5CF"
ACCENT_AMBER = "#D29922"
ACCENT_RED = "#E05D56"
ACCENT_VIOLET = "#A371F7"
ACCENT_SLATE = "#6E7C8A"

CHART_PALETTE = [
    ACCENT_CYAN,
    ACCENT_AMBER,
    ACCENT_GREEN,
    ACCENT_VIOLET,
    ACCENT_RED,
    "#58A6FF",
    "#8B949E",
]

STATUS_COLORS: dict[str, str] = {
    "READY": ACCENT_CYAN,
    "RUNNING": ACCENT_GREEN,
    "PAUSED": ACCENT_AMBER,
    "COMPLETED": ACCENT_GREEN,
    "FAILED": ACCENT_RED,
}

ROBOT_STATE_COLORS: dict[str, str] = {
    "ACTIVE": ACCENT_CYAN,
    "IDLE": "#5E819D",
    "DEGRADED": ACCENT_AMBER,
    "COMMUNICATION_ISOLATED": ACCENT_VIOLET,
    "FAILED": ACCENT_RED,
    "RECOVERING": ACCENT_GREEN,
}

TASK_STATE_COLORS: dict[str, str] = {
    "UNASSIGNED": "#6E7C8A",
    "ASSIGNED": ACCENT_AMBER,
    "IN_PROGRESS": ACCENT_CYAN,
    "COMPLETED": ACCENT_GREEN,
    "BLOCKED": ACCENT_VIOLET,
    "EXPIRED": ACCENT_RED,
}


DARK_CSS = f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');

  html, body, [class*="css"] {{
    font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif;
    color: {TEXT_PRIMARY};
  }}

  .stApp {{
    background-color: {BG_PRIMARY};
  }}

  [data-testid="stHeader"] {{
    background: rgba(13, 17, 20, 0.92);
    border-bottom: 1px solid {BORDER};
  }}

  [data-testid="stSidebar"] {{
    background-color: {BG_PANEL};
    border-right: 1px solid {BORDER};
  }}

  [data-testid="stSidebar"] > div:first-child {{
    padding-top: 1.0rem;
  }}

  .block-container {{
    padding-top: 1.25rem;
    padding-bottom: 1.8rem;
    max-width: 1480px;
  }}

  h1, h2, h3, h4 {{
    color: {TEXT_PRIMARY};
    font-weight: 600;
    letter-spacing: -0.015em;
  }}

  /* Compact restrained buttons */
  .stButton > button {{
    background-color: {BG_ELEVATED};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 4px;
    font-size: 0.80rem;
    font-weight: 500;
    padding: 0.34rem 0.65rem;
    transition: border-color 120ms ease, background-color 120ms ease;
  }}
  .stButton > button:hover {{
    border-color: {ACCENT_CYAN};
    background-color: #212B34;
    color: {TEXT_PRIMARY};
  }}
  .stButton > button[kind="primary"] {{
    background-color: #163322;
    border-color: {ACCENT_GREEN};
    color: #B4F1BF;
  }}
  .stButton > button[kind="primary"]:hover {{
    background-color: #1E442D;
    border-color: #56D364;
  }}

  /* Inputs & dataframes */
  [data-testid="stDataFrame"] {{
    border: 1px solid {BORDER};
    border-radius: 4px;
    overflow: hidden;
  }}

  [data-testid="stMetric"] {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 0.55rem 0.75rem;
  }}
  [data-testid="stMetricLabel"] {{
    color: {TEXT_SECONDARY};
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.055em;
  }}
  [data-testid="stMetricValue"] {{
    color: {TEXT_PRIMARY};
    font-family: 'IBM Plex Mono', monospace;
    font-size: 1.22rem;
    font-weight: 600;
  }}

  /* Radio navigation styled as crisp lab rail */
  [data-testid="stSidebar"] .stRadio > div {{
    gap: 2px;
  }}
  [data-testid="stSidebar"] .stRadio label {{
    padding: 0.30rem 0.55rem;
    border-radius: 4px;
    border: 1px solid transparent;
    font-size: 0.84rem;
    color: {TEXT_SECONDARY};
  }}
  [data-testid="stSidebar"] .stRadio label:hover {{
    background-color: {BG_ELEVATED};
    color: {TEXT_PRIMARY};
  }}

  hr {{
    border-color: {BORDER};
    margin: 0.65rem 0;
  }}

  /* Custom laboratory components */
  .res-header-bar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0.60rem 0.95rem;
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 4px;
    margin-bottom: 0.85rem;
  }}
  .res-header-title {{
    font-size: 1.05rem;
    font-weight: 600;
    color: {TEXT_PRIMARY};
    letter-spacing: -0.01em;
  }}
  .res-header-sub {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.74rem;
    color: {TEXT_SECONDARY};
    margin-top: 2px;
  }}
  .res-badge {{
    display: inline-block;
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.06em;
    padding: 0.20rem 0.55rem;
    border-radius: 3px;
    border: 1px solid currentColor;
  }}
  .res-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
    gap: 0.50rem;
    margin-bottom: 0.80rem;
  }}
  .res-kpi {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 0.55rem 0.72rem;
  }}
  .res-kpi-label {{
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: {TEXT_SECONDARY};
    margin-bottom: 0.20rem;
  }}
  .res-kpi-val {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 1.15rem;
    font-weight: 600;
    color: {TEXT_PRIMARY};
    line-height: 1.2;
  }}
  .res-kpi-sub {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.67rem;
    color: {TEXT_MUTED};
    margin-top: 2px;
  }}
  .res-panel {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 0.75rem 0.90rem;
    margin-bottom: 0.75rem;
  }}
  .res-panel-title {{
    font-size: 0.73rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    color: {TEXT_SECONDARY};
    margin-bottom: 0.45rem;
    border-bottom: 1px solid {BORDER};
    padding-bottom: 0.30rem;
  }}
  .res-brand {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.95rem;
    font-weight: 600;
    letter-spacing: 0.14em;
    color: {TEXT_PRIMARY};
    margin-bottom: 2px;
  }}
  .res-brand-sub {{
    font-size: 0.70rem;
    color: {TEXT_MUTED};
    letter-spacing: 0.04em;
    text-transform: uppercase;
    margin-bottom: 0.6rem;
  }}
  .res-mono {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.78rem;
  }}
  .res-note {{
    font-size: 0.78rem;
    color: {TEXT_SECONDARY};
    background-color: {BG_ELEVATED};
    border-left: 2px solid {ACCENT_CYAN};
    padding: 0.45rem 0.70rem;
    border-radius: 0 3px 3px 0;
    margin: 0.45rem 0;
  }}
  .res-warn {{
    font-size: 0.78rem;
    color: #F0C969;
    background-color: #211B0F;
    border-left: 2px solid {ACCENT_AMBER};
    padding: 0.45rem 0.70rem;
    border-radius: 0 3px 3px 0;
    margin: 0.45rem 0;
  }}
</style>
"""


def inject_theme() -> None:
    """Inject the dark-graphite laboratory stylesheet once per rerun."""
    st.markdown(DARK_CSS, unsafe_allow_html=True)


def status_badge_html(status: str) -> str:
    color = STATUS_COLORS.get(status, ACCENT_SLATE)
    safe = html.escape(status)
    return f'<span class="res-badge" style="color:{color};background:{color}1A;">{safe}</span>'


def render_page_header(title: str, subtitle: str, status: str | None = None) -> None:
    badge = status_badge_html(status) if status else ""
    st.markdown(
        f'<div class="res-header-bar">'
        f'<div><div class="res-header-title">{html.escape(title)}</div>'
        f'<div class="res-header-sub">{html.escape(subtitle)}</div></div>'
        f'<div>{badge}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_kpi_strip(items: list[tuple[str, str, str, str]]) -> None:
    """Render compact monospace KPI tiles: ``(label, value, subtext, accent_hex)``."""
    cells = []
    for label, value, sub, accent in items:
        cells.append(
            f'<div class="res-kpi" style="border-top:2px solid {accent};">'
            f'<div class="res-kpi-label">{html.escape(label)}</div>'
            f'<div class="res-kpi-val">{html.escape(value)}</div>'
            f'<div class="res-kpi-sub">{html.escape(sub)}</div>'
            f'</div>'
        )
    st.markdown(f'<div class="res-kpi-grid">{"".join(cells)}</div>', unsafe_allow_html=True)


def render_note(text: str, *, warn: bool = False) -> None:
    cls = "res-warn" if warn else "res-note"
    st.markdown(f'<div class="{cls}">{html.escape(text)}</div>', unsafe_allow_html=True)


def apply_dark_plotly_layout(
    fig: go.Figure,
    *,
    title: str | None = None,
    height: int = 420,
    x_title: str | None = None,
    y_title: str | None = None,
    margin: dict[str, int] | None = None,
    legend_horizontal: bool = False,
) -> go.Figure:
    """Apply consistent dark-graphite laboratory styling to any Plotly figure."""
    layout_kw: dict[str, Any] = {
        "template": "plotly_dark",
        "paper_bgcolor": BG_PANEL,
        "plot_bgcolor": BG_PRIMARY,
        "font": {
            "family": "IBM Plex Sans, system-ui, sans-serif",
            "color": TEXT_PRIMARY,
            "size": 11,
        },
        "height": height,
        "margin": margin or {"l": 48, "r": 20, "t": 44 if title else 24, "b": 52},
        "xaxis": {
            "gridcolor": "#1E2730",
            "zerolinecolor": BORDER,
            "linecolor": BORDER,
            "tickfont": {"family": "IBM Plex Mono, monospace", "size": 10, "color": TEXT_SECONDARY},
        },
        "yaxis": {
            "gridcolor": "#1E2730",
            "zerolinecolor": BORDER,
            "linecolor": BORDER,
            "tickfont": {"family": "IBM Plex Mono, monospace", "size": 10, "color": TEXT_SECONDARY},
        },
        "hoverlabel": {
            "bgcolor": BG_ELEVATED,
            "bordercolor": BORDER,
            "font": {"family": "IBM Plex Mono, monospace", "size": 11, "color": TEXT_PRIMARY},
        },
    }
    if title is not None:
        layout_kw["title"] = {
            "text": title,
            "font": {"size": 13, "color": TEXT_PRIMARY, "family": "IBM Plex Sans, sans-serif"},
            "x": 0.01,
            "xanchor": "left",
        }
    if legend_horizontal:
        layout_kw["legend"] = {
            "orientation": "h",
            "yanchor": "top",
            "y": -0.14,
            "bgcolor": "rgba(0,0,0,0)",
            "font": {"size": 10, "color": TEXT_SECONDARY},
        }
    else:
        layout_kw["legend"] = {
            "bgcolor": "rgba(0,0,0,0)",
            "font": {"size": 10, "color": TEXT_SECONDARY},
        }
    fig.update_layout(**layout_kw)
    if x_title is not None:
        fig.update_xaxes(title_text=x_title, title_font={"size": 11, "color": TEXT_SECONDARY})
    if y_title is not None:
        fig.update_yaxes(title_text=y_title, title_font={"size": 11, "color": TEXT_SECONDARY})
    return fig


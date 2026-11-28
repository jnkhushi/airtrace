"""Presentation helpers: page chrome, KPI cards, callouts and Plotly defaults."""

from __future__ import annotations

import html
from itertools import count
from typing import Iterable, Sequence

import plotly.graph_objects as go
import streamlit as st

from app.airtrace import settings as S

_RENDER_IDS = count(1)


def inject_css() -> None:
    st.markdown(
        f"""
        <style>
        :root {{
            --ink: {S.INK};
            --muted: {S.MUTED};
            --paper: {S.PAPER};
            --card: {S.CARD};
            --border: {S.BORDER};
            --teal: {S.TEAL};
            --amber: {S.AMBER};
            --clay: {S.CLAY};
        }}
        html, body, [class*="css"] {{
            font-family: {S.FONT_STACK};
        }}
        .stApp {{
            background: {S.PAPER};
            color: {S.INK};
        }}
        .block-container {{
            padding-top: 1.7rem;
            padding-bottom: 3rem;
            max-width: 1480px;
        }}
        header[data-testid="stHeader"] {{
            background: transparent;
        }}
        #MainMenu, footer {{ visibility: hidden; }}
        [data-testid="stSidebar"] {{
            background: {S.INK};
            border-right: 0;
        }}
        [data-testid="stSidebar"] * {{
            color: #F7F4EC;
        }}
        [data-testid="stSidebar"] .block-container {{
            padding-top: 1.6rem;
        }}
        [data-testid="stSidebar"] div[role="radiogroup"] {{
            gap: 0.28rem;
        }}
        [data-testid="stSidebar"] div[role="radiogroup"] label {{
            border-radius: 8px;
            padding: 0.53rem 0.65rem;
            border: 1px solid transparent;
            transition: background 120ms ease, border-color 120ms ease;
        }}
        [data-testid="stSidebar"] div[role="radiogroup"] label:hover {{
            background: rgba(255,255,255,0.06);
            border-color: rgba(255,255,255,0.12);
        }}
        [data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {{
            background: rgba(14,124,134,0.24);
            border-color: rgba(14,124,134,0.65);
        }}
        [data-testid="stSidebar"] div[role="radiogroup"] label p {{
            font-size: 0.83rem;
            line-height: 1.25;
            letter-spacing: 0.01em;
        }}
        [data-testid="stSidebar"] hr {{
            border-color: rgba(255,255,255,0.13);
        }}
        h1, h2, h3 {{
            color: {S.INK};
            letter-spacing: -0.02em;
        }}
        a {{ color: {S.TEAL}; }}
        .sidebar-brand {{
            display: flex;
            align-items: center;
            gap: 0.72rem;
            margin-bottom: 1.25rem;
        }}
        .brand-mark {{
            width: 2.45rem;
            height: 2.45rem;
            border-radius: 10px;
            background: {S.TEAL};
            color: white;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: 700;
            font-size: 0.95rem;
            letter-spacing: 0.08em;
        }}
        .brand-name {{
            font-size: 1.02rem;
            font-weight: 650;
            line-height: 1.05;
        }}
        .brand-sub {{
            color: rgba(247,244,236,0.63);
            font-size: 0.72rem;
            line-height: 1.25;
            margin-top: 0.18rem;
        }}
        .hero-kicker {{
            color: {S.TEAL};
            font-size: 0.69rem;
            font-weight: 700;
            letter-spacing: 0.17em;
            text-transform: uppercase;
            margin-bottom: 0.55rem;
        }}
        .hero-title {{
            color: {S.INK};
            font-size: clamp(1.75rem, 2.5vw, 2.45rem);
            line-height: 1.08;
            font-weight: 660;
            letter-spacing: -0.035em;
            margin: 0;
        }}
        .hero-lede {{
            color: {S.MUTED};
            font-size: 0.98rem;
            line-height: 1.55;
            max-width: 72ch;
            margin-top: 0.55rem;
            margin-bottom: 0.2rem;
        }}
        .metric-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
            gap: 0.7rem;
            margin: 0.65rem 0 0.45rem 0;
        }}
        .metric-card {{
            background: {S.CARD};
            border: 1px solid {S.BORDER};
            border-top: 3px solid var(--accent, {S.TEAL});
            border-radius: 10px;
            padding: 0.82rem 0.9rem 0.78rem 0.9rem;
            min-height: 5.3rem;
            box-shadow: 0 1px 0 rgba(22,36,46,0.03);
        }}
        .metric-label {{
            color: {S.MUTED};
            font-size: 0.68rem;
            font-weight: 650;
            letter-spacing: 0.075em;
            text-transform: uppercase;
            line-height: 1.25;
        }}
        .metric-value {{
            color: {S.INK};
            font-size: 1.55rem;
            font-weight: 680;
            letter-spacing: -0.035em;
            line-height: 1.15;
            margin-top: 0.28rem;
            font-variant-numeric: tabular-nums;
        }}
        .metric-detail {{
            color: {S.MUTED};
            font-size: 0.72rem;
            line-height: 1.35;
            margin-top: 0.18rem;
        }}
        .section-title {{
            color: {S.INK};
            font-size: 1.13rem;
            font-weight: 680;
            letter-spacing: -0.018em;
            margin: 1.15rem 0 0.1rem 0;
        }}
        .section-sub {{
            color: {S.MUTED};
            font-size: 0.83rem;
            line-height: 1.45;
            margin: 0 0 0.45rem 0;
            max-width: 95ch;
        }}
        .note {{
            border: 1px solid {S.BORDER};
            border-left: 4px solid var(--tone, {S.TEAL});
            background: var(--tone-bg, {S.TEAL_LIGHT});
            border-radius: 8px;
            padding: 0.75rem 0.9rem;
            margin: 0.55rem 0 0.65rem 0;
        }}
        .note-title {{
            color: {S.INK};
            font-size: 0.77rem;
            font-weight: 700;
            letter-spacing: 0.055em;
            text-transform: uppercase;
            margin-bottom: 0.18rem;
        }}
        .note-body {{
            color: {S.INK};
            font-size: 0.83rem;
            line-height: 1.52;
        }}
        .empty {{
            border: 1px dashed {S.BORDER};
            border-radius: 10px;
            background: {S.CARD};
            padding: 1.6rem 1.2rem;
            text-align: center;
            color: {S.MUTED};
            font-size: 0.9rem;
        }}
        .source {{
            color: {S.FAINT};
            font-size: 0.69rem;
            line-height: 1.4;
            margin-top: 0.25rem;
        }}
        .tag {{
            display: inline-block;
            border-radius: 999px;
            background: {S.TEAL_LIGHT};
            color: {S.TEAL_DARK};
            border: 1px solid rgba(14,124,134,0.2);
            padding: 0.1rem 0.45rem;
            font-size: 0.68rem;
            font-weight: 650;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            margin-right: 0.28rem;
        }}
        .tag.warn {{
            background: {S.AMBER_LIGHT};
            color: #7B5210;
            border-color: rgba(216,154,43,0.35);
        }}
        .tag.clay {{
            background: {S.CLAY_LIGHT};
            color: #7C2F21;
            border-color: rgba(184,83,59,0.28);
        }}
        .stDownloadButton button {{
            border-radius: 8px;
            border: 1px solid {S.BORDER};
        }}
        [data-testid="stDataFrame"] {{
            border: 1px solid {S.BORDER};
            border-radius: 8px;
            overflow: hidden;
        }}
        .stTabs [data-baseweb="tab-list"] {{
            gap: 0.35rem;
        }}
        .stTabs [data-baseweb="tab"] {{
            border-radius: 8px 8px 0 0;
        }}
        @media (max-width: 700px) {{
            .metric-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
            .metric-value {{ font-size: 1.3rem; }}
            .block-container {{ padding-left: 1rem; padding-right: 1rem; }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def sidebar_brand() -> None:
    st.sidebar.markdown(
        f"""
        <div class="sidebar-brand">
          <div class="brand-mark">AT</div>
          <div>
            <div class="brand-name">{html.escape(S.APP_TITLE)}</div>
            <div class="brand-sub">Stubble burning x air quality<br/>2015-2020</div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def page_header(kicker: str, title: str, lede: str) -> None:
    render_id = next(_RENDER_IDS)
    st.session_state["_airtrace_render_id"] = render_id
    st.markdown(
        f"""
        <div class="hero-kicker" data-render-id="{render_id}">{html.escape(kicker)}</div>
        <h1 class="hero-title">{html.escape(title)}</h1>
        <p class="hero-lede">{html.escape(lede)}</p>
        """,
        unsafe_allow_html=True,
    )


def section_title(title: str, sub: str | None = None) -> None:
    body = f'<div class="section-title">{html.escape(title)}</div>'
    if sub:
        body += f'<div class="section-sub">{html.escape(sub)}</div>'
    st.markdown(body, unsafe_allow_html=True)


def kpi_grid(items: Sequence[tuple[str, str, str, str]]) -> None:
    """Each item is (label, value, detail, accent colour)."""
    cards = []
    for label, value, detail, accent in items:
        cards.append(
            f'<div class="metric-card" style="--accent:{html.escape(accent)}">'
            f'<div class="metric-label">{html.escape(label)}</div>'
            f'<div class="metric-value">{html.escape(value)}</div>'
            f'<div class="metric-detail">{html.escape(detail)}</div>'
            "</div>"
        )
    st.markdown(f'<div class="metric-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def note_box(title: str, body: str, tone: str = "info") -> None:
    if tone == "warn":
        border, background = S.AMBER, S.AMBER_LIGHT
    elif tone == "risk":
        border, background = S.CLAY, S.CLAY_LIGHT
    elif tone == "good":
        border, background = S.GREEN, "#E7EFE8"
    else:
        border, background = S.TEAL, S.TEAL_LIGHT
    st.markdown(
        f"""
        <div class="note" style="--tone:{border};--tone-bg:{background}">
          <div class="note-title">{html.escape(title)}</div>
          <div class="note-body">{body}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def empty_state(message: str) -> None:
    st.markdown(f'<div class="empty">{html.escape(message)}</div>', unsafe_allow_html=True)


def chart_caption(text: str) -> None:
    render_id = st.session_state.get("_airtrace_render_id", 0)
    st.markdown(
        f'<div class="source" data-render-id="{render_id}">{html.escape(text)}</div>',
        unsafe_allow_html=True,
    )


def plotly_theme(
    fig: go.Figure,
    *,
    height: int = 380,
    hovermode: str | None = None,
    legend: bool = True,
    margin_left: int = 16,
    margin_right: int = 16,
    margin_bottom: int = 24,
) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=margin_left, r=margin_right, t=36, b=margin_bottom),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=S.FONT_STACK, color=S.INK, size=12),
        colorway=[
            S.TEAL,
            S.AMBER,
            S.CLAY,
            "#1B365D",
            "#8B5E83",
            "#4F7A5A",
        ],
        hoverlabel=dict(
            bgcolor=S.CARD,
            bordercolor=S.BORDER,
            font=dict(family=S.FONT_STACK, color=S.INK, size=12),
        ),
        showlegend=legend,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="left",
            x=0,
            font=dict(size=10.5),
            bgcolor="rgba(0,0,0,0)",
        ),
    )
    if hovermode:
        fig.update_layout(hovermode=hovermode)
    fig.update_xaxes(
        showgrid=False,
        zeroline=False,
        linecolor=S.BORDER,
        tickfont=dict(color=S.MUTED, size=10.5),
        title_font=dict(color=S.MUTED, size=11),
    )
    fig.update_yaxes(
        gridcolor=S.GRID,
        zeroline=False,
        linecolor=S.BORDER,
        tickfont=dict(color=S.MUTED, size=10.5),
        title_font=dict(color=S.MUTED, size=11),
    )
    return fig


def render_plot(
    fig: go.Figure,
    *,
    height: int = 380,
    hovermode: str | None = None,
    legend: bool = True,
    margin_left: int = 16,
    margin_right: int = 16,
    margin_bottom: int = 24,
) -> None:
    plotly_theme(
        fig,
        height=height,
        hovermode=hovermode,
        legend=legend,
        margin_left=margin_left,
        margin_right=margin_right,
        margin_bottom=margin_bottom,
    )
    st.plotly_chart(fig, width="stretch", config=S.PLOTLY_CONFIG, theme=None)


def download_csv(frame, filename: str, label: str = "Download CSV") -> None:
    st.download_button(
        label,
        data=frame.to_csv(index=False).encode("utf-8"),
        file_name=filename,
        mime="text/csv",
        width="content",
    )


def compact_table(frame, *, height: int | str | None = None, columns: Iterable[str] | None = None) -> None:
    view = frame.loc[:, list(columns)] if columns else frame
    st.dataframe(
        view,
        width="stretch",
        hide_index=True,
        height="content" if height is None else height,
    )
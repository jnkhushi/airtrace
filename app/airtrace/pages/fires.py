"""Page 2: interactive fire-detection map and fire-season trends."""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from app.airtrace import data as D
from app.airtrace import formatting as F
from app.airtrace import settings as S
from app.airtrace import theme as T


def render() -> None:
    T.page_header(
        "Fire activity / VIIRS 375 m",
        "Where and when the archive detected burning",
        "Each dot is a satellite hotspot detection, not a confirmed individual farm fire. "
        "The map, counts and FRP summaries use the Stage 2 fire table filtered to nominal and high confidence.",
    )

    filters = st.columns([1.35, 1.05, 0.9], gap="medium")
    with filters[0]:
        area = st.selectbox(
            "Area",
            ["Study bounding box"] + [f"Within 300 km of {city}" for city in S.CITIES],
            key="fire_area",
            help="A city view keeps detections inside that city's Stage 3 300 km disk.",
        )
    with filters[1]:
        date_value = st.date_input(
            "Date range (IST)",
            value=(date(2019, 10, 1), date(2019, 11, 30)),
            min_value=date(2015, 1, 1),
            max_value=date(2020, 12, 31),
            key="fire_dates",
        )
    with filters[2]:
        confidence = st.multiselect(
            "Confidence",
            ["H", "N"],
            default=["H", "N"],
            key="fire_confidence",
            help="Low-confidence detections were excluded in Stage 2 and are not available here.",
        )

    start, end = _normalise_dates(date_value)
    if start is None:
        st.error("Choose a start and an end date.")
        return
    if start > end:
        st.error("The start date must not be after the end date.")
        return
    if not confidence:
        T.empty_state("Select at least one confidence category, or clear the filter by choosing H and N.")
        return

    city = None if area == "Study bounding box" else area.removeprefix("Within 300 km of ")
    with st.spinner("Reading the fire archive for this window..."):
        fires = D.load_fires(start, end, city)
    if not fires.empty:
        fires = fires[fires["confidence"].isin(confidence)].copy()

    if fires.empty:
        T.empty_state("No detections match this area, date range and confidence selection.")
        T.note_box(
            "Why a zero here is real",
            "A zero count means the archive has no matching detection in this selection. "
            "The dashboard does not invent a background fire count.",
        )
        return

    total_frp = float(fires["frp"].sum())
    high_share = 100.0 * float((fires["confidence"] == "H").mean())
    night_share = 100.0 * float((fires["daynight"] == "N").mean())
    T.kpi_grid(
        [
            ("Detections", F.count(len(fires)), f"{start.isoformat()} to {end.isoformat()} IST", S.CLAY),
            ("Total FRP", F.compact(total_frp), "MW, pixel-integrated radiative power", S.AMBER),
            ("Mean FRP", F.number(fires["frp"].mean(), 2), "MW per detection", S.TEAL),
            ("High confidence", F.percent(high_share, 1), "share of selected detections", "#8B5E83"),
            ("Night detections", F.percent(night_share, 1), "day/night flag in the archive", S.SLATE),
        ]
    )

    T.section_title(
        "Detection map",
        "Marker colour is FRP; marker size is a square-root scale of FRP. A deterministic sample is drawn only when the window is very large.",
    )
    sample, step = D.fire_sample(fires)
    fig = _fire_map(sample, city)
    T.render_plot(fig, height=520, margin_left=30, margin_right=30)
    if step > 1:
        T.chart_caption(
            f"Map draws {len(sample):,} of {len(fires):,} filtered detections (1 in {step}); "
            "all counts and trend values below use the full filtered selection."
        )
    else:
        T.chart_caption(f"Map draws all {len(fires):,} filtered detections.")

    T.section_title(
        "Monthly rhythm",
        "Detection counts and mean FRP by calendar month. Counts are detections, not distinct fires.",
    )
    monthly = _monthly(fires)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=monthly["month_start"],
            y=monthly["detections"],
            name="detections",
            marker_color="rgba(184,83,59,0.78)",
            hovertemplate="%{x|%b %Y}<br>%{y:,} detections<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=monthly["month_start"],
            y=monthly["mean_frp"],
            name="mean FRP (MW)",
            mode="lines+markers",
            line=dict(color=S.AMBER, width=2),
            marker=dict(size=5),
            hovertemplate="%{x|%b %Y}<br>mean FRP %{y:.2f} MW<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_yaxes(title_text="detections", secondary_y=False, rangemode="tozero")
    fig.update_yaxes(title_text="mean FRP (MW)", secondary_y=True, rangemode="tozero")
    fig.update_xaxes(tickformat="%b %Y")
    T.render_plot(fig, height=330, hovermode="x unified", margin_left=65, margin_right=65, margin_bottom=48)

    c1, c2 = st.columns([1, 1], gap="large")
    with c1:
        T.section_title("Yearly total", "Rows include only the years selected in the date range.")
        yearly = (
            fires.assign(year=fires["date_ist"].dt.year)
            .groupby("year", as_index=False)
            .agg(detections=("frp", "size"), total_frp=("frp", "sum"))
        )
        fig = go.Figure(
            go.Bar(
                x=yearly["year"].astype(str),
                y=yearly["detections"],
                marker_color=S.CLAY,
                text=[F.compact(v) for v in yearly["detections"]],
                textposition="outside",
                hovertemplate="%{x}<br>%{y:,} detections<extra></extra>",
            )
        )
        fig.update_yaxes(title="detections", rangemode="tozero")
        T.render_plot(fig, height=300, legend=False, margin_left=55)
    with c2:
        T.section_title("Confidence and overpass", "The archive's categorical confidence and day/night flags.")
        composition = (
            fires.groupby(["daynight", "confidence"], as_index=False)
            .size()
            .rename(columns={"size": "detections"})
        )
        fig = go.Figure()
        for conf in ["H", "N"]:
            sub = composition[composition["confidence"] == conf]
            fig.add_trace(
                go.Bar(
                    x=sub["daynight"].map({"D": "Day", "N": "Night"}),
                    y=sub["detections"],
                    name=f"{conf} confidence",
                    marker_color=S.CONFIDENCE_COLORS[conf],
                    hovertemplate="%{x}<br>%{y:,} detections<extra></extra>",
                )
            )
        fig.update_layout(barmode="group")
        fig.update_yaxes(title="detections", rangemode="tozero")
        T.render_plot(fig, height=300, margin_left=55)

    T.section_title("Download the selected summaries", "These are dashboard summaries of the real fire table; the raw archive is not rewritten.")
    d1, d2 = st.columns(2)
    with d1:
        T.download_csv(monthly, "airtrace_fire_monthly_selection.csv", "Monthly summary CSV")
    with d2:
        T.download_csv(yearly, "airtrace_fire_yearly_selection.csv", "Yearly summary CSV")

    T.note_box(
        "What this page does not claim",
        "A satellite hotspot can represent part of a larger burn, several detections can belong to one burn, "
        "and cloud or overpass timing can hide fires. City views count each detection once per city disk, so "
        "overlapping city counts are not a regional total.",
        tone="warn",
    )
    T.chart_caption("Source: data/processed/fires (Stage 2, VIIRS_SNPP_SP, N+H).")


def _normalise_dates(value) -> tuple[date | None, date | None]:
    if isinstance(value, (tuple, list)):
        if len(value) == 2:
            return value[0], value[1]
        if len(value) == 1:
            return value[0], value[0]
        return None, None
    if isinstance(value, (date, datetime)):
        return value, value
    return None, None


def _fire_map(fires: pd.DataFrame, city: str | None) -> go.Figure:
    max_frp = float(fires["frp"].max()) if len(fires) else 1.0
    sizes = 4.0 + 10.0 * np.sqrt(fires["frp"].clip(lower=0.0) / max(max_frp, 1.0))
    custom = np.column_stack(
        [
            fires["date_ist"].dt.strftime("%Y-%m-%d"),
            fires["confidence"],
            fires["daynight"].map({"D": "Day", "N": "Night"}),
            fires["frp"].round(2),
        ]
    )
    fig = go.Figure(
        go.Scattergeo(
            lon=fires["longitude"],
            lat=fires["latitude"],
            mode="markers",
            marker=dict(
                size=sizes,
                color=fires["frp"],
                colorscale=[
                    [0.0, "#F4C77A"],
                    [0.45, "#D89A2B"],
                    [0.75, "#C8643F"],
                    [1.0, "#7B2D26"],
                ],
                cmin=0,
                cmax=max_frp,
                colorbar=dict(
                    title=dict(text="FRP (MW)", font=dict(size=10)),
                    thickness=9,
                    len=0.62,
                    outlinewidth=0,
                ),
                line=dict(width=0.3, color="rgba(40,30,20,0.28)"),
                opacity=0.82,
            ),
            customdata=custom,
            hovertemplate=(
                "%{customdata[0]}<br>FRP %{customdata[3]} MW"
                "<br>%{customdata[1]} confidence, %{customdata[2]}<extra></extra>"
            ),
            name="Detections",
        )
    )
    plot_cities = [city] if city else S.CITIES
    lats = [S.CITY_COORDS[c][0] for c in plot_cities]
    lons = [S.CITY_COORDS[c][1] for c in plot_cities]
    fig.add_trace(
        go.Scattergeo(
            lon=lons,
            lat=lats,
            mode="markers+text",
            text=plot_cities,
            textposition="top center",
            textfont=dict(size=10, color=S.INK),
            marker=dict(
                size=[12 if c == city else 8 for c in plot_cities],
                color=[S.CITY_COLORS[c] for c in plot_cities],
                symbol="star",
                line=dict(color="white", width=1),
            ),
            hovertemplate="%{text}<extra></extra>",
            name="Cities",
            showlegend=False,
        )
    )
    fig.update_geos(
        scope="asia",
        fitbounds="locations",
        showland=True,
        landcolor="#EFE9DD",
        showcountries=True,
        countrycolor="#D7CEBE",
        showcoastlines=True,
        coastlinecolor="#D7CEBE",
        showocean=True,
        oceancolor="#E8F0F1",
        bgcolor="rgba(0,0,0,0)",
    )
    return fig


def _monthly(fires: pd.DataFrame) -> pd.DataFrame:
    out = (
        fires.assign(month_start=fires["date_ist"].dt.to_period("M").dt.to_timestamp())
        .groupby("month_start", as_index=False)
        .agg(
            detections=("frp", "size"),
            total_frp=("frp", "sum"),
            mean_frp=("frp", "mean"),
        )
    )
    return out.sort_values("month_start")
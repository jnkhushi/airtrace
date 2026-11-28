"""Page 3: observed city-day PM2.5, coverage, seasonality and exceedance."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from app.airtrace import data as D
from app.airtrace import formatting as F
from app.airtrace import settings as S
from app.airtrace import theme as T

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def render() -> None:
    T.page_header(
        "Air quality / CPCB city-day",
        "Observed PM2.5, with the gaps left visible",
        "Daily city aggregates from the Kaggle CPCB dataset. A line breaks where an observation is missing; "
        "no value is interpolated and no missing day is treated as zero.",
    )

    c1, c2, c3 = st.columns([1.5, 1.35, 0.8], gap="medium")
    with c1:
        cities = st.multiselect("Cities", S.CITIES, default=S.CITIES, key="aq_cities")
    with c2:
        date_value = st.date_input(
            "Date range",
            value=(date(2015, 1, 1), date(2020, 7, 1)),
            min_value=date(2015, 1, 1),
            max_value=date(2020, 7, 1),
            key="aq_dates",
        )
    with c3:
        st.markdown(
            f'<div style="padding-top:1.73rem"><span class="tag">Unit</span>'
            f'<span style="font-size:0.78rem;color:{S.MUTED}">µg/m³</span></div>',
            unsafe_allow_html=True,
        )

    start, end = _normalise_dates(date_value)
    if start is None:
        st.error("Choose a start and an end date.")
        return
    if start > end:
        st.error("The start date must not be after the end date.")
        return
    if not cities:
        T.empty_state("Choose at least one city to display its observed PM2.5 series.")
        return

    features = D.load_features()
    grid = features[
        (features["City"].isin(cities))
        & (features["Date"] >= pd.Timestamp(start))
        & (features["Date"] <= pd.Timestamp(end))
    ].copy()
    if grid.empty:
        T.empty_state("No feature-grid rows fall inside this city and date selection.")
        return

    observed = grid[grid["pm25_ugm3"].notna()].copy()
    if observed.empty:
        T.empty_state("The selected cities have no observed PM2.5 in this date window.")
        T.note_box(
            "Nothing was filled in",
            "The grid rows exist, but PM2.5 is null. The dashboard leaves those days blank instead of "
            "replacing them with zero or an interpolation.",
            tone="warn",
        )
        return

    coverage = _coverage(grid, cities)
    pooled_exceed = 100.0 * float((observed["pm25_ugm3"] > S.PM25_STANDARD).mean())
    T.kpi_grid(
        [
            ("Observed city-days", F.count(len(observed)), "rows with a non-null PM2.5 value", S.TEAL),
            ("Days without PM2.5", F.count(len(grid) - len(observed)), "null or absent observations", S.CLAY),
            ("Mean observed PM2.5", F.number(observed["pm25_ugm3"].mean(), 1), "µg/m³ across selected observations", S.AMBER),
            ("Above 60 ug/m3", F.percent(pooled_exceed, 1), "share of observed city-days", "#8B5E83"),
            ("Cities", F.count(len(cities)), "selected for this view", S.SLATE),
        ]
    )

    T.section_title(
        "Daily series",
        "Every city has its own line. Gaps are gaps: Plotly is not told to connect across missing dates.",
    )
    fig = go.Figure()
    for city in cities:
        sub = observed[observed["City"] == city].sort_values("Date")
        if sub.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=sub["Date"],
                y=sub["pm25_ugm3"],
                mode="lines",
                name=city,
                line=dict(width=1.4, color=S.CITY_COLORS[city]),
                connectgaps=False,
                hovertemplate=(
                    "%{x|%Y-%m-%d}<br>PM2.5 %{y:.2f} µg/m³<extra>" + city + "</extra>"
                ),
            )
        )
    fig.add_hline(
        y=S.PM25_STANDARD,
        line_dash="dash",
        line_color=S.INK,
        line_width=1,
        annotation_text=f"CPCB 24-h standard {S.PM25_STANDARD:g}",
        annotation_position="top left",
        annotation_font=dict(size=10, color=S.INK),
    )
    fig.update_yaxes(title="PM2.5 (µg/m³)", rangemode="tozero")
    T.render_plot(fig, height=430, hovermode="x unified", margin_left=55)
    T.chart_caption("Source: processed AQI city-day table, joined into the Stage 3 daily grid. The 2020 series ends 2020-07-01.")

    T.section_title(
        "PM2.5 with fire activity overlaid",
        "Choose one selected city. PM2.5 keeps its missing-day gaps; total detections inside the 300 km disk use the second axis.",
    )
    timeline_city = st.selectbox("Overlay city", cities, key="aq_fire_city")
    city_grid = grid[grid["City"] == timeline_city].sort_values("Date")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=city_grid["Date"],
            y=city_grid["pm25_ugm3"],
            mode="lines",
            name="Observed PM2.5",
            line=dict(color=S.CITY_COLORS[timeline_city], width=1.6),
            connectgaps=False,
            hovertemplate="%{x|%Y-%m-%d}<br>PM2.5 %{y:.2f} ug/m3<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=city_grid["Date"],
            y=city_grid["fires_total_300km"],
            mode="lines",
            name="Fire detections in disk",
            line=dict(color=S.CLAY, width=1.1),
            hovertemplate="%{x|%Y-%m-%d}<br>%{y:,} detections<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_yaxes(title_text="PM2.5 (ug/m3)", secondary_y=False, rangemode="tozero")
    fig.update_yaxes(title_text="detections within 300 km", secondary_y=True, rangemode="tozero")
    T.render_plot(fig, height=360, hovermode="x unified", margin_left=55, margin_right=55)
    T.chart_caption("Fire counts are city-disk detection counts, not distinct regional fires. Coincident peaks do not establish causation.")

    left, right = st.columns([1.12, 1.0], gap="large")
    with left:
        T.section_title("City comparison", "Mean and median use only observed days in the selected window.")
        compare = (
            observed.groupby("City", as_index=False)
            .agg(
                mean_pm25=("pm25_ugm3", "mean"),
                median_pm25=("pm25_ugm3", "median"),
                exceed_share=("pm25_ugm3", lambda s: 100.0 * float((s > S.PM25_STANDARD).mean())),
                observed_days=("pm25_ugm3", "size"),
            )
            .sort_values("mean_pm25", ascending=True)
        )
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                x=compare["mean_pm25"],
                y=compare["City"],
                orientation="h",
                name="mean",
                marker_color=S.TEAL,
                customdata=np.column_stack([compare["observed_days"], compare["exceed_share"]]),
                hovertemplate=(
                    "%{y}<br>mean %{x:.1f} µg/m³<br>%{customdata[0]:,} observed days"
                    "<br>%{customdata[1]:.1f}% above 60<extra></extra>"
                ),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=compare["median_pm25"],
                y=compare["City"],
                mode="markers",
                name="median",
                marker=dict(color=S.AMBER, size=9, line=dict(color="white", width=1)),
                hovertemplate="%{y}<br>median %{x:.1f} µg/m³<extra></extra>",
            )
        )
        fig.add_vline(
            x=S.PM25_STANDARD,
            line_dash="dash",
            line_color=S.INK,
            annotation_text="60",
            annotation_position="top",
            annotation_font=dict(size=10),
        )
        fig.update_xaxes(title="PM2.5 (µg/m³)")
        T.render_plot(fig, height=320, hovermode="closest", margin_left=80)
    with right:
        T.section_title("Observed distribution", "Boxes use every observed value, including extreme readings.")
        fig = go.Figure()
        for city in cities:
            sub = observed[observed["City"] == city]
            if sub.empty:
                continue
            fig.add_trace(
                go.Box(
                    y=sub["pm25_ugm3"],
                    name=city,
                    marker_color=S.CITY_COLORS[city],
                    boxpoints="outliers",
                    jitter=0.2,
                    pointpos=0,
                    line=dict(width=1.2),
                    hovertemplate="%{y:.2f} µg/m³<extra>" + city + "</extra>",
                )
            )
        fig.add_hline(y=S.PM25_STANDARD, line_dash="dash", line_color=S.INK, line_width=1)
        fig.update_yaxes(title="PM2.5 (µg/m³)")
        T.render_plot(fig, height=320, margin_left=55)

    T.section_title(
        "Monthly pattern",
        "Mean observed PM2.5 by calendar month inside the selected window. Blank cells have no observation; they are not zero.",
    )
    monthly = (
        observed.assign(month=observed["Date"].dt.month)
        .groupby(["City", "month"], as_index=False)
        .agg(mean_pm25=("pm25_ugm3", "mean"), days=("pm25_ugm3", "size"))
    )
    z = []
    text = []
    hover = []
    for city in cities:
        row_z, row_text, row_hover = [], [], []
        for month in range(1, 13):
            sub = monthly[(monthly["City"] == city) & (monthly["month"] == month)]
            if sub.empty:
                row_z.append(np.nan)
                row_text.append("")
                row_hover.append("no observation")
            else:
                value = float(sub.iloc[0]["mean_pm25"])
                days = int(sub.iloc[0]["days"])
                row_z.append(value)
                row_text.append(f"{value:.0f}")
                row_hover.append(f"{value:.1f} µg/m³, {days} observed days")
        z.append(row_z)
        text.append(row_text)
        hover.append(row_hover)
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=MONTH_LABELS,
            y=cities,
            text=text,
            texttemplate="%{text}",
            textfont=dict(size=10, color="#2E3B43"),
            colorscale=[
                [0.0, "#F6F1E5"],
                [0.35, "#F4C77A"],
                [0.70, "#D89A2B"],
                [1.0, "#8C3B2E"],
            ],
            zmin=0,
            zmax=200,
            customdata=hover,
            hovertemplate="%{y} %{x}<br>%{customdata}<extra></extra>",
            colorbar=dict(title=dict(text="µg/m³", font=dict(size=10)), thickness=9, len=0.6),
        )
    )
    T.render_plot(fig, height=300, legend=False, margin_left=80)
    T.chart_caption("Colour is capped at 200 µg/m³ for readability; the printed value and hover show the measured mean.")

    T.section_title(
        "Coverage and missingness",
        "Coverage is observed PM2.5 days divided by feature-grid days in the selected window. Record start dates differ by city.",
    )
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            y=coverage["City"],
            x=coverage["observed_days"],
            orientation="h",
            name="observed",
            marker_color=S.TEAL,
            hovertemplate="%{y}<br>%{x:,} observed days<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            y=coverage["City"],
            x=coverage["missing_days"],
            orientation="h",
            name="no observed PM2.5",
            marker_color="#D8CFC1",
            customdata=coverage["coverage_pct"],
            hovertemplate="%{y}<br>%{x:,} days without PM2.5<br>coverage %{customdata:.1f}%<extra></extra>",
        )
    )
    fig.update_layout(barmode="stack")
    fig.update_xaxes(title="feature-grid days")
    T.render_plot(fig, height=280, legend=True, margin_left=80)
    show = coverage[
        ["City", "grid_days", "observed_days", "missing_days", "coverage_pct", "mean_pm25", "exceed_share"]
    ].copy()
    show.columns = [
        "City",
        "Grid days",
        "Observed",
        "No PM2.5",
        "Coverage %",
        "Mean µg/m³",
        "Above 60 %",
    ]
    T.compact_table(show)

    T.download_csv(coverage, "airtrace_pm25_coverage_selection.csv", "Download coverage summary")
    T.download_csv(
        observed[["City", "Date", "pm25_ugm3"]].sort_values(["City", "Date"]),
        "airtrace_pm25_observed_selection.csv",
        "Download observed daily PM2.5",
    )

    T.note_box(
        "Do not read means without the gaps",
        "Coverage ranges from a long Delhi record to Chandigarh's record beginning in 2019-09. "
        "A city mean in a partial window is not a national exposure estimate. Extreme values are retained; "
        "six Gurugram readings exceed 800 µg/m³ and are likely sensor artefacts, but no value is capped or deleted.",
        tone="warn",
    )
    T.chart_caption("Source: Kaggle CPCB city_day, via data/processed/aqi and the Stage 3 feature grid.")


def _normalise_dates(value) -> tuple[date | None, date | None]:
    if isinstance(value, (tuple, list)):
        if len(value) == 2:
            return value[0], value[1]
        if len(value) == 1:
            return value[0], value[0]
        return None, None
    if isinstance(value, date):
        return value, value
    return None, None


def _coverage(grid: pd.DataFrame, cities: list[str]) -> pd.DataFrame:
    rows = []
    for city in cities:
        sub = grid[grid["City"] == city]
        observed = sub[sub["pm25_ugm3"].notna()]
        grid_days = int(len(sub))
        observed_days = int(len(observed))
        missing = max(grid_days - observed_days, 0)
        rows.append(
            {
                "City": city,
                "grid_days": grid_days,
                "observed_days": observed_days,
                "missing_days": missing,
                "coverage_pct": (100.0 * observed_days / grid_days) if grid_days else float("nan"),
                "mean_pm25": observed["pm25_ugm3"].mean() if observed_days else float("nan"),
                "exceed_share": (
                    100.0 * float((observed["pm25_ugm3"] > S.PM25_STANDARD).mean())
                    if observed_days
                    else float("nan")
                ),
            }
        )
    return pd.DataFrame(rows).sort_values("coverage_pct", ascending=False)
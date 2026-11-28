"""Page 6: observational planning priorities from the saved Stage 4 outputs."""

from __future__ import annotations

import html

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.airtrace import data as D
from app.airtrace import formatting as F
from app.airtrace import settings as S
from app.airtrace import theme as T

CLASS_COLOURS = {
    "none": "#B9C2C6",
    "fire_only": "#D89A2B",
    "pollution_only": "#8B5E83",
    "combined_both": "#7B2D26",
    "combined_total": "#C8643F",
    "combined_upwind": "#0E7C86",
}


def render() -> None:
    T.page_header(
        "Prescriptive insights / planning priorities",
        "Where monitoring and preparedness deserve attention",
        "These are observational priorities derived from measured exceedance and fire-season thresholds. "
        "No intervention effect, avoided concentration or policy benefit is estimated.",
    )

    summary = D.load_prescriptive_summary()
    thresholds = summary["thresholds"]
    city_priority = D.prescriptive_city()
    month_priority = D.prescriptive_month()
    periods = D.prescriptive_periods()
    recommendations = D.prescriptive_recommendations()
    periods["period_start"] = pd.to_datetime(periods["period_start"])
    periods["period_end"] = pd.to_datetime(periods["period_end"])

    T.kpi_grid(
        [
            ("PM2.5 threshold", F.number(thresholds["pm25_p75"], 1), "ug/m3; city-month P75", S.CLAY),
            ("Total-fire threshold", F.number(thresholds["fire_total_p75"], 1), "detections/day; city-month P75", S.AMBER),
            ("Upwind-fire threshold", F.number(thresholds["fire_upwind_p75"], 1), "detections/day; city-month P75", S.TEAL),
            ("Combined high months", F.count(thresholds["class_counts"].get("combined_both", 0)), "high PM2.5 and both fire thresholds", "#8B5E83"),
        ]
    )

    min_year, max_year = int(month_priority["year"].min()), int(month_priority["year"].max())
    classes = sorted(month_priority["priority_class"].dropna().unique().tolist())
    c1, c2, c3 = st.columns([1.2, 1.0, 1.2], gap="medium")
    with c1:
        cities = st.multiselect("Cities", S.CITIES, default=S.CITIES, key="prescriptive_cities")
    with c2:
        year_range = st.slider("Years", min_year, max_year, (min_year, max_year), key="prescriptive_years")
    with c3:
        selected_classes = st.multiselect("Priority classes", classes, default=classes, key="prescriptive_classes")
    if not cities:
        T.empty_state("Choose at least one city to view planning priorities.")
        return
    if not selected_classes:
        T.empty_state("Choose at least one priority class.")
        return

    city_view = city_priority[city_priority["City"].isin(cities)].copy()
    month_view = month_priority[
        month_priority["City"].isin(cities)
        & month_priority["year"].between(year_range[0], year_range[1])
        & month_priority["priority_class"].isin(selected_classes)
    ].copy()
    period_view = periods[
        periods["City"].isin(cities)
        & periods["period_start"].dt.year.between(year_range[0], year_range[1])
    ].copy()
    rec_view = recommendations[recommendations["City"].isin(cities)].copy()

    T.section_title("City priority", "Scores are normalized to the strongest city in the saved analysis; rank 1 is highest priority.")
    metric_label = st.selectbox(
        "Ranking measure",
        ["Combined score", "Combined score, upwind-weighted", "Pollution score", "Total-fire score", "Upwind-fire score"],
        key="prescriptive_metric",
    )
    metric_map = {
        "Combined score": "combined_score",
        "Combined score, upwind-weighted": "combined_score_upwind",
        "Pollution score": "pm25_score",
        "Total-fire score": "fire_total_score",
        "Upwind-fire score": "fire_upwind_score",
    }
    metric = metric_map[metric_label]
    city_view = city_view.sort_values(metric, ascending=True)
    fig = go.Figure(
        go.Bar(
            x=city_view[metric],
            y=city_view["City"],
            orientation="h",
            marker=dict(color=[S.CITY_COLORS[c] for c in city_view["City"]]),
            customdata=np.column_stack(
                [city_view["n_combined_months"], city_view["exceed_share_pct"], city_view["combined_rank"]]
            ),
            hovertemplate=(
                "%{y}<br>score %{x:.1f}"
                "<br>%{customdata[0]} combined-high months"
                "<br>%{customdata[1]:.1f}% above standard"
                "<br>combined rank %{customdata[2]}<extra></extra>"
            ),
        )
    )
    fig.update_xaxes(title=f"{metric_label} (0-100 scale)", rangemode="tozero")
    T.render_plot(fig, height=330, margin_left=80, legend=False)

    left, right = st.columns([1.18, 0.82], gap="large")
    with left:
        T.section_title("Monthly priority explorer", "Each point is one analysed city-month; colour is the saved priority class.")
        if month_view.empty:
            T.empty_state("No city-months match the selected cities, years and priority classes.")
        else:
            fig = go.Figure()
            for cls in classes:
                sub = month_view[month_view["priority_class"] == cls]
                if sub.empty:
                    continue
                fig.add_trace(
                    go.Scatter(
                        x=sub["fires_total_mean_per_day"],
                        y=sub["pm25_mean_ugm3"],
                        mode="markers",
                        name=cls.replace("_", " "),
                        marker=dict(
                            size=7 + 7.0 * sub["exceed_share_pct"].clip(0, 100) / 100.0,
                            color=CLASS_COLOURS.get(cls, S.SLATE),
                            opacity=0.78,
                            line=dict(color="white", width=0.6),
                        ),
                        customdata=np.column_stack(
                            [
                                sub["City"],
                                sub["month_start"].dt.strftime("%Y-%m"),
                                sub["fires_upwind_mean_per_day"].round(1),
                                sub["exceed_share_pct"].round(1),
                            ]
                        ),
                        hovertemplate=(
                            "%{customdata[0]} %{customdata[1]}"
                            "<br>PM2.5 %{y:.1f} ug/m3"
                            "<br>total fires/day %{x:.1f}"
                            "<br>upwind fires/day %{customdata[2]}"
                            "<br>%{customdata[3]}% above standard<extra>" + cls + "</extra>"
                        ),
                    )
                )
            fig.add_hline(y=float(thresholds["pm25_p75"]), line_dash="dash", line_color=S.CLAY, annotation_text="PM2.5 P75")
            fig.add_vline(x=float(thresholds["fire_total_p75"]), line_dash="dash", line_color=S.AMBER, annotation_text="fire P75")
            fig.update_xaxes(title="mean total detections per day", type="log")
            fig.update_yaxes(title="mean observed PM2.5 (ug/m3)", rangemode="tozero")
            T.render_plot(fig, height=430, margin_left=60, margin_right=60)
    with right:
        T.section_title("High-risk periods", "Saved consecutive-period summaries, filtered by city and start year.")
        if period_view.empty:
            T.empty_state("No saved high-risk periods match this selection.")
        else:
            show = period_view[
                ["period_rank", "City", "period_start", "period_end", "n_months", "pm25_mean_ugm3", "exceed_share_pct", "fire_total_mean", "fire_upwind_mean"]
            ].copy()
            show["period_start"] = show["period_start"].dt.strftime("%Y-%m")
            show["period_end"] = show["period_end"].dt.strftime("%Y-%m")
            show.columns = ["Rank", "City", "Start", "End", "Months", "PM2.5", "Above 60 %", "Total fires/day", "Upwind fires/day"]
            T.compact_table(show, height=370)

    T.section_title("Saved recommendations", "Actions and evidence are read verbatim from the Stage 4 prescriptive output.")
    if rec_view.empty:
        T.empty_state("No saved recommendations match the selected cities.")
    else:
        for _, rec in rec_view.sort_values("rec_id").head(18).iterrows():
            period = "All analysed months"
            if not F.is_null(rec["period_start"]):
                period = f"{rec['period_start']} to {rec['period_end']}"
            with st.expander(f"{rec['rec_id']}  |  {rec['City']}  |  {period}"):
                st.markdown(html.escape(str(rec["action"])))
                evidence = pd.DataFrame(
                    {
                        "Evidence": [
                            "Mean PM2.5 (ug/m3)",
                            "Share above 60 ug/m3",
                            "Mean total detections/day",
                            "Mean upwind detections/day",
                            "Threshold: PM2.5 / total / upwind",
                        ],
                        "Value": [
                            F.number(rec["pm25_mean"], 1),
                            F.percent(rec["exceed_share_pct"], 1),
                            F.number(rec["fire_total_mean"], 1),
                            F.number(rec["fire_upwind_mean"], 1),
                            f"{F.number(rec['threshold_pm25'], 1)} / {F.number(rec['threshold_fire_total'], 1)} / {F.number(rec['threshold_fire_upwind'], 1)}",
                        ],
                    }
                )
                T.compact_table(evidence)
                st.caption(f"Source: {rec['source']}. {rec['note']}")

    T.section_title("Download the selected evidence", "Downloads contain the filtered saved rows, not newly estimated scores.")
    d1, d2 = st.columns(2)
    with d1:
        T.download_csv(month_view, "airtrace_prescriptive_month_selection.csv", "Monthly priorities CSV")
    with d2:
        T.download_csv(period_view, "airtrace_prescriptive_period_selection.csv", "High-risk periods CSV")

    T.note_box(
        "Priority is not an effect estimate",
        "A high score means the saved observations crossed planning thresholds more often. It does not show that reducing fire activity "
        "would reduce PM2.5 by a particular amount, and it does not account for every local or regional source.",
        tone="warn",
    )
    T.chart_caption("Source: results/prescriptive_summary.json and the four prescriptive CSV outputs from Stage 4.")

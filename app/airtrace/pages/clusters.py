"""Page 5: saved city-month K-Means clusters and seasonal patterns."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from app.airtrace import data as D
from app.airtrace import formatting as F
from app.airtrace import settings as S
from app.airtrace import theme as T

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
Z_FEATURES = [
    ("z_pm25_mean_ugm3", "PM2.5"),
    ("z_log_fires_total", "log total fires"),
    ("z_log_fires_upwind", "log upwind fires"),
    ("z_temperature_mean_c", "temperature"),
    ("z_rh_mean_pct", "humidity"),
    ("z_wind_speed_mean_kmh", "wind speed"),
    ("z_precip_sum_mm", "precipitation"),
]


def render() -> None:
    T.page_header(
        "Clustering / saved K-Means partition",
        "Three recurring city-month regimes",
        "K-Means was fit and verified in Stage 4. This page reads the saved labels and profiles; it does not refit the model. "
        "The clusters describe co-occurring conditions, not causal mechanisms.",
    )

    profiles = D.cluster_profiles()
    city_months = D.city_month_clusters()
    k_selection = D.cluster_k_selection()
    sensitivity = D.cluster_sensitivity()
    chosen = k_selection[k_selection["chosen"]].iloc[0]
    excluded = int(D.load_metrics()["stage4_analysis"]["stage4_clustering"]["input"]["excluded_months"])

    T.kpi_grid(
        [
            ("Analysed city-months", F.count(len(city_months)), "at least 20 observed PM2.5 days", S.TEAL),
            ("Clusters", F.count(chosen["n_clusters_observed"]), "selected by the documented silhouette rule", S.AMBER),
            ("Silhouette", F.number(chosen["silhouette"], 3), "stored score at the chosen k", "#8B5E83"),
            ("Excluded city-months", F.count(excluded), "insufficient PM2.5 coverage", S.SLATE),
        ]
    )

    years = [int(city_months["year"].min()), int(city_months["year"].max())]
    c1, c2, c3 = st.columns([1.3, 1.0, 1.0], gap="medium")
    with c1:
        cities = st.multiselect("Cities", S.CITIES, default=S.CITIES, key="cluster_cities")
    with c2:
        year_range = st.slider("Years", years[0], years[1], (years[0], years[1]), key="cluster_years")
    with c3:
        timeline_city = st.selectbox("Timeline city", S.CITIES, key="cluster_timeline_city")
    if not cities:
        T.empty_state("Choose at least one city to explore the saved cluster labels.")
        return

    selected = city_months[
        city_months["City"].isin(cities)
        & city_months["year"].between(year_range[0], year_range[1])
    ].copy()
    if selected.empty:
        T.empty_state("No analysed city-months match this city and year selection.")
        return

    T.section_title(
        "Cluster fingerprints",
        "Rows are saved cluster centres in standardized units. Positive values are above the analysis mean; negative values are below it.",
    )
    labels = profiles.sort_values("cluster")["label"].tolist()
    clusters = profiles.sort_values("cluster")["cluster"].tolist()
    z = [[float(profiles.loc[profiles["cluster"] == c, col].iloc[0]) for col, _ in Z_FEATURES] for c in clusters]
    text = [[f"{v:+.2f}" for v in row] for row in z]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=[label for _, label in Z_FEATURES],
            y=labels,
            text=text,
            texttemplate="%{text}",
            zmid=0,
            zmin=-2,
            zmax=2,
            colorscale=[[0.0, "#4C7891"], [0.5, "#F7F4EC"], [1.0, "#B8533B"]],
            colorbar=dict(title=dict(text="z score", font=dict(size=10)), thickness=9, len=0.65),
            hovertemplate="%{y}<br>%{x}: %{z:+.3f}<extra></extra>",
        )
    )
    T.render_plot(fig, height=300, legend=False, margin_left=220)

    left, right = st.columns([1.0, 1.0], gap="large")
    with left:
        T.section_title("Cluster mix by city", "Counts of analysed city-months in the saved partition.")
        by_city = D.cluster_by_city().set_index("cluster")
        melted = []
        for c in clusters:
            for city in cities:
                melted.append([city, int(by_city.loc[c, city]), c])
        mix = pd.DataFrame(melted, columns=["City", "months", "cluster"])
        fig = go.Figure()
        for c in clusters:
            sub = mix[mix["cluster"] == c]
            label = profiles.loc[profiles["cluster"] == c, "label"].iloc[0]
            fig.add_trace(
                go.Bar(
                    x=sub["City"],
                    y=sub["months"],
                    name=label,
                    marker_color=S.CLUSTER_COLORS[int(c)],
                    hovertemplate="%{x}<br>%{y} city-months<extra>" + label + "</extra>",
                )
            )
        fig.update_layout(barmode="stack")
        fig.update_yaxes(title="analysed city-months", rangemode="tozero")
        T.render_plot(fig, height=340, margin_left=55)
    with right:
        T.section_title("Cluster mix by calendar month", "Counts across all six cities; this panel is not changed by the city filter.")
        by_month = D.cluster_by_month().set_index("cluster")
        z = [[int(by_month.loc[c, month]) for month in MONTHS] for c in clusters]
        fig = go.Figure(
            go.Heatmap(
                z=z,
                x=MONTHS,
                y=labels,
                text=[[str(v) for v in row] for row in z],
                texttemplate="%{text}",
                colorscale=[[0.0, "#F7F4EC"], [0.5, "#F4C77A"], [1.0, "#B8533B"]],
                colorbar=dict(title=dict(text="city-months", font=dict(size=10)), thickness=9, len=0.65),
                hovertemplate="%{y} %{x}<br>%{z} city-months<extra></extra>",
            )
        )
        T.render_plot(fig, height=340, legend=False, margin_left=220)

    T.section_title(
        "City-month explorer",
        "Each point is one analysed city-month. Filter cities and years above; marker colour is the saved cluster label.",
    )
    fig = go.Figure()
    for c in clusters:
        sub = selected[selected["cluster"] == c]
        if sub.empty:
            continue
        label = sub["label"].iloc[0]
        fig.add_trace(
            go.Scatter(
                x=sub["fires_total_mean_per_day"],
                y=sub["pm25_mean_ugm3"],
                mode="markers",
                name=label,
                marker=dict(
                    size=8 + 8.0 * sub["pm25_coverage_pct"].clip(0, 100) / 100.0,
                    color=S.CLUSTER_COLORS[int(c)],
                    opacity=0.78,
                    line=dict(color="white", width=0.7),
                ),
                customdata=np.column_stack(
                    [sub["City"], sub["month_start"].dt.strftime("%Y-%m"), sub["pm25_coverage_pct"].round(1)]
                ),
                hovertemplate=(
                    "%{customdata[0]} %{customdata[1]}"
                    "<br>PM2.5 %{y:.1f} ug/m3"
                    "<br>total fires/day %{x:.1f}"
                    "<br>coverage %{customdata[2]}%<extra>" + label + "</extra>"
                ),
            )
        )
    fig.add_hline(y=S.PM25_STANDARD, line_dash="dash", line_color=S.INK, line_width=1)
    fig.update_xaxes(title="mean total fire detections per day", type="log")
    fig.update_yaxes(title="mean observed PM2.5 (ug/m3)", rangemode="tozero")
    T.render_plot(fig, height=430, margin_left=55)

    T.section_title("Selected-city seasonal timeline", "Monthly PM2.5 and fire detections; bar colour marks the saved cluster.")
    timeline = selected[selected["City"] == timeline_city].sort_values("month_start")
    if timeline.empty:
        T.empty_state("The timeline city has no analysed months in the selected years.")
    else:
        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_trace(
            go.Scatter(
                x=timeline["month_start"],
                y=timeline["pm25_mean_ugm3"],
                mode="lines+markers",
                name="PM2.5",
                line=dict(color=S.INK, width=1.8),
                marker=dict(size=5),
                hovertemplate="%{x|%Y-%m}<br>PM2.5 %{y:.1f} ug/m3<extra></extra>",
            ),
            secondary_y=False,
        )
        fig.add_trace(
            go.Bar(
                x=timeline["month_start"],
                y=timeline["fires_total_mean_per_day"],
                name="total fires/day",
                marker=dict(color=[S.CLUSTER_COLORS[int(c)] for c in timeline["cluster"]], opacity=0.62),
                customdata=timeline["label"],
                hovertemplate="%{x|%Y-%m}<br>%{y:.1f} detections/day<br>%{customdata}<extra></extra>",
            ),
            secondary_y=True,
        )
        fig.update_yaxes(title_text="PM2.5 (ug/m3)", secondary_y=False, rangemode="tozero")
        fig.update_yaxes(title_text="detections/day", secondary_y=True, rangemode="tozero")
        fig.update_xaxes(tickformat="%b %Y")
        T.render_plot(
            fig,
            height=360,
            hovermode="x unified",
            margin_left=55,
            margin_right=55,
            margin_bottom=44,
        )

    T.section_title("Why k = 3?", "The stored k scan balances silhouette separation with the documented minimum-cluster-share rule.")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=k_selection["k"],
            y=k_selection["wss_scaled"],
            mode="lines+markers",
            name="within-cluster sum of squares",
            line=dict(color=S.SLATE, width=2),
            hovertemplate="k=%{x}<br>WSS %{y:.1f}<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=k_selection["k"],
            y=k_selection["silhouette"],
            mode="lines+markers",
            name="silhouette",
            line=dict(color=S.TEAL, width=2),
            customdata=k_selection["chosen"],
            hovertemplate="k=%{x}<br>silhouette %{y:.3f}<br>chosen %{customdata}<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.add_vline(x=int(chosen["k"]), line_dash="dash", line_color=S.AMBER)
    fig.update_xaxes(title="k", dtick=1)
    fig.update_yaxes(title_text="WSS", secondary_y=False)
    fig.update_yaxes(title_text="silhouette", secondary_y=True, range=[0, 0.65])
    T.render_plot(fig, height=320, margin_left=55, margin_right=45)

    T.section_title("Sensitivity checks", "Alternative coverage, clipping and exclusions are compared with the primary partition.")
    show = sensitivity[["variant", "n_months", "k_refit", "refit_silhouette", "min_cluster_size", "ari_vs_primary", "max_center_shift_z", "note"]].copy()
    show.columns = ["Variant", "Months", "k", "Silhouette", "Min size", "ARI vs primary", "Max centre shift", "Note"]
    T.compact_table(show, height=240)
    T.download_csv(selected.sort_values(["City", "month_start"]), "airtrace_cluster_city_month_selection.csv", "Download selected city-months")

    T.note_box(
        "Interpretation boundary",
        "Cluster names summarize observed profiles. They are not source-apportionment classes, and a month being in the winter cluster "
        "does not mean fires caused its PM2.5. Sparse city-months were excluded rather than imputed.",
        tone="warn",
    )
    T.chart_caption("Source: results/cluster_profiles.csv, cluster_by_city.csv, cluster_by_month.csv, cluster_k_selection.csv, cluster_sensitivity.csv and city_month_clusters.csv.")


def _normalise_years(value) -> tuple[int, int]:
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return int(value[0]), int(value[1])
    return int(value), int(value)

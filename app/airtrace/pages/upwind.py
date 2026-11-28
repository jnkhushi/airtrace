"""Page 4: reconstruct one city-day's hour-matched upwind classification."""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from app.airtrace import data as D
from app.airtrace import formatting as F
from app.airtrace import geometry as G
from app.airtrace import settings as S
from app.airtrace import theme as T


def render() -> None:
    T.page_header(
        "Upwind explorer / city-day audit",
        "Which detections sat inside the wind's upwind cone?",
        "Open one city-day to compare the dashboard's hour-matched reconstruction with the saved Stage 3 counts. "
        "The upwind rule is a transport screen, not proof that a detection caused the city's pollution.",
    )

    c1, c2 = st.columns([1.0, 1.0], gap="medium")
    with c1:
        city = st.selectbox("City", S.CITIES, key="upwind_city")
    with c2:
        default_day = D.default_upwind_date(city)
        day_value = st.date_input(
            "IST date",
            value=default_day,
            min_value=pd.Timestamp(S.FEATURE_START).date(),
            max_value=pd.Timestamp(S.FEATURE_END).date(),
            key="upwind_date",
        )
    day = _normalise_day(day_value)
    if day is None:
        st.error("Choose a single IST date.")
        return

    with st.spinner("Reading detections and hourly wind..."):
        result = D.reconcile_upwind(city, day)
    row = result["row"]
    if row is None:
        T.empty_state("No feature-grid row exists for this city-day.")
        return

    measured = result["measured"]
    stored = result["stored"]
    fires, _ = D.annotate_day_fires(city, day)
    mean_wind = row["wind_dir_from_deg"]
    T.kpi_grid(
        [
            ("Detections in disk", F.count(stored["total"]), "within 300 km of the city", S.CLAY),
            ("Upwind detections", F.count(stored["upwind"]), "bearing within +/-45 degrees of wind-from", S.TEAL),
            ("Wind unknown", F.count(stored["unknown_wind"]), "no usable detection-hour wind", S.SLATE),
            ("Upwind FRP", F.number(stored["frp_upwind"], 1), "MW from the stored Stage 3 feature row", S.AMBER),
            ("Wind-from direction", F.number(mean_wind, 0), f"degrees; daily circular mean ({G.compass_label(mean_wind)})", "#8B5E83"),
        ]
    )
    if result["match"]:
        T.note_box(
            "Reconstruction matches Stage 3",
            "Total detections, upwind detections, unknown-wind detections and upwind FRP agree with the saved feature row.",
            tone="good",
        )
    else:
        T.note_box(
            "Reconstruction differs from Stage 3",
            f"{result['reason']} The saved Stage 3 values remain the source of truth; inspect the comparison table below.",
            tone="warn",
        )

    T.section_title(
        "City disk and detections",
        "The disk is 300 km. Each detection is classified with the wind at its acquisition hour; the filled cone uses the daily circular-mean wind only as an illustration.",
    )
    fig = _city_day_map(city, fires, mean_wind)
    T.render_plot(fig, height=520, margin_left=30, margin_right=30)
    if fires.empty:
        T.note_box(
            "Zero-detection day",
            "The archive contains no detection inside this city's 300 km disk on the selected day. "
            "The zero is a measured empty selection, not a missing value filled with zero.",
        )

    left, right = st.columns([1.15, 0.85], gap="large")
    with left:
        T.section_title("Hourly wind", "Direction is the compass bearing the wind comes from; speed is at 10 m.")
        weather = D.load_weather_day(city, day)
        if weather.empty:
            T.empty_state("No hourly weather rows are available for this city-day.")
        else:
            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_trace(
                go.Scatter(
                    x=weather["time_local"],
                    y=weather["wind_speed_10m"],
                    mode="lines+markers",
                    name="wind speed",
                    line=dict(color=S.TEAL, width=2),
                    marker=dict(size=4),
                    hovertemplate="%{x|%H:%M}<br>%{y:.2f} km/h<extra></extra>",
                ),
                secondary_y=False,
            )
            fig.add_trace(
                go.Scatter(
                    x=weather["time_local"],
                    y=weather["wind_direction_10m"],
                    mode="lines+markers",
                    name="wind-from direction",
                    line=dict(color=S.AMBER, width=1.4),
                    marker=dict(size=4),
                    connectgaps=False,
                    hovertemplate="%{x|%H:%M}<br>%{y:.1f} degrees<extra></extra>",
                ),
                secondary_y=True,
            )
            fig.update_yaxes(title_text="km/h", secondary_y=False, rangemode="tozero")
            fig.update_yaxes(title_text="degrees", secondary_y=True, range=[0, 360], dtick=90)
            fig.update_xaxes(tickformat="%H:%M")
            T.render_plot(fig, height=340, hovermode="x unified", margin_left=55, margin_right=55, margin_bottom=44)
    with right:
        T.section_title("Reconciliation", "Dashboard reconstruction versus the stored Stage 3 row.")
        comparison = pd.DataFrame(
            [
                ["All detections", stored["total"], measured["total"]],
                ["Upwind detections", stored["upwind"], measured["upwind"]],
                ["Unknown-wind detections", stored["unknown_wind"], measured["unknown_wind"]],
                ["Upwind FRP (MW)", stored["frp_upwind"], measured["frp_upwind"]],
            ],
            columns=["Measure", "Stored Stage 3", "Reconstructed"],
        )
        T.compact_table(comparison)
        T.note_box(
            "Exact rule, limited meaning",
            "A detection is upwind when its city-to-fire bearing is within +/-45 degrees of wind-from at the detection hour. "
            "That geometry does not identify a source, quantify a contribution or establish causation.",
            tone="warn",
        )
        if not fires.empty:
            columns = [
                "date_ist",
                "acq_ts_ist",
                "latitude",
                "longitude",
                "distance_km",
                "bearing_deg",
                "wind_from_deg",
                "angular_diff_deg",
                "frp",
                "confidence",
                "daynight",
                "category",
            ]
            T.download_csv(
                fires[columns].sort_values("acq_ts_ist"),
                f"airtrace_upwind_{city}_{day.isoformat()}.csv",
                "Download reconstruction",
            )
        T.download_csv(weather, f"airtrace_hourly_wind_{city}_{day.isoformat()}.csv", "Download hourly wind")

    T.chart_caption(
        "Sources: data/processed/fires, data/processed/weather/weather_hourly, and "
        "data/processed/features/city_daily_features_all_types. Classification tolerance: +/-45 degrees; radius: 300 km."
    )


def _normalise_day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (tuple, list)) and len(value) == 1:
        return _normalise_day(value[0])
    return None


def _city_day_map(city: str, fires: pd.DataFrame, mean_wind: float) -> go.Figure:
    lat, lon = S.CITY_COORDS[city]
    bearings = np.linspace(0.0, 360.0, 73)
    disk_points = [G.destination_point(lat, lon, b, S.RADIUS_KM) for b in bearings]
    disk_lats = [p[0] for p in disk_points]
    disk_lons = [p[1] for p in disk_points]
    fig = go.Figure(
        go.Scattergeo(
            lon=disk_lons,
            lat=disk_lats,
            mode="lines",
            line=dict(color=S.SLATE, width=1.4, dash="dot"),
            name="300 km disk",
            hoverinfo="skip",
        )
    )
    if not F.is_null(mean_wind):
        cone_lons, cone_lats = G.cone_polygon(lat, lon, float(mean_wind))
        fig.add_trace(
            go.Scattergeo(
                lon=cone_lons,
                lat=cone_lats,
                mode="lines",
                fill="toself",
                fillcolor="rgba(14,124,134,0.12)",
                line=dict(color=S.TEAL, width=1.2),
                name="Illustrative daily-mean cone",
                hoverinfo="skip",
            )
        )

    colours = {"upwind": S.CLAY, "non-upwind": S.TEAL, "wind unknown": S.SLATE}
    for label, colour in colours.items():
        sub = fires[fires["category"] == label]
        if sub.empty:
            continue
        custom = np.column_stack(
            [
                sub["frp"].round(2),
                sub["bearing_deg"].round(1),
                sub["wind_from_deg"].round(1),
                sub["angular_diff_deg"].round(1),
                sub["confidence"],
                sub["daynight"].map({"D": "Day", "N": "Night"}),
            ]
        )
        fig.add_trace(
            go.Scattergeo(
                lon=sub["longitude"],
                lat=sub["latitude"],
                mode="markers",
                name=label,
                marker=dict(size=6, color=colour, line=dict(color="white", width=0.6)),
                customdata=custom,
                hovertemplate=(
                    "%{lat:.3f}, %{lon:.3f}<br>FRP %{customdata[0]} MW"
                    "<br>bearing %{customdata[1]} deg, wind %{customdata[2]} deg"
                    "<br>difference %{customdata[3]} deg"
                    "<br>%{customdata[4]} confidence, %{customdata[5]}<extra>" + label + "</extra>"
                ),
            )
        )
    fig.add_trace(
        go.Scattergeo(
            lon=[lon],
            lat=[lat],
            mode="markers+text",
            text=[city],
            textposition="top center",
            marker=dict(size=13, color=S.INK, symbol="star", line=dict(color="white", width=1)),
            name=city,
            showlegend=False,
            hovertemplate=f"{city}<extra></extra>",
        )
    )
    if fires.empty:
        fig.add_annotation(
            text="No detections in this 300 km disk",
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
            font=dict(color=S.MUTED, size=13),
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

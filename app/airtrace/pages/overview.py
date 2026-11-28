"""Page 1: project scope, sources, headline measurements and limits."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.airtrace import data as D
from app.airtrace import formatting as F
from app.airtrace import settings as S
from app.airtrace import theme as T


def render() -> None:
    T.page_header(
        "Airtrace / integrated project view",
        "Stubble burning, wind and the air over North India",
        "Six cities, 2015-2020. The dashboard presents measured Stage 2-6 outputs: "
        "satellite fire detections, CPCB city-day PM2.5, modelled weather, "
        "upwind fire counts and held-out next-day forecasts.",
    )

    metrics = D.load_metrics()
    s2 = metrics["stage2_etl"]
    s3 = metrics["stage3_features"]["features"]
    s4 = metrics["stage4_analysis"]["stage4_descriptive"]
    s5 = metrics["stage5_models"]["stage5_forecasting"]
    verdict = s5["verdicts"]["scenario_a_operational"]
    delhi = D.city_pm25_summary().query("City == 'Delhi' and window == 'full_2015_01_01_2020_12_31'").iloc[0]
    lag0 = D.correlation_summary().query("lag_days == 0").iloc[0]

    T.kpi_grid(
        [
            ("Fire detections", F.compact(s2["fires"]["rows_out"]), "VIIRS N + H confidence, 2015-2020", S.CLAY),
            ("AQI city-days", F.count(s2["aqi"]["rows_out"]), "PM2.5 target source; ends 2020-07-01", S.TEAL),
            ("Weather hours", F.count(s2["weather"]["rows_out"]), "Open-Meteo grid values, six cities", S.AMBER),
            ("Study cities", "6", "Delhi, Gurugram, Amritsar, Chandigarh, Jaipur, Lucknow", S.SLATE),
            ("City-fire pairs", F.compact(s3["pairs_within_radius"]["all_types"]), "Within 300 km; counted per city", "#8B5E83"),
        ]
    )

    st.write("")
    left, right = st.columns([1.08, 1.0], gap="large")
    with left:
        T.section_title(
            "What the pipeline actually measures",
            "Each layer answers a different question; none of them is a source apportionment model.",
        )
        st.markdown(
            """
            <div style="font-size:0.9rem;line-height:1.65;color:#3D4A52">
            <p><strong>Fire layer.</strong> NASA FIRMS VIIRS 375 m hotspots are filtered to nominal and high
            confidence. A count is a detection count, not a confirmed individual farm fire.</p>
            <p><strong>Air layer.</strong> CPCB city-day PM2.5 is kept as observed. Missing readings stay missing;
            the dashboard never fills them with zero or interpolates a line through them.</p>
            <p><strong>Transport layer.</strong> For each city-day, fires inside a 300 km great-circle disk are
            tested against the wind at the detection hour. A fire is upwind when its bearing from the city is
            within +/-45 degrees of the wind-from direction.</p>
            <p><strong>Prediction layer.</strong> A held-out 2019-2020 test measures next-day PM2.5 against a
            persistence baseline. The operational scenario does not pretend day-t PM2.5 is already known.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        T.section_title("Headline measurements", "Selected from the saved Stage 4-6 result files.")
        st.markdown(
            f"""
            <div style="display:grid;grid-template-columns:1fr;gap:0.5rem">
              <div style="border-left:3px solid {S.CLAY};padding-left:0.8rem">
                <span style="font-weight:700;color:{S.INK}">November is the fire peak.</span>
                <span style="color:{S.MUTED}">The regional monthly mean is {F.number(s4["fire_peak_mean_monthly"],1)}
                detections per city-day; the upwind series peaks in the same month.</span>
              </div>
              <div style="border-left:3px solid {S.TEAL};padding-left:0.8rem">
                <span style="font-weight:700;color:{S.INK}">Delhi's measured PM2.5 averages {F.number(delhi["mean_pm25_ugm3"],1)} ug/m3.</span>
                <span style="color:{S.MUTED}">{F.percent(delhi["pct_days_above_standard"],1)} of its observed days are above the
                CPCB 24-hour standard of {S.PM25_STANDARD:g} ug/m3.</span>
              </div>
              <div style="border-left:3px solid {S.AMBER};padding-left:0.8rem">
                <span style="font-weight:700;color:{S.INK}">Upwind is not automatically better.</span>
                <span style="color:{S.MUTED}">The pooled correlation is slightly higher at lag 0
                (upwind r {F.number(lag0["pooled_r_upwind"],3)} vs total {F.number(lag0["pooled_r_total"],3)}),
                but the edge is not consistent at later lags.</span>
              </div>
              <div style="border-left:3px solid #8B5E83;padding-left:0.8rem">
                <span style="font-weight:700;color:{S.INK}">The forecast is useful, not transformative.</span>
                <span style="color:{S.MUTED}">Operational Linear Regression: MAE {F.number(verdict["best_test_mae"],2)}
                vs persistence {F.number(verdict["persistence_test_mae"],2)} ug/m3
                ({F.percent(verdict["best_improvement_vs_persistence_pct"],1)} lower).</span>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with right:
        T.section_title("The six-city study area", "Marker size is fixed; the 300 km disks overlap, so city counts are not regional totals.")
        fig = _city_map()
        T.render_plot(fig, height=390, legend=False)

        T.section_title("Fire detections by year", "Complete archive years; 2021 holds only the 142 detections that crossed midnight IST.")
        yearly = pd.DataFrame(
            sorted(s2["fires"]["per_year"].items(), key=lambda item: int(item[0])),
            columns=["year", "detections"],
        )
        fig = go.Figure(
            go.Bar(
                x=yearly["year"].astype(str),
                y=yearly["detections"],
                marker_color=S.CLAY,
                text=[F.compact(v) for v in yearly["detections"]],
                textposition="outside",
                textfont=dict(size=10),
                hovertemplate="%{x}<br>%{y:,} detections<extra></extra>",
            )
        )
        fig.update_yaxes(title="detections", rangemode="tozero")
        T.render_plot(fig, height=250, legend=False, margin_left=55)

    T.section_title("How to use this dashboard", "Start broad, then inspect a city-day.")
    c1, c2, c3 = st.columns(3, gap="medium")
    with c1:
        T.note_box(
            "Explore the evidence",
            "Fire Activity and Air Quality show the raw signals; the Upwind Explorer opens one "
            "city-day and shows which detections the wind placed inside the upwind cone.",
        )
    with c2:
        T.note_box(
            "Interpret patterns carefully",
            "Clustering groups similar city-months; Prescriptive Insights turns measured thresholds "
            "into planning priorities. Neither is a causal estimate.",
            tone="warn",
        )
    with c3:
        T.note_box(
            "Check the model and cost",
            "The Prediction page uses stored held-out predictions from Stage 5. The Benchmark page "
            "reports the measured Spark-vs-pandas result on this laptop only.",
            tone="good",
        )

    T.note_box(
        "Read this before quoting a number",
        "FIRMS hotspots are detections, not farms; a 300 km radius and +/-45 degree cone are modelling "
        "choices; AQI coverage ends 2020-07-01; Chandigarh starts in 2019-09 and has no training rows. "
        "Correlation is not causation. See docs/LIMITATIONS.md for the full list.",
        tone="warn",
    )
    T.chart_caption(
        "Sources: NASA FIRMS VIIRS_SNPP_SP (N+H); Kaggle CPCB city_day; Open-Meteo archive. "
        "Counts from results/metrics.json, Stage 2-5."
    )


def _city_map() -> go.Figure:
    lats = [S.CITY_COORDS[c][0] for c in S.CITIES]
    lons = [S.CITY_COORDS[c][1] for c in S.CITIES]
    fig = go.Figure(
        go.Scattergeo(
            lon=lons,
            lat=lats,
            mode="markers+text",
            text=S.CITIES,
            textposition="top center",
            textfont=dict(size=10, color=S.INK),
            marker=dict(
                size=11,
                color=[S.CITY_COLORS[c] for c in S.CITIES],
                line=dict(color="white", width=1.4),
            ),
            hovertemplate="%{text}<br>%{lat:.3f}, %{lon:.3f}<extra></extra>",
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
    fig.update_layout(margin=dict(l=0, r=0, t=0, b=0))
    return fig
"""Page 7: verified stored next-day PM2.5 predictions and diagnostics."""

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


def render() -> None:
    T.page_header(
        "Forecasting / saved Stage 5 predictions",
        "Next-day PM2.5, without hiding when inputs become available",
        "Every plotted prediction is read from the verified Stage 5 CSV outputs. The dashboard does not load Spark MLlib models, "
        "retrain, tune or generate a live forecast.",
    )

    table_label = st.selectbox("Prediction table", list(S.PREDICTION_TABLES), key="prediction_table")
    table_id = next(key for key, spec in S.PREDICTION_TABLE_IDS.items() if spec == S.PREDICTION_TABLES[table_label])
    scenario, issue_variant, fire_variant, _ = S.PREDICTION_TABLE_IDS[table_id]
    predictions = D.load_predictions(table_id)
    min_day, max_day = predictions["target_date"].min().date(), predictions["target_date"].max().date()
    default_start = max(min_day, date(2019, 10, 1))
    default_end = min(max_day, date(2020, 6, 30))

    if issue_variant == "operational":
        T.note_box(
            "Operational scenario",
            "The prediction is issued without day-t PM2.5. Lagged PM2.5, weather and, in Scenario B, available fire predictors are used; "
            "the target day's observed PM2.5 is never an input.",
            tone="good",
        )
    else:
        T.note_box(
            "After-publication scenario - not operational",
            "This diagnostic uses day-t PM2.5 information that is only available after publication. It shows the value of contemporaneous "
            "air-quality information and must not be presented as a deployable next-day forecast.",
            tone="warn",
        )

    c1, c2, c3 = st.columns([1.3, 1.0, 1.1], gap="medium")
    with c1:
        cities = st.multiselect("Cities", S.CITIES, default=S.CITIES, key="prediction_cities")
    with c2:
        dates = st.date_input(
            "Target-date range",
            value=(default_start, default_end),
            min_value=min_day,
            max_value=max_day,
            key="prediction_dates",
        )
    with c3:
        split = st.selectbox("Split", ["test", "train", "all"], key="prediction_split")
    model = st.selectbox(
        "Model",
        S.MODEL_ORDER + ["persistence"],
        format_func=lambda value: S.MODEL_LABELS[value],
        key="prediction_model",
    )
    start, end = _normalise_dates(dates)
    if start is None or end is None:
        st.error("Choose a start and an end target date.")
        return
    if start > end:
        st.error("The start date must not be after the end date.")
        return
    if not cities:
        T.empty_state("Choose at least one city to inspect its stored predictions.")
        return

    selected = predictions[
        predictions["City"].isin(cities)
        & predictions["target_date"].between(pd.Timestamp(start), pd.Timestamp(end))
    ].copy()
    if split != "all":
        selected = selected[selected["split"] == split].copy()
    if selected.empty:
        T.empty_state("No stored prediction rows match this table, city, split and target-date selection.")
        return

    prediction_col = "persistence_pred_pm25" if model == "persistence" else S.PREDICTION_COLUMNS[model]
    selected = selected.dropna(subset=[prediction_col, "target_pm25_ugm3"]).copy()
    if selected.empty:
        T.empty_state("The selected rows contain no paired observed target and stored prediction.")
        return
    error = selected[prediction_col] - selected["target_pm25_ugm3"]
    mae = float(error.abs().mean())
    rmse = float(np.sqrt(np.mean(np.square(error))))
    bias = float(error.mean())
    T.kpi_grid(
        [
            ("Stored prediction rows", F.count(len(selected)), f"{split} split; {start} to {end}", S.TEAL),
            ("MAE", F.number(mae, 2), "ug/m3, recomputed from the selected stored rows", S.CLAY),
            ("RMSE", F.number(rmse, 2), "ug/m3, recomputed from the selected stored rows", S.AMBER),
            ("Bias", F.number(bias, 2), "ug/m3; prediction minus observation", "#8B5E83"),
            ("Scenario", f"{scenario} / {issue_variant.replace('_', ' ')}", fire_variant.replace("_", " "), S.SLATE),
        ]
    )

    T.section_title(
        "Observed target and stored prediction",
        "Each panel is one selected city. The observed target is shown for evaluation only; it is not an input to an operational prediction.",
    )
    plot_cities = [city for city in cities if selected["City"].eq(city).any()]
    fig = make_subplots(
        rows=len(plot_cities),
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        subplot_titles=plot_cities,
    )
    for row_index, city in enumerate(plot_cities, start=1):
        sub = selected[selected["City"] == city].sort_values("target_date")
        fig.add_trace(
            go.Scatter(
                x=sub["target_date"],
                y=sub["target_pm25_ugm3"],
                mode="lines",
                name="Observed PM2.5",
                line=dict(color=S.SLATE, width=1.5),
                connectgaps=False,
                showlegend=row_index == 1,
                hovertemplate="%{x|%Y-%m-%d}<br>observed %{y:.2f}<extra></extra>",
            ),
            row=row_index,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=sub["target_date"],
                y=sub[prediction_col],
                mode="lines",
                name=S.MODEL_LABELS[model],
                line=dict(color=S.CITY_COLORS[city], width=1.5),
                connectgaps=False,
                showlegend=row_index == 1,
                hovertemplate="%{x|%Y-%m-%d}<br>prediction %{y:.2f}<extra></extra>",
            ),
            row=row_index,
            col=1,
        )
    fig.update_yaxes(title_text="PM2.5 (ug/m3)")
    T.render_plot(fig, height=max(330, 210 * len(plot_cities)), hovermode="x unified", margin_left=65, margin_right=30, margin_bottom=44)

    left, right = st.columns([1.0, 1.0], gap="large")
    with left:
        T.section_title("Prediction versus observation", "The dashed line is the 1:1 reference, not a fitted calibration line.")
        fig = go.Figure()
        for city in plot_cities:
            sub = selected[selected["City"] == city]
            fig.add_trace(
                go.Scatter(
                    x=sub["target_pm25_ugm3"],
                    y=sub[prediction_col],
                    mode="markers",
                    name=city,
                    marker=dict(color=S.CITY_COLORS[city], size=6, opacity=0.6),
                    hovertemplate=f"{city}<br>observed %{{x:.2f}}<br>prediction %{{y:.2f}}<extra></extra>",
                )
            )
        finite = selected[["target_pm25_ugm3", prediction_col]].replace([np.inf, -np.inf], np.nan).dropna()
        if not finite.empty:
            low = float(min(finite.min()))
            high = float(max(finite.max()))
            fig.add_trace(
                go.Scatter(
                    x=[low, high],
                    y=[low, high],
                    mode="lines",
                    name="1:1",
                    line=dict(color=S.INK, width=1, dash="dash"),
                    hoverinfo="skip",
                )
            )
        fig.update_xaxes(title="observed PM2.5 (ug/m3)", rangemode="tozero")
        fig.update_yaxes(title="predicted PM2.5 (ug/m3)", rangemode="tozero")
        T.render_plot(fig, height=360, margin_left=55, margin_right=30, margin_bottom=55)
    with right:
        T.section_title("Saved test metrics by city", "These are the stored Stage 5 metrics, independent of the date filter above.")
        city_metrics = D.per_city_metrics(table_id)
        city_metrics = city_metrics[
            city_metrics["City"].isin(cities) & city_metrics["model"].isin([model, "persistence"])
        ].copy()
        city_metrics = city_metrics.sort_values(["City", "model"])
        if city_metrics.empty:
            T.empty_state("No saved city metrics match this model and city selection.")
        else:
            show = city_metrics[
                ["City", "model", "city_model_status", "n_train_city", "n", "mae", "rmse", "r2", "bias"]
            ].copy()
            show["model"] = show["model"].map(lambda value: S.MODEL_LABELS.get(value, value))
            show.columns = ["City", "Model", "Model status", "Train rows", "Test rows", "MAE", "RMSE", "R2", "Bias"]
            T.compact_table(show, height=350)
        if "Chandigarh" in cities:
            T.note_box(
                "Chandigarh limitation",
                "Chandigarh has no training rows. Its displayed predictions and city metrics use the pooled model, not a Chandigarh-specific trained model.",
                tone="warn",
            )

    T.section_title("What drives the stored model?", "Importance and coefficients are saved Stage 5 diagnostics; they are not live explanations.")
    if model == "persistence":
        T.note_box(
            "Persistence baseline",
            "The baseline carries the previous day's PM2.5 forward. It has no fitted feature-importance table.",
        )
    elif model == "linear_regression":
        coefficients = D.linear_coefficients(table_id).copy()
        if coefficients.empty:
            T.empty_state("No saved Linear Regression coefficients are available for this table.")
        else:
            coefficients["magnitude"] = coefficients["coefficient_standardized"].abs()
            top = coefficients.sort_values("magnitude", ascending=False).head(14).sort_values("coefficient_standardized")
            fig = go.Figure(
                go.Bar(
                    x=top["coefficient_standardized"],
                    y=top["feature"],
                    orientation="h",
                    marker=dict(color=np.where(top["coefficient_standardized"] >= 0, S.TEAL, S.CLAY)),
                    customdata=top["feature_kind"],
                    hovertemplate="%{y}<br>standardized coefficient %{x:+.3f}<br>%{customdata}<extra></extra>",
                )
            )
            fig.update_xaxes(title="standardized coefficient")
            T.render_plot(fig, height=400, margin_left=190)
            T.chart_caption("Linear coefficients are standardized. Positive and negative values have different directions; magnitude alone is not a causal effect.")
    else:
        importance = D.feature_importance(table_id, model).head(14).sort_values("importance")
        if importance.empty:
            T.empty_state("No saved feature importance is available for this table and model.")
        else:
            fig = go.Figure(
                go.Bar(
                    x=importance["importance"],
                    y=importance["feature"],
                    orientation="h",
                    marker_color=S.TEAL if model == "random_forest" else S.AMBER,
                    customdata=importance["feature_kind"],
                    hovertemplate="%{y}<br>importance %{x:.4f}<br>%{customdata}<extra></extra>",
                )
            )
            fig.update_xaxes(title="saved model importance")
            T.render_plot(fig, height=400, margin_left=190)
            T.chart_caption("Tree importance describes the fitted model's split usage, not a physical or causal effect.")

    T.section_title("Operational versus after publication", "Same model and fire variant, evaluated on the common saved test rows.")
    issue = D.issue_time_by_city()
    issue = issue[
        (issue["scenario"] == scenario)
        & (issue["fire_variant"] == fire_variant)
        & (issue["model"] == model)
        & issue["City"].isin(cities)
    ].copy()
    if issue.empty:
        T.empty_state("The saved issue-time comparison does not include this model selection.")
    else:
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                x=issue["City"],
                y=issue["mae_operational"],
                name="Operational MAE",
                marker_color=S.TEAL,
                hovertemplate="%{x}<br>operational MAE %{y:.2f}<extra></extra>",
            )
        )
        fig.add_trace(
            go.Bar(
                x=issue["City"],
                y=issue["mae_after_publication"],
                name="After-publication MAE",
                marker_color=S.AMBER,
                hovertemplate="%{x}<br>after-publication MAE %{y:.2f}<extra></extra>",
            )
        )
        fig.update_layout(barmode="group")
        fig.update_yaxes(title="MAE (ug/m3)", rangemode="tozero")
        T.render_plot(fig, height=320, margin_left=55, margin_bottom=48)
        show = issue[["City", "n_common_test", "mae_operational", "mae_after_publication", "delta_after_minus_operational"]].copy()
        show.columns = ["City", "Common test rows", "Operational MAE", "After-publication MAE", "After minus operational"]
        T.compact_table(show)
        T.chart_caption("A negative after-minus-operational value means contemporaneous information lowered MAE on common rows; it is not an operational improvement.")

    if scenario == "B":
        T.section_title("Effect of adding fire predictors", "Saved per-city MAE comparison: Scenario B minus Scenario A. Negative is better.")
        fire_comparison = D.fire_scenario_by_city()
        fire_comparison = fire_comparison[
            (fire_comparison["issue_variant"] == issue_variant)
            & (fire_comparison["model"] == model)
            & fire_comparison["City"].isin(cities)
        ].copy()
        if fire_comparison.empty:
            T.empty_state("No saved fire-scenario comparison matches this model and issue variant.")
        else:
            delta_col = "delta_b_type0" if fire_variant == "type0" else "delta_b_all"
            b_col = "mae_b_type0" if fire_variant == "type0" else "mae_b_all"
            show = fire_comparison[["City", "mae_a", b_col, delta_col]].copy()
            show.columns = ["City", "Scenario A MAE", "Scenario B MAE", "B minus A"]
            T.compact_table(show)
            T.note_box(
                "Fire predictors are not a guarantee",
                "Adding fire variables changes MAE by city and model; some differences are improvements and some are not. "
                "The saved comparison is the evidence, rather than a blanket claim that fires always improve the forecast.",
                tone="warn",
            )

    T.download_csv(
        selected.sort_values(["City", "target_date"]),
        f"airtrace_stored_predictions_{table_id}_{model}.csv",
        "Download selected stored predictions",
    )
    T.chart_caption(
        "Sources: results/forecasting/predictions_*.csv, per_city_metrics.csv, model_comparison.csv, feature_importance.csv, "
        "linear_coefficients.csv, issue_time_by_city.csv and fire_scenario_by_city.csv."
    )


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

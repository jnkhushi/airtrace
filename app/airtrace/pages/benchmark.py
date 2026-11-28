"""Page 8: saved Stage 6 Spark-versus-pandas benchmark results."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.airtrace import data as D
from app.airtrace import formatting as F
from app.airtrace import settings as S
from app.airtrace import theme as T


def render() -> None:
    T.page_header(
        "Benchmark / one laptop, local[4]",
        "Spark versus pandas, measured rather than assumed",
        "The saved Stage 6 benchmark compares read, filter, join and aggregation tasks on this Windows laptop. "
        "It does not start Spark here and cannot establish cluster-scale performance.",
    )

    scaling = D.benchmark_scaling().sort_values("slice_years")
    aggregated = D.benchmark_aggregated()
    formats = D.benchmark_formats()
    memory = D.benchmark_memory()
    environment = D.benchmark_environment()
    summary = D.benchmark_summary()
    largest = scaling.iloc[-1]

    T.kpi_grid(
        [
            ("Largest fire slice", F.count(largest["fire_rows"]), f"{largest['period']} input rows", S.SLATE),
            ("Pandas median", F.number(largest["pandas_median_s"], 3), "seconds, warm timed runs", S.TEAL),
            ("Spark median", F.number(largest["spark_median_s"], 3), "seconds, warm timed runs; local[4]", S.AMBER),
            ("Pandas / Spark", F.number(largest["pandas_over_spark_ratio"], 3), "ratio; below 1 means pandas was faster", S.CLAY),
        ]
    )

    cpu = environment["cpu"]
    ram = environment["ram"]
    packages = environment["packages"]
    st.markdown(
        f"""
        <div style="font-size:0.82rem;line-height:1.6;color:{S.MUTED};margin:0.45rem 0 0.7rem 0">
        <strong>Measured environment:</strong> {environment['platform']}; {cpu['logical']} logical CPUs;
        {ram['total_phys_bytes'] / 1024**3:.1f} GiB physical RAM; Python {packages['python']};
        pandas {packages['pandas']}; PySpark {packages['pyspark']}; Spark master <code>{environment['spark']['master']}</code>.
        </div>
        """,
        unsafe_allow_html=True,
    )

    T.section_title(
        "Scaling run",
        "Median of three timed runs after a warm-up. Every Spark query ends in an action; cold is first-in-process, not disk-cold.",
    )
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=scaling["fire_rows"],
            y=scaling["pandas_median_s"],
            mode="lines+markers",
            name="pandas",
            line=dict(color=S.TEAL, width=2.4),
            marker=dict(size=8),
            customdata=scaling["period"],
            hovertemplate="%{customdata}<br>%{x:,} rows<br>pandas %{y:.3f} s<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=scaling["fire_rows"],
            y=scaling["spark_median_s"],
            mode="lines+markers",
            name="Spark local[4]",
            line=dict(color=S.AMBER, width=2.4),
            marker=dict(size=8),
            customdata=scaling["period"],
            hovertemplate="%{customdata}<br>%{x:,} rows<br>Spark %{y:.3f} s<extra></extra>",
        )
    )
    fig.update_xaxes(title="fire input rows")
    fig.update_yaxes(title="median seconds", rangemode="tozero")
    T.render_plot(fig, height=350, hovermode="x unified", margin_left=60, margin_bottom=50)
    show = scaling[["slice_years", "period", "fire_rows", "pandas_median_s", "spark_median_s", "pandas_over_spark_ratio", "measured_faster"]].copy()
    show.columns = ["Years", "Period", "Fire rows", "Pandas s", "Spark s", "Pandas / Spark", "Faster"]
    T.compact_table(show)

    T.section_title("Task-level results", "Choose a saved task; bars show median elapsed seconds by framework.")
    task = st.selectbox("Task", sorted(aggregated["task"].unique()), key="benchmark_task")
    task_view = aggregated[aggregated["task"] == task].copy()
    if task_view.empty:
        T.empty_state("No saved rows match this benchmark task.")
    else:
        task_view["case"] = task_view["detail"].where(task_view["detail"].notna(), task_view["dataset"])
        fig = go.Figure()
        for framework, colour in [("pandas", S.TEAL), ("spark", S.AMBER)]:
            sub = task_view[task_view["framework"] == framework]
            if sub.empty:
                continue
            fig.add_trace(
                go.Bar(
                    x=sub["median_s"],
                    y=sub["case"],
                    orientation="h",
                    name=framework,
                    marker_color=colour,
                    customdata=np.column_stack([sub["reps"], sub["cold_s"], sub["rows_in"], sub["rows_out"]]),
                    hovertemplate=(
                        "%{y}<br>median %{x:.4f} s"
                        "<br>cold %{customdata[1]:.4f} s"
                        "<br>%{customdata[0]} timed reps"
                        "<br>rows in %{customdata[2]}, out %{customdata[3]}<extra></extra>"
                    ),
                )
            )
        fig.update_layout(barmode="group")
        fig.update_xaxes(
            title="median seconds",
            type="log",
            tickmode="array",
            tickvals=[0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10],
            tickformat=".3g",
        )
        fig.update_yaxes(title="saved case")
        T.render_plot(fig, height=350, margin_left=260, margin_bottom=55)
        show = task_view[["dataset", "detail", "framework", "reps", "cold_s", "median_s", "min_s", "max_s", "rows_in", "rows_out", "notes"]].copy()
        show.columns = ["Dataset", "Detail", "Framework", "Reps", "Cold s", "Median s", "Min s", "Max s", "Rows in", "Rows out", "Notes"]
        T.compact_table(show, height=280)

    left, right = st.columns([1.0, 1.0], gap="large")
    with left:
        T.section_title("CSV versus Parquet footprint", "Canonical stored bytes by dataset, layout and format; duplicate reader/writer rows are collapsed.")
        layouts = ["All"] + sorted(formats["layout"].dropna().unique().tolist())
        layout = st.selectbox("Layout", layouts, key="benchmark_layout")
        size_view = formats.drop_duplicates(subset=["dataset", "layout", "format"])[
            ["dataset", "layout", "format", "bytes", "files", "rows"]
        ].copy()
        if layout != "All":
            size_view = size_view[size_view["layout"] == layout].copy()
        size_view["dataset_layout"] = size_view["dataset"] + " / " + size_view["layout"]
        size_view["MiB"] = size_view["bytes"] / 1024**2
        if size_view.empty:
            T.empty_state("No saved format rows match this layout.")
        else:
            fig = go.Figure()
            for fmt, colour in [("csv", S.SLATE), ("parquet", S.TEAL)]:
                sub = size_view[size_view["format"] == fmt]
                if sub.empty:
                    continue
                fig.add_trace(
                    go.Bar(
                        x=sub["MiB"],
                        y=sub["dataset_layout"],
                        orientation="h",
                        name=fmt,
                        marker_color=colour,
                        customdata=np.column_stack([sub["bytes"], sub["files"], sub["rows"]]),
                        hovertemplate="%{y}<br>%{x:.2f} MiB<br>%{customdata[0]:,} bytes<br>%{customdata[1]} files<br>%{customdata[2]:,} rows<extra></extra>",
                    )
                )
            fig.update_layout(barmode="group")
            fig.update_xaxes(title="stored size (MiB)", rangemode="tozero")
            fig.update_yaxes(title="dataset / layout")
            T.render_plot(fig, height=350, margin_left=210, margin_bottom=55)
            show = size_view[["dataset", "layout", "format", "bytes", "files", "rows"]].copy()
            show["MiB"] = show["bytes"] / 1024**2
            show = show[["dataset", "layout", "format", "MiB", "bytes", "files", "rows"]]
            show.columns = ["Dataset", "Layout", "Format", "MiB", "Bytes", "Files", "Rows"]
            T.compact_table(show, height=270)
    with right:
        T.section_title("Memory observations", "These metrics are not directly equivalent and are not sampled peak memory.")
        mem_view = memory.copy()
        mem_view["MiB"] = mem_view["bytes"] / 1024**2
        dataset = st.selectbox("Memory dataset", sorted(mem_view["dataset"].unique()), key="benchmark_memory_dataset")
        mem_view = mem_view[mem_view["dataset"] == dataset]
        if mem_view.empty:
            T.empty_state("No saved memory rows match this dataset.")
        else:
            fig = go.Figure(
                go.Bar(
                    x=mem_view["MiB"],
                    y=mem_view["framework"] + " / " + mem_view["metric"],
                    orientation="h",
                    marker=dict(color=[S.TEAL if f == "pandas" else S.AMBER for f in mem_view["framework"]]),
                    customdata=mem_view["bytes"],
                    hovertemplate="%{y}<br>%{x:.1f} MiB<br>%{customdata:,} bytes<extra></extra>",
                )
            )
            fig.update_xaxes(title="reported bytes (MiB)", rangemode="tozero")
            fig.update_yaxes(title="framework / metric")
            T.render_plot(fig, height=350, margin_left=250, margin_bottom=55)
            show = mem_view[["framework", "metric", "bytes", "rows", "notes"]].copy()
            show["MiB"] = show["bytes"] / 1024**2
            show = show[["framework", "metric", "MiB", "bytes", "rows", "notes"]]
            show.columns = ["Framework", "Metric", "MiB", "Bytes", "Rows", "Notes"]
            T.compact_table(show, height=270)

    T.section_title("Equivalence and caveats", "Output equivalence passed; runtime conclusions remain specific to this machine and configuration.")
    equivalence = summary["equivalence"]
    T.note_box(
        "Equivalent outputs",
        f"The saved verifier reports {equivalence['passed']} of {equivalence['pairs']} framework comparison pairs passed, "
        f"with {len(equivalence['failed_tasks'])} failed tasks.",
        tone="good" if not equivalence["failed_tasks"] else "warn",
    )
    with st.expander("Read the full benchmark caveats"):
        for caveat in summary["caveats"]:
            st.markdown(f"- {caveat}")
        st.caption(environment["memory_note"])

    d1, d2 = st.columns(2)
    with d1:
        T.download_csv(scaling, "airtrace_benchmark_scaling.csv", "Scaling results CSV")
    with d2:
        T.download_csv(aggregated, "airtrace_benchmark_task_results.csv", "Task results CSV")

    T.note_box(
        "What can and cannot be concluded",
        "On this laptop, pandas was faster for every measured operation and Parquet files were smaller than their CSV counterparts. "
        "Spark's startup, scheduling and lazy execution matter at this scale. The result is not evidence that pandas will outperform "
        "Spark on a distributed cluster or a larger workload.",
        tone="warn",
    )
    T.chart_caption("Source: results/benchmark/benchmark_scaling.csv, aggregated.csv, csv_vs_parquet.csv, memory.csv, summary.json and environment.json.")

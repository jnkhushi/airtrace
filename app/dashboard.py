
"""Airtrace read-only Streamlit dashboard."""

from __future__ import annotations

from pathlib import Path
import sys

# Add the repository root to Python's import path.
# This allows Streamlit Cloud to resolve the app package.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from app.airtrace import settings as S
from app.airtrace import theme as T
from app.airtrace.pages import (
    air_quality,
    benchmark,
    clusters,
    fires,
    overview,
    prescriptive,
    prediction,
    upwind,
)

PAGES = {
    S.PAGE_NAMES[0]: overview.render,
    S.PAGE_NAMES[1]: fires.render,
    S.PAGE_NAMES[2]: air_quality.render,
    S.PAGE_NAMES[3]: upwind.render,
    S.PAGE_NAMES[4]: clusters.render,
    S.PAGE_NAMES[5]: prescriptive.render,
    S.PAGE_NAMES[6]: prediction.render,
    S.PAGE_NAMES[7]: benchmark.render,
}


def main() -> None:
    st.set_page_config(
        page_title="Airtrace | Stubble burning and air quality",
        page_icon="AT",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    T.inject_css()
    T.sidebar_brand()

    selected = st.sidebar.radio(
        "Navigate",
        S.PAGE_NAMES,
        key="nav",
        help=(
            "Eight evidence pages. Every value is read "
            "from the saved Stage 2-6 deliverables."
        ),
    )

    st.sidebar.markdown("---")

    st.sidebar.markdown(
        """
        <div style="font-size:0.72rem;line-height:1.55;color:rgba(247,244,236,.62)">
        READ-ONLY DASHBOARD<br/>
        No Spark session starts on page load.<br/>
        No model is retrained.<br/>
        Missing PM2.5 stays missing.
        </div>
        """,
        unsafe_allow_html=True,
    )

    PAGES[selected]()


if __name__ == "__main__":
    main()

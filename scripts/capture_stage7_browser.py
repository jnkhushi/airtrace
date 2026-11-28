"""Capture real-browser Stage 7 screenshots and DOM evidence through Chrome DevTools."""

from __future__ import annotations

import argparse
import base64
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8501/"
SCREENSHOT_DIR = ROOT / "results" / "stage7_screenshots"
EVIDENCE_PATH = ROOT / "results" / "stage7_browser_validation.json"
VIEWPORT = {"width": 1440, "height": 1000}

PAGES = [
    (
        "1. Project Overview",
        "Stubble burning, wind and the air over North India",
        "01_overview.png",
    ),
    (
        "2. Fire Activity Explorer",
        "Where and when the archive detected burning",
        "02_fire_activity.png",
    ),
    (
        "3. Air Quality Analysis",
        "Observed PM2.5, with the gaps left visible",
        "03_air_quality.png",
    ),
    (
        "4. Upwind Fire Explorer",
        "Which detections sat inside the wind's upwind cone?",
        "04_upwind.png",
    ),
    (
        "5. Clustering and Seasonal Patterns",
        "Three recurring city-month regimes",
        "05_clusters.png",
    ),
    (
        "6. Prescriptive Insights",
        "Where monitoring and preparedness deserve attention",
        "06_prescriptive.png",
    ),
    (
        "7. Next-Day PM2.5 Prediction",
        "Next-day PM2.5, without hiding when inputs become available",
        "07_prediction.png",
    ),
    (
        "8. Spark vs Pandas Benchmark",
        "Spark versus pandas, measured rather than assumed",
        "08_benchmark.png",
    ),
]

PAGE_MARKERS = {
    PAGES[0][1]: "Counts from results/metrics.json, Stage 2-5.",
    PAGES[1][1]: "Source: data/processed/fires (Stage 2, VIIRS_SNPP_SP, N+H).",
    PAGES[2][1]: "Source: Kaggle CPCB city_day, via data/processed/aqi and the Stage 3 feature grid.",
    PAGES[3][1]: "Classification tolerance: +/-45 degrees; radius: 300 km.",
    PAGES[4][1]: "Source: results/cluster_profiles.csv, cluster_by_city.csv, cluster_by_month.csv, cluster_k_selection.csv, cluster_sensitivity.csv and city_month_clusters.csv.",
    PAGES[5][1]: "Source: results/prescriptive_summary.json and the four prescriptive CSV outputs from Stage 4.",
    PAGES[6][1]: "linear_coefficients.csv, issue_time_by_city.csv and fire_scenario_by_city.csv.",
    PAGES[7][1]: "Source: results/benchmark/benchmark_scaling.csv, aggregated.csv, csv_vs_parquet.csv, memory.csv, summary.json and environment.json.",
}

METRICS_JS = r"""(() => ({
    title: document.title,
    hero: document.querySelector('.hero-title')?.textContent?.trim() || '',
    heroRenderId: Number(document.querySelector('.hero-kicker')?.getAttribute('data-render-id') || 0),
    finalSourceRenderId: Number([...document.querySelectorAll('.source')].at(-1)?.getAttribute('data-render-id') || 0),
    finalSourceText: [...document.querySelectorAll('.source')].at(-1)?.textContent?.trim() || '',
    viewport: [innerWidth, innerHeight],
    visibility: document.visibilityState,
    sidebar: !!document.querySelector('[data-testid="stSidebar"]'),
    radios: document.querySelectorAll('[data-testid="stSidebar"] input[type="radio"]').length,
    kpiCards: document.querySelectorAll('.metric-grid .metric-card').length,
    escapedMarkdown: document.querySelectorAll('[data-testid="stMarkdownPre"]').length,
    exceptions: document.querySelectorAll('[data-testid="stException"]').length,
    plotlyCharts: document.querySelectorAll('.js-plotly-plot').length,
    plotlyReady: [...document.querySelectorAll('.js-plotly-plot')].every(
        element => !!element.querySelector('svg.main-svg')
    ),
    clippedChartLabels: [...document.querySelectorAll('.js-plotly-plot svg.main-svg')].flatMap(svg => {
        const bounds = svg.getBoundingClientRect();
        return [...svg.querySelectorAll('text')].flatMap(label => {
            const box = label.getBoundingClientRect();
            const clipped = box.width > 0 && (
                box.left < bounds.left - 1 || box.right > bounds.right + 1
                || box.top < bounds.top - 1 || box.bottom > bounds.bottom + 1
            );
            return clipped ? [label.textContent?.trim() || ''] : [];
        });
    }),
    tables: document.querySelectorAll('[data-testid="stDataFrame"]').length,
    textLength: document.body?.innerText.length || 0,
    running: document.querySelector('[data-testid="stStatusWidget"]') !== null
}))()"""


class CDP:
    def __init__(self, websocket_url: str) -> None:
        self.websocket = connect(websocket_url, max_size=32_000_000, open_timeout=15, legacy=True)
        self.next_id = 0
        self.events: list[dict] = []

    def send(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        message_id = self.next_id
        self.websocket.send(
            json.dumps({"id": message_id, "method": method, "params": params or {}})
        )
        while True:
            response = json.loads(self.websocket.recv(timeout=30))
            if response.get("id") == message_id:
                if "error" in response:
                    raise RuntimeError(f"{method}: {response['error']}")
                return response.get("result", {})
            self.events.append(response)

    def evaluate(self, expression: str, argument: object = None) -> object:
        if argument is not None:
            expression = f"({expression})({json.dumps(argument)})"
        result = self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": True,
                "returnByValue": True,
                "userGesture": True,
            },
        )
        if "exceptionDetails" in result:
            raise RuntimeError(str(result["exceptionDetails"]))
        return result.get("result", {}).get("value")

    def close(self) -> None:
        self.websocket.close()


def page_complete(state: dict, expected_title: str, after_render_id: int = 0) -> bool:
    return (
        state.get("hero") == expected_title
        and state.get("heroRenderId", 0) > after_render_id
        and state.get("finalSourceRenderId") == state.get("heroRenderId")
        and PAGE_MARKERS[expected_title] in state.get("finalSourceText", "")
        and state.get("sidebar")
        and state.get("radios") == 8
        and state.get("plotlyCharts", 0) > 0
        and state.get("plotlyReady")
        and not state.get("clippedChartLabels")
        and not state.get("running")
    )


def wait_for_page(cdp: CDP, expected_title: str, after_render_id: int = 0, timeout: float = 90.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        try:
            last = cdp.evaluate(METRICS_JS)
        except RuntimeError:
            time.sleep(0.25)
            continue
        if last.get("exceptions"):
            raise AssertionError(f"Streamlit exception on {expected_title}: {last}")
        if page_complete(last, expected_title, after_render_id):
            return last
        time.sleep(0.25)
    raise TimeoutError(f"Page did not settle: {expected_title}; last state={last}")


def click_radio(cdp: CDP, label: str) -> int:
    before_render_id = int(cdp.evaluate(METRICS_JS).get("heroRenderId", 0))
    clicked = cdp.evaluate(
        r"""label => {
            const input = [...document.querySelectorAll('[data-testid="stSidebar"] input[type="radio"]')]
                .find(element => element.closest('label')?.textContent?.trim() === label);
            if (!input) return false;
            input.click();
            return true;
        }""",
        label,
    )
    if not clicked:
        raise AssertionError(f"Sidebar radio not found: {label}")
    return before_render_id


def press_key(cdp: CDP, key: str, code: str, virtual_key: int) -> None:
    cdp.send(
        "Input.dispatchKeyEvent",
        {"type": "keyDown", "key": key, "code": code, "windowsVirtualKeyCode": virtual_key},
    )
    cdp.send(
        "Input.dispatchKeyEvent",
        {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": virtual_key},
    )


def choose_select(cdp: CDP, label: str, option: str) -> None:
    found = cdp.evaluate(
        r"""label => {
            const labelElement = [...document.querySelectorAll('label')]
                .find(element => element.textContent?.trim() === label);
            const root = labelElement?.closest('[data-testid="stSelectbox"]') || labelElement?.parentElement;
            const input = root?.querySelector('input[role="combobox"]');
            if (!input) return false;
            input.scrollIntoView({block: 'center'});
            input.focus();
            return true;
        }""",
        label,
    )
    if not found:
        raise AssertionError(f"Selectbox not found: {label}")
    press_key(cdp, "ArrowDown", "ArrowDown", 40)
    deadline = time.monotonic() + 30
    options = []
    while time.monotonic() < deadline:
        try:
            options = cdp.evaluate(
                """(() => [...document.querySelectorAll('[role="option"]')]
                    .map(element => element.textContent?.trim() || ''))()"""
            )
        except RuntimeError:
            options = []
        if option in options:
            break
        time.sleep(0.1)
    if option not in options:
        state = cdp.evaluate(
            r"""label => {
                const labelElement = [...document.querySelectorAll('label')]
                    .find(element => element.textContent?.trim() === label);
                const input = labelElement?.closest('[data-testid="stSelectbox"]')
                    ?.querySelector('input[role="combobox"]');
                return {
                    value: input?.value,
                    expanded: input?.getAttribute('aria-expanded'),
                    active: document.activeElement === input,
                    options: [...document.querySelectorAll('[role="option"]')]
                        .map(element => element.textContent?.trim() || ''),
                };
            }""",
            label,
        )
        raise AssertionError(f"Selectbox option not found: {label} -> {option}; state={state}")
    press_key(cdp, "Home", "Home", 36)
    for _ in range(options.index(option)):
        press_key(cdp, "ArrowDown", "ArrowDown", 40)
    press_key(cdp, "Enter", "Enter", 13)


def selected_select(cdp: CDP, label: str) -> str:
    return cdp.evaluate(
        r"""label => {
            const labelElement = [...document.querySelectorAll('label')]
                .find(element => element.textContent?.trim() === label);
            const root = labelElement?.closest('[data-testid="stSelectbox"]') || labelElement?.parentElement;
            return root?.querySelector('input[role="combobox"]')?.value || '';
        }""",
        label,
    )


def capture(cdp: CDP, filename: str) -> dict:
    result = cdp.send(
        "Page.captureScreenshot",
        {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": {
                "x": 0,
                "y": 0,
                "width": VIEWPORT["width"],
                "height": VIEWPORT["height"],
                "scale": 1,
            },
        },
    )
    path = SCREENSHOT_DIR / filename
    path.write_bytes(base64.b64decode(result["data"]))
    return {"file": filename, "bytes": path.stat().st_size}


def console_errors(cdp: CDP) -> list[dict]:
    errors = []
    for event in cdp.events:
        method = event.get("method")
        params = event.get("params", {})
        if method == "Runtime.exceptionThrown":
            errors.append({"method": method, "detail": params.get("exceptionDetails")})
        elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            errors.append({"method": method, "detail": params.get("args")})
        elif method == "Log.entryAdded" and params.get("entry", {}).get("level") == "error":
            errors.append({"method": method, "detail": params["entry"]})
    cdp.events.clear()
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug-port", type=int, default=9223)
    args = parser.parse_args()

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    targets = json.load(urlopen(f"http://127.0.0.1:{args.debug_port}/json/list", timeout=15))
    target = next(item for item in targets if item.get("type") == "page")
    cdp = CDP(target["webSocketDebuggerUrl"])
    started = datetime.now(timezone.utc)
    evidence = {
        "captured_at": started.isoformat(),
        "url": URL,
        "debug_port": args.debug_port,
        "browser": cdp.send("Browser.getVersion"),
        "viewport": VIEWPORT,
        "pages": [],
        "interactions": [],
        "console_errors": [],
    }
    try:
        cdp.send("Page.enable")
        cdp.send("Runtime.enable")
        cdp.send("Log.enable")
        cdp.send(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": VIEWPORT["width"],
                "height": VIEWPORT["height"],
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )
        cdp.send("Page.navigate", {"url": URL})
        wait_for_page(cdp, PAGES[0][1])
        cdp.events.clear()

        for label, hero, filename in PAGES:
            after_render_id = 0
            if label != PAGES[0][0]:
                after_render_id = click_radio(cdp, label)
            state = wait_for_page(cdp, hero, after_render_id=after_render_id)
            if state["escapedMarkdown"]:
                raise AssertionError(f"Escaped HTML/Markdown block on {label}: {state}")
            if state["clippedChartLabels"]:
                raise AssertionError(f"Out-of-bounds chart labels on {label}: {state['clippedChartLabels']}")
            screenshot = capture(cdp, filename)
            evidence["pages"].append(
                {
                    "page": label,
                    "hero": state["hero"],
                    "state": state,
                    "screenshot": screenshot,
                }
            )
            errors = console_errors(cdp)
            if errors:
                raise AssertionError(f"Browser console errors on {label}: {errors}")

        click_radio(cdp, PAGES[1][0])
        before = wait_for_page(cdp, PAGES[1][1])
        before_render_id = before["heroRenderId"]
        choose_select(cdp, "Area", "Within 300 km of Delhi")
        deadline = time.monotonic() + 60
        after = before
        while time.monotonic() < deadline:
            after = cdp.evaluate(METRICS_JS)
            if selected_select(cdp, "Area") == "Within 300 km of Delhi" and page_complete(after, PAGES[1][1], before_render_id):
                break
            time.sleep(0.25)
        else:
            raise TimeoutError("Fire Activity city filter did not settle")
        evidence["interactions"].append(
            {
                "page": PAGES[1][0],
                "filter": "Area",
                "value": selected_select(cdp, "Area"),
                "before_text_length": before["textLength"],
                "after_text_length": after["textLength"],
                "screenshot": capture(cdp, "09_fire_activity_delhi.png"),
            }
        )

        after_render_id = click_radio(cdp, PAGES[6][0])
        before = wait_for_page(cdp, PAGES[6][1], after_render_id=after_render_id)
        before_render_id = before["heroRenderId"]
        choose_select(cdp, "Prediction table", "B / operational (no day-t PM2.5)")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            state = cdp.evaluate(METRICS_JS)
            notes = cdp.evaluate(
                """(() => [...document.querySelectorAll('.note-title')]
                    .map(element => element.textContent?.trim() || ''))()"""
            )
            if (
                selected_select(cdp, "Prediction table") == "B / operational (no day-t PM2.5)"
                and "Operational scenario" in notes
                and page_complete(state, PAGES[6][1], before_render_id)
            ):
                break
            time.sleep(0.25)
        else:
            raise TimeoutError("Prediction Scenario B filter did not settle")
        evidence["interactions"].append(
            {
                "page": PAGES[6][0],
                "filter": "Prediction table",
                "value": selected_select(cdp, "Prediction table"),
                "screenshot": capture(cdp, "10_prediction_scenario_b_operational.png"),
            }
        )

        after_render_id = click_radio(cdp, PAGES[7][0])
        before = wait_for_page(cdp, PAGES[7][1], after_render_id=after_render_id)
        before_render_id = before["heroRenderId"]
        choose_select(cdp, "Task", "aqi_city_month")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            state = cdp.evaluate(METRICS_JS)
            if selected_select(cdp, "Task") == "aqi_city_month" and page_complete(state, PAGES[7][1], before_render_id):
                break
            time.sleep(0.25)
        else:
            raise TimeoutError("Benchmark task filter did not settle")
        evidence["interactions"].append(
            {
                "page": PAGES[7][0],
                "filter": "Task",
                "value": selected_select(cdp, "Task"),
                "screenshot": capture(cdp, "11_benchmark_selected_task.png"),
            }
        )

        evidence["console_errors"] = console_errors(cdp)
        evidence["status"] = "PASS" if not evidence["console_errors"] else "FAIL"
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        print(json.dumps({"status": evidence["status"], "pages": len(evidence["pages"]), "interactions": len(evidence["interactions"]), "evidence": str(EVIDENCE_PATH)}, indent=2))
        return 0 if evidence["status"] == "PASS" else 1
    finally:
        cdp.close()


if __name__ == "__main__":
    raise SystemExit(main())

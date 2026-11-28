"""Small, explicit formatters so numbers on screen keep their real precision."""

from __future__ import annotations

import pandas as pd


def is_null(value) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def count(value) -> str:
    if is_null(value):
        return "n/a"
    return f"{int(round(value)):,}"


def number(value, digits: int = 1) -> str:
    if is_null(value):
        return "n/a"
    return f"{float(value):,.{digits}f}"


def compact(value) -> str:
    if is_null(value):
        return "n/a"
    value = float(value)
    if abs(value) >= 1_000_000:
        return f"{value / 1_000_000:,.2f}M"
    if abs(value) >= 1_000:
        return f"{value / 1_000:,.1f}k"
    return f"{value:,.0f}"


def percent(value, digits: int = 1) -> str:
    if is_null(value):
        return "n/a"
    return f"{float(value):,.{digits}f}%"


def date_text(value) -> str:
    if value is None or is_null(value):
        return "n/a"
    try:
        return value.strftime("%Y-%m-%d")
    except AttributeError:
        return str(value)
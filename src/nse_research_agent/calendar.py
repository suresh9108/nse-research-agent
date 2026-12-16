from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache
from importlib.resources import files


@lru_cache(maxsize=1)
def load_calendar() -> dict:
    raw = files("nse_research_agent").joinpath("data/nse_cash_calendar.json").read_text(
        encoding="utf-8"
    )
    return json.loads(raw)


def holiday_dates() -> set[date]:
    return {date.fromisoformat(item["date"]) for item in load_calendar()["holidays"]}


def special_session_dates() -> set[date]:
    return {
        date.fromisoformat(item["date"]) for item in load_calendar()["special_sessions"]
    }


def covered_years() -> set[int]:
    return {int(year) for year in load_calendar()["coverage_years"]}


def is_expected_session(day: date) -> bool:
    if day in special_session_dates():
        return True
    if day.weekday() >= 5:
        return False
    if day.year in covered_years() and day in holiday_dates():
        return False
    return True


def expected_sessions(start: date, end: date) -> list[date]:
    if end < start:
        return []
    days: list[date] = []
    current = start
    while current <= end:
        if is_expected_session(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def last_session_on_or_before(day: date) -> date:
    current = day
    for _ in range(370):
        if is_expected_session(current):
            return current
        current -= timedelta(days=1)
    raise ValueError(f"No NSE cash session found on or before {day.isoformat()}.")


def previous_session(day: date) -> date:
    return last_session_on_or_before(day - timedelta(days=1))


def next_session(day: date) -> date:
    current = day + timedelta(days=1)
    for _ in range(370):
        if is_expected_session(current):
            return current
        current += timedelta(days=1)
    raise ValueError(f"No NSE cash session found after {day.isoformat()}.")

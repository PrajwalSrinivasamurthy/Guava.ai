"""The holiday break (settings.HOLIDAY_BREAK): closed every day, with its own greeting."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from guava.testing import MockCall

import utils

_BREAK = ("2026-12-23", "2027-01-03", "January 4th")


def _at(app, *when):
    return datetime(*when, tzinfo=ZoneInfo(app.settings.PRACTICE_TZ))


@pytest.mark.parametrize("day", [(2026, 12, 23), (2026, 12, 26), (2027, 1, 2), (2027, 1, 3)])
def test_every_day_of_the_break_is_closed_and_names_the_reopening_day(app, monkeypatch, day):
    monkeypatch.setattr(app.settings, "HOLIDAY_BREAK", _BREAK)
    app.settings.FORCE_HOURS = ""
    now = _at(app, *day, 10, 0)

    assert utils.is_open(now) is False
    assert utils.reopening_day(now) == "January 4th"


def test_the_day_we_reopen_is_open(app, monkeypatch):
    monkeypatch.setattr(app.settings, "HOLIDAY_BREAK", _BREAK)
    app.settings.FORCE_HOURS = ""
    now = _at(app, 2027, 1, 4, 10, 0)  # Monday

    assert utils.reopening_day(now) is None
    assert utils.is_open(now) is True


def test_during_the_break_callers_hear_the_holiday_break_greeting(app, monkeypatch):
    today = datetime.now(ZoneInfo(app.settings.PRACTICE_TZ)).date().isoformat()
    monkeypatch.setattr(app.settings, "HOLIDAY_BREAK", (today, today, "January 4th"))
    app.settings.FORCE_HOURS = "after"
    call = MockCall()

    app.on_call_start(call)

    task = [c for c in call._command_queue if type(c).__name__ == "SetTaskCommand"][-1]
    greeting = next(item for item in task.action_items if getattr(item, "key", None) == "greeting").statement
    assert greeting.startswith(f"Thank you for calling {app.settings.ORGANIZATION_NAME}!")
    assert "your virtual assistant" in greeting and "may be recorded" in greeting
    assert "closed for the holiday break, and we'll be back to normal business hours on January 4th" in greeting
    assert greeting.endswith("I'll be happy to transfer you to leave a voicemail.")
    assert "in observance of" not in greeting

"""Alarm registry: targeted cancel, listing, refusals and delay wording (#126, #127, #128)."""

import sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def alarm(load_source, monkeypatch):
    monkeypatch.setitem(sys.modules, "langchain_core.tools", SimpleNamespace(tool=lambda fn: fn))
    monkeypatch.setitem(sys.modules, "common", SimpleNamespace(show_tool_animation_sync=Mock()))
    module = load_source("alarm_registry", "tools/alarm.py")
    timers = []

    class FakeTimer:
        def __init__(self, delay, fn):
            self.delay, self.fn, self.cancelled, self.daemon = delay, fn, False, False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr(module, "Timer", FakeTimer)
    module._alarms.clear()
    module.timers = timers
    return module


def test_bare_cancel_with_several_entries_cancels_nothing(alarm):
    alarm.alarm_tool("set alarm for 6:00 am")
    alarm.alarm_tool("remind me in 2 hours to move the laundry")
    reply = alarm.alarm_tool("cancel the alarm")
    assert reply.startswith("Nothing was cancelled")
    assert "laundry" in reply and "AM alarm" in reply
    assert len(alarm._alarms) == 2 and not any(t.cancelled for t in alarm.timers)


def test_cancel_by_time_names_only_that_alarm(alarm):
    alarm.alarm_tool("set alarm for 6 am")
    alarm.alarm_tool("remind me in 2 hours to move the laundry")
    reply = alarm.alarm_tool("cancel the 6 a.m. alarm")
    assert reply.startswith("Cancelled the 6:00 AM alarm.")
    assert "laundry" in reply.split("Set:")[1]
    assert [e.kind for e in alarm._alarms.values()] == ["reminder"]


def test_cancel_by_reminder_words(alarm):
    alarm.alarm_tool("remind me in 10 minutes to call mom")
    alarm.alarm_tool("remind me in 2 hours to move the laundry")
    reply = alarm.alarm_tool("cancel the laundry reminder")
    assert "to move the laundry" in reply.split("Set:")[0]
    assert [e.text for e in alarm._alarms.values()] == ["call mom"]


def test_cancel_with_no_match_cancels_nothing(alarm):
    alarm.alarm_tool("set alarm for 6 am")
    reply = alarm.alarm_tool("cancel the 9 pm alarm")
    assert reply.startswith("Nothing matches") and len(alarm._alarms) == 1


def test_list_alarms(alarm):
    assert alarm.alarm_tool("list alarms") == "No alarms or reminders are set."
    alarm.alarm_tool("remind me in 5 minutes to stretch")
    assert "to stretch" in alarm.alarm_tool("what reminders are set")


def test_fired_entry_leaves_the_registry(alarm, monkeypatch):
    monkeypatch.setattr(alarm, "_play_alarm", Mock())
    alarm.alarm_tool("set alarm for 6 am")
    alarm.timers[0].fn()
    alarm._play_alarm.assert_called_once()
    assert alarm._alarms == {}


@pytest.mark.parametrize(
    "command",
    ["remind me every tuesday and thursday at 8 am to water the plants", "set alarm for 8 am every day"],
)
def test_repeating_requests_set_nothing(alarm, command):
    assert "aren't supported, so nothing was set" in alarm.alarm_tool(command)
    assert alarm._alarms == {}


def test_repeat_word_inside_reminder_text_still_sets(alarm):
    reply = alarm.alarm_tool("remind me in 5 minutes to check every door")
    assert reply.startswith("I'll remind you aloud to check every door")


def test_silent_request_sets_nothing(alarm):
    reply = alarm.alarm_tool("remind me silently in 12 minutes to wrap up the interview")
    assert "nothing was set" in reply and alarm._alarms == {}


def test_tool_description_says_reminders_are_spoken(alarm):
    doc = alarm.alarm_tool.__doc__
    assert "spoken aloud" in doc and "no silent" in doc and "repeating" in doc


@pytest.mark.parametrize(
    ("seconds", "words"),
    [(719, "12 minutes"), (60, "1 minute"), (5400, "1 hour and 30 minutes"), (7200, "2 hours"), (30, "30 seconds")],
)
def test_delay_reads_to_the_nearest_minute(alarm, seconds, words):
    assert alarm._human_delay(seconds) == words

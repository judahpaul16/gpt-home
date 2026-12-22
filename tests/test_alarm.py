import sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def _alarm(load_source):
    return load_source("alarm_iso", "tools/alarm.py")


@pytest.fixture
def fixed_alarm(load_source, monkeypatch):
    monkeypatch.setitem(
        sys.modules, "langchain_core.tools", SimpleNamespace(tool=lambda fn: fn)
    )
    monkeypatch.setitem(
        sys.modules,
        "common",
        SimpleNamespace(show_tool_animation_sync=Mock()),
    )
    alarm = _alarm(load_source)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 1, 2, 23, 45)

    monkeypatch.setattr(alarm, "datetime", FixedDatetime)
    return alarm, FixedDatetime.now()


@pytest.mark.parametrize(
    ("expression", "hours", "minutes"),
    [
        ("in 1 hour and 30 minutes", 1, 30),
        ("2 hours 15 minutes", 2, 15),
        ("  IN 1 HR AND 5 MINS  ", 1, 5),
        ("2 hrs and 0 mins", 2, 0),
        ("0 hours and 45 minutes", 0, 45),
    ],
)
def test_parse_combined_duration(fixed_alarm, expression, hours, minutes):
    alarm, now = fixed_alarm
    assert alarm._parse_time_expression(expression) == now + timedelta(
        hours=hours, minutes=minutes
    )


@pytest.mark.parametrize(
    "command",
    [
        "set alarm in 1 hour and 30 minutes",
        "remind me in 1 hour and 30 minutes to take a break",
    ],
)
def test_combined_duration_schedules_full_delay(fixed_alarm, monkeypatch, command):
    alarm, _ = fixed_alarm
    timer = Mock()
    timer_factory = Mock(return_value=timer)
    monkeypatch.setattr(alarm, "Timer", timer_factory)

    alarm.alarm_tool(command)

    timer_factory.assert_called_once()
    assert timer_factory.call_args.args[0] == 5400
    assert callable(timer_factory.call_args.args[1])
    timer.start.assert_called_once_with()


@pytest.mark.parametrize(
    ("command", "seconds"),
    [
        ("set a timer for 2 minutes", 120),
        ("start a timer for 10 minutes", 600),
        ("set a countdown for 1 hour", 3600),
        ("set an alarm for 5 minutes", 300),
    ],
)
def test_timer_phrasings_schedule(fixed_alarm, monkeypatch, command, seconds):
    alarm, _ = fixed_alarm
    timer_factory = Mock(return_value=Mock())
    monkeypatch.setattr(alarm, "Timer", timer_factory)

    reply = alarm.alarm_tool(command)

    assert reply.startswith("Alarm set for"), reply
    assert timer_factory.call_args.args[0] == seconds


def test_parse_in_minutes(load_source):
    alarm = _alarm(load_source)
    before = datetime.now()
    delta = (alarm._parse_time_expression("in 5 minutes") - before).total_seconds()
    assert 295 <= delta <= 305


def test_parse_hours(load_source):
    alarm = _alarm(load_source)
    before = datetime.now()
    delta = (alarm._parse_time_expression("2 hours") - before).total_seconds()
    assert 7195 <= delta <= 7205


def test_parse_absolute_am(load_source):
    target = _alarm(load_source)._parse_time_expression("7:30 am")
    assert (target.hour, target.minute) == (7, 30)


def test_parse_absolute_pm(load_source):
    target = _alarm(load_source)._parse_time_expression("3:15 pm")
    assert (target.hour, target.minute) == (15, 15)


def test_parse_invalid_raises(load_source):
    with pytest.raises(ValueError):
        _alarm(load_source)._parse_time_expression("gibberish")

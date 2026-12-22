"""
Alarm and reminder tool for GPT Home.

Sets, lists, cancels and snoozes one-time alarms and reminders. Every entry is kept with
its time and text, so a cancellation can target one entry and name what it cancelled.
Alarms play a sound and reminders are spoken with the configured speech engine; neither
can be silent, and repeating schedules are not supported.
"""

import logging
import os
import re
import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Timer

from langchain_core.tools import tool

logger = logging.getLogger("tools.alarm")


@dataclass
class _Entry:
    id: str
    kind: str  # "alarm", "reminder" or "snooze"
    when: datetime
    text: str
    timer: Timer


_alarms: dict[str, _Entry] = {}
_lock = threading.Lock()

_REPEATING = re.compile(
    r"\b(every|each|daily|weekly|weekdays?|weekends?|repeat\w*|recurring|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?)\b"
)
_SILENT = re.compile(r"\b(silent(?:ly)?|no sound|without (?:a )?sound|quiet(?:ly)?|vibrat\w*|visual cue)\b")
_CANCEL = re.compile(r"\b(cancel|delete|remove|clear|turn off|stop)\b")
_LIST = re.compile(r"\b(list|show|what|which|any)\b.*\b(alarms?|reminders?)\b|\b(alarms?|reminders?)\b.*\bset\b\?")
_FILLER = {
    "cancel", "delete", "remove", "clear", "turn", "off", "stop", "the", "my", "a", "an",
    "alarm", "alarms", "reminder", "reminders", "for", "at", "to", "please", "that", "this",
    "one", "set", "old", "only", "it",
}


def _load_settings() -> dict:
    try:
        from src.common import load_settings
        return load_settings()
    except Exception:
        return {}


def _parse_time_expression(time_expr: str) -> datetime:
    """
    Parse time expression and return the target datetime directly.

    This avoids the bug where we parse to components and then reconstruct,
    which can cause timing issues with relative times like "in X minutes".
    """
    time_expr = re.sub(r"^\s*(?:in|at|for)\s+", "", time_expr.strip().lower())
    now = datetime.now()

    # Combined durations first, so "1 hour and 30 minutes" keeps both parts.
    hours_mins_match = re.search(
        r"(\d+)\s*(?:hours?|hrs?)\s*(?:and\s*)?(\d+)\s*(?:minutes?|mins?)", time_expr
    )
    if hours_mins_match:
        hours = int(hours_mins_match.group(1))
        minutes = int(hours_mins_match.group(2))
        return now + timedelta(hours=hours, minutes=minutes)

    minutes_match = re.search(r"(\d+)\s*(?:minutes?|mins?)", time_expr)
    if minutes_match:
        return now + timedelta(minutes=int(minutes_match.group(1)))

    hours_match = re.search(r"(\d+)\s*(?:hours?|hrs?)", time_expr)
    if hours_match:
        return now + timedelta(hours=int(hours_match.group(1)))

    target = _parse_clock_time(time_expr, now)
    if target is not None:
        return target

    raise ValueError(f"Could not parse time expression: {time_expr}")


def _parse_clock_time(text: str, now: datetime) -> datetime | None:
    """Next occurrence of a clock time: "7:00", "7:30 pm", "6 am", "6 a.m."."""
    match = re.search(r"\b(\d{1,2}):(\d{2})\s*([ap])?\.?\s*m?\.?", text) or re.search(
        r"\b(\d{1,2})()\s*([ap])\.?\s*m\b\.?", text
    )
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    meridiem = match.group(3)
    if hour > 23 or minute > 59 or (meridiem and not 1 <= hour <= 12):
        return None
    if meridiem == "p" and hour != 12:
        hour += 12
    elif meridiem == "a" and hour == 12:
        hour = 0
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def _human_delay(delay: float) -> str:
    """Delay rounded to the nearest minute, so 11:58 reads as 12 minutes."""
    if delay < 60:
        return f"{max(1, round(delay))} seconds"
    minutes = round(delay / 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes or not hours:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " and ".join(parts)


def _describe(entry: _Entry) -> str:
    at = entry.when.strftime("%I:%M %p").lstrip("0")
    if entry.kind == "reminder":
        return f"the {at} reminder to {entry.text}"
    return f"the {at} {'snoozed alarm' if entry.kind == 'snooze' else 'alarm'}"


def _list_entries() -> str:
    with _lock:
        entries = sorted(_alarms.values(), key=lambda e: e.when)
    if not entries:
        return "No alarms or reminders are set."
    return "Set: " + "; ".join(_describe(e) for e in entries) + "."


def _schedule(kind: str, when: datetime, text: str, action) -> _Entry:
    entry_id = f"{kind}_{when.strftime('%Y%m%d%H%M%S')}_{id(action)}"

    def fire():
        with _lock:
            _alarms.pop(entry_id, None)
        action()

    timer = Timer((when - datetime.now()).total_seconds(), fire)
    timer.daemon = True
    entry = _Entry(entry_id, kind, when, text, timer)
    with _lock:
        _alarms[entry_id] = entry
    timer.start()
    return entry


def _cancel(command_lower: str) -> str:
    """Cancel only what the command names; a bare cancel with several entries cancels nothing."""
    with _lock:
        entries = list(_alarms.values())
    if not entries:
        return "No alarms or reminders are set, so nothing was cancelled."

    if re.search(r"\b(all|every|everything)\b", command_lower):
        targets = entries
    else:
        clock = _parse_clock_time(command_lower, datetime.now())
        words = {w for w in re.findall(r"[a-z]+", command_lower) if w not in _FILLER and len(w) > 2}
        if clock is not None:
            targets = [e for e in entries if (e.when.hour, e.when.minute) == (clock.hour, clock.minute)]
        elif words:
            targets = [e for e in entries if words & set(re.findall(r"[a-z]+", e.text))]
        elif len(entries) == 1:
            targets = entries
        else:
            return "Nothing was cancelled because more than one is set. " + _list_entries() + " Say which one to cancel."
        if not targets:
            return "Nothing matches that, so nothing was cancelled. " + _list_entries()

    with _lock:
        for e in targets:
            e.timer.cancel()
            _alarms.pop(e.id, None)
    remaining = _list_entries()
    return "Cancelled " + "; ".join(_describe(e) for e in targets) + ". " + remaining


def _play_alarm():
    """Play the alarm sound."""
    subprocess.Popen(["aplay", "/usr/share/sounds/alarm.wav"])


def _speak_reminder(reminder_text: str):
    """
    Speak the reminder using the configured speech engine.

    Uses the same speech engine configured in settings.json.
    """
    settings = _load_settings()
    speech_engine = settings.get("ttsEngine", "gtts")

    logger.info(
        "Speaking reminder with engine: %s, text: %s", speech_engine, reminder_text
    )

    if speech_engine == "litellm":
        # Use litellm TTS via the common speak function
        try:
            import asyncio

            from common import speak

            # Run async speak function
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(speak(f"Reminder: {reminder_text}"))
            finally:
                loop.close()
            return
        except Exception as e:
            logger.warning("LiteLLM TTS failed: %s, falling back to pyttsx3", e)

    elif speech_engine == "gtts":
        # Use Google TTS
        try:
            import tempfile

            from gtts import gTTS
            from pygame import mixer

            tts = gTTS(text=f"Reminder: {reminder_text}", lang="en")
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                tts.save(tmp.name)
                mixer.init()
                mixer.music.load(tmp.name)
                mixer.music.play()
                while mixer.music.get_busy():
                    pass
                mixer.quit()
                os.unlink(tmp.name)
            return
        except Exception as e:
            logger.warning("gTTS failed: %s, falling back to pyttsx3", e)

    # Default to pyttsx3
    try:
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", 145)
        engine.say(f"Reminder: {reminder_text}")
        engine.runAndWait()
    except Exception as e:
        logger.error("pyttsx3 failed: %s", e)


@tool
def alarm_tool(command: str) -> str:
    """Set, list, cancel or snooze one-time alarms and reminders.

    Alarms play a sound and reminders are spoken aloud; there is no silent or visual-only
    option, and repeating schedules (every day, every Tuesday) are not supported. When a
    request needs either, tell the user it is not possible instead of setting something else.
    Cancelling needs a target (a time like "6 am" or words from the reminder); list first
    when unsure, and the reply names exactly what was cancelled.

    Args:
        command: e.g. "set alarm for 7:00 AM", "wake me up in 30 minutes",
                "remind me in 1 hour and 30 minutes to take a break", "list alarms",
                "cancel the 6 am alarm", "cancel the laundry reminder", "snooze for 5 minutes"

    Returns:
        What was set, listed or cancelled, or why nothing changed
    """
    command_lower = command.lower()
    is_setting = re.match(r"\s*(set|create|schedule|start|wake|remind)\b", command_lower)

    if not is_setting and _LIST.search(command_lower) and not _CANCEL.search(command_lower):
        return _list_entries()
    if not is_setting and _CANCEL.search(command_lower):
        return _cancel(command_lower)

    # Only the scheduling part, so reminder text like "check every door" is not a repeat.
    schedule_part = command_lower.split(" to ", 1)[0]
    if is_setting and _REPEATING.search(schedule_part):
        return "Repeating alarms and reminders aren't supported, so nothing was set."
    if is_setting and _SILENT.search(command_lower):
        return "Alarms play a sound and reminders are spoken aloud. Silent ones aren't supported, so nothing was set."

    # Show the countdown on the display
    try:
        from common import show_tool_animation_sync

        duration = 0
        mins_match = re.search(r"(\d+)\s*(?:minutes?|mins?)", command_lower)
        hrs_match = re.search(r"(\d+)\s*(?:hours?|hrs?)", command_lower)
        if mins_match:
            duration += int(mins_match.group(1)) * 60
        if hrs_match:
            duration += int(hrs_match.group(1)) * 3600
        show_tool_animation_sync(
            "timer",
            {"duration": duration, "name": "Reminder" if "remind" in command_lower else "Alarm"},
        )
    except Exception:
        pass

    set_match = re.search(
        r"(?:set|create|schedule|start|wake\s+me\s+up)\s+(?:an?\s+)?(?:alarm|timer|countdown)?\s*"
        r"(?:for|in|at)\s+(.+?)(?:\s+to\s+|$)",
        command_lower,
    )
    if set_match:
        try:
            alarm_time = _parse_time_expression(set_match.group(1))
        except ValueError as e:
            return str(e)
        delay = (alarm_time - datetime.now()).total_seconds()
        if delay <= 0:
            return "Cannot set an alarm for a time in the past. Please specify a future time."
        _schedule("alarm", alarm_time, "", _play_alarm)
        formatted = alarm_time.strftime("%I:%M %p").lstrip("0")
        logger.info("Alarm set for %s (delay=%ds)", alarm_time, delay)
        return f"Alarm set for {formatted} (in {_human_delay(delay)})."

    remind_match = re.search(r"remind\s+(?:me\s+)?(.+?)\s+to\s+(.+)", command_lower)
    if remind_match:
        reminder_text = remind_match.group(2).strip().rstrip(".")
        try:
            reminder_time = _parse_time_expression(remind_match.group(1))
        except ValueError as e:
            return str(e)
        delay = (reminder_time - datetime.now()).total_seconds()
        if delay <= 0:
            return "Cannot set a reminder for a time in the past. Please specify a future time."
        if delay < 5:
            return f"Reminder time is too soon ({delay:.1f}s). Please specify a longer time, like 'in 1 minute'."
        _schedule("reminder", reminder_time, reminder_text, lambda: _speak_reminder(reminder_text))
        logger.info("Reminder set for %s (delay=%ds): %s", reminder_time, delay, reminder_text)
        return f"I'll remind you aloud to {reminder_text} in {_human_delay(delay)}."

    snooze_match = re.search(r"snooze.*?(\d+)", command_lower)
    if snooze_match:
        snooze_minutes = int(snooze_match.group(1))
        _schedule("snooze", datetime.now() + timedelta(minutes=snooze_minutes), "", _play_alarm)
        logger.info("Alarm snoozed for %d minutes", snooze_minutes)
        return f"Alarm snoozed for {snooze_minutes} minutes."

    return "I didn't understand that alarm command. Try 'set alarm for 7:00 AM' or 'remind me in 10 minutes to take a break'."

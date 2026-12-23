import re
from typing import Iterable, List

KEYWORDS = {
    "alarm_tool": ("alarm", "wake me", "reminder", "remind me", "timer", "countdown", "snooze"),
    "weather_tool": ("weather", "temperature", "forecast", "rain", "sunny", "cloudy", "snow", "humid", "wind"),
    "spotify_tool": ("spotify", "play ", "music", "song", "pause", "skip", "next track", "volume", "playlist", "album"),
    "lights_tool": ("light", "lamp", "bulb", "hue", "brightness", "dim ", "scene"),
    "calendar_tool": ("calendar", "event", "meeting", "schedule", "appointment"),
}
MEMORY_WORDS = re.compile(r"\b(remember|forget|my name|you know about me|what do you know)\b", re.I)


def select_tools(text: str, tools: Iterable) -> List:
    low = f" {text.lower()} "
    wanted = {name for name, words in KEYWORDS.items() if any(w in low for w in words)}
    if MEMORY_WORDS.search(text):
        wanted |= {"manage_memory", "search_memory"}
    return [t for t in tools if getattr(t, "name", "") in wanted]

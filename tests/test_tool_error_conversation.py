"""A tool that raises doesn't break the conversation: the next question still gets an answer.

Before the fix, a tool exception ended the run and left the model's tool call in the
thread with no result, so every later request on that thread failed.
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytest.importorskip("langgraph.prebuilt")

# src.common opens its log file at import; keep it out of /app.
os.environ.setdefault("GPT_HOME_LOG_FILE", str(Path(tempfile.mkdtemp()) / "events.log"))
# Speaker and microphone libraries, which src.common imports at load: not installed in CI.
for _name in ("pyttsx3", "speech_recognition", "gtts", "pygame", "pygame.mixer"):
    sys.modules.setdefault(_name, MagicMock())

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

from src.agent import core  # noqa: E402
from src.agent.config import AgentConfig  # noqa: E402


class _FakeChatModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@tool
def lights_tool(command: str) -> str:
    """Control the lights."""
    raise TimeoutError("the Hue bridge did not answer")


def test_a_failing_tool_does_not_break_the_next_question(monkeypatch):
    replies = iter(
        [
            AIMessage(
                content="",
                tool_calls=[{"name": "lights_tool", "args": {"command": "on"}, "id": "call-1"}],
            ),
            AIMessage(content="Sorry, the lights aren't responding."),
            AIMessage(content="It's ten o'clock."),
        ]
    )
    monkeypatch.setattr(core, "make_chat_model", lambda *a, **k: _FakeChatModel(messages=replies))
    monkeypatch.setattr(core, "get_all_tools", lambda: [lights_tool])
    agent = core.GPTHomeAgent(AgentConfig(model="openai/gpt-4o-mini"), checkpointer=MemorySaver())

    first = asyncio.run(agent.invoke("Turn on the lights.", thread_id="t1"))
    second = asyncio.run(agent.invoke("What time is it?", thread_id="t1"))

    assert first == "Sorry, the lights aren't responding."
    assert second == "It's ten o'clock."

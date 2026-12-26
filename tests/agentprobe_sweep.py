"""Offline fault sweep of the voice agent (AgentProbe), run by .github/workflows/agentprobe.yml.

Each tool the agent has (and any added later) is made to raise, time out and be rate
limited, and the model to return an empty reply; the sweep then checks the user still gets
a reply and the next question on the same conversation still reaches the model.

Run in its own process, so the network block and the module stubs stay out of the other
tests (this file isn't collected by pytest):

    pip install -r requirements-test.txt
    pip install agentprobe-toolkit==1.11.0
    python tests/agentprobe_sweep.py

Every chat model and every tool is replaced by AgentProbe for the run: no provider, no
device (Hue, Spotify, CalDAV), no database is contacted, and no key is needed.
"""

import asyncio
import os
import socket
import sys
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import MagicMock


def block_network(event, args):
    if event == "socket.getaddrinfo" or (
        event == "socket.connect" and args[0].family in (socket.AF_INET, socket.AF_INET6)
    ):
        raise RuntimeError("the sweep must stay offline")


sys.addaudithook(block_network)

os.environ.pop("DATABASE_URL", None)  # in-memory checkpointer and store
os.environ.update(
    LITELLM_LOCAL_MODEL_COST_MAP="True",
    GPT_HOME_LOG_FILE=str(Path(mkdtemp()) / "events.log"),
)
for name in ("pyttsx3", "speech_recognition", "gtts", "pygame", "pygame.mixer"):
    sys.modules[name] = MagicMock()  # speaker and microphone libraries
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from agentprobe.sweep import sweep  # noqa: E402

from src import routes  # noqa: E402


async def all_integrations_on():
    return {"spotify": True, "openweather": True, "philipshue": True, "caldav": True}


routes.load_integration_statuses = all_integrations_on  # reads Postgres
routes._store_index = lambda *a, **k: None  # memories without embeddings


async def chat(question, thread_id):
    return await routes.action_router(question, thread_id=thread_id)


def run(mode, question):
    if mode == "cloud":
        os.environ["LITELLM_API_KEY"] = "offline"
    else:
        os.environ.pop("LITELLM_API_KEY", None)  # keyless default: local model
    routes.reset_agent()
    report = sweep(chat, question, max_tools=10, timeout=90)
    print(f"--- {mode}\n{report.table()}")
    # "Memory" is LangMem's extraction schema in the background memory task, not a tool.
    report.assert_ok(waive=["Memory"])


if __name__ == "__main__":
    run("cloud", "Turn on the living room lights.")
    run("local", "Turn on the lights and play some music.")

import types

import pytest


@pytest.fixture
def config(load_source, monkeypatch):
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_API_BASE", raising=False)
    return load_source("agent_config", "agent/config.py")


@pytest.fixture
def select(load_source):
    return load_source("agent_tool_select", "agent/tool_select.py").select_tools


def tools(*names):
    return [types.SimpleNamespace(name=n) for n in names]


ALL = tools("alarm_tool", "weather_tool", "spotify_tool", "lights_tool", "calendar_tool", "manage_memory", "search_memory")


def test_local_model_is_the_default_without_a_key(config):
    assert config.default_model() == "ollama_chat/llama3.2:3b"
    assert config.is_local_model(config.default_model())


def test_hosted_model_without_a_key_falls_back_to_the_local_model(config):
    assert config.usable_model("gpt-4o-mini") == "ollama_chat/llama3.2:3b"


def test_hosted_model_is_kept_when_a_key_is_set(config, monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    assert config.usable_model("gpt-4o-mini") == "gpt-4o-mini"
    assert config.default_model() == "gpt-4o-mini"


def test_local_models_never_need_a_key(config):
    assert config.usable_model("ollama_chat/qwen2.5:3b") == "ollama_chat/qwen2.5:3b"
    assert config.is_local_model("ollama/llama3.2") and not config.is_local_model("openai/gpt-4o-mini")


def test_ollama_address_defaults_to_the_device(config, monkeypatch):
    assert config.ollama_api_base() == "http://127.0.0.1:11434"
    monkeypatch.setenv("OLLAMA_API_BASE", "http://box:11434")
    assert config.ollama_api_base() == "http://box:11434"


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("set an alarm in 1 hour and 30 minutes", ["alarm_tool"]),
        ("remind me in 12 minutes to check the oven", ["alarm_tool"]),
        ("start a 5 minute timer", ["alarm_tool"]),
        ("what's the weather in Atlanta", ["weather_tool"]),
        ("turn off the living room lights", ["lights_tool"]),
        ("play some jazz on spotify", ["spotify_tool"]),
        ("what's on my calendar tomorrow", ["calendar_tool"]),
        ("what's the capital of France?", []),
        ("remember that my name is Judah", ["manage_memory", "search_memory"]),
    ],
)
def test_requests_get_only_the_tools_they_need(select, text, names):
    assert sorted(t.name for t in select(text, ALL)) == sorted(names)

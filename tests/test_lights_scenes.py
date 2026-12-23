import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

SCENES = {
    "abc": {"name": "Relax", "type": "GroupScene", "group": "1", "lights": ["1", "2"]},
    "def": {"name": "Relax", "type": "GroupScene", "group": "2", "lights": ["3"]},
    "ghi": {"name": "Energize", "type": "GroupScene", "group": "2", "lights": ["3"]},
    "jkl": {"name": "Movie night", "type": "LightScene", "lights": ["1", "3"]},
    "bad": "not a scene",
}
GROUPS = {"1": {"name": "Living room"}, "2": {"name": "Kitchen"}}


@pytest.fixture
def lights(load_source, monkeypatch):
    monkeypatch.setitem(sys.modules, "langchain_core.tools", SimpleNamespace(tool=lambda fn: fn))
    monkeypatch.setitem(sys.modules, "common", SimpleNamespace(show_tool_animation_sync=Mock()))
    monkeypatch.setitem(
        sys.modules,
        "lights_pkg.env_utils",
        SimpleNamespace(get_env=lambda *_: None, get_host_ip=lambda: "gpt-home.local", get_integration_fields=lambda *_: {}),
    )
    module = load_source("lights_pkg.lights", "tools/lights.py")
    bridge = Mock()
    bridge.get_scene.return_value = SCENES
    bridge.get_group.return_value = GROUPS
    monkeypatch.setattr(module, "_get_bridge", lambda: bridge)
    return module, bridge


@pytest.mark.parametrize(
    ("command", "group", "scene", "reply"),
    [
        ("set the relax scene in the kitchen", "2", "def", "Setting the Relax scene in the Kitchen."),
        ("relax scene in the living room", "1", "abc", "Setting the Relax scene in the Living room."),
        ("turn on the energize scene", "2", "ghi", "Setting the Energize scene in the Kitchen."),
        ("movie night", "0", "jkl", "Setting the Movie night scene."),
    ],
)
def test_scene_by_name_and_room(lights, command, group, scene, reply):
    module, bridge = lights
    assert module.lights_tool(command) == reply
    bridge.activate_scene.assert_called_once_with(group, scene)
    bridge.set_group.assert_not_called()


def test_list_scenes(lights):
    module, bridge = lights
    assert module.lights_tool("what scenes do I have") == "Hue scenes: Energize, Movie night, Relax."
    bridge.activate_scene.assert_not_called()


def test_unknown_scene_names_the_scenes(lights):
    module, bridge = lights
    reply = module.lights_tool("set the party scene")
    assert reply == "I couldn't find that scene. Hue scenes: Energize, Movie night, Relax."
    bridge.activate_scene.assert_not_called()


@pytest.mark.parametrize("command", ["turn on lights", "set brightness to 80", "change lights to blue"])
def test_plain_light_commands_do_not_run_scenes(lights, command):
    module, bridge = lights
    module.lights_tool(command)
    bridge.activate_scene.assert_not_called()
    bridge.set_group.assert_called()

import re

from langchain_core.tools import tool

from .env_utils import get_env, get_host_ip, get_integration_fields

HUE_COLORS = {
    "red": 0,
    "green": 25500,
    "blue": 46920,
    "yellow": 12750,
    "purple": 56100,
    "orange": 6000,
    "pink": 56100,
    "white": 15330,
}


def _get_bridge():
    """Get Philips Hue bridge connection."""
    from phue import Bridge

    fields = get_integration_fields("philipshue")
    bridge_ip = fields.get("BRIDGE IP ADDRESS") or get_env("PHILIPS_HUE_BRIDGE_IP")
    username = fields.get("USERNAME") or get_env("PHILIPS_HUE_USERNAME")

    if not bridge_ip or not username:
        return None

    bridge = Bridge(bridge_ip, username)
    bridge.connect()
    return bridge


def _scenes(bridge) -> list:
    """Scenes on the bridge as (scene_id, name, group_id), group "0" when the scene has no room."""
    try:
        raw = bridge.get_scene() or {}
    except Exception:
        return []
    groups = {}
    try:
        groups = {gid: (g.get("name") or "") for gid, g in (bridge.get_group() or {}).items()}
    except Exception:
        pass
    found = []
    for scene_id, scene in raw.items():
        if not isinstance(scene, dict) or not scene.get("name"):
            continue
        group_id = str(scene.get("group") or "0")
        found.append((scene_id, scene["name"], group_id, groups.get(group_id, "")))
    return found


def _scene_command(bridge, command_lower: str):
    if re.search(r"\b(list|what|which|show)\b.*\bscenes\b", command_lower):
        names = sorted({name for _, name, _, _ in _scenes(bridge)}, key=str.lower)
        if not names:
            return "There are no scenes on the Hue Bridge."
        return "Hue scenes: " + ", ".join(names) + "."

    scenes = _scenes(bridge)
    matches = [s for s in scenes if re.search(r"\b" + re.escape(s[1].lower()) + r"\b", command_lower)]
    if not matches:
        if "scene" in command_lower:
            names = ", ".join(sorted({s[1] for s in scenes}, key=str.lower)) or "none"
            return f"I couldn't find that scene. Hue scenes: {names}."
        return None
    longest = max(len(s[1]) for s in matches)
    matches = [s for s in matches if len(s[1]) == longest]
    in_room = [s for s in matches if s[3] and re.search(r"\b" + re.escape(s[3].lower()) + r"\b", command_lower)]
    scene_id, name, group_id, room = (in_room or matches)[0]
    bridge.activate_scene(group_id, scene_id)
    return f"Setting the {name} scene" + (f" in the {room}." if room else ".")


@tool
def lights_tool(command: str) -> str:
    """Control Philips Hue smart lights and scenes.

    Args:
        command: Light command like "turn on lights", "turn off lights",
                "dim lights to 50", "change lights to red", "set brightness to 80",
                "set the Relax scene", "Energize scene in the kitchen", "list scenes".
                A bare "lights" toggles all lights.

    Returns:
        Status message about the action taken
    """
    # Trigger lights animation on display
    try:
        from common import show_tool_animation_sync

        action = (
            "on"
            if "on" in command.lower()
            else "off"
            if "off" in command.lower()
            else "toggle"
        )
        show_tool_animation_sync("lights", {"action": action})
    except Exception:
        pass

    bridge = _get_bridge()

    if not bridge:
        host_ip = get_host_ip()
        return f"Philips Hue is not configured. Please visit http://{host_ip}/integrations to connect your Hue Bridge."

    command_lower = command.lower()

    scene_reply = _scene_command(bridge, command_lower)
    if scene_reply:
        return scene_reply

    on_off_match = re.search(r"(turn|switch|put).*(on|off)", command_lower)
    if on_off_match:
        is_on = "on" in on_off_match.group(0)
        bridge.set_group(0, "on", is_on)
        return f"Turning {'on' if is_on else 'off'} all lights."

    color_match = re.search(
        r"\b(red|green|blue|yellow|purple|orange|pink|white)\b", command_lower
    )
    if color_match:
        color_name = color_match.group(1)
        hue_value = HUE_COLORS.get(color_name, HUE_COLORS["white"])
        bridge.set_group(0, "on", True)
        bridge.set_group(0, "hue", hue_value)
        return f"Changing lights to {color_name}."

    brightness_match = re.search(r"(\d{1,3})", command_lower)
    if brightness_match and any(
        word in command_lower for word in ["dim", "bright", "brightness"]
    ):
        brightness_pct = int(brightness_match.group(1))
        brightness = max(0, min(254, int(brightness_pct * 254 / 100)))
        bridge.set_group(0, "on", True)
        bridge.set_group(0, "bri", brightness)
        return f"Setting brightness to {brightness_pct}%."

    if re.search(r"\blights?\b", command_lower) or "toggle" in command_lower:
        currently_on = False
        try:
            currently_on = bool(bridge.get_group(0, "on"))
        except Exception:
            pass
        bridge.set_group(0, "on", not currently_on)
        return f"Turning {'off' if currently_on else 'on'} all lights."

    return "I didn't understand that light command. Try 'lights' to toggle, 'turn on lights', 'set lights to blue', or 'dim lights to 50'."

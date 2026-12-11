"""Native Gemini speech without changing the LiteLLM dependency floor."""

import base64

import requests


GEMINI_TTS_MODEL = "gemini-3.8-flash-lite-tts"
GEMINI_TTS_VOICES = ("Kore", "Puck", "Charon", "Aoede", "Zephyr", "Fenrir")
_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def synthesize_gemini_speech(text: str, voice: str, api_key: str) -> bytes:
    """Return one WAV from the Gemini API using the configured Google key."""
    if not api_key:
        raise ValueError("A Google API key is required for Gemini speech")

    if voice not in GEMINI_TTS_VOICES:
        voice = GEMINI_TTS_VOICES[0]

    response = requests.post(
        _INTERACTIONS_URL,
        headers={"x-goog-api-key": api_key},
        json={
            "model": GEMINI_TTS_MODEL,
            "input": [{"type": "user_input", "content": [{"type": "text", "text": text}]}],
            "response_format": {"type": "audio", "mime_type": "audio/wav"},
            "generation_config": {"speech_config": [{"voice": voice}]},
            "store": False,
        },
        timeout=(5, 30),
        allow_redirects=False,
    )
    response.raise_for_status()

    for step in reversed(response.json().get("steps", [])):
        if step.get("type") != "model_output":
            continue
        for part in reversed(step.get("content", [])):
            if part.get("type") == "audio" and part.get("data"):
                audio = base64.b64decode(part["data"], validate=True)
                if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
                    return audio
                raise ValueError("Gemini speech did not return WAV audio")

    raise ValueError("Gemini speech returned no audio")

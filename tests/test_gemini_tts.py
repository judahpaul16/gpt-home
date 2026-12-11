"""Offline tests for Gemini's native speech request and WAV response."""

import base64
import io
import wave
from unittest.mock import Mock, patch

import pytest
import requests

from src.gemini_tts import synthesize_gemini_speech


@pytest.fixture
def wav_bytes():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        output.writeframes(b"\x00\x00" * 240)
    return buffer.getvalue()


@pytest.mark.parametrize("voice,expected_voice", [("Puck", "Puck"), ("en-US-Standard-A", "Kore")])
def test_synthesize_uses_native_model_and_keeps_wav(wav_bytes, voice, expected_voice):
    reply = Mock()
    reply.json.return_value = {
        "steps": [
            {"type": "user_input", "content": [{"type": "text", "text": "Read me."}]},
            {
                "type": "model_output",
                "content": [{"type": "audio", "data": base64.b64encode(wav_bytes).decode()}],
            },
        ],
    }

    with patch("src.gemini_tts.requests.post", return_value=reply) as post:
        assert synthesize_gemini_speech("Read me.", voice, "test-key") == wav_bytes

    reply.raise_for_status.assert_called_once()
    post.assert_called_once_with(
        "https://generativelanguage.googleapis.com/v1beta/interactions",
        headers={"x-goog-api-key": "test-key"},
        json={
            "model": "gemini-3.8-flash-lite-tts",
            "input": [{"type": "user_input", "content": [{"type": "text", "text": "Read me."}]}],
            "response_format": {"type": "audio", "mime_type": "audio/wav"},
            "generation_config": {"speech_config": [{"voice": expected_voice}]},
            "store": False,
        },
        timeout=(5, 30),
        allow_redirects=False,
    )


def test_synthesize_rejects_missing_audio():
    reply = Mock()
    reply.json.return_value = {"steps": [{"type": "model_output", "content": []}]}
    with patch("src.gemini_tts.requests.post", return_value=reply):
        with pytest.raises(ValueError, match="returned no audio"):
            synthesize_gemini_speech("Read me.", "Kore", "test-key")


def test_synthesize_rejects_non_wav_audio():
    reply = Mock()
    reply.json.return_value = {
        "steps": [{"type": "model_output", "content": [{"type": "audio", "data": "YWJj"}]}],
    }
    with patch("src.gemini_tts.requests.post", return_value=reply):
        with pytest.raises(ValueError, match="did not return WAV"):
            synthesize_gemini_speech("Read me.", "Kore", "test-key")


def test_synthesize_checks_status_before_parsing():
    reply = Mock()
    reply.raise_for_status.side_effect = requests.HTTPError("Unavailable")
    with patch("src.gemini_tts.requests.post", return_value=reply):
        with pytest.raises(requests.HTTPError):
            synthesize_gemini_speech("Read me.", "Kore", "test-key")
    reply.json.assert_not_called()


def test_synthesize_does_not_send_a_request_without_a_key():
    with patch("src.gemini_tts.requests.post") as post:
        with pytest.raises(ValueError, match="Google API key is required"):
            synthesize_gemini_speech("Read me.", "Kore", "")
    post.assert_not_called()

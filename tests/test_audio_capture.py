import numpy as np
import pytest

from src.audio_capture import AudioCapture, is_byte_slipped


def _room(n=1024, seed=1):
    rng = np.random.default_rng(seed)
    return np.clip(263 + rng.normal(0, 121, n), -32768, 32767).astype(np.int16).tobytes()


def _sine(amplitude, n=1024):
    t = np.arange(n)
    return (amplitude * np.sin(2 * np.pi * 220 * t / 44100)).astype(np.int16).tobytes()


def test_quiet_room_read_one_byte_off_is_slipped():
    data = _room(1025)
    slipped = data[1 : 1 + 2048]
    as_read = np.frombuffer(slipped, dtype=np.int16).astype(np.float64)
    assert 20 * np.log10(np.sqrt(np.mean(as_read**2)) / 32767) > -8
    assert is_byte_slipped(slipped)


@pytest.mark.parametrize(
    "data",
    [
        _room(),
        _sine(3000),
        _sine(20000),
        _sine(32000),
        np.random.default_rng(2).integers(-32768, 32767, 1024, dtype=np.int16).tobytes(),
        b"",
        b"\x01\x02\x03",
    ],
    ids=["quiet-room", "speech-level", "loud", "near-clipping", "loud-noise", "empty", "short"],
)
def test_aligned_audio_is_not_slipped(data):
    assert not is_byte_slipped(data)


def _pcm(values):
    return np.array(values, dtype=np.int16).tobytes()


def test_rms_empty_is_zero():
    assert AudioCapture()._calculate_rms(b"") == 0.0


def test_rms_silence_is_zero():
    assert AudioCapture()._calculate_rms(_pcm([0, 0, 0, 0])) == 0.0


def test_rms_full_scale_is_one():
    data = _pcm([16384, -16384, 16384, -16384])
    assert AudioCapture()._calculate_rms(data) == pytest.approx(1.0)


def test_rms_half_scale():
    assert AudioCapture()._calculate_rms(_pcm([8192, -8192])) == pytest.approx(0.5)


def test_bar_values_silence_all_zero():
    out = AudioCapture()._calculate_bar_values(_pcm([0] * 1024))
    assert len(out) == 32
    assert all(v == 0.0 for v in out)


def test_bar_values_loud_last_is_positive():
    out = AudioCapture()._calculate_bar_values(_pcm([20000, -20000] * 512))
    assert len(out) == 32
    assert out[-1] > 0.0

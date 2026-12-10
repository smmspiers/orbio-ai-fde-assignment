"""WAV recordings for the voice tests."""

import io
import wave

import numpy as np

SAMPLE_RATE = 16_000  # what the web chat sends


def wav(frames: int = SAMPLE_RATE, *, rate: int = SAMPLE_RATE, channels: int = 1) -> bytes:
    """A 16-bit WAV of a constant half-scale tone; the default is a second at 16 kHz, mono."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(np.full(frames * channels, 16384, dtype="<i2").tobytes())
    return buffer.getvalue()


def silence(seconds: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(bytes(SAMPLE_RATE * 2 * seconds))
    return buffer.getvalue()

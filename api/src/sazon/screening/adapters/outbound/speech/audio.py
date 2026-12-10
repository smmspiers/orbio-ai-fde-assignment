"""The audio the voice endpoint accepts: a mono 16-bit PCM WAV at a common sample rate.

The web chat sends 16 kHz, what Parakeet hears at; other rates are resampled by onnx-asr.
"""

import io
import wave

import numpy as np
from numpy.typing import NDArray

from sazon.screening.application.errors import UnreadableAudio

SAMPLE_RATES = (8_000, 11_025, 16_000, 22_050, 24_000, 32_000, 44_100, 48_000)
MAX_SECONDS = 60  # a chat answer, not a speech


def samples(wav: bytes) -> tuple[NDArray[np.float32], int]:
    """The recording as floats in [-1, 1], and its sample rate. Raises ``UnreadableAudio``."""
    try:
        with wave.open(io.BytesIO(wav)) as reader:
            rate = reader.getframerate()
            if rate not in SAMPLE_RATES or (reader.getnchannels(), reader.getsampwidth()) != (1, 2):
                msg = "expected mono 16-bit PCM at 8 to 48 kHz"
                raise UnreadableAudio(msg)
            if reader.getnframes() > rate * MAX_SECONDS:
                msg = f"longer than {MAX_SECONDS} s"
                raise UnreadableAudio(msg)
            frames = reader.readframes(reader.getnframes())
    except (wave.Error, EOFError) as error:
        raise UnreadableAudio(str(error)) from error
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0, rate

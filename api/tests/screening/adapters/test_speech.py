"""The speech adapters: the WAV checks and text clean-up always; the real models when installed
(``pnpm models:fetch``), on audio they generate themselves."""

import asyncio

import numpy as np
import pytest

from sazon.platform.settings import Settings
from sazon.screening.adapters.outbound.speech.audio import MAX_SECONDS, samples
from sazon.screening.adapters.outbound.speech.piper import speakable
from sazon.screening.application.dto import Voice
from sazon.screening.application.errors import UnreadableAudio
from sazon.screening.domain.values import Country
from sazon.shared_kernel.language import Language
from support.audio import SAMPLE_RATE, silence, wav


@pytest.mark.parametrize("rate", [SAMPLE_RATE, 48_000])
def test_a_mono_16_bit_wav_is_read_as_floats(rate: int) -> None:
    audio, read_rate = samples(wav(1600, rate=rate))
    assert read_rate == rate
    assert audio.dtype == np.float32
    assert audio.shape == (1600,)
    assert audio.max() == pytest.approx(0.5)


@pytest.mark.parametrize(
    "audio",
    [
        wav(rate=12_345),
        wav(channels=2),
        wav(SAMPLE_RATE * MAX_SECONDS + 1),
        b"not audio",
        b"",
    ],
    ids=["odd rate", "stereo", "too long", "not a wav", "empty"],
)
def test_anything_else_is_unreadable(audio: bytes) -> None:
    with pytest.raises(UnreadableAudio):
        samples(audio)


def test_links_and_emoji_are_seen_not_heard() -> None:
    greeting = "¡Hola! Soy Sofía 👋 ¿Aceptas? Privacidad: https://sazon.example/privacidad"
    assert speakable(greeting) == "¡Hola! Soy Sofía ¿Aceptas?"
    assert speakable("Son 12,50 € (más IVA).") == "Son 12,50 € (más IVA)."


# ── the real models ──────────────────────────────────────────────────────────────────────────

MODELS = Settings().speech_models_dir
installed = pytest.mark.skipif(
    not (MODELS / "parakeet-tdt-0.6b-v3").is_dir() or not (MODELS / "piper").is_dir(),
    reason="speech models not installed (pnpm models:fetch)",
)


@installed
@pytest.mark.parametrize(
    ("voice", "text", "heard"),
    [
        (Voice(Language.SPANISH), "Tengo carnet desde hace cinco años.", "cinco años"),
        (Voice(Language.SPANISH, Country.MEXICO), "Vivo en la Ciudad de México.", "méxico"),
        (Voice(Language.ENGLISH), "I can start on Monday.", "start on monday"),
    ],
)
async def test_what_piper_says_parakeet_hears(voice: Voice, text: str, heard: str) -> None:
    from sazon.screening.adapters.outbound.speech.parakeet import (
        ParakeetSpeechToText,
    )
    from sazon.screening.adapters.outbound.speech.piper import (
        PiperTextToSpeech,
    )

    spoken = await PiperTextToSpeech(MODELS / "piper").speak(text, voice)
    transcript = await ParakeetSpeechToText(MODELS / "parakeet-tdt-0.6b-v3").transcribe(
        spoken  # 22.05 kHz: onnx-asr resamples it
    )
    assert heard in transcript.lower()


@installed
async def test_silence_is_heard_as_nothing() -> None:
    from sazon.screening.adapters.outbound.speech.parakeet import (
        ParakeetSpeechToText,
    )

    stt = ParakeetSpeechToText(MODELS / "parakeet-tdt-0.6b-v3")
    assert await stt.transcribe(silence()) == ""


@installed
async def test_overlapping_requests_hear_and_say_the_same_as_one_at_a_time() -> None:
    """No lock around the models: ONNX Runtime sessions run concurrently, Piper locks espeak-ng."""
    from sazon.screening.adapters.outbound.speech.parakeet import ParakeetSpeechToText
    from sazon.screening.adapters.outbound.speech.piper import PiperTextToSpeech

    tts, stt = (
        PiperTextToSpeech(MODELS / "piper"),
        ParakeetSpeechToText(MODELS / "parakeet-tdt-0.6b-v3"),
    )
    lines = [
        (Voice(Language.SPANISH), "Tengo carnet desde hace cinco años."),
        (Voice(Language.SPANISH, Country.MEXICO), "Vivo en la Ciudad de México."),
        (Voice(Language.ENGLISH), "I can start on Monday."),
    ] * 2
    spoken = await asyncio.gather(*(tts.speak(text, voice) for voice, text in lines))
    one_at_a_time = [await stt.transcribe(audio) for audio in spoken]
    overlapping = await asyncio.gather(*(stt.transcribe(audio) for audio in spoken))

    assert overlapping == one_at_a_time
    assert "monday" in overlapping[2].lower()

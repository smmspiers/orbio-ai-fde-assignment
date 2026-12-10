import asyncio
import io
import re
import wave
from pathlib import Path

from piper_tts import PiperVoice
from piper_tts.config import SynthesisConfig

from sazon.screening.application.dto import Voice
from sazon.screening.domain.values import Country
from sazon.shared_kernel.language import Language

# Voice files (in models/piper) and the speaker to use where a file has several.
SPAIN = ("es_ES-sharvard-medium", 1)  # speaker 1 is the female voice ("F")
MEXICO = ("es_MX-claude-high", None)
ENGLISH = ("en_GB-cori-high", None)

LINK = re.compile(r"\s*(?:[^\s:]+:\s*)?https?://\S+")  # "Privacidad: https://…" reads badly
NOT_SPOKEN = re.compile(r"[^\w\s.,;:!?¡¿'\"()%€$-]")  # emoji and other symbols


class PiperTextToSpeech:
    """``TextToSpeech`` with Piper voices on ONNX Runtime: Spain, Mexico and British English."""

    def __init__(self, voice_dir: Path) -> None:
        self._voices = {
            name: PiperVoice.load(voice_dir / f"{name}.onnx")
            for name, _ in (SPAIN, MEXICO, ENGLISH)
        }

    async def speak(self, text: str, voice: Voice) -> bytes:
        name, speaker = _choose(voice)
        return await asyncio.to_thread(self._wav, self._voices[name], speakable(text), speaker)

    @staticmethod
    def _wav(voice: PiperVoice, text: str, speaker: int | None) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            voice.synthesize_wav(text, writer, SynthesisConfig(speaker_id=speaker))
        return buffer.getvalue()


def speakable(text: str) -> str:
    """The text as it should sound: links (with their label) and emoji are left out, since they
    are there to be seen."""
    text = NOT_SPOKEN.sub("", LINK.sub("", text))
    return re.sub(r"\s+", " ", text).strip()


def _choose(voice: Voice) -> tuple[str, int | None]:
    if voice.language is Language.ENGLISH:
        return ENGLISH
    return MEXICO if voice.country is Country.MEXICO else SPAIN

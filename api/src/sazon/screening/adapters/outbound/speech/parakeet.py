import asyncio
import logging
from pathlib import Path

import onnx_asr
from onnx_asr.utils import is_supported_sample_rate

from sazon.screening.adapters.outbound.speech.audio import samples
from sazon.screening.application.errors import UnreadableAudio

log = logging.getLogger(__name__)

MODEL = "nemo-parakeet-tdt-0.6b-v3"
FILES = (
    "config.json",
    "vocab.txt",
    "nemo128.onnx",
    "encoder-model.int8.onnx",
    "decoder_joint-model.int8.onnx",
)
QUIET = 1e-3  # peak amplitude below which a recording is silence: Parakeet isn't asked


class ParakeetSpeechToText:
    """``SpeechToText`` with Parakeet TDT 0.6B v3 (int8) on ONNX Runtime's CPU provider.

    Measured on short Spanish, Mexican, Spanglish and English answers (architecture.md, section
    6): about 55 ms per 3 s clip on a laptop CPU, after a 0.4 s load at startup.
    """

    def __init__(self, model_dir: Path) -> None:
        # onnx-asr would download a missing model from Hugging Face; startup never should.
        missing = [name for name in FILES if not (model_dir / name).is_file()]
        if missing:
            msg = f"{model_dir} lacks {', '.join(missing)}"
            raise FileNotFoundError(msg)
        self._model = onnx_asr.load_model(
            MODEL, model_dir, quantization="int8", providers=["CPUExecutionProvider"]
        )

    async def transcribe(self, wav: bytes) -> str:
        audio, rate = samples(wav)
        seconds, peak = audio.size / rate, float(abs(audio).max()) if audio.size else 0.0
        if not is_supported_sample_rate(rate):  # samples() checked already; this tells ty
            msg = f"unsupported sample rate {rate}"
            raise UnreadableAudio(msg)
        if peak < QUIET:
            log.warning("voice message of %.1f s is silent (peak %.4f)", seconds, peak)
            return ""
        text = str(await asyncio.to_thread(self._model.recognize, audio, sample_rate=rate)).strip()
        # Size and level only, never the words: enough to tell a bad recording from a bad model.
        log.log(
            logging.INFO if text else logging.WARNING,
            "voice message of %.1f s at %.1f kHz, peak %.3f: heard %d characters",
            seconds,
            rate / 1000,
            peak,
            len(text),
        )
        return text

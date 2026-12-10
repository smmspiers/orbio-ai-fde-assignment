"""Download the speech models into ``models/`` at the repository root (``pnpm models:fetch``).

- Parakeet TDT 0.6B v3, int8 ONNX (speech to text; Spanish, English and 23 more languages).
- Piper voices (text to speech, ONNX): Spain, Mexico and British English.

About 900 MB in all, downloaded once; files already there are skipped. The API turns voice on
when it finds them (see ``sazon.screening.adapters.outbound.speech``).
"""

from pathlib import Path

from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"

PARAKEET = ("istupakov/parakeet-tdt-0.6b-v3-onnx", "parakeet-tdt-0.6b-v3")
PARAKEET_FILES = (
    "config.json",
    "vocab.txt",
    "nemo128.onnx",
    "encoder-model.int8.onnx",
    "decoder_joint-model.int8.onnx",
)
VOICES = (
    "es/es_ES/sharvard/medium/es_ES-sharvard-medium",
    "es/es_MX/claude/high/es_MX-claude-high",
    "en/en_GB/cori/high/en_GB-cori-high",
)


def main() -> None:
    repo, folder = PARAKEET
    for name in PARAKEET_FILES:
        _fetch(repo, name, MODELS / folder)
    for voice in VOICES:
        for suffix in (".onnx", ".onnx.json"):
            _fetch("rhasspy/piper-voices", voice + suffix, MODELS / "piper")
    print(f"Speech models are in {MODELS}")


def _fetch(repo: str, name: str, into: Path) -> None:
    target = into / Path(name).name
    if target.exists():
        return
    print(f"Downloading {repo}/{name}")
    downloaded = Path(hf_hub_download(repo, name))
    into.mkdir(parents=True, exist_ok=True)
    target.symlink_to(downloaded)  # the file stays in the Hugging Face cache, shared


if __name__ == "__main__":
    main()

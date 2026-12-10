"""Speech adapters: ONNX Runtime models running in the API process, on the CPU.

- ``ParakeetSpeechToText``: NVIDIA Parakeet TDT 0.6B v3 (int8), via onnx-asr. Spanish and
  English (and 23 more), the language detected per message, punctuated output.
- ``PiperTextToSpeech``: Piper voices for Spain, Mexico and British English.

The models are downloaded by ``pnpm models:fetch`` into ``models/``. ``bootstrap`` loads them once
at startup, only when they are there, and the adapters keep them in memory for the app's life.

Inference is CPU-bound, so it runs in a worker thread, keeping the event loop free for other
conversations. Calls may overlap: ONNX Runtime sessions allow concurrent runs, and Piper locks
espeak-ng (its one process-global) itself. Checked: eight overlapping transcriptions give the same
text as eight in turn, and overlapping speech (with Piper's random variation off) the same
audio.
"""

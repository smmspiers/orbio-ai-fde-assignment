import { expect, test } from "vitest";
import { encodeWav, SAMPLE_RATE } from "./wav.ts";

test("samples become a mono 16-bit PCM WAV, clipped to range", async () => {
  const wav = encodeWav(new Float32Array([0, 0.5, -1, 2]), SAMPLE_RATE);
  const view = new DataView(await wav.arrayBuffer());
  const text = (at: number) => String.fromCharCode(...new Uint8Array(view.buffer, at, 4));

  expect(wav.type).toBe("audio/wav");
  expect([text(0), text(8), text(12), text(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
  expect(view.getUint16(20, true)).toBe(1); // PCM
  expect(view.getUint16(22, true)).toBe(1); // mono
  expect(view.getUint32(24, true)).toBe(16_000);
  expect(view.getUint16(34, true)).toBe(16); // bits per sample
  expect(view.getUint32(40, true)).toBe(8); // 4 samples × 2 bytes
  expect([0, 1, 2, 3].map((i) => view.getInt16(44 + i * 2, true))).toEqual([
    0, 16383, -32768, 32767,
  ]);
});

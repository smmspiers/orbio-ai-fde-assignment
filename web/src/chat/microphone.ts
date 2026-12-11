/** How long to wait for a microphone that's still waking up before recording anyway. */
const WAKE_UP_MS = 1500;

/** Resolves once the microphone sends real sound rather than digital silence. Many devices,
 * Bluetooth headsets especially, send silence for the first half-second or so after the stream
 * opens; recording through it cut the start off answers ("…que lo tengo"). Where Web Audio isn't
 * available, it resolves at once. */
export async function untilSoundArrives(stream: MediaStream, timeoutMs = WAKE_UP_MS) {
  if (typeof AudioContext === "undefined") return;
  const context = new AudioContext();
  try {
    const analyser = context.createAnalyser();
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    const deadline = performance.now() + timeoutMs;
    while (performance.now() < deadline) {
      analyser.getFloatTimeDomainData(samples);
      if (samples.some((sample) => sample !== 0)) return;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  } finally {
    void context.close();
  }
}

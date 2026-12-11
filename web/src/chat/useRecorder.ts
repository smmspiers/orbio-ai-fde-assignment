import { useEffect, useRef, useState } from "react";
import { untilSoundArrives } from "./microphone.ts";
import { toWav } from "./wav.ts";

/** The API's limit: a chat answer, not a speech. */
export const MAX_SECONDS = 60;

export type RecorderState = "idle" | "starting" | "recording" | "denied";

/** Records from the microphone. ``stop`` resolves to a 16 kHz mono WAV, ``cancel`` to nothing;
 * recording stops by itself at the API's limit and calls ``onLimit`` with the WAV. */
export function useRecorder(onLimit: (wav: Blob) => void) {
  const [state, setState] = useState<RecorderState>("idle");
  const [seconds, setSeconds] = useState(0);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const finished = useRef<((recording: Blob | null) => void) | null>(null);
  const startedAt = useRef(0);
  const atLimit = useRef<() => void>(() => {});
  atLimit.current = () => void stop().then((wav) => wav && onLimit(wav));

  useEffect(() => {
    if (state !== "recording") return;
    const timer = window.setInterval(() => {
      const elapsed = Math.floor((Date.now() - startedAt.current) / 1000);
      setSeconds(elapsed);
      if (elapsed >= MAX_SECONDS) atLimit.current();
    }, 250);
    return () => window.clearInterval(timer);
  }, [state]);

  useEffect(() => () => release(recorder.current), []); // leaving the page stops the microphone

  async function start() {
    setState("starting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      // "Recording" shows only once the microphone is live, so the applicant's first words count.
      await untilSoundArrives(stream);
      const media = new MediaRecorder(stream);
      chunks.current = [];
      media.ondataavailable = (event) => chunks.current.push(event.data);
      media.onstop = () => {
        const done = finished.current;
        finished.current = null;
        release(media);
        recorder.current = null;
        done?.(new Blob(chunks.current, { type: media.mimeType }));
      };
      recorder.current = media;
      media.start();
      startedAt.current = Date.now();
      setSeconds(0);
      setState("recording");
    } catch {
      setState("denied"); // no microphone, or permission refused
    }
  }

  function finish(): Promise<Blob | null> {
    const media = recorder.current;
    setState("idle");
    if (!media || media.state === "inactive") return Promise.resolve(null);
    return new Promise((resolve) => {
      finished.current = resolve;
      media.stop();
    });
  }

  async function stop(): Promise<Blob | null> {
    const recording = await finish();
    return recording && recording.size > 0 ? toWav(recording) : null;
  }

  async function cancel() {
    await finish();
  }

  return { state, seconds, start, stop, cancel };
}

function release(media: MediaRecorder | null) {
  for (const track of media?.stream.getTracks() ?? []) track.stop();
}

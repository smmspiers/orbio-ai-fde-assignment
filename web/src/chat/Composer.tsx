import { type FormEvent, type KeyboardEvent, useState } from "react";
import type { Strings } from "./strings.ts";
import { MAX_SECONDS, useRecorder } from "./useRecorder.ts";

const MAX_CHARS = 2000; // the API's limit

type Props = {
  disabled: boolean;
  strings: Strings;
  onSend: (text: string) => void;
  /** Set when the API can transcribe: the empty composer offers the microphone instead of Send. */
  onSendVoice?: ((wav: Blob) => void) | undefined;
  /** Called as the microphone opens: anything playing should stop, or it talks over them. */
  onRecord?: (() => void) | undefined;
};

/** Enter sends; Shift+Enter starts a new line. With voice on, an empty composer shows a mic:
 * tap to record, then send or discard (like a WhatsApp voice note, without holding). */
export function Composer({ disabled, strings, onSend, onSendVoice, onRecord }: Props) {
  const [text, setText] = useState("");
  const recorder = useRecorder((wav) => onSendVoice?.(wav));

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const message = text.trim();
    if (!message || disabled) return;
    onSend(message);
    setText("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
  }

  async function sendRecording() {
    const wav = await recorder.stop();
    if (wav) onSendVoice?.(wav);
  }

  if (recorder.state === "recording") {
    const left = MAX_SECONDS - recorder.seconds;
    return (
      <div className="flex items-center gap-2 border-t border-gray-200 bg-white p-2">
        <button
          type="button"
          onClick={() => void recorder.cancel()}
          className="h-10 rounded-full px-3 text-sm text-gray-600 hover:bg-gray-100"
        >
          {strings.cancelRecording}
        </button>
        <p className="flex flex-1 items-center gap-2 text-sm text-gray-700" aria-live="polite">
          <span className="size-2.5 animate-pulse rounded-full bg-red-500" aria-hidden />
          {strings.recording} {clock(recorder.seconds)}
          {left <= 10 && <span className="text-gray-400">(−{left} s)</span>}
        </p>
        <button
          type="button"
          onClick={() => void sendRecording()}
          aria-label={strings.sendRecording}
          className="h-10 rounded-full bg-emerald-600 px-4 font-medium text-white"
        >
          {strings.send}
        </button>
      </div>
    );
  }

  const offerMic = onSendVoice !== undefined && !text.trim();
  return (
    <form onSubmit={submit} className="border-t border-gray-200 bg-white p-2">
      {recorder.state === "denied" && (
        <p role="status" className="px-2 pb-2 text-xs text-gray-500">
          {strings.micDenied}
        </p>
      )}
      <div className="flex items-end gap-2">
        <textarea
          aria-label={strings.placeholder}
          className="max-h-32 min-h-10 flex-1 resize-none rounded-2xl border border-gray-300 px-3 py-2 text-[15px] focus:border-emerald-600 focus:outline-none disabled:bg-gray-100"
          rows={1}
          maxLength={MAX_CHARS}
          placeholder={strings.placeholder}
          value={text}
          disabled={disabled}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
        />
        {offerMic ? (
          <button
            type="button"
            disabled={disabled || recorder.state === "starting"}
            aria-busy={recorder.state === "starting"}
            onClick={() => {
              onRecord?.();
              void recorder.start();
            }}
            aria-label={strings.record}
            title={strings.record}
            className="grid size-10 place-items-center rounded-full bg-emerald-600 text-white disabled:opacity-40"
          >
            <MicIcon />
          </button>
        ) : (
          <button
            type="submit"
            disabled={disabled || !text.trim()}
            className="h-10 rounded-full bg-emerald-600 px-4 font-medium text-white disabled:opacity-40"
          >
            {strings.send}
          </button>
        )}
      </div>
    </form>
  );
}

function clock(seconds: number) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function MicIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      className="size-5"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      aria-hidden
    >
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" strokeLinecap="round" />
    </svg>
  );
}

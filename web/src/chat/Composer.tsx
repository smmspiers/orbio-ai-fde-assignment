import { type FormEvent, type KeyboardEvent, useState } from "react";

const MAX_CHARS = 2000; // the API's limit

type Props = {
  disabled: boolean;
  placeholder: string;
  sendLabel: string;
  onSend: (text: string) => void;
};

/** Enter sends; Shift+Enter starts a new line. */
export function Composer({ disabled, placeholder, sendLabel, onSend }: Props) {
  const [text, setText] = useState("");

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

  return (
    <form onSubmit={submit} className="flex items-end gap-2 border-t border-gray-200 bg-white p-2">
      <textarea
        aria-label={placeholder}
        className="max-h-32 min-h-10 flex-1 resize-none rounded-2xl border border-gray-300 px-3 py-2 text-[15px] focus:border-emerald-600 focus:outline-none disabled:bg-gray-100"
        rows={1}
        maxLength={MAX_CHARS}
        placeholder={placeholder}
        value={text}
        disabled={disabled}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
      />
      <button
        type="submit"
        disabled={disabled || !text.trim()}
        className="h-10 rounded-full bg-emerald-600 px-4 font-medium text-white disabled:opacity-40"
      >
        {sendLabel}
      </button>
    </form>
  );
}

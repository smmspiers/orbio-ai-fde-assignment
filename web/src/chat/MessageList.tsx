import { useEffect, useRef } from "react";
import type { ConversationMessage } from "../api/generated.ts";
import { Linkified } from "./Linkified.tsx";

type Props = {
  messages: readonly ConversationMessage[];
  pending: string | null; // the applicant's message while the agent replies
  typingLabel: string;
  /** Set when the API can read the agent's messages aloud. */
  listening?: Listening | undefined;
};

export type Listening = {
  playing: number | null; // the position of the message being read aloud
  toggle: (position: number) => void;
  listenLabel: string;
  stopLabel: string;
};

export function MessageList({ messages, pending, typingLabel, listening }: Props) {
  const end = useRef<HTMLDivElement>(null);
  const shown = messages.length + (pending === null ? 0 : 1);
  useEffect(() => {
    if (shown > 0) end.current?.scrollIntoView?.({ block: "end" }); // keep the newest in view
  }, [shown]);

  return (
    <ol className="flex flex-1 flex-col gap-2 overflow-y-auto px-3 py-4" aria-live="polite">
      {messages.map((message, position) => (
        <Bubble
          // biome-ignore lint/suspicious/noArrayIndexKey: the transcript is append-only, so a message's position is its identity
          key={position}
          mine={message.role === "applicant"}
          time={message.sentAt}
          action={
            listening &&
            message.role === "agent" && (
              <ListenButton
                playing={listening.playing === position}
                label={listening.playing === position ? listening.stopLabel : listening.listenLabel}
                onClick={() => listening.toggle(position)}
              />
            )
          }
        >
          <Linkified text={message.text} />
        </Bubble>
      ))}
      {pending !== null && (
        <>
          <Bubble mine>{pending}</Bubble>
          <li className="self-start rounded-2xl bg-white px-3 py-2 text-sm text-gray-500 shadow-sm">
            {typingLabel}
          </li>
        </>
      )}
      <div ref={end} />
    </ol>
  );
}

function Bubble({
  mine,
  time,
  action,
  children,
}: {
  mine: boolean;
  time?: string;
  action?: React.ReactNode; // shown on the timestamp's row
  children: React.ReactNode;
}) {
  return (
    <li
      className={`max-w-[85%] rounded-2xl px-3 py-2 text-[15px] leading-snug whitespace-pre-wrap shadow-sm ${
        mine ? "self-end rounded-br-sm bg-emerald-100" : "self-start rounded-bl-sm bg-white"
      }`}
    >
      {children}
      {time && (
        <span className="mt-1 flex items-center justify-between gap-3">
          {action || <span />}
          <time dateTime={time} className="text-[11px] text-gray-400">
            {new Date(time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
          </time>
        </span>
      )}
    </li>
  );
}

function ListenButton({
  playing,
  label,
  onClick,
}: {
  playing: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      aria-pressed={playing}
      className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline"
    >
      <svg viewBox="0 0 24 24" className="size-3.5" fill="currentColor" aria-hidden>
        {playing ? (
          <rect x="6" y="6" width="12" height="12" rx="1" />
        ) : (
          <path d="M4 9v6h4l5 4V5L8 9H4zm12.5 3a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4z" />
        )}
      </svg>
      {label}
    </button>
  );
}

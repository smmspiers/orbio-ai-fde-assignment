import { useEffect, useRef } from "react";
import type { ConversationMessage } from "../api/generated.ts";
import { Linkified } from "./Linkified.tsx";

type Props = {
  messages: readonly ConversationMessage[];
  pending: string | null; // the applicant's message while the agent replies
  typingLabel: string;
};

export function MessageList({ messages, pending, typingLabel }: Props) {
  const end = useRef<HTMLDivElement>(null);
  const shown = messages.length + (pending === null ? 0 : 1);
  useEffect(() => {
    if (shown > 0) end.current?.scrollIntoView?.({ block: "end" }); // keep the newest in view
  }, [shown]);

  return (
    <ol className="flex flex-1 flex-col gap-2 overflow-y-auto px-3 py-4" aria-live="polite">
      {messages.map((message, position) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the transcript is append-only, so a message's position is its identity
        <Bubble key={position} mine={message.role === "applicant"} time={message.sentAt}>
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
  children,
}: {
  mine: boolean;
  time?: string;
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
        <time dateTime={time} className="mt-1 block text-right text-[11px] text-gray-400">
          {new Date(time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
        </time>
      )}
    </li>
  );
}

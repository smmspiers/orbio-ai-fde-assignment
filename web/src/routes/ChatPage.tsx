import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  getGetConversationQueryKey,
  useEraseApplicantData,
  useGetConversation,
  useSendApplicantMessage,
} from "../api/generated.ts";
import { ChatShell, Notice } from "../chat/ChatShell.tsx";
import { Composer } from "../chat/Composer.tsx";
import { MessageList } from "../chat/MessageList.tsx";
import { rememberedScreening } from "../chat/storage.ts";
import { STRINGS } from "../chat/strings.ts";

/** How often an open chat checks for nudges sent while the applicant was away. */
export const POLL_MS = 15_000;

/** The applicant's chat with the screening agent. */
export function ChatPage() {
  const { screeningId = "" } = useParams();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [pending, setPending] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [notice, setNotice] = useState<"unavailable" | "erased" | null>(null);

  const conversation = useGetConversation(screeningId, {
    query: {
      // While a reply is on its way the list would show the message twice: hold off.
      refetchInterval: pending === null ? POLL_MS : false,
      refetchOnWindowFocus: pending === null,
    },
  });
  const send = useSendApplicantMessage();
  const erase = useEraseApplicantData();

  const current = conversation.data?.status === 200 ? conversation.data.data : null;
  const strings = STRINGS[current?.language ?? "es"];
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: getGetConversationQueryKey(screeningId) });

  function deliver(text: string) {
    setPending(text);
    setFailed(null);
    send.mutate(
      { screeningId, data: { text } },
      {
        onSuccess: async (response) => {
          const status: number = response.status;
          if (status === 503) setNotice("unavailable");
          if (status !== 200 && status !== 409) setFailed(text); // 409: it ended; the refresh shows it
          await refresh();
          setPending(null);
        },
        onError: () => {
          setFailed(text);
          setPending(null);
        },
      },
    );
  }

  function eraseData() {
    if (!window.confirm(strings.eraseConfirm)) return;
    erase.mutate(
      { screeningId },
      {
        onSuccess: async (response) => {
          if (response.status !== 204) return;
          rememberedScreening.forget();
          setNotice("erased");
          await refresh();
        },
      },
    );
  }

  const eraseButton = current && notice !== "erased" && (
    <button
      type="button"
      onClick={eraseData}
      className="rounded-full px-2 py-1 text-xs text-white/90 underline-offset-2 hover:underline"
    >
      {strings.erase}
    </button>
  );

  if (notice === "erased") {
    return (
      <ChatShell strings={strings}>
        <Notice>{strings.erased}</Notice>
      </ChatShell>
    );
  }
  if (!current) {
    const missing = conversation.data?.status === 404;
    if (missing) rememberedScreening.forget();
    return (
      <ChatShell strings={strings}>
        <Notice>
          {conversation.isPending
            ? strings.loading
            : missing
              ? strings.notFound
              : strings.unavailable}
          {missing && (
            <Link to="/apply" className="font-medium text-emerald-700 underline">
              {strings.startAgain}
            </Link>
          )}
        </Notice>
      </ChatShell>
    );
  }

  const ended = current.outcome !== null;
  return (
    <ChatShell strings={strings} action={eraseButton}>
      <MessageList messages={current.messages} pending={pending} typingLabel={strings.typing} />
      {failed !== null && (
        <p
          role="alert"
          className="flex items-center justify-between gap-2 bg-red-50 px-3 py-2 text-sm text-red-700"
        >
          {notice === "unavailable" ? strings.unavailable : strings.failed}
          <button type="button" className="font-medium underline" onClick={() => deliver(failed)}>
            {strings.retry}
          </button>
        </p>
      )}
      {ended ? (
        <div className="flex flex-col items-center gap-2 border-t border-gray-200 bg-white p-4 text-sm text-gray-600">
          <p>{strings.ended}</p>
          {/* This device forgets the finished screening and starts a fresh one. Fine for the web
              demo; on WhatsApp the phone number identifies the applicant, so re-applying would
              be a recruiting policy (e.g. after six months), not a button. */}
          <button
            type="button"
            className="font-medium text-emerald-700 underline"
            onClick={() => {
              rememberedScreening.forget();
              navigate(`/apply?lang=${current.language}`);
            }}
          >
            {strings.newApplication}
          </button>
        </div>
      ) : (
        <Composer
          disabled={pending !== null}
          placeholder={strings.placeholder}
          sendLabel={strings.send}
          onSend={deliver}
        />
      )}
    </ChatShell>
  );
}

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import {
  type Conversation,
  type getConversationResponse,
  getGetConversationQueryKey,
  getGetMessageSpeechUrl,
  useEraseApplicantData,
  useGetConversation,
  useGetVoiceSupport,
  useSendApplicantMessage,
  useSendVoiceMessage,
} from "../api/generated.ts";
import { ChatShell, Notice } from "../chat/ChatShell.tsx";
import { Composer } from "../chat/Composer.tsx";
import { type Listening, MessageList } from "../chat/MessageList.tsx";
import { rememberedScreening } from "../chat/storage.ts";
import { STRINGS } from "../chat/strings.ts";

/** How often an open chat checks for nudges sent while the applicant was away. */
export const POLL_MS = 15_000;

/** A message that couldn't be sent, kept for Retry. */
type Unsent = { text: string } | { wav: Blob };

/** The applicant's chat with the screening agent. */
export function ChatPage() {
  const { screeningId = "" } = useParams();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [pending, setPending] = useState<string | null>(null);
  const [failed, setFailed] = useState<Unsent | null>(null);
  const [notice, setNotice] = useState<"unavailable" | "erased" | "notHeard" | null>(null);

  const conversation = useGetConversation(screeningId, {
    query: {
      // While a reply is on its way the list would show the message twice: hold off.
      refetchInterval: pending === null ? POLL_MS : false,
      refetchOnWindowFocus: pending === null,
    },
  });
  const send = useSendApplicantMessage();
  const sendVoice = useSendVoiceMessage();
  const erase = useEraseApplicantData();
  const voiceSupport = useGetVoiceSupport({ query: { staleTime: Number.POSITIVE_INFINITY } });
  const voice = voiceSupport.data?.status === 200 ? voiceSupport.data.data : null;
  const player = usePlayer(screeningId);

  const current = conversation.data?.status === 200 ? conversation.data.data : null;
  const strings = STRINGS[current?.language ?? "es"];
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: getGetConversationQueryKey(screeningId) });

  function deliver(text: string) {
    setPending(text);
    setFailed(null);
    setNotice(null);
    send.mutate(
      { screeningId, data: { text } },
      {
        onSuccess: async (response) => {
          const status: number = response.status;
          if (response.status === 200 && response.data.erased) return erased();
          if (status === 503) setNotice("unavailable");
          if (status !== 200 && status !== 409) setFailed({ text }); // 409: it ended; the refresh shows it
          await refresh();
          setPending(null);
        },
        onError: () => {
          setFailed({ text });
          setPending(null);
        },
      },
    );
  }

  /** A voice message: what was heard joins the chat like a typed message, and the reply is
   * read aloud, since someone who speaks probably wants to listen. */
  function deliverVoice(wav: Blob) {
    player.stop();
    setPending(strings.voiceMessage);
    setFailed(null);
    setNotice(null);
    sendVoice.mutate(
      { screeningId, data: wav },
      {
        onSuccess: async (response) => {
          const status: number = response.status;
          if (response.status === 200 && response.data.turn.erased) return erased();
          // Nothing heard: nothing to retry, say it again. Any other 422 is a bad recording.
          if (status === 422 && heardNothing(response.data)) setNotice("notHeard");
          else if (status !== 200 && status !== 409) setFailed({ wav });
          if (status === 503) setNotice("unavailable");
          await refresh();
          setPending(null);
          const latest = queryClient.getQueryData<getConversationResponse>(
            getGetConversationQueryKey(screeningId),
          );
          if (status === 200 && voice?.textToSpeech && latest?.status === 200) {
            const reply = lastAgentMessage(latest.data);
            if (reply !== null) player.toggle(reply);
          }
        },
        onError: () => {
          setFailed({ wav });
          setPending(null);
        },
      },
    );
  }

  function retry(unsent: Unsent) {
    if ("text" in unsent) deliver(unsent.text);
    else deliverVoice(unsent.wav);
  }

  const listening: Listening | undefined = voice?.textToSpeech
    ? {
        playing: player.playing,
        toggle: player.toggle,
        listenLabel: strings.listen,
        stopLabel: strings.stopListening,
      }
    : undefined;

  function eraseData() {
    if (!window.confirm(strings.eraseConfirm)) return;
    erase.mutate(
      { screeningId },
      {
        onSuccess: async (response) => {
          if (response.status === 204) await erased();
        },
      },
    );
  }

  /** Erased by the button or by confirming in the chat: this device forgets the screening. */
  async function erased() {
    rememberedScreening.forget();
    setPending(null);
    setNotice("erased");
    await refresh();
  }

  /** A fresh screening on this device. The web demo's way to apply again; on WhatsApp the phone
   * number identifies the applicant, so re-applying would be a recruiting policy (e.g. after six
   * months), not a button. An open screening is left as it is: unanswered, it's nudged and then
   * recorded as abandoned, like any other. */
  function restart(conversation: Conversation) {
    if (conversation.outcome === null && !window.confirm(strings.restartConfirm)) return;
    player.stop();
    rememberedScreening.forget();
    // The country from the link this chat came from, else this chat's own. Not the language:
    // a new chat greets in its country's Spanish, and follows the applicant from there.
    const country = params.get("country") ?? conversation.country;
    navigate(country ? `/apply?${new URLSearchParams({ country })}` : "/apply");
  }

  const headerButton =
    "rounded-full px-2 py-1 text-xs text-white/90 underline-offset-2 hover:underline";
  const headerActions = current && notice !== "erased" && (
    <div className="flex flex-col items-end sm:flex-row sm:gap-1">
      <button type="button" onClick={() => restart(current)} className={headerButton}>
        {strings.startAgain}
      </button>
      <button type="button" onClick={eraseData} className={headerButton}>
        {strings.erase}
      </button>
    </div>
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
    <ChatShell strings={strings} action={headerActions}>
      <MessageList
        messages={current.messages}
        pending={pending}
        typingLabel={strings.typing}
        listening={listening}
      />
      {notice === "notHeard" && (
        <p role="status" className="bg-amber-50 px-3 py-2 text-sm text-amber-800">
          {strings.notHeard}
        </p>
      )}
      {failed !== null && (
        <p
          role="alert"
          className="flex items-center justify-between gap-2 bg-red-50 px-3 py-2 text-sm text-red-700"
        >
          {notice === "unavailable" ? strings.unavailable : strings.failed}
          <button type="button" className="font-medium underline" onClick={() => retry(failed)}>
            {strings.retry}
          </button>
        </p>
      )}
      {ended ? (
        <div className="flex flex-col items-center gap-2 border-t border-gray-200 bg-white p-4 text-sm text-gray-600">
          <p>{strings.ended}</p>
          <button
            type="button"
            className="font-medium text-emerald-700 underline"
            onClick={() => restart(current)}
          >
            {strings.newApplication}
          </button>
        </div>
      ) : (
        <Composer
          disabled={pending !== null}
          strings={strings}
          onSend={deliver}
          onSendVoice={voice?.speechToText ? deliverVoice : undefined}
          onRecord={player.stop}
        />
      )}
    </ChatShell>
  );
}

function heardNothing(body: unknown): boolean {
  return (body as { detail?: unknown } | null)?.detail === "no words heard";
}

function lastAgentMessage(conversation: Conversation): number | null {
  const position = conversation.messages.findLastIndex((m) => m.role === "agent");
  return position === -1 ? null : position;
}

/** Reads the agent's messages aloud, one at a time: the API speaks them (Piper, server-side). */
function usePlayer(screeningId: string) {
  const [playing, setPlaying] = useState<number | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);

  function stop() {
    audio.current?.pause();
    audio.current = null;
    setPlaying(null);
  }

  function toggle(position: number) {
    const same = playing === position;
    stop();
    if (same) return;
    const sound = new Audio(getGetMessageSpeechUrl(screeningId, position));
    sound.onended = sound.onerror = () => {
      if (audio.current === sound) stop();
    };
    audio.current = sound;
    setPlaying(position);
    sound.play().catch(() => audio.current === sound && stop()); // e.g. autoplay refused
  }

  useEffect(() => () => audio.current?.pause(), []);

  return { playing, toggle, stop };
}

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Conversation, ConversationMessage } from "../api/generated.ts";
import { fakeApi, renderAt } from "../test/render.tsx";

// jsdom can't decode audio: the recording is "converted" to a WAV as it is.
vi.mock("../chat/wav.ts", async (actual) => ({
  ...(await actual<typeof import("../chat/wav.ts")>()),
  toWav: async (recording: Blob) => new Blob([recording], { type: "audio/wav" }),
}));

const ID = "0193c6b0-0000-7000-8000-000000000001";
const VOICE_MESSAGES = `POST /api/screenings/${ID}/voice-messages`;

function message(role: ConversationMessage["role"], text: string): ConversationMessage {
  return { role, text, sentAt: "2026-12-14T09:00:00Z" };
}

const greeting = (): Conversation => ({
  screeningId: ID,
  stage: "consent",
  outcome: null,
  language: "es",
  country: null,
  messages: [message("agent", "¡Hola! Soy Sofía. ¿Aceptas?")],
});

const VOICE = { status: 200, body: { speechToText: true, textToSpeech: true } };

/** A microphone that records "audio" and an Audio element that remembers what it played. */
class FakeRecorder {
  state = "inactive";
  mimeType = "audio/webm";
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(readonly stream: MediaStream) {}
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["sound"]) });
    this.onstop?.();
  }
}

class FakeAudio {
  static played: string[] = [];
  static paused = 0;
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly src: string) {}
  play() {
    FakeAudio.played.push(this.src);
    return Promise.resolve();
  }
  pause() {
    FakeAudio.paused += 1;
  }
}

let microphone: "allowed" | "denied";

beforeEach(() => {
  localStorage.clear();
  FakeAudio.played = [];
  FakeAudio.paused = 0;
  microphone = "allowed";
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal("Audio", FakeAudio);
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia: async () => {
        if (microphone === "denied") throw new DOMException("denied", "NotAllowedError");
        return { getTracks: () => [{ stop() {} }] };
      },
    },
  });
});
afterEach(() => vi.unstubAllGlobals());

test("a voice message shows what was heard, then the reply is read aloud", async () => {
  let current = greeting();
  const requests = fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: current }),
    [VOICE_MESSAGES]: () => {
      current = {
        ...current,
        stage: "full_name",
        messages: [
          ...current.messages,
          message("applicant", "Sí, acepto."),
          message("agent", "¿Cómo te llamas?"),
        ],
      };
      const turn = {
        screeningId: ID,
        reply: "¿Cómo te llamas?",
        stage: "full_name",
        outcome: null,
      };
      return { status: 200, body: { transcript: "Sí, acepto.", turn } };
    },
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.click(await screen.findByRole("button", { name: "Grabar un mensaje de voz" }));
  expect(screen.getByText(/Grabando 0:00/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Enviar mensaje de voz" }));

  expect(await screen.findByText("¿Cómo te llamas?")).toBeInTheDocument();
  expect(screen.getByText("Sí, acepto.")).toBeInTheDocument();
  const sent = requests.find((r) => r.method === "POST");
  expect(sent?.url).toBe(`/api/screenings/${ID}/voice-messages`);
  expect(sent?.body).toBeInstanceOf(Blob);
  await waitFor(() =>
    expect(FakeAudio.played).toEqual([`/api/screenings/${ID}/messages/2/speech`]),
  );
});

test("typing turns the microphone into Send", async () => {
  fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.type(await screen.findByRole("textbox"), "hola");

  expect(screen.getByRole("button", { name: "Enviar" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Grabar un mensaje de voz" })).toBeNull();
});

test("when nothing was heard the applicant is asked to try again", async () => {
  fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
    [VOICE_MESSAGES]: () => ({ status: 422, body: { detail: "no words heard" } }),
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.click(await screen.findByRole("button", { name: "Grabar un mensaje de voz" }));
  await user.click(screen.getByRole("button", { name: "Enviar mensaje de voz" }));

  expect(await screen.findByRole("status")).toHaveTextContent(/No te he oído bien/);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("an unreadable recording can be sent again, rather than asking them to repeat it", async () => {
  fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
    [VOICE_MESSAGES]: () => ({ status: 422, body: { detail: "unreadable audio: bad header" } }),
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.click(await screen.findByRole("button", { name: "Grabar un mensaje de voz" }));
  await user.click(screen.getByRole("button", { name: "Enviar mensaje de voz" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo enviar el mensaje.");
  expect(screen.queryByText(/No te he oído bien/)).toBeNull();
});

test("recording stops Sofía talking", async () => {
  fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);
  await user.click(await screen.findByRole("button", { name: "Escuchar" }));
  expect(screen.getByRole("button", { name: "Parar" })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Grabar un mensaje de voz" }));

  expect(FakeAudio.paused).toBe(1);
});

test("a discarded recording sends nothing", async () => {
  const requests = fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.click(await screen.findByRole("button", { name: "Grabar un mensaje de voz" }));
  await user.click(screen.getByRole("button", { name: "Descartar" }));

  expect(await screen.findByRole("button", { name: "Grabar un mensaje de voz" })).toBeEnabled();
  expect(requests.some((r) => r.method === "POST")).toBe(false);
});

test("without the microphone the applicant can still type", async () => {
  microphone = "denied";
  fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.click(await screen.findByRole("button", { name: "Grabar un mensaje de voz" }));

  expect(await screen.findByText(/No hay acceso al micrófono/)).toBeInTheDocument();
  expect(screen.getByRole("textbox")).toBeEnabled();
});

test("any of Sofía's messages can be listened to, and stopped", async () => {
  fakeApi({
    "GET /api/voice": () => VOICE,
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.click(await screen.findByRole("button", { name: "Escuchar" }));

  expect(FakeAudio.played).toEqual([`/api/screenings/${ID}/messages/0/speech`]);
  await user.click(screen.getByRole("button", { name: "Parar" }));
  expect(screen.getByRole("button", { name: "Escuchar" })).toBeInTheDocument();
});

test("without the speech models the chat is text only", async () => {
  fakeApi({
    "GET /api/voice": () => ({ status: 200, body: { speechToText: false, textToSpeech: false } }),
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: greeting() }),
  });
  renderAt(`/apply/${ID}`);

  expect(await screen.findByRole("button", { name: "Enviar" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Grabar un mensaje de voz" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Escuchar" })).toBeNull();
});

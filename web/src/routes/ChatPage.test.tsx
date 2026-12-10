import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Conversation, ConversationMessage } from "../api/generated.ts";
import { fakeApi, renderAt } from "../test/render.tsx";

const ID = "0193c6b0-0000-7000-8000-000000000001";
const GREETING = "¡Hola! Soy Sofía. ¿Aceptas? Más info: https://gruposazon.example/privacidad";

function message(role: ConversationMessage["role"], text: string): ConversationMessage {
  return { role, text, sentAt: "2026-12-14T09:00:00Z" };
}

function conversation(overrides: Partial<Conversation> = {}): Conversation {
  return {
    screeningId: ID,
    stage: "consent",
    outcome: null,
    language: "es",
    messages: [message("agent", GREETING)],
    ...overrides,
  };
}

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

test("/apply starts a screening, remembers it and opens its chat", async () => {
  const requests = fakeApi({
    "POST /api/screenings": () => ({
      status: 201,
      body: { screeningId: ID, reply: GREETING, stage: "consent", outcome: null },
    }),
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: conversation() }),
  });

  renderAt("/apply?lang=en");

  expect(await screen.findByText(/Soy Sofía/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /privacidad/ })).toHaveAttribute(
    "href",
    "https://gruposazon.example/privacidad",
  );
  expect(requests.filter((r) => r.method === "POST")).toEqual([
    { method: "POST", url: "/api/screenings", body: { language: "en" } },
  ]);
  expect(localStorage.getItem("sazon.screeningId")).toBe(ID);
});

test("/apply resumes the screening this device already has", async () => {
  localStorage.setItem("sazon.screeningId", ID);
  const requests = fakeApi({
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: conversation() }),
  });

  renderAt("/apply");

  expect(await screen.findByText(/Soy Sofía/)).toBeInTheDocument();
  expect(requests.some((r) => r.method === "POST")).toBe(false);
});

test("sending shows the message at once, then the agent's reply", async () => {
  let current = conversation();
  fakeApi({
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: current }),
    [`POST /api/screenings/${ID}/messages`]: (body) => {
      const { text } = body as { text: string };
      current = conversation({
        stage: "full_name",
        messages: [
          ...current.messages,
          message("applicant", text),
          message("agent", "¿Tu nombre?"),
        ],
      });
      return {
        status: 200,
        body: { screeningId: ID, reply: "¿Tu nombre?", stage: "full_name", outcome: null },
      };
    },
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.type(await screen.findByRole("textbox"), "sí, acepto{Enter}");

  expect(await screen.findByText("¿Tu nombre?")).toBeInTheDocument();
  expect(screen.getByText("sí, acepto")).toBeInTheDocument();
  expect(screen.queryByText("Sofía está escribiendo…")).not.toBeInTheDocument();
  expect(screen.getByRole("textbox")).toHaveValue("");
});

test("a failed send keeps the message and offers a retry", async () => {
  let attempts = 0;
  fakeApi({
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: conversation() }),
    [`POST /api/screenings/${ID}/messages`]: () => {
      attempts += 1;
      return attempts === 1
        ? { status: 500 }
        : {
            status: 200,
            body: { screeningId: ID, reply: "ok", stage: "full_name", outcome: null },
          };
    },
  });
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.type(await screen.findByRole("textbox"), "hola{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo enviar el mensaje.");

  await user.click(screen.getByRole("button", { name: "Reintentar" }));
  await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  expect(attempts).toBe(2);
});

test("an ended screening can't be written to, in the conversation's language", async () => {
  fakeApi({
    [`GET /api/screenings/${ID}`]: () => ({
      status: 200,
      body: conversation({ outcome: "qualified", stage: "recap", language: "en" }),
    }),
  });

  renderAt(`/apply/${ID}`);

  expect(await screen.findByText("This conversation has ended. Thank you!")).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
});

test("a finished chat can start another application, in its language", async () => {
  localStorage.setItem("sazon.screeningId", ID);
  const NEXT = "0193c6b0-0000-7000-8000-000000000002";
  const requests = fakeApi({
    [`GET /api/screenings/${ID}`]: () => ({
      status: 200,
      body: conversation({ outcome: "qualified", stage: "recap", language: "en" }),
    }),
    "POST /api/screenings": () => ({
      status: 201,
      body: { screeningId: NEXT, reply: GREETING, stage: "consent", outcome: null },
    }),
    [`GET /api/screenings/${NEXT}`]: () => ({
      status: 200,
      body: conversation({ screeningId: NEXT }),
    }),
  });

  renderAt(`/apply/${ID}`);
  await userEvent.click(await screen.findByRole("button", { name: "Start another application" }));

  expect(await screen.findByRole("textbox")).toBeInTheDocument();
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ language: "en" });
  expect(localStorage.getItem("sazon.screeningId")).toBe(NEXT);
});

test("the applicant can erase their data", async () => {
  localStorage.setItem("sazon.screeningId", ID);
  const requests = fakeApi({
    [`GET /api/screenings/${ID}`]: () => ({ status: 200, body: conversation() }),
    [`DELETE /api/screenings/${ID}/personal-data`]: () => ({ status: 204 }),
  });
  vi.stubGlobal("confirm", () => true);
  const user = userEvent.setup();
  renderAt(`/apply/${ID}`);

  await user.click(await screen.findByRole("button", { name: "Borrar mis datos" }));

  expect(await screen.findByText(/Tus datos se han borrado/)).toBeInTheDocument();
  expect(requests.some((r) => r.method === "DELETE")).toBe(true);
  expect(localStorage.getItem("sazon.screeningId")).toBeNull();
});

test("an unknown screening offers to start again", async () => {
  fakeApi({ [`GET /api/screenings/${ID}`]: () => ({ status: 404 }) });
  renderAt(`/apply/${ID}`);
  expect(await screen.findByText("No encontramos esta conversación.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Empezar de nuevo" })).toHaveAttribute("href", "/apply");
});

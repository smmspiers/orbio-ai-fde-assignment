import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { App } from "../App.tsx";

/** The whole app at ``path``, with a fresh query cache that doesn't retry. */
export function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

type Route = (body: unknown) => { status: number; body?: unknown };

/** A fake API: ``"POST /api/screenings"`` → handler. Returns the requests it received. */
export function fakeApi(routes: Record<string, Route>) {
  const requests: { method: string; url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      // JSON bodies are parsed; anything else (a voice message's WAV) is passed on as it is.
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
      requests.push({ method, url, body });
      const route = routes[`${method} ${url}`];
      if (!route) return new Response(null, { status: 500 });
      const answer = route(body);
      const payload = answer.body === undefined ? null : JSON.stringify(answer.body);
      return new Response(payload, { status: answer.status });
    }),
  );
  return requests;
}

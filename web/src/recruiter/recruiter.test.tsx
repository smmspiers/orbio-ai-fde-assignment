import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type {
  CandidateDetail,
  CandidateSummary,
  PipelineOverview,
  ScreeningStats,
} from "../api/generated.ts";
import { fakeApi, renderAt } from "../test/render.tsx";
import { CONFLICT_MESSAGE } from "./CandidatePage.tsx";

const ID = "0193c6b0-0000-7000-8000-0000000000aa";
const LIST = "/api/recruiter/candidates?status=new&sort=newest&limit=25&offset=0";

function candidate(overrides: Partial<CandidateSummary> = {}): CandidateSummary {
  return {
    candidateId: ID,
    fullName: "Ana García López",
    status: "new",
    qualifiedAt: "2026-12-14T09:10:00Z",
    city: "Madrid",
    zone: "Vallecas",
    availability: ["full_time"],
    shifts: ["evening"],
    yearsExperience: 2,
    platforms: ["Glovo"],
    startDate: "2026-12-15",
    needsReview: [],
    interviewAt: null,
    ...overrides,
  };
}

function detail(overrides: Partial<CandidateSummary> = {}): CandidateDetail {
  return {
    candidate: candidate(overrides),
    language: "es",
    country: "ES",
    summary: "Ana busca jornada completa de noche en Vallecas.",
    rawQuotes: { location: "vivo en Vallecas" },
    history: [{ status: "new", changedAt: "2026-12-14T09:10:00Z", by: null, reason: null }],
    notes: [],
    transcript: [
      {
        fromApplicant: false,
        text: "¡Hola! Soy Sofía",
        sentAt: "2026-12-14T09:00:00Z",
        language: "es",
      },
    ],
    erased: false,
  };
}

const OVERVIEW: PipelineOverview = {
  statusCounts: { new: 1, shortlisted: 3 },
  cities: ["Madrid", "Ciudad de México"],
};

/** Records the X-Recruiter header of every request, on top of fakeApi. */
function recruiterHeaders() {
  const inner = globalThis.fetch;
  const sent: (string | null)[] = [];
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
    sent.push(new Headers(init?.headers).get("X-Recruiter"));
    return inner(url, init);
  });
  return sent;
}

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

test("the queue opens on new candidates, with counts per status", async () => {
  fakeApi({
    "GET /api/recruiter/overview": () => ({ status: 200, body: OVERVIEW }),
    [`GET ${LIST}`]: () => ({
      status: 200,
      body: {
        items: [candidate({ needsReview: ["location"] })],
        total: 1,
        limit: 25,
        offset: 0,
      },
    }),
  });

  renderAt("/recruiter");

  expect(await screen.findByRole("link", { name: "Ana García López" })).toHaveAttribute(
    "href",
    `/recruiter/candidates/${ID}`,
  );
  expect(screen.getByText("Vallecas, Madrid")).toBeInTheDocument();
  expect(screen.getByText(/1 answer to check/)).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "New 1" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByRole("tab", { name: "Shortlisted 3" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "All 4" })).toBeInTheDocument();
});

test("filters go into the query", async () => {
  const requests = fakeApi({
    "GET /api/recruiter/overview": () => ({ status: 200, body: OVERVIEW }),
    [`GET ${LIST}`]: () => ({ status: 200, body: { items: [], total: 0, limit: 25, offset: 0 } }),
    "GET /api/recruiter/candidates?status=shortlisted&city=Madrid&needsReview=true&sort=newest&limit=25&offset=0":
      () => ({ status: 200, body: { items: [], total: 0, limit: 25, offset: 0 } }),
  });

  renderAt("/recruiter");
  const user = userEvent.setup();
  await user.click(await screen.findByRole("tab", { name: /Shortlisted/ }));
  await user.selectOptions(await screen.findByRole("combobox", { name: "City" }), "Madrid");
  await user.click(screen.getByRole("checkbox", { name: "Only answers to check" }));

  await waitFor(() =>
    expect(requests.at(-1)?.url).toBe(
      "/api/recruiter/candidates?status=shortlisted&city=Madrid&needsReview=true&sort=newest&limit=25&offset=0",
    ),
  );
  expect(await screen.findByText("No candidates match.")).toBeInTheDocument();
});

test("a candidate shows their answers beside their own words, and can be shortlisted", async () => {
  localStorage.setItem("sazon.recruiterName", "Marta (RRHH)");
  let status: CandidateSummary["status"] = "new";
  const requests = fakeApi({
    [`GET /api/recruiter/candidates/${ID}`]: () => ({ status: 200, body: detail({ status }) }),
    [`POST /api/recruiter/candidates/${ID}/shortlist`]: () => {
      status = "shortlisted";
      return { status: 204 };
    },
  });
  const headers = recruiterHeaders();

  renderAt(`/recruiter/candidates/${ID}`);

  expect(
    await screen.findByText("Ana busca jornada completa de noche en Vallecas."),
  ).toBeInTheDocument();
  expect(screen.getByText("“vivo en Vallecas”")).toBeInTheDocument();
  expect(screen.getByText("2 years (Glovo)")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Shortlist" }));

  expect(await screen.findByRole("button", { name: "Schedule interview" })).toBeInTheDocument();
  const post = requests.findIndex((r) => r.method === "POST");
  expect(requests[post]?.url).toBe(`/api/recruiter/candidates/${ID}/shortlist`);
  expect(headers[post]).toBe("Marta (RRHH)");
});

test("a decision someone else got to first is reported, and the candidate reloaded", async () => {
  localStorage.setItem("sazon.recruiterName", "Marta");
  const requests = fakeApi({
    [`GET /api/recruiter/candidates/${ID}`]: () => ({ status: 200, body: detail() }),
    [`POST /api/recruiter/candidates/${ID}/reject`]: () => ({ status: 409 }),
  });

  renderAt(`/recruiter/candidates/${ID}`);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Reject" }));
  await user.type(screen.getByRole("textbox", { name: /Reason/ }), "No vehicle");
  await user.click(screen.getByRole("button", { name: "Reject candidate" }));

  expect(await screen.findByRole("alert")).toHaveTextContent(CONFLICT_MESSAGE);
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ reason: "No vehicle" });
  expect(requests.filter((r) => r.method === "GET")).toHaveLength(2);
});

test("decisions wait for the recruiter's name", async () => {
  fakeApi({ [`GET /api/recruiter/candidates/${ID}`]: () => ({ status: 200, body: detail() }) });

  renderAt(`/recruiter/candidates/${ID}`);

  expect(await screen.findByText(/Type your name at the top/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Shortlist" })).not.toBeInTheDocument();
});

test("analytics show completion and where applicants drop off", async () => {
  const stats: ScreeningStats = {
    startedFrom: null,
    startedTo: null,
    started: 40,
    inProgress: 4,
    outcomes: { qualified: 20, disqualified: 6, abandoned: 8, escalated: 1, opted_out: 1 },
    completionRate: 26 / 36,
    qualificationRate: 20 / 26,
    dropOff: [
      { stage: "consent", abandoned: 1, optedOut: 1 },
      { stage: "location", abandoned: 5, optedOut: 0 },
    ],
    disqualificationReasons: { no_licence: 4, outside_service_area: 2 },
    escalationReasons: { abuse: 1 },
    byCity: [{ city: "Madrid", started: 30, qualified: 16, disqualified: 3 }],
    timeToDecision: { medianMinutes: 4.2, p90Minutes: 75 },
    nudged: 10,
    nudgeRecoveryRate: 0.4,
  };
  fakeApi({ "GET /api/analytics/screenings": () => ({ status: 200, body: stats }) });

  renderAt("/recruiter/analytics");

  expect(await screen.findByText("72%")).toBeInTheDocument(); // completion
  expect(screen.getByText("77%")).toBeInTheDocument(); // qualification
  expect(screen.getByText("4 min")).toBeInTheDocument();
  expect(screen.getByText("median · p90 1.3 h")).toBeInTheDocument();
  expect(screen.getByTitle("Location: 5 (5 stopped answering, 0 opted out)")).toBeInTheDocument();
  expect(screen.getByText("No driver's licence")).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "Madrid" })).toBeInTheDocument();
});

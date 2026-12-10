import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router";
import {
  type CandidateDetail,
  type CandidateSummary,
  useAddRecruiterNote,
  useGetCandidate,
  useHireCandidate,
  useRejectCandidate,
  useScheduleInterview,
  useShortlistCandidate,
} from "../api/generated.ts";
import { StatusBadge } from "./CandidatesPage.tsx";
import {
  CRITERIA,
  CRITERION_LABELS,
  dateTime,
  day,
  options,
  STATUS_LABELS,
  years,
} from "./format.ts";
import { Panel, useRecruiter } from "./RecruiterLayout.tsx";

export const CONFLICT_MESSAGE =
  "That change wasn't made: someone else may have changed this candidate first. " +
  "It has been reloaded, so check it and decide again.";

/** One qualified candidate: what they answered, what the agent wrote, and what to do next. */
export function CandidatePage() {
  const { candidateId = "" } = useParams();
  const detail = useGetCandidate(candidateId);

  if (detail.data?.status === 404) {
    return <Missing>This candidate doesn't exist.</Missing>;
  }
  if (detail.data?.status !== 200) {
    return (
      <Missing>
        {detail.isError || detail.data ? "Couldn't load the candidate." : "Loading…"}
      </Missing>
    );
  }
  const c = detail.data.data;

  return (
    <div className="flex flex-col gap-4">
      <Link to="/recruiter" className="text-sm text-gray-600 hover:underline">
        ← All candidates
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-2xl font-semibold text-gray-900">{c.candidate.fullName}</h2>
        <StatusBadge status={c.candidate.status} />
        <span className="text-sm text-gray-500">
          Qualified {dateTime(c.candidate.qualifiedAt)} · screened in{" "}
          {c.language === "es" ? "Spanish" : "English"}
        </span>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="flex flex-col gap-4 lg:col-span-2">
          {c.summary && (
            <Panel title="Agent's summary">
              <p className="text-sm leading-relaxed text-gray-800">{c.summary}</p>
            </Panel>
          )}
          <Answers detail={c} />
          <Transcript detail={c} />
        </div>
        <div className="flex flex-col gap-4">
          <Decision candidate={c.candidate} />
          <Notes detail={c} />
          <History detail={c} />
        </div>
      </div>
    </div>
  );
}

function Missing({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-3">
      <Link to="/recruiter" className="text-sm text-gray-600 hover:underline">
        ← All candidates
      </Link>
      <p className="text-gray-600">{children}</p>
    </div>
  );
}

function recorded(c: CandidateSummary, criterion: (typeof CRITERIA)[number]): string {
  switch (criterion) {
    case "full_name":
      return c.fullName;
    case "drivers_licence":
      return "Yes, valid";
    case "location":
      return c.zone ? `${c.zone}, ${c.city}` : c.city;
    case "availability":
      return options(c.availability);
    case "schedule":
      return options(c.shifts);
    case "experience":
      return c.platforms.length > 0
        ? `${years(c.yearsExperience)} (${c.platforms.join(", ")})`
        : years(c.yearsExperience);
    case "start_date":
      return day(c.startDate);
  }
}

/** Each answer as recorded, beside the applicant's own words. */
function Answers({ detail }: { detail: CandidateDetail }) {
  const unsure = new Set(detail.candidate.needsReview);
  return (
    <Panel title="Answers">
      <dl className="divide-y divide-gray-100 text-sm">
        {CRITERIA.map((criterion) => (
          <div key={criterion} className="grid grid-cols-3 gap-3 py-2">
            <dt className="text-gray-500">{CRITERION_LABELS[criterion]}</dt>
            <dd className="col-span-2">
              <span className="text-gray-900">{recorded(detail.candidate, criterion)}</span>
              {unsure.has(criterion) && (
                <span className="ml-2 rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-900">
                  ⚠ check
                </span>
              )}
              {detail.rawQuotes[criterion] && (
                <div className="text-xs text-gray-500 italic">“{detail.rawQuotes[criterion]}”</div>
              )}
            </dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}

/** Refreshes everything the recruiter pages show after a change. */
function useRefresh() {
  const queryClient = useQueryClient();
  return () =>
    queryClient.invalidateQueries({
      predicate: (query) => String(query.queryKey[0]).startsWith("/api/recruiter"),
    });
}

/** Runs a change and reports a conflict (409) or another failure; refreshes either way. */
function useChange() {
  const refresh = useRefresh();
  const [error, setError] = useState<string | null>(null);
  async function run(change: () => Promise<{ status: number }>): Promise<boolean> {
    setError(null);
    try {
      const { status } = await change();
      if (status === 409) setError(CONFLICT_MESSAGE);
      else if (status >= 400) setError("That didn't work. Try again.");
      return status < 400;
    } catch {
      setError("Couldn't reach the server. Try again.");
      return false;
    } finally {
      await refresh();
    }
  }
  return { run, error };
}

/** The next moves the pipeline allows from the candidate's status. */
function Decision({ candidate }: { candidate: CandidateSummary }) {
  const recruiter = useRecruiter();
  const fetch = { headers: { "X-Recruiter": recruiter } };
  const shortlist = useShortlistCandidate({ fetch });
  const schedule = useScheduleInterview({ fetch });
  const hire = useHireCandidate({ fetch });
  const reject = useRejectCandidate({ fetch });
  const { run, error } = useChange();
  const [form, setForm] = useState<"interview" | "reject" | null>(null);
  const [at, setAt] = useState("");
  const [reason, setReason] = useState("");

  const id = candidate.candidateId;
  const status = candidate.status;
  const busy = [shortlist, schedule, hire, reject].some((m) => m.isPending);
  const final = status === "hired" || status === "rejected";

  async function submitInterview(e: FormEvent) {
    e.preventDefault();
    const ok = await run(() =>
      schedule.mutateAsync({ candidateId: id, data: { at: new Date(at).toISOString() } }),
    );
    if (ok) setForm(null);
  }

  async function submitReject(e: FormEvent) {
    e.preventDefault();
    const ok = await run(() => reject.mutateAsync({ candidateId: id, data: { reason } }));
    if (ok) setForm(null);
  }

  const button =
    "rounded-md px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-40";
  const primary = `${button} bg-emerald-700 text-white hover:bg-emerald-800`;
  const secondary = `${button} border border-gray-300 bg-white text-gray-800 hover:bg-gray-50`;

  return (
    <Panel title="Decision">
      {candidate.interviewAt && (
        <p className="mb-3 text-sm text-gray-700">
          Interview: <strong>{dateTime(candidate.interviewAt)}</strong>
        </p>
      )}
      {final ? (
        <p className="text-sm text-gray-600">{STATUS_LABELS[status]}: no further steps.</p>
      ) : !recruiter ? (
        <p className="text-sm text-amber-800">Type your name at the top to make decisions.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {status === "new" && (
            <button
              type="button"
              disabled={busy}
              className={primary}
              onClick={() => run(() => shortlist.mutateAsync({ candidateId: id }))}
            >
              Shortlist
            </button>
          )}
          {(status === "shortlisted" || status === "interview") && (
            <button
              type="button"
              disabled={busy}
              className={status === "shortlisted" ? primary : secondary}
              onClick={() => setForm(form === "interview" ? null : "interview")}
            >
              {status === "interview" ? "Reschedule" : "Schedule interview"}
            </button>
          )}
          {status === "interview" && (
            <button
              type="button"
              disabled={busy}
              className={primary}
              onClick={() => run(() => hire.mutateAsync({ candidateId: id }))}
            >
              Hire
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            className={secondary}
            onClick={() => setForm(form === "reject" ? null : "reject")}
          >
            Reject
          </button>
        </div>
      )}

      {form === "interview" && !final && recruiter && (
        <form onSubmit={submitInterview} className="mt-3 flex flex-col gap-2">
          <label className="text-sm text-gray-700">
            Interview at
            <input
              type="datetime-local"
              required
              value={at}
              onChange={(e) => setAt(e.target.value)}
              className="mt-1 block w-full rounded-md border border-gray-300 px-2 py-1.5"
            />
          </label>
          <button type="submit" disabled={busy} className={primary}>
            Save interview
          </button>
        </form>
      )}
      {form === "reject" && !final && recruiter && (
        <form onSubmit={submitReject} className="mt-3 flex flex-col gap-2">
          <label className="text-sm text-gray-700">
            Reason (kept in their history)
            <textarea
              required
              maxLength={2000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className="mt-1 block w-full rounded-md border border-gray-300 px-2 py-1.5"
            />
          </label>
          <button type="submit" disabled={busy || !reason.trim()} className={primary}>
            Reject candidate
          </button>
        </form>
      )}
      {error && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          {error}
        </p>
      )}
    </Panel>
  );
}

function Notes({ detail }: { detail: CandidateDetail }) {
  const recruiter = useRecruiter();
  const add = useAddRecruiterNote({ fetch: { headers: { "X-Recruiter": recruiter } } });
  const { run, error } = useChange();
  const [text, setText] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await run(() =>
      add.mutateAsync({ candidateId: detail.candidate.candidateId, data: { text } }),
    );
    if (ok) setText("");
  }

  return (
    <Panel title="Notes">
      <ul className="flex flex-col gap-3 text-sm">
        {detail.notes.map((note) => (
          <li key={`${note.writtenAt}-${note.author}`}>
            <p className="whitespace-pre-wrap text-gray-800">{note.text}</p>
            <p className="text-xs text-gray-500">
              {note.author} · {dateTime(note.writtenAt)}
            </p>
          </li>
        ))}
        {detail.notes.length === 0 && <li className="text-gray-500">No notes yet.</li>}
      </ul>
      {recruiter && !detail.erased && (
        <form onSubmit={submit} className="mt-3 flex flex-col gap-2">
          <textarea
            aria-label="New note"
            placeholder="Add a note for the team"
            maxLength={2000}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="rounded-md border border-gray-300 px-2 py-1.5 text-sm"
          />
          <button
            type="submit"
            disabled={add.isPending || !text.trim()}
            className="self-end rounded-md border border-gray-300 bg-white px-3 py-1 text-sm disabled:opacity-40"
          >
            Add note
          </button>
        </form>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      )}
    </Panel>
  );
}

function History({ detail }: { detail: CandidateDetail }) {
  return (
    <Panel title="History">
      <ol className="flex flex-col gap-2 text-sm">
        {detail.history.map((change) => (
          <li key={`${change.changedAt}-${change.status}`}>
            <span className="font-medium text-gray-900">{STATUS_LABELS[change.status]}</span>
            <span className="text-gray-500">
              {" "}
              · {change.by ?? "Screening agent"} · {dateTime(change.changedAt)}
            </span>
            {change.reason && <p className="text-gray-700">{change.reason}</p>}
          </li>
        ))}
      </ol>
    </Panel>
  );
}

function Transcript({ detail }: { detail: CandidateDetail }) {
  if (detail.erased) {
    return (
      <Panel title="Screening conversation">
        <p className="text-sm text-gray-600">The applicant erased their conversation.</p>
      </Panel>
    );
  }
  return (
    <Panel title="Screening conversation">
      <details>
        <summary className="cursor-pointer text-sm text-gray-700">
          Show all {detail.transcript.length} messages
        </summary>
        <ol className="mt-3 flex flex-col gap-2">
          {detail.transcript.map((m) => (
            <li
              key={`${m.sentAt}-${m.fromApplicant}`}
              className={`max-w-[85%] rounded-lg px-3 py-2 text-sm ${
                m.fromApplicant ? "self-end bg-emerald-50" : "self-start bg-stone-100"
              }`}
            >
              <p className="whitespace-pre-wrap text-gray-800">{m.text}</p>
              <p className="mt-0.5 text-xs text-gray-500">
                {m.fromApplicant ? "Applicant" : "Agent"} · {dateTime(m.sentAt)}
              </p>
            </li>
          ))}
        </ol>
      </details>
    </Panel>
  );
}

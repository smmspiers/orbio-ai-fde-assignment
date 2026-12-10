import { keepPreviousData } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router";
import {
  type CandidateSort,
  type CandidateSummary,
  type PipelineStatus,
  useGetPipelineOverview,
  useListCandidates,
} from "../api/generated.ts";
import { dateTime, day, options, STATUS_LABELS, STATUS_STYLES, STATUSES, years } from "./format.ts";
import { Panel } from "./RecruiterLayout.tsx";

export const PAGE_SIZE = 25;

const SORTS: Record<CandidateSort, string> = {
  newest: "Newest first",
  start_date: "Earliest start",
  experience: "Most experience",
};

/** The queue of qualified candidates: a tab per status, filters, and a page of results. */
export function CandidatesPage() {
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") ?? "new") as PipelineStatus | "all";
  const city = params.get("city") ?? "";
  const search = params.get("search") ?? "";
  const review = params.get("review") === "1";
  const sort = (params.get("sort") ?? "newest") as CandidateSort;
  const page = Number(params.get("page") ?? "0");

  /** Changes one filter and goes back to the first page. */
  function set(key: string, value: string) {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value) next.set(key, value);
        else next.delete(key);
        if (key !== "page") next.delete("page");
        return next;
      },
      { replace: key === "search" },
    );
  }

  const overview = useGetPipelineOverview();
  const counts = overview.data?.status === 200 ? overview.data.data.statusCounts : {};
  const cities = overview.data?.status === 200 ? overview.data.data.cities : [];
  const total = STATUSES.reduce((sum, s) => sum + (counts[s] ?? 0), 0);

  const list = useListCandidates(
    {
      ...(status === "all" ? {} : { status: [status] }),
      ...(city ? { city } : {}),
      ...(search ? { search } : {}),
      ...(review ? { needsReview: true } : {}),
      sort,
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    },
    { query: { placeholderData: keepPreviousData } },
  );
  const result = list.data?.status === 200 ? list.data.data : null;

  return (
    <div className="flex flex-col gap-4">
      <div role="tablist" aria-label="Status" className="flex flex-wrap gap-1">
        {[...STATUSES, "all" as const].map((s) => (
          <button
            key={s}
            type="button"
            role="tab"
            aria-selected={status === s}
            onClick={() => set("status", s === "new" ? "" : s)}
            className={`rounded-md px-3 py-1.5 text-sm ${
              status === s ? "bg-gray-900 text-white" : "text-gray-700 hover:bg-gray-200"
            }`}
          >
            {s === "all" ? "All" : STATUS_LABELS[s]}{" "}
            <span className={status === s ? "text-white/70" : "text-gray-500"}>
              {s === "all" ? total : (counts[s] ?? 0)}
            </span>
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <input
          type="search"
          aria-label="Search by name"
          placeholder="Search by name"
          value={search}
          onChange={(e) => set("search", e.target.value)}
          className="w-56 rounded-md border border-gray-300 bg-white px-3 py-1.5"
        />
        <select
          aria-label="City"
          value={city}
          onChange={(e) => set("city", e.target.value)}
          className="rounded-md border border-gray-300 bg-white px-2 py-1.5"
        >
          <option value="">All cities</option>
          {cities.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <select
          aria-label="Sort"
          value={sort}
          onChange={(e) => set("sort", e.target.value === "newest" ? "" : e.target.value)}
          className="rounded-md border border-gray-300 bg-white px-2 py-1.5"
        >
          {Object.entries(SORTS).map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-gray-700">
          <input
            type="checkbox"
            checked={review}
            onChange={(e) => set("review", e.target.checked ? "1" : "")}
          />
          Only answers to check
        </label>
      </div>

      <Panel className="overflow-x-auto p-0!">
        {result === null ? (
          <p className="p-6 text-gray-500">
            {list.isError || list.data ? "Couldn't load candidates." : "Loading…"}
          </p>
        ) : result.items.length === 0 ? (
          <p className="p-6 text-gray-500">No candidates match.</p>
        ) : (
          <CandidateTable items={result.items} />
        )}
      </Panel>

      {result && result.total > PAGE_SIZE && (
        <div className="flex items-center justify-end gap-3 text-sm text-gray-700">
          <span>
            {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, result.total)} of{" "}
            {result.total}
          </span>
          <button
            type="button"
            disabled={page === 0}
            onClick={() => set("page", page - 1 ? String(page - 1) : "")}
            className="rounded-md border border-gray-300 bg-white px-3 py-1 disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={(page + 1) * PAGE_SIZE >= result.total}
            onClick={() => set("page", String(page + 1))}
            className="rounded-md border border-gray-300 bg-white px-3 py-1 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      )}
    </div>
  );
}

function CandidateTable({ items }: { items: CandidateSummary[] }) {
  const navigate = useNavigate();
  return (
    <table className="w-full text-left text-sm">
      <thead className="border-b border-gray-200 text-xs text-gray-500 uppercase">
        <tr>
          <th className="px-4 py-2 font-medium">Name</th>
          <th className="px-4 py-2 font-medium">Location</th>
          <th className="px-4 py-2 font-medium">Availability</th>
          <th className="px-4 py-2 font-medium">Experience</th>
          <th className="px-4 py-2 font-medium">Can start</th>
          <th className="px-4 py-2 font-medium">Status</th>
        </tr>
      </thead>
      <tbody>
        {items.map((c) => (
          <tr
            key={c.candidateId}
            onClick={() => navigate(`/recruiter/candidates/${c.candidateId}`)}
            className="cursor-pointer border-b border-gray-100 last:border-0 hover:bg-stone-50"
          >
            <td className="px-4 py-3">
              <Link
                to={`/recruiter/candidates/${c.candidateId}`}
                className="font-medium text-gray-900 hover:underline"
                onClick={(e) => e.stopPropagation()}
              >
                {c.fullName}
              </Link>
              {c.needsReview.length > 0 && <CheckBadge count={c.needsReview.length} />}
              <div className="text-xs text-gray-500">Qualified {dateTime(c.qualifiedAt)}</div>
            </td>
            <td className="px-4 py-3">{c.zone ? `${c.zone}, ${c.city}` : c.city}</td>
            <td className="px-4 py-3">
              {options(c.availability)}
              <div className="text-xs text-gray-500">{options(c.shifts)}</div>
            </td>
            <td className="px-4 py-3">
              {years(c.yearsExperience)}
              {c.platforms.length > 0 && (
                <div className="text-xs text-gray-500">{c.platforms.join(", ")}</div>
              )}
            </td>
            <td className="px-4 py-3 whitespace-nowrap">{day(c.startDate)}</td>
            <td className="px-4 py-3">
              <StatusBadge status={c.status} />
              {c.interviewAt && (
                <div className="mt-1 text-xs text-gray-500">{dateTime(c.interviewAt)}</div>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function StatusBadge({ status }: { status: PipelineStatus }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLES[status]}`}>
      {STATUS_LABELS[status]}
    </span>
  );
}

function CheckBadge({ count }: { count: number }) {
  const text = `${count} ${count === 1 ? "answer" : "answers"} to check`;
  return (
    <span
      title="The agent was unsure about these answers"
      className="ml-2 rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-900"
    >
      ⚠ {text}
    </span>
  );
}

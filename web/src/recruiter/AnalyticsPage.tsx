import { useSearchParams } from "react-router";
import { type OutcomeKind, type ScreeningStats, useGetScreeningStats } from "../api/generated.ts";
import { minutes, OUTCOME_LABELS, percent, REASON_LABELS, STAGE_LABELS } from "./format.ts";
import { Panel } from "./RecruiterLayout.tsx";

const OUTCOMES: OutcomeKind[] = [
  "qualified",
  "disqualified",
  "escalated",
  "abandoned",
  "opted_out",
];

/** How screenings are going: completion, where people drop off, outcomes and cities. */
export function AnalyticsPage() {
  const [params, setParams] = useSearchParams();
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const stats = useGetScreeningStats({
    ...(from ? { startedFrom: from } : {}),
    ...(to ? { startedTo: to } : {}),
  });

  function set(key: string, value: string) {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value) next.set(key, value);
      else next.delete(key);
      return next;
    });
  }

  const data = stats.data?.status === 200 ? stats.data.data : null;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3 text-sm text-gray-700">
        <span>Screenings started</span>
        <label className="flex items-center gap-2">
          from
          <input
            type="date"
            value={from}
            onChange={(e) => set("from", e.target.value)}
            className="rounded-md border border-gray-300 bg-white px-2 py-1"
          />
        </label>
        <label className="flex items-center gap-2">
          to
          <input
            type="date"
            value={to}
            onChange={(e) => set("to", e.target.value)}
            className="rounded-md border border-gray-300 bg-white px-2 py-1"
          />
        </label>
        {(from || to) && (
          <button type="button" className="underline" onClick={() => setParams({})}>
            All time
          </button>
        )}
      </div>

      {data === null ? (
        <p className="text-gray-500">
          {stats.isError || stats.data ? "Couldn't load the analytics." : "Loading…"}
        </p>
      ) : data.started === 0 ? (
        <Panel>
          <p className="text-gray-600">No screenings started in this period.</p>
        </Panel>
      ) : (
        <Dashboard stats={data} />
      )}
    </div>
  );
}

function Dashboard({ stats }: { stats: ScreeningStats }) {
  const ended = OUTCOMES.reduce((sum, o) => sum + (stats.outcomes[o] ?? 0), 0);
  const dropOff = stats.dropOff.map((d) => ({
    label: STAGE_LABELS[d.stage],
    value: d.abandoned + d.optedOut,
    detail: `${d.abandoned} stopped answering, ${d.optedOut} opted out`,
  }));
  const reasons = [
    ...Object.entries(stats.disqualificationReasons),
    ...Object.entries(stats.escalationReasons),
  ];

  return (
    <>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-6">
        <Tile
          label="Started"
          value={String(stats.started)}
          note={`${stats.inProgress} in progress`}
        />
        <Tile
          label="Completion rate"
          value={percent(stats.completionRate)}
          note="reached a decision, of those ended"
        />
        <Tile
          label="Qualification rate"
          value={percent(stats.qualificationRate)}
          note="qualified, of those decided"
        />
        <Tile
          label="Time to decision"
          value={stats.timeToDecision ? minutes(stats.timeToDecision.medianMinutes) : "–"}
          note={
            stats.timeToDecision
              ? `median · p90 ${minutes(stats.timeToDecision.p90Minutes)}`
              : "median"
          }
        />
        <Tile label="Nudged" value={String(stats.nudged)} note="sent a reminder" />
        <Tile
          label="Nudge recovery"
          value={percent(stats.nudgeRecoveryRate)}
          note="nudged, then reached a decision"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Where applicants drop off">
          <p className="mb-3 text-xs text-gray-500">
            Screenings that stopped at each question (stopped answering or opted out).
          </p>
          <Bars rows={dropOff} />
        </Panel>
        <Panel title={`Outcomes of ${ended} ended screenings`}>
          <Bars
            rows={OUTCOMES.map((o) => ({
              label: OUTCOME_LABELS[o],
              value: stats.outcomes[o] ?? 0,
              detail: ended ? `${percent((stats.outcomes[o] ?? 0) / ended)} of ended` : "",
            }))}
          />
          {reasons.length > 0 && (
            <ul className="mt-4 flex flex-col gap-1 border-t border-gray-100 pt-3 text-sm text-gray-700">
              {reasons.map(([reason, n]) => (
                <li key={reason} className="flex justify-between">
                  <span>{REASON_LABELS[reason] ?? reason}</span>
                  <span className="tabular-nums">{n}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <Panel title="By city">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-gray-200 text-xs text-gray-500 uppercase">
            <tr>
              <th className="py-2 font-medium">City</th>
              <th className="py-2 text-right font-medium">Started</th>
              <th className="py-2 text-right font-medium">Qualified</th>
              <th className="py-2 text-right font-medium">Disqualified</th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {stats.byCity.map((row) => (
              <tr key={row.city ?? "none"} className="border-b border-gray-100 last:border-0">
                <td className="py-2">
                  {row.city ?? <span className="text-gray-500">Not given</span>}
                </td>
                <td className="py-2 text-right">{row.started}</td>
                <td className="py-2 text-right">{row.qualified}</td>
                <td className="py-2 text-right">{row.disqualified}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4">
      <p className="text-xs text-gray-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold text-gray-900 tabular-nums">{value}</p>
      <p className="mt-1 text-xs text-gray-500">{note}</p>
    </div>
  );
}

/** One series of horizontal bars, each labelled with its count; hover gives the detail. */
function Bars({ rows }: { rows: { label: string; value: number; detail: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="flex flex-col gap-1.5">
      {rows.map((row) => (
        <li
          key={row.label}
          title={`${row.label}: ${row.value}${row.detail ? ` (${row.detail})` : ""}`}
          className="grid grid-cols-[8rem_1fr_2.5rem] items-center gap-3 rounded py-0.5 text-sm hover:bg-stone-50"
        >
          <span className="truncate text-gray-700">{row.label}</span>
          <span className="h-3">
            {row.value > 0 && (
              <span
                className="block h-full rounded-r bg-emerald-600"
                style={{ width: `${(row.value / max) * 100}%` }}
              />
            )}
          </span>
          <span className="text-right text-gray-900 tabular-nums">{row.value}</span>
        </li>
      ))}
    </ul>
  );
}

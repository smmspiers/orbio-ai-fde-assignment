import type { OutcomeKind, PipelineStatus, Stage } from "../api/generated.ts";

/** The pipeline's statuses, in the order a candidate moves through them. */
export const STATUSES: PipelineStatus[] = ["new", "shortlisted", "interview", "hired", "rejected"];

export const STATUS_LABELS: Record<PipelineStatus, string> = {
  new: "New",
  shortlisted: "Shortlisted",
  interview: "Interview",
  hired: "Hired",
  rejected: "Rejected",
};

export const STATUS_STYLES: Record<PipelineStatus, string> = {
  new: "bg-sky-100 text-sky-900",
  shortlisted: "bg-violet-100 text-violet-900",
  interview: "bg-amber-100 text-amber-900",
  hired: "bg-emerald-100 text-emerald-900",
  rejected: "bg-gray-200 text-gray-700",
};

/** The screening's criteria, in asking order. */
export const CRITERIA = [
  "full_name",
  "drivers_licence",
  "location",
  "availability",
  "schedule",
  "experience",
  "start_date",
] as const;

export const CRITERION_LABELS: Record<string, string> = {
  full_name: "Name",
  drivers_licence: "Driver's licence",
  location: "Location",
  availability: "Availability",
  schedule: "Shifts",
  experience: "Experience",
  start_date: "Start date",
};

export const STAGE_LABELS: Record<Stage, string> = {
  consent: "Consent",
  full_name: "Name",
  drivers_licence: "Licence",
  location: "Location",
  availability: "Availability",
  schedule: "Shifts",
  experience: "Experience",
  start_date: "Start date",
  recap: "Recap",
};

export const OUTCOME_LABELS: Record<OutcomeKind, string> = {
  qualified: "Qualified",
  disqualified: "Disqualified",
  escalated: "Handed to a person",
  abandoned: "Stopped answering",
  opted_out: "Opted out",
};

export const REASON_LABELS: Record<string, string> = {
  no_licence: "No driver's licence",
  outside_service_area: "Outside the service area",
  requested_human: "Asked for a person",
  repeated_confusion: "Kept getting stuck",
  abuse: "Abusive messages",
};

const OPTION_LABELS: Record<string, string> = {
  full_time: "Full time",
  part_time: "Part time",
  weekends: "Weekends",
  morning: "Morning",
  afternoon: "Afternoon",
  evening: "Evening",
  flexible: "Flexible",
};

/** "full_time" → "Full time"; anything unknown as it is. */
export function option(value: string): string {
  return OPTION_LABELS[value] ?? value;
}

export function options(values: string[]): string {
  return values.map(option).join(", ");
}

export function years(n: number): string {
  if (n === 0) return "No experience";
  if (n < 1) return `${Math.round(n * 12)} months`;
  return `${n} ${n === 1 ? "year" : "years"}`;
}

const DAY = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});
const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

/** A calendar day ("2026-12-15") → "Tue 15 Dec", the same everywhere. */
export function day(isoDate: string): string {
  return DAY.format(new Date(`${isoDate.slice(0, 10)}T00:00:00Z`));
}

/** A moment → "14 Dec, 09:00" in the viewer's time zone. */
export function dateTime(iso: string): string {
  return DATE_TIME.format(new Date(iso));
}

export function percent(rate: number | null): string {
  return rate === null ? "–" : `${Math.round(rate * 100)}%`;
}

export function minutes(value: number): string {
  if (value < 60) return `${Math.round(value)} min`;
  return `${(value / 60).toFixed(1)} h`;
}

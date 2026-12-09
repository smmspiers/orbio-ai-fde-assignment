"""Turns results into the comparison table (report.md) and the raw record (conversations.jsonl)."""

import json
from collections.abc import Sequence
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from statistics import mean, median, quantiles

from evals.runner import RunResult


def write(results: Sequence[RunResult], directory: Path, *, header: str = "") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.md").write_text(summary(results, header=header))
    with (directory / "conversations.jsonl").open("w") as out:
        for result in results:
            out.write(json.dumps(record(result), ensure_ascii=False, default=str) + "\n")
    return directory / "report.md"


def summary(results: Sequence[RunResult], *, header: str = "") -> str:
    models = list(dict.fromkeys(r.model for r in results))
    lines = [header, "## Models", ""] if header else ["## Models", ""]
    lines += [
        "| Model | Passed | Right outcome | Fields right | Rule breaks | Avg turns | Tone "
        "| Turn p50 / p95 (s) | Cost / conversation | Errors |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for model in models:
        lines.append(_model_row(model, [r for r in results if r.model == model]))

    scenarios = list(dict.fromkeys(r.scenario.id for r in results))
    lines += ["", "## Scenarios", "", "| Scenario | " + " | ".join(models) + " |"]
    lines.append("|---|" + "---|" * len(models))
    for scenario_id in scenarios:
        cells = []
        for model in models:
            runs = [r for r in results if r.model == model and r.scenario.id == scenario_id]
            cells.append(f"{sum(r.score.passed for r in runs)}/{len(runs)}" if runs else "")
        lines.append(f"| {scenario_id} | " + " | ".join(cells) + " |")

    failures = [r for r in results if not r.score.passed]
    if failures:
        lines += ["", "## Failures", ""]
        for r in failures:
            issues = r.score.problems + r.score.rule_breaks
            lines.append(
                f"- **{r.scenario.id}** on `{r.model}` (#{r.attempt}): {'; '.join(issues)}"
            )
    return "\n".join(lines) + "\n"


def _model_row(model: str, runs: Sequence[RunResult]) -> str:
    n = len(runs)
    fields_ok = sum(r.score.fields_ok for r in runs)
    fields = sum(r.score.fields_checked for r in runs)
    latencies = [s for r in runs for s in r.conversation.reply_latencies]
    tones = [r.tone.score for r in runs if r.tone]
    priced = [r.agent_usage for r in runs if not r.agent_usage.unpriced_requests]
    cost = (
        f"${sum((u.cost_usd for u in priced), Decimal(0)) / len(priced):.4f}" if priced else "n/a"
    )
    return (
        f"| `{model}` | {_pct(sum(r.score.passed for r in runs), n)} "
        f"| {_pct(sum(r.score.outcome_ok for r in runs), n)} | {_pct(fields_ok, fields)} "
        f"| {sum(len(r.score.rule_breaks) for r in runs)} "
        f"| {mean(r.conversation.applicant_messages for r in runs):.1f} "
        f"| {f'{mean(tones):.1f}' if tones else 'n/a'} | {_latency(latencies)} | {cost} "
        f"| {sum(r.conversation.error is not None for r in runs)} |"
    )


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}% ({part}/{whole})" if whole else "n/a"


def _latency(seconds: Sequence[float]) -> str:
    if not seconds:
        return "n/a"
    p95 = seconds[0] if len(seconds) == 1 else quantiles(seconds, n=20, method="inclusive")[-1]
    return f"{median(seconds):.1f} / {p95:.1f}"


def record(result: RunResult) -> dict[str, object]:
    return {
        "model": result.model,
        "scenario": result.scenario.id,
        "attempt": result.attempt,
        "passed": result.score.passed,
        "outcome": result.conversation.outcome,
        "ended": result.conversation.ended,
        "problems": result.score.problems,
        "rule_breaks": result.score.rule_breaks,
        "fields": f"{result.score.fields_ok}/{result.score.fields_checked}",
        "applicant_messages": result.conversation.applicant_messages,
        "reply_latencies_s": [round(s, 2) for s in result.conversation.reply_latencies],
        "tone": result.tone.model_dump() if result.tone else None,
        "usage": {role: asdict(u) for role, u in result.usage_by_role.items()},
        "applicant_usage": asdict(result.applicant_usage),
        "transcript": [
            {"speaker": t.speaker, "kind": t.kind, "text": t.text, "at": t.at}
            | ({"language": t.language} if t.language else {})
            for t in result.conversation.turns
        ],
    }

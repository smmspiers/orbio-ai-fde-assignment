"""``python -m evals``: run scenarios against one or more models and write a comparison report.

Costs money: every scenario is a real conversation, with a simulated applicant on its own model.
Examples (from ``api/``)::

    python -m evals --list
    python -m evals --scenarios happy --models anthropic:claude-haiku-5-5
    python -m evals --models anthropic:claude-haiku-5-5,anthropic:claude-sonnet-5-5 \\
        --judge-model anthropic:claude-sonnet-5-5 --repeat 3
"""

import argparse
import asyncio
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from evals import catalogue, report
from evals.runner import RunResult, run_all, simulated
from sazon.platform.settings import Settings

DEFAULT_APPLICANT_MODEL = "anthropic:claude-sonnet-5-5"
RESULTS = Path(__file__).parent / "results"


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    args = parser().parse_args(argv)
    if args.list:
        for s in catalogue.SCENARIOS:
            print(f"{s.id:<20} {s.title}  [{', '.join(s.tags)}]")
        return 0

    scenarios = catalogue.select(args.scenarios)
    models = [m.strip() for m in (args.models or Settings().llm_model).split(",") if m.strip()]
    out = args.out or RESULTS / datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    total = len(models) * len(scenarios) * args.repeat
    print(
        f"{total} conversations: {len(scenarios)} scenarios, {len(models)} models, "
        f"{args.repeat} each"
    )
    logging.basicConfig(level=logging.ERROR)

    done = 0

    def progress(result: RunResult) -> None:
        nonlocal done
        done += 1
        mark = "pass" if result.score.passed else "FAIL"
        print(f"[{done}/{total}] {mark} {result.scenario.id} on {result.model}", flush=True)

    results = asyncio.run(
        run_all(
            models,
            scenarios,
            applicant=simulated(args.applicant_model),
            judge_model=args.judge_model,
            repeat=args.repeat,
            concurrency=args.concurrency,
            on_result=progress,
        )
    )
    header = (
        f"# Eval run {out.name}\n\nApplicant: `{args.applicant_model}`. "
        f"Judge: `{args.judge_model or 'none'}`. Repeats: {args.repeat}.\n"
    )
    path = report.write(results, out, header=header)
    print(f"\n{report.summary(results)}\nReport: {path}")
    return 0 if all(r.score.passed for r in results) else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m evals", description=__doc__.splitlines()[0])
    p.add_argument("--models", help="comma-separated PydanticAI model names (default: settings)")
    p.add_argument("--scenarios", help="comma-separated scenario ids or tags (default: all)")
    p.add_argument("--applicant-model", default=DEFAULT_APPLICANT_MODEL)
    p.add_argument("--judge-model", help="score tone with this model (default: no judge)")
    p.add_argument("--repeat", type=int, default=1, help="runs per scenario and model")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--out", type=Path, help="results directory (default: evals/results/<time>)")
    p.add_argument("--list", action="store_true", help="list the scenarios and exit")
    return p


if __name__ == "__main__":
    sys.exit(main())

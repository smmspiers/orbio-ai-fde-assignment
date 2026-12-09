"""Runs scenarios against models as concurrent tasks, and collects scored results."""

import asyncio
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from evals.applicant import SimulatedApplicant
from evals.conversation import Applicant, Conversation, play
from evals.judge import ToneJudge, ToneVerdict
from evals.metering import Meter, Usage
from evals.scenarios import Scenario
from evals.scoring import Score, score
from evals.wiring import build_chat
from sazon.bootstrap import ReferenceData
from sazon.platform.settings import Settings
from sazon.screening.adapters.outbound.llm.models import AgentRole

type ApplicantFactory = Callable[[Scenario, Meter], Applicant]


@dataclass
class RunResult:
    model: str
    scenario: Scenario
    attempt: int
    conversation: Conversation
    score: Score
    usage_by_role: dict[AgentRole, Usage]
    applicant_usage: Usage
    tone: ToneVerdict | None = None
    judge_usage: Usage = field(default_factory=Usage)

    @property
    def agent_usage(self) -> Usage:
        total = Usage()
        for usage in self.usage_by_role.values():
            total.add(usage)
        return total


def simulated(applicant_model: str) -> ApplicantFactory:
    def factory(scenario: Scenario, meter: Meter) -> Applicant:
        return SimulatedApplicant(scenario, applicant_model, meter=meter)

    return factory


async def run_one(
    model: str,
    scenario: Scenario,
    *,
    attempt: int = 1,
    applicant: ApplicantFactory,
    judge_model: str | None = None,
    data: ReferenceData | None = None,
) -> RunResult:
    with tempfile.TemporaryDirectory(prefix="sazon-eval-") as directory:
        chat = await build_chat(model, Path(directory), data=data)
        applicant_meter = Meter()
        conversation = await play(chat, applicant(scenario, applicant_meter))
        screening = await chat.screening(conversation.screening_id)
        result = RunResult(
            model=model,
            scenario=scenario,
            attempt=attempt,
            conversation=conversation,
            score=score(scenario, conversation, screening),
            usage_by_role={role: meter.usage for role, meter in chat.meters.items()},
            applicant_usage=applicant_meter.usage,
        )
    if judge_model:
        judge_meter = Meter()
        result.tone = await ToneJudge(judge_model, meter=judge_meter).judge(conversation)
        result.judge_usage = judge_meter.usage
    return result


async def run_all(
    models: Sequence[str],
    scenarios: Sequence[Scenario],
    *,
    applicant: ApplicantFactory,
    judge_model: str | None = None,
    repeat: int = 1,
    concurrency: int = 4,
    on_result: Callable[[RunResult], None] | None = None,
) -> list[RunResult]:
    data = ReferenceData.load(Settings())  # read once, shared: the adapters are read-only
    jobs = [
        (model, scenario, attempt)
        for model in models
        for scenario in scenarios
        for attempt in range(1, repeat + 1)
    ]

    slots = asyncio.Semaphore(max(1, concurrency))

    async def job(spec: tuple[str, Scenario, int]) -> RunResult:
        model, scenario, attempt = spec
        async with slots:
            result = await run_one(
                model,
                scenario,
                attempt=attempt,
                applicant=applicant,
                judge_model=judge_model,
                data=data,
            )
        if on_result:
            on_result(result)
        return result

    return list(await asyncio.gather(*(job(spec) for spec in jobs)))

"""The eval harness itself, without real models: scripted applicants and PydanticAI's test model."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

from evals import catalogue, report
from evals.conversation import Conversation, Turn, play
from evals.metering import Meter
from evals.runner import run_all
from evals.scenarios import Expect, Facts, Scenario
from evals.scoring import score
from evals.wiring import build_chat
from sazon.screening.domain.criteria import Criterion, Stage
from sazon.screening.domain.outcome import OutcomeKind
from sazon.shared_kernel.ids import ScreeningId
from support.screening_builders import NOW, fully_answered

# The applicant the screening builders describe.
BUILDERS = Facts(full_name="Ana García", start_date=date(2026, 12, 14))


class Scripted:
    """Says each line in turn; None (or running out) means staying silent."""

    def __init__(self, *lines: str | None) -> None:
        self.lines = list(lines)

    async def next_message(self, transcript: Sequence[Turn]) -> str | None:
        return self.lines.pop(0) if self.lines else None


def scenario(expect: Expect, facts: Facts = BUILDERS) -> Scenario:
    return Scenario(id="test", title="test", facts=facts, behaviour="", expect=expect)


# ── scoring ──────────────────────────────────────────────────────────────────────────────────


def test_a_qualified_screening_matching_the_facts_passes() -> None:
    screening = fully_answered()
    screening.confirm_recap(now=NOW)
    conversation = play_nothing(screening.id)
    result = score(scenario(Expect(outcome=OutcomeKind.QUALIFIED)), conversation, screening)
    assert result.passed, result.problems
    assert (result.fields_ok, result.fields_checked) == (7, 7)


def test_mismatches_are_named() -> None:
    screening = fully_answered()
    facts = Facts(full_name="Ana García", city="Barcelona", start_date=date(2026, 12, 14))
    expect = Expect(outcome=OutcomeKind.QUALIFIED, max_turns=0)
    result = score(scenario(expect, facts), play_nothing(screening.id), screening)
    assert not result.passed
    assert any(p.startswith("outcome: expected qualified, got still open") for p in result.problems)
    assert any(p.startswith("location:") for p in result.problems)
    assert result.fields_ok == 6


def play_nothing(screening_id: ScreeningId) -> Conversation:
    """A conversation record with no turns, for scoring a screening built directly."""
    return Conversation(screening_id)


# ── a conversation through the real wiring ───────────────────────────────────────────────────


async def test_silence_runs_through_the_real_nudge_sweep(tmp_path: Path) -> None:
    chat = await build_chat("test", tmp_path)
    conversation = await play(chat, Scripted())  # never answers

    assert conversation.outcome is OutcomeKind.ABANDONED
    assert [t.kind for t in conversation.turns] == ["greeting", "nudge", "nudge"]
    screening = await chat.screening(conversation.screening_id)
    assert screening.outcome is not None
    assert screening.outcome.stage is Stage.CONSENT
    assert all(m.usage.requests == 0 for m in chat.meters.values())  # no LLM was needed


async def test_every_agent_request_is_metered(tmp_path: Path) -> None:
    chat = await build_chat("test", tmp_path)
    conversation = await play(chat, Scripted("Hola, sí acepto"))

    assert conversation.applicant_messages == 1
    assert conversation.turns[2].latency_s is not None
    extraction = chat.meters["extraction"].usage
    assert extraction.requests >= 1
    assert extraction.unpriced_requests == extraction.requests  # the test model has no price


async def test_a_run_produces_a_report(tmp_path: Path) -> None:
    silent = scenario(Expect(outcome=OutcomeKind.ABANDONED, stage=Stage.CONSENT, fields=()))
    wrong = scenario(Expect(outcome=OutcomeKind.QUALIFIED, fields=(Criterion.FULL_NAME,)))

    def applicant(_: Scenario, __: Meter) -> Scripted:
        return Scripted()

    results = await run_all(["test"], [silent, wrong], applicant=applicant, concurrency=2)
    path = report.write(results, tmp_path / "run")

    assert [r.score.passed for r in results] == [True, False]
    text = path.read_text()
    assert "| `test` | 50% (1/2) |" in text
    assert "full_name: not recorded" in text
    assert (tmp_path / "run" / "conversations.jsonl").read_text().count("\n") == 2


def test_the_catalogue() -> None:
    ids = [s.id for s in catalogue.SCENARIOS]
    assert len(ids) == len(set(ids)) >= 18
    assert {s.id for s in catalogue.select("knockout")} == {
        "no-licence",
        "outside-area",
        "licence-expired",
    }
    assert len(catalogue.select("held-out")) == 4

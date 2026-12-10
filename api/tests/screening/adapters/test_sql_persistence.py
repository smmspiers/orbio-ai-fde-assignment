"""The SQL repository and unit of work, against a real SQLite database built by the migrations."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import SQLModel

import sazon.recruitment.adapters.outbound.persistence.tables  # noqa: F401 - all tables
from sazon.platform.db import Sessions, SqlUnitOfWork, make_engine, make_sessions
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.application.errors import ConcurrentUpdate, ScreeningNotFound
from sazon.screening.domain.criteria import ClarificationReason, Criterion
from sazon.screening.domain.outcome import DisqualificationReason, OutcomeKind
from sazon.screening.domain.screening import ERASED_TEXT, Screening
from sazon.screening.domain.values import Answer, Country, DeliveryExperience
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language
from support.screening_builders import NOW, fully_answered, licence, name, new_screening

API_DIR = Path(__file__).parents[3]


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    url = f"sqlite:///{tmp_path / 'sazon.sqlite'}"
    config = Config(API_DIR / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    engine = make_engine(url)
    yield engine
    await engine.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> Sessions:
    return make_sessions(engine)


@pytest.fixture
def screenings(sessions: Sessions) -> SqlScreeningRepository:
    return SqlScreeningRepository(sessions)


@pytest.fixture
def uow(sessions: Sessions) -> SqlUnitOfWork:
    return SqlUnitOfWork(sessions)


def assert_same_state(actual: Screening, expected: Screening) -> None:
    assert vars(actual) == vars(expected)


# ── schema ───────────────────────────────────────────────────────────────────────────────────


async def test_the_migrations_build_exactly_the_tables_the_models_describe(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as connection:
        drift = await connection.run_sync(
            lambda sync: compare_metadata(MigrationContext.configure(sync), SQLModel.metadata)
        )
    assert drift == []


# ── round trips ──────────────────────────────────────────────────────────────────────────────


async def test_a_new_screening_round_trips(screenings: SqlScreeningRepository) -> None:
    screening = Screening.start(
        ScreeningId(uuid4()), now=NOW, language=Language.ENGLISH, country=Country.MEXICO
    )
    screening.reply("hello", now=NOW)
    await screenings.add(screening)
    loaded = await screenings.get(screening.id)
    assert_same_state(loaded, screening)
    assert loaded.country is Country.MEXICO


async def test_every_kind_of_answer_and_the_outcome_round_trip(
    screenings: SqlScreeningRepository,
) -> None:
    screening = fully_answered()
    screening.receive("sí, todo bien", now=NOW)
    screening.confirm_recap(now=NOW)
    await screenings.add(screening)

    loaded = await screenings.get(screening.id)
    assert_same_state(loaded, screening)
    assert loaded.started_at.tzinfo is not None
    assert loaded.outcome is not None
    assert loaded.outcome.kind is OutcomeKind.QUALIFIED


async def test_clarifications_disqualifications_and_nudges_round_trip(
    screenings: SqlScreeningRepository,
) -> None:
    screening = new_screening()
    screening.reject_answer(Criterion.LOCATION, ClarificationReason.UNKNOWN_PLACE, now=NOW)
    screening.reply("¿en qué ciudad?", now=NOW)
    screening.record_nudge(1, "¿sigues ahí?", now=NOW + timedelta(hours=4))
    await screenings.add(screening)
    assert_same_state(await screenings.get(screening.id), screening)

    stored = await screenings.get(screening.id)
    stored.record_answer(licence(held=False), now=NOW)
    await screenings.save(stored)
    loaded = await screenings.get(screening.id)
    assert_same_state(loaded, stored)
    assert loaded.outcome is not None
    assert loaded.outcome.disqualification_reason is DisqualificationReason.NO_LICENCE


async def test_unknown_screening(screenings: SqlScreeningRepository) -> None:
    with pytest.raises(ScreeningNotFound):
        await screenings.get(ScreeningId(uuid4()))


# ── saving ───────────────────────────────────────────────────────────────────────────────────


async def test_save_appends_the_conversation_and_bumps_the_version(
    screenings: SqlScreeningRepository,
) -> None:
    screening = new_screening()
    await screenings.add(screening)
    for turn in range(2):
        stored = await screenings.get(screening.id)
        stored.receive(f"mensaje {turn}", now=NOW)
        stored.reply(f"respuesta {turn}", now=NOW)
        await screenings.save(stored)
        assert stored.version == turn + 1

    loaded = await screenings.get(screening.id)
    assert loaded.version == 2
    assert [m.text for m in loaded.transcript][-2:] == ["mensaje 1", "respuesta 1"]


async def test_experience_whose_apps_are_not_asked_yet_round_trips(
    screenings: SqlScreeningRepository,
) -> None:
    screening = new_screening()
    screening.record_answer(Answer(DeliveryExperience(2), raw_quote="2 años"), now=NOW)
    await screenings.add(screening)
    stored = await screenings.get(screening.id)
    assert stored.answers[Criterion.EXPERIENCE].value == DeliveryExperience(2, None)
    stored.record_platforms((), "ninguna", now=NOW)
    await screenings.save(stored)
    reloaded = (await screenings.get(screening.id)).answers[Criterion.EXPERIENCE]
    assert reloaded.value == DeliveryExperience(2, ())


async def test_answers_can_be_corrected(screenings: SqlScreeningRepository) -> None:
    screening = new_screening()
    screening.record_answer(name("Ana"), now=NOW)
    await screenings.add(screening)
    stored = await screenings.get(screening.id)
    stored.record_answer(name("Ana García"), now=NOW)
    await screenings.save(stored)
    assert (await screenings.get(screening.id)).answers[
        Criterion.FULL_NAME
    ].raw_quote == "Ana García"


async def test_a_stale_copy_cannot_overwrite_a_newer_one(
    screenings: SqlScreeningRepository,
) -> None:
    screening = new_screening()
    await screenings.add(screening)
    first, second = await screenings.get(screening.id), await screenings.get(screening.id)
    for copy, text in ((first, "primero"), (second, "segundo")):
        copy.receive(text, now=NOW)

    await screenings.save(first)
    with pytest.raises(ConcurrentUpdate):
        await screenings.save(second)
    assert [m.text for m in (await screenings.get(screening.id)).transcript] == ["primero"]


async def test_saving_a_screening_that_was_never_added(screenings: SqlScreeningRepository) -> None:
    with pytest.raises(ScreeningNotFound):
        await screenings.save(new_screening())


async def test_erasure_redacts_the_stored_transcript(
    screenings: SqlScreeningRepository, engine: AsyncEngine
) -> None:
    screening = new_screening()
    screening.record_answer(name(), now=NOW)
    screening.receive("soy Ana García, 600 123 456", now=NOW)
    await screenings.add(screening)
    stored = await screenings.get(screening.id)
    stored.erase_personal_data(now=NOW)
    await screenings.save(stored)

    loaded = await screenings.get(screening.id)
    assert loaded.answers == {}
    assert [m.text for m in loaded.transcript] == [ERASED_TEXT]
    async with engine.connect() as connection:
        rows = [
            *await connection.exec_driver_sql("SELECT * FROM screening_message"),
            *await connection.exec_driver_sql("SELECT * FROM screening_answer"),
        ]
    dump = "\n".join(map(str, rows))
    assert "Ana" not in dump


# ── the nudge sweep's query ──────────────────────────────────────────────────────────────────


async def test_awaiting_reply_finds_open_screenings_where_the_agent_spoke_last(
    screenings: SqlScreeningRepository,
) -> None:
    quiet = new_screening()
    quiet.reply("¿cómo te llamas?", now=NOW)
    replied = new_screening()
    replied.reply("¿cómo te llamas?", now=NOW)
    replied.receive("Ana", now=NOW)
    recent = new_screening()
    recent.reply("¿cómo te llamas?", now=NOW)
    recent.receive("Ana", now=NOW + timedelta(hours=3))
    recent.reply("¿tienes carnet?", now=NOW + timedelta(hours=3))
    closed = fully_answered()
    closed.reply("¿todo correcto?", now=NOW)
    closed.opt_out(now=NOW)
    for screening in (quiet, replied, recent, closed):
        await screenings.add(screening)

    assert await screenings.awaiting_reply(NOW + timedelta(hours=1)) == [quiet.id]
    due_later = await screenings.awaiting_reply(NOW + timedelta(hours=4))
    assert set(due_later) == {quiet.id, recent.id}


# ── the unit of work ─────────────────────────────────────────────────────────────────────────


async def test_the_unit_of_work_does_not_nest(uow: SqlUnitOfWork) -> None:
    with pytest.raises(RuntimeError):
        await uow.commit()
    async with uow:
        with pytest.raises(RuntimeError):
            await uow.__aenter__()


@pytest.mark.parametrize("commit", [True, False])
async def test_repository_calls_inside_a_unit_of_work_join_its_transaction(
    screenings: SqlScreeningRepository, uow: SqlUnitOfWork, *, commit: bool
) -> None:
    """Whatever is written inside ``async with uow:`` lands, or vanishes, as one."""
    existing = new_screening()
    await screenings.add(existing)
    added = new_screening()
    async with uow:
        await screenings.add(added)
        changed = await screenings.get(existing.id)
        changed.receive("hola", now=NOW)
        await screenings.save(changed)
        if commit:
            await uow.commit()

    assert ((await screenings.get(existing.id)).version == 1) is commit
    if commit:
        assert (await screenings.get(added.id)).id == added.id
    else:
        with pytest.raises(ScreeningNotFound):
            await screenings.get(added.id)


async def test_a_failure_inside_the_unit_of_work_rolls_everything_back(
    screenings: SqlScreeningRepository, uow: SqlUnitOfWork
) -> None:
    added = new_screening()
    async with uow:
        await screenings.add(added)
        with pytest.raises(ScreeningNotFound):
            await screenings.save(new_screening())  # never added: refused
    with pytest.raises(ScreeningNotFound):
        await screenings.get(added.id)


async def test_one_unit_of_work_serves_concurrent_requests(
    screenings: SqlScreeningRepository, uow: SqlUnitOfWork
) -> None:
    """Bootstrap shares one instance: each request (its own task) gets only its own session."""
    kept, discarded = new_screening(), new_screening()
    both_open = asyncio.Barrier(2)

    async def write(screening: Screening, *, commit: bool) -> None:
        async with uow:
            await both_open.wait()  # both inside at once (SQLite then takes turns writing)
            await screenings.add(screening)
            if commit:
                await uow.commit()

    async with asyncio.timeout(10), asyncio.TaskGroup() as requests:
        requests.create_task(write(kept, commit=True))
        requests.create_task(write(discarded, commit=False))

    assert (await screenings.get(kept.id)).id == kept.id
    with pytest.raises(ScreeningNotFound):
        await screenings.get(discarded.id)

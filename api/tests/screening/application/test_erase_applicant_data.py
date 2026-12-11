import pytest

from sazon.screening.application.dto import ApplicantMessage
from sazon.screening.domain.screening import ERASED_TEXT
from support.screening_app import ScreeningApp, extraction, qualify


async def test_erases_the_screening_and_its_candidate_together() -> None:
    app = ScreeningApp()
    screening_id = await qualify(app)
    assert screening_id in app.store.candidates

    await app.erase.execute(screening_id)

    stored = app.stored(screening_id)
    assert stored.erased_at is not None
    assert stored.answers == {}
    assert all(m.text == ERASED_TEXT for m in stored.transcript)
    assert screening_id not in app.store.candidates


# ── asked for in the chat: a question first, then one word, checked in code ─────────────────

ASKS_TO_ERASE = extraction(wants_data_deleted=True)


async def test_a_request_to_delete_data_is_asked_back_and_erases_nothing() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()

    reply = await app.turn(screening_id, "borra mis datos", ASKS_TO_ERASE)

    assert reply == "reply BORRAR or DELETE to erase[es]"
    stored = app.stored(screening_id)
    assert stored.erased_at is None
    assert stored.is_open


@pytest.mark.parametrize("word", ["BORRAR", "¡Borrar!", "delete"])
async def test_the_keyword_after_the_question_erases_the_screening_and_its_candidate(
    word: str,
) -> None:
    app = ScreeningApp()
    screening_id = await qualify(app)
    await app.turn(screening_id, "delete my data", ASKS_TO_ERASE)
    app.extractor.next = None  # the keyword never reaches the LLM

    result = await app.handle.execute(ApplicantMessage(screening_id, word))

    assert result.erased
    assert result.reply == "erased[es]"
    stored = app.stored(screening_id)
    assert stored.erased_at is not None
    assert all(m.text == ERASED_TEXT for m in stored.transcript)
    assert screening_id not in app.store.candidates


async def test_anything_else_after_the_question_carries_on_as_a_normal_turn() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    await app.turn(screening_id, "borra mis datos", ASKS_TO_ERASE)

    await app.turn(screening_id, "no, mejor sigo", extraction(gives_consent=True))

    stored = app.stored(screening_id)
    assert stored.erased_at is None
    assert stored.has_consent


async def test_the_keyword_without_the_question_is_an_ordinary_message() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()

    await app.turn(screening_id, "delete", extraction())

    assert app.stored(screening_id).erased_at is None

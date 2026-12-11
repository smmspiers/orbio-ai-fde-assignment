"""Voice: a spoken message is an ordinary turn, marked as spoken; agent messages, read aloud."""

from dataclasses import replace
from uuid import UUID

import pytest

from sazon.screening.application.dto import (
    LocationProposal,
    SpeechRequest,
    SpokenMessage,
    StartScreeningRequest,
)
from sazon.screening.application.errors import (
    NotAnAgentMessage,
    NothingHeard,
    ScreeningNotFound,
)
from sazon.screening.domain.flow import Ask
from sazon.screening.domain.screening import Role
from sazon.screening.domain.values import Country
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language
from support.screening_app import EVERYTHING, ScreeningApp, extraction, proposed

WAV = b"RIFF...WAVE"


async def test_a_spoken_message_is_a_turn_and_the_extractor_knows_it_was_spoken() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    app.speech_to_text.heard = "  Sí, acepto.  "
    app.extractor.next = extraction(gives_consent=True)

    result = await app.spoken_message.execute(SpokenMessage(screening_id, WAV))

    assert result.transcript == "Sí, acepto."
    assert isinstance(app.reply_writer.contexts[-1].next_action, Ask)
    assert result.turn.reply == "reply[es]: Ask"
    assert app.speech_to_text.audio == [WAV]
    assert app.extractor.contexts[-1].spoken
    assert app.reply_writer.contexts[-1].spoken
    assert app.extractor.contexts[-1].applicant_message == "Sí, acepto."
    assert app.stored(screening_id).transcript[-2].text == "Sí, acepto."


async def test_a_typed_message_is_not_marked_spoken() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    await app.turn(screening_id, "sí", extraction(gives_consent=True))
    assert not app.extractor.contexts[-1].spoken
    assert not app.reply_writer.contexts[-1].spoken


async def test_silence_is_not_a_turn() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    app.speech_to_text.heard = "   "

    with pytest.raises(NothingHeard):
        await app.spoken_message.execute(SpokenMessage(screening_id, WAV))
    assert len(app.stored(screening_id).transcript) == 1  # the greeting only


async def test_the_greeting_is_read_in_a_spanish_voice_from_spain_by_default() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()

    speech = await app.speak.execute(SpeechRequest(screening_id, 0))

    greeting = app.stored(screening_id).transcript[0].text
    assert speech == f"es/None: {greeting}".encode()


async def test_the_greeting_follows_the_guessed_country() -> None:
    app = ScreeningApp()
    started = await app.start.execute(StartScreeningRequest(country=Country.MEXICO))
    speech = await app.speak.execute(SpeechRequest(started.screening_id, 0))
    assert speech.startswith(b"es/MX: ")


@pytest.mark.parametrize(("place", "voice"), [("narvarte", b"es/MX"), ("vallecas", b"es/ES")])
async def test_the_voice_follows_where_the_applicant_lives(place: str, voice: bytes) -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    lives = tuple(
        proposed(LocationProposal(place), place)
        if isinstance(answer.proposal, LocationProposal)
        else answer
        for answer in EVERYTHING.answers
    )
    await app.turn(screening_id, "…", replace(EVERYTHING, answers=lives))
    position = len(app.stored(screening_id).transcript) - 1

    assert (await app.speak.execute(SpeechRequest(screening_id, position))).startswith(voice)


async def test_only_the_agents_messages_can_be_spoken() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    await app.turn(screening_id, "sí", extraction(gives_consent=True))
    assert app.stored(screening_id).transcript[1].role is Role.APPLICANT

    for position in (1, 99, -1):
        with pytest.raises(NotAnAgentMessage):
            await app.speak.execute(SpeechRequest(screening_id, position))


async def test_speaking_for_an_unknown_screening_is_not_found() -> None:
    app = ScreeningApp()
    with pytest.raises(ScreeningNotFound):
        await app.speak.execute(SpeechRequest(ScreeningId(UUID(int=999)), 0))


async def test_a_short_voice_message_heard_as_english_keeps_the_language() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    app.speech_to_text.heard = "Uber it's"  # "Uber Eats", said in Spanish
    app.extractor.next = extraction(language=Language.ENGLISH)

    await app.spoken_message.execute(SpokenMessage(screening_id, WAV))

    assert app.stored(screening_id).language is Language.SPANISH


async def test_a_longer_voice_message_in_english_switches_the_language() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    app.speech_to_text.heard = "Sorry, I only speak English, is that okay?"
    app.extractor.next = extraction(language=Language.ENGLISH)

    await app.spoken_message.execute(SpokenMessage(screening_id, WAV))

    assert app.stored(screening_id).language is Language.ENGLISH


async def test_a_short_voice_message_can_still_ask_for_a_language() -> None:
    app = ScreeningApp()
    screening_id = await app.new_screening()
    app.speech_to_text.heard = "English, please"
    app.extractor.next = extraction(language=Language.ENGLISH, asks_for_language=Language.ENGLISH)

    await app.spoken_message.execute(SpokenMessage(screening_id, WAV))

    assert app.stored(screening_id).language is Language.ENGLISH

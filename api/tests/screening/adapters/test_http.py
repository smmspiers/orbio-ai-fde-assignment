"""The chat API over the real use cases, wired to in-memory fakes."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sazon.main import create_app
from sazon.platform.settings import Settings
from sazon.screening.adapters.inbound.http import (
    MAX_MESSAGE_CHARS,
    MAX_VOICE_BYTES,
    ScreeningUseCases,
    router,
    voice_router,
)
from sazon.screening.application.dto import AgentReplyResult, ApplicantMessage
from sazon.screening.application.errors import ConcurrentUpdate
from sazon.screening.domain.screening import ERASED_TEXT
from sazon.shared_kernel.ids import ScreeningId
from support.audio import wav
from support.screening_app import ScreeningApp, extraction, qualify


@pytest.fixture
def screening_app() -> ScreeningApp:
    return ScreeningApp()


def chat_api(screening: ScreeningUseCases) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.include_router(voice_router, prefix="/api")
    app.state.screening = screening
    return TestClient(app)


def wired(screening_app: ScreeningApp) -> ScreeningUseCases:
    return ScreeningUseCases(
        start=screening_app.start,
        handle_message=screening_app.handle,
        erase=screening_app.erase,
        conversation=screening_app.conversation,
        spoken_message=screening_app.spoken_message,
        speak=screening_app.speak,
    )


@pytest.fixture
def client(screening_app: ScreeningApp) -> Iterator[TestClient]:
    with chat_api(wired(screening_app)) as client:
        yield client


def start(client: TestClient, **body: str) -> str:
    response = client.post("/api/screenings", json=body)
    assert response.status_code == 201
    return response.json()["screeningId"]


# ── starting ─────────────────────────────────────────────────────────────────────────────────


def test_starting_a_screening_returns_the_greeting(client: TestClient) -> None:
    response = client.post("/api/screenings", json={})
    assert response.status_code == 201
    body = response.json()
    assert UUID(body["screeningId"])
    assert body == {
        "screeningId": body["screeningId"],
        "reply": "greeting[es]",
        "stage": "consent",
        "outcome": None,
        "erased": False,
    }


def test_a_screening_can_start_in_english(client: TestClient) -> None:
    assert client.post("/api/screenings", json={"language": "en"}).json()["reply"] == (
        "greeting[en]"
    )


def test_the_guessed_country_comes_back_with_the_conversation(client: TestClient) -> None:
    screening_id = start(client, language="en", country="MX")
    body = client.get(f"/api/screenings/{screening_id}").json()
    assert (body["language"], body["country"]) == ("en", "MX")
    assert client.get(f"/api/screenings/{start(client)}").json()["country"] is None


def test_an_unsupported_language_is_rejected(client: TestClient) -> None:
    assert client.post("/api/screenings", json={"language": "fr"}).status_code == 422


# ── messages ─────────────────────────────────────────────────────────────────────────────────


def test_a_message_gets_the_agents_reply_and_the_new_stage(
    client: TestClient, screening_app: ScreeningApp
) -> None:
    screening_id = start(client)
    screening_app.extractor.next = extraction(gives_consent=True)

    response = client.post(f"/api/screenings/{screening_id}/messages", json={"text": "¡sí!"})

    assert response.status_code == 200
    assert response.json() == {
        "screeningId": screening_id,
        "reply": "reply[es]: Ask",
        "stage": "location",
        "outcome": None,
        "erased": False,
    }
    stored = screening_app.stored(ScreeningId(UUID(screening_id)))
    assert stored.transcript[1].text == "¡sí!"


def test_the_outcome_is_reported_when_the_screening_ends(
    client: TestClient, screening_app: ScreeningApp
) -> None:
    screening_id = start(client)
    screening_app.extractor.next = extraction(wants_to_stop=True)
    body = client.post(f"/api/screenings/{screening_id}/messages", json={"text": "adiós"}).json()
    assert body["outcome"] == "opted_out"


@pytest.mark.parametrize(
    "body",
    [{}, {"text": ""}, {"text": "x" * (MAX_MESSAGE_CHARS + 1)}, {"text": "hola", "extra": 1}],
    ids=["missing", "empty", "too long", "unknown field"],
)
def test_malformed_messages_are_rejected(client: TestClient, body: dict[str, object]) -> None:
    screening_id = start(client)
    assert client.post(f"/api/screenings/{screening_id}/messages", json=body).status_code == 422


def test_a_message_to_an_unknown_screening_is_not_found(client: TestClient) -> None:
    response = client.post(f"/api/screenings/{UUID(int=404)}/messages", json={"text": "hola"})
    assert response.status_code == 404


async def test_the_conversation_so_far_includes_nudges(
    client: TestClient, screening_app: ScreeningApp
) -> None:
    screening_id = start(client)
    screening_app.extractor.next = extraction(gives_consent=True)
    client.post(f"/api/screenings/{screening_id}/messages", json={"text": "¡sí!"})
    screening_app.clock.advance(timedelta(hours=3))
    await screening_app.send_due_nudges.execute()

    response = client.get(f"/api/screenings/{screening_id}")

    assert response.status_code == 200
    body = response.json()
    assert (body["stage"], body["outcome"], body["language"]) == ("location", None, "es")
    assert [(m["role"], m["text"]) for m in body["messages"]][1:] == [
        ("applicant", "¡sí!"),
        ("agent", "reply[es]: Ask"),
        ("agent", "nudge 1[es]"),
    ]
    assert body["messages"][0]["sentAt"].startswith("20")


def test_an_unknown_conversation_is_not_found(client: TestClient) -> None:
    assert client.get(f"/api/screenings/{UUID(int=404)}").status_code == 404


def test_a_message_after_erasure_is_a_conflict(client: TestClient) -> None:
    screening_id = start(client)
    assert client.delete(f"/api/screenings/{screening_id}/personal-data").status_code == 204
    response = client.post(f"/api/screenings/{screening_id}/messages", json={"text": "hola"})
    assert response.status_code == 409
    assert response.json() == {"detail": "the screening has ended"}


def test_a_concurrent_change_is_a_conflict(screening_app: ScreeningApp) -> None:
    class Racing:
        def execute(self, message: ApplicantMessage) -> AgentReplyResult:
            raise ConcurrentUpdate(message.screening_id)

    racing = replace(wired(screening_app), handle_message=Racing())
    with chat_api(racing) as client:
        response = client.post(f"/api/screenings/{UUID(int=1)}/messages", json={"text": "hola"})
    assert response.status_code == 409


# ── erasure ──────────────────────────────────────────────────────────────────────────────────


async def test_erasure_deletes_the_personal_data(
    client: TestClient, screening_app: ScreeningApp
) -> None:
    screening_id = await qualify(screening_app)
    assert client.delete(f"/api/screenings/{screening_id}/personal-data").status_code == 204
    stored = screening_app.stored(screening_id)
    assert stored.answers == {}
    assert {m.text for m in stored.transcript} == {ERASED_TEXT}
    assert screening_app.store.candidates == {}


def test_erasing_an_unknown_screening_is_not_found(client: TestClient) -> None:
    assert client.delete(f"/api/screenings/{UUID(int=404)}/personal-data").status_code == 404


# ── the real app ─────────────────────────────────────────────────────────────────────────────


def test_the_app_publishes_the_chat_api_in_its_schema(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    operations = {
        op["operationId"] for path in app.openapi()["paths"].values() for op in path.values()
    }
    assert {
        "startScreening",
        "getConversation",
        "sendApplicantMessage",
        "eraseApplicantData",
        "sendVoiceMessage",
        "getMessageSpeech",
        "getVoiceSupport",
    } <= operations


# ── voice ────────────────────────────────────────────────────────────────────────────────────


def send_voice(client: TestClient, screening_id: str, audio: bytes) -> httpx2.Response:
    return client.post(
        f"/api/screenings/{screening_id}/voice-messages",
        content=audio,
        headers={"Content-Type": "audio/wav"},
    )


def test_a_voice_message_returns_what_was_heard_and_the_reply(
    client: TestClient, screening_app: ScreeningApp
) -> None:
    screening_id = start(client)
    screening_app.speech_to_text.heard = "Sí, acepto."
    screening_app.extractor.next = extraction(gives_consent=True)

    response = send_voice(client, screening_id, wav())

    assert response.status_code == 200
    body = response.json()
    assert body["transcript"] == "Sí, acepto."
    assert body["turn"]["reply"] == "reply[es]: Ask"
    assert body["turn"]["stage"] == "location"


def test_a_voice_message_with_no_words_is_unprocessable(
    client: TestClient, screening_app: ScreeningApp
) -> None:
    screening_app.speech_to_text.heard = ""
    response = send_voice(client, start(client), wav())
    assert response.status_code == 422
    assert response.json()["detail"] == "no words heard"


def test_an_overlong_voice_message_is_refused(client: TestClient) -> None:
    response = send_voice(client, start(client), bytes(MAX_VOICE_BYTES + 1))
    assert response.status_code == 413


def test_an_agent_message_can_be_listened_to(client: TestClient) -> None:
    screening_id = start(client)
    response = client.get(f"/api/screenings/{screening_id}/messages/0/speech")
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"es/None: ")


def test_an_applicants_message_cannot_be_listened_to(
    client: TestClient, screening_app: ScreeningApp
) -> None:
    screening_id = start(client)
    screening_app.extractor.next = extraction(gives_consent=True)
    client.post(f"/api/screenings/{screening_id}/messages", json={"text": "sí"})
    assert client.get(f"/api/screenings/{screening_id}/messages/1/speech").status_code == 404


def test_voice_support_follows_what_is_installed(screening_app: ScreeningApp) -> None:
    with chat_api(wired(screening_app)) as client:
        assert client.get("/api/voice").json() == {"speechToText": True, "textToSpeech": True}
    without = replace(wired(screening_app), spoken_message=None, speak=None)
    with chat_api(without) as client:
        assert client.get("/api/voice").json() == {"speechToText": False, "textToSpeech": False}
        screening_id = start(client)
        assert send_voice(client, screening_id, wav()).status_code == 503
        speech = client.get(f"/api/screenings/{screening_id}/messages/0/speech")
        assert speech.status_code == 503


def test_without_an_llm_key_the_chat_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(create_app(_settings(tmp_path))) as client:
        response = client.post("/api/screenings", json={})
    assert response.status_code == 503
    assert "no LLM" in response.json()["detail"]


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url="sqlite://",
        dbos_system_database_url=f"sqlite:///{tmp_path / 'dbos.sqlite'}",
    )

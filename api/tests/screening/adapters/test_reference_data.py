"""Service areas, FAQ, message templates, and the system clock and ids.

The directory, FAQ and templates are tested against the shipped data files, so a broken edit to
``api/data`` fails here rather than in a conversation.
"""

from datetime import UTC
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from sazon.platform.settings import Settings
from sazon.screening.adapters.outbound.knowledge import FaqConfig, YamlKnowledgeBase
from sazon.screening.adapters.outbound.message_templates import (
    TemplatesConfig,
    YamlMessageTemplates,
)
from sazon.screening.adapters.outbound.messaging import WebChatMessenger
from sazon.screening.adapters.outbound.service_areas import (
    ServiceAreasConfig,
    YamlServiceAreaDirectory,
)
from sazon.screening.adapters.outbound.system import SystemClock, Uuid7Ids
from sazon.screening.adapters.outbound.text_matching import fold
from sazon.screening.domain.values import Country, Location
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

DATA = Settings().data_dir

MADRID = Location("Madrid", served=True, country=Country.SPAIN)
VALLECAS = Location("Madrid", served=True, country=Country.SPAIN, zone="Vallecas")
CDMX = Location("Ciudad de México", served=True, country=Country.MEXICO)
ROMA = Location("Ciudad de México", served=True, country=Country.MEXICO, zone="Roma")


@pytest.fixture(scope="module")
def directory() -> YamlServiceAreaDirectory:
    return YamlServiceAreaDirectory.from_file(DATA / "service_areas.yaml")


# ── matching ─────────────────────────────────────────────────────────────────────────────────


def test_folding_ignores_case_accents_and_punctuation() -> None:
    assert fold("  ¡Ciudad de MÉXICO! ") == "ciudad de mexico"
    assert fold("Gràcia") == "gracia"


# ── service areas ────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Madrid", MADRID),
        ("vallecas", VALLECAS),
        ("CDMX", CDMX),
        ("DF", CDMX),
        ("ciudad de mexico", CDMX),
        ("Roma, Ciudad de México", ROMA),
        ("en Madrid", MADRID),
        ("vivo en Vallecas, Madrid", VALLECAS),
        ("Barcelna", Location("Barcelona", served=True, country=Country.SPAIN)),
    ],
)
def test_served_places_resolve(
    directory: YamlServiceAreaDirectory, said: str, expected: Location
) -> None:
    assert directory.resolve(said) == expected


@pytest.mark.parametrize(
    ("said", "country"), [("Bilbao", Country.SPAIN), ("Cancún", Country.MEXICO), ("Lisboa", None)]
)
def test_places_we_know_but_dont_serve_are_not_served(
    directory: YamlServiceAreaDirectory, said: str, country: Country | None
) -> None:
    location = directory.resolve(said)
    assert location is not None
    assert not location.served
    assert location.country is country


@pytest.mark.parametrize("said", ["Narnia", "", "Sevilla o Madrid", "DX"])
def test_unknown_or_ambiguous_places_are_asked_again(
    directory: YamlServiceAreaDirectory, said: str
) -> None:
    assert directory.resolve(said) is None


def test_a_zone_shared_by_two_cities_needs_its_city() -> None:
    config = ServiceAreasConfig.model_validate(
        {
            "default_timezone": "Europe/Madrid",
            "countries": {
                "ES": {
                    "timezone": "Europe/Madrid",
                    "cities": {"Madrid": {"zones": ["Centro"]}, "Valencia": {"zones": ["Centro"]}},
                }
            },
        }
    )
    directory = YamlServiceAreaDirectory(config)
    assert directory.resolve("Centro") is None
    centro = directory.resolve("Centro, Valencia")
    assert centro == Location("Valencia", served=True, country=Country.SPAIN, zone="Centro")


def test_time_zones_come_from_the_city_or_its_country(
    directory: YamlServiceAreaDirectory,
) -> None:
    assert directory.timezone_of(VALLECAS) == ZoneInfo("Europe/Madrid")
    assert directory.timezone_of(ROMA) == ZoneInfo("America/Mexico_City")
    monterrey = directory.resolve("Monterrey")
    assert directory.timezone_of(monterrey) == ZoneInfo("America/Monterrey")
    assert directory.timezone_of(None) == ZoneInfo("Europe/Madrid")
    # Before they say where they are: the country guessed when the chat started.
    assert directory.timezone_of(None, Country.MEXICO) == ZoneInfo("America/Mexico_City")
    assert directory.timezone_of(ROMA, Country.SPAIN) == ZoneInfo("America/Mexico_City")
    assert directory.timezone_of(directory.resolve("Lisboa")) == ZoneInfo("Europe/Madrid")


def test_a_malformed_service_areas_file_fails_on_load() -> None:
    with pytest.raises(ValidationError):
        ServiceAreasConfig.model_validate({"default_timezone": "UTC", "countries": {"FR": {}}})


# ── FAQ ──────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def faq() -> YamlKnowledgeBase:
    return YamlKnowledgeBase.from_file(DATA / "faq.yaml")


@pytest.mark.parametrize(
    ("question", "starts"),
    [
        ("¿Cuánto pagáis?", "El pago"),
        ("how much is the pay?", "El pago"),
        ("cuanto se cobra x hora", "El pago"),
        ("¿necesito moto propia?", "Los detalles del vehículo"),
        ("¿cuándo me llaman para la entrevista?", "Si completas"),
    ],
)
def test_questions_get_the_approved_answer(
    faq: YamlKnowledgeBase, question: str, starts: str
) -> None:
    answer = faq.answer(question)
    assert answer is not None
    assert answer.startswith(starts)


@pytest.mark.parametrize("question", ["¿qué tiempo hace?", "", "do you like football?"])
def test_questions_without_an_approved_answer_get_none(
    faq: YamlKnowledgeBase, question: str
) -> None:
    assert faq.answer(question) is None


def test_the_topic_with_the_most_hits_wins() -> None:
    faq = YamlKnowledgeBase(
        FaqConfig.model_validate(
            {
                "entries": [
                    {"topic": "pay", "keywords": ["pago"], "answer": "pay"},
                    {"topic": "hours", "keywords": ["horas", "turnos"], "answer": "hours"},
                ]
            }
        )
    )
    assert faq.answer("pago por horas y turnos") == "hours"


# ── message templates ────────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def templates() -> YamlMessageTemplates:
    return YamlMessageTemplates.from_file(
        DATA / "message_templates.yaml", privacy_url="https://example.test/privacy"
    )


@pytest.mark.parametrize("language", list(Language))
def test_the_greeting_discloses_the_ai_and_asks_for_consent(
    templates: YamlMessageTemplates, language: Language
) -> None:
    greeting = templates.greeting(language)
    assert "Sofía" in greeting
    assert ("automática" if language is Language.SPANISH else "automated") in greeting
    assert greeting.endswith("https://example.test/privacy")
    assert greeting.count("?") == 1  # the consent question, and nothing else to answer
    assert len(greeting.removesuffix("https://example.test/privacy")) < 250


def test_there_is_a_nudge_for_each_number_the_policy_uses(
    templates: YamlMessageTemplates,
) -> None:
    for number in (1, 2):
        assert templates.nudge(number, Language.ENGLISH)
    assert templates.agent_unavailable(Language.SPANISH).startswith("Perdona")


@pytest.mark.parametrize(
    "broken",
    [
        {"greeting": {"es": "hola"}, "nudges": {}, "agent_unavailable": {"es": "x", "en": "x"}},
        {
            "greeting": {"es": "hola", "en": "hi"},
            "nudges": {2: {"es": "x", "en": "x"}},
            "agent_unavailable": {"es": "x", "en": "x"},
        },
    ],
    ids=["missing language", "nudge numbering"],
)
def test_incomplete_templates_fail_on_load(broken: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TemplatesConfig.model_validate(broken)


# ── system ───────────────────────────────────────────────────────────────────────────────────


def test_the_clock_is_aware_utc() -> None:
    assert SystemClock().now().tzinfo is UTC


def test_ids_are_unique_and_time_ordered() -> None:
    ids = [Uuid7Ids().new_screening_id() for _ in range(100)]
    assert len(set(ids)) == 100
    assert ids == sorted(ids)
    assert all(i.version == 7 for i in ids)


async def test_the_web_chat_messenger_sends_nothing_itself() -> None:
    await WebChatMessenger().send(ScreeningId(Uuid7Ids().new_screening_id()), "¿sigues ahí?")


def test_settings_point_at_the_shipped_data() -> None:
    assert {p.name for p in Path(DATA).iterdir()} >= {
        "service_areas.yaml",
        "faq.yaml",
        "message_templates.yaml",
    }

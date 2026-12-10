"""The demo applicants: who they are, how each screening ends, and what they write.

Everything is drawn from one seeded random generator, so every run produces the same people.
Messages are written the way applicants write them (Spain, Mexico and English), and each comes
with the reading the extraction model would give it, so the real use cases can apply it.
"""

import random
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Literal

from sazon.screening.application.dto import (
    AvailabilityProposal,
    ExperienceProposal,
    Extraction,
    LicenceProposal,
    LocationProposal,
    NameProposal,
    PlatformsProposal,
    Proposal,
    ProposedAnswer,
    ScheduleProposal,
    StartDateProposal,
)
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.flow import (
    Ask,
    AskConsent,
    AskPlatforms,
    Clarify,
    ConfirmRecap,
    NextAction,
)
from sazon.screening.domain.values import AvailabilityOption, Confidence, Shift
from sazon.shared_kernel.language import Language

type Ending = Literal[
    "qualified",
    "no_licence",
    "outside_area",
    "abandoned",
    "opted_out",
    "wants_human",
    "in_progress",
]
type Region = Literal["es", "mx", "en"]
REGIONS: tuple[Region, ...] = ("es", "mx", "en")

# How the demo's screenings end. Drop-offs sit mostly mid-screening, where they do in practice.
ENDINGS: tuple[tuple[Ending, int], ...] = (
    ("qualified", 34),
    ("no_licence", 5),
    ("outside_area", 4),
    ("abandoned", 10),
    ("opted_out", 3),
    ("wants_human", 2),
    ("in_progress", 4),
)
STOPS = (
    Criterion.FULL_NAME,
    Criterion.LOCATION,
    Criterion.LOCATION,
    Criterion.AVAILABILITY,
    Criterion.SCHEDULE,
    Criterion.EXPERIENCE,
    Criterion.EXPERIENCE,
    Criterion.START_DATE,
)

FIRST = {
    "es": ["Lucía", "Javier", "Carmen", "Sergio", "Marta", "Pablo", "Elena", "Raúl", "Nuria",
           "Adrián", "Irene", "Álvaro", "Paula", "Hugo", "Sara", "Iván", "Noelia", "Rubén"],
    "mx": ["Daniela", "José Luis", "Fernanda", "Alejandro", "Guadalupe", "Diego", "Ximena",
           "Ricardo", "Mariana", "Emilio", "Valeria", "Arturo"],
    "en": ["James", "Priya", "Tom", "Amara", "Liam", "Chloe"],
}  # fmt: skip
LAST = {
    "es": ["García", "Fernández", "López", "Martín", "Sánchez", "Romero", "Navarro", "Torres",
           "Domínguez", "Vázquez", "Ramos", "Gil", "Serrano", "Molina", "Ortega", "Delgado"],
    "mx": ["Hernández", "Ramírez", "Flores", "Morales", "Ortiz", "Cruz", "Reyes", "Mendoza",
           "Aguilar", "Castillo", "Vega", "Rojas"],
    "en": ["Wilson", "Shah", "Brennan", "Okafor", "Walsh", "Turner"],
}  # fmt: skip
PLACES = {
    "es": [("Madrid", "Vallecas"), ("Madrid", "Chamberí"), ("Madrid", "Carabanchel"),
           ("Madrid", "Tetuán"), ("Madrid", "Usera"), ("Madrid", None), ("Barcelona", "Gràcia"),
           ("Barcelona", "Sants"), ("Barcelona", "Poblenou"), ("Valencia", "Ruzafa"),
           ("Valencia", "Benimaclet"), ("Sevilla", "Triana"), ("Málaga", "Teatinos")],
    "mx": [("Ciudad de México", "Roma"), ("Ciudad de México", "Narvarte"),
           ("Ciudad de México", "Coyoacán"), ("Ciudad de México", "Iztapalapa"),
           ("Guadalajara", "Providencia"), ("Guadalajara", "Chapalita"),
           ("Monterrey", "Cumbres"), ("Puebla", "Angelópolis")],
    "en": [("Madrid", "Chamberí"), ("Barcelona", "Gràcia"), ("Madrid", "Salamanca"),
           ("Málaga", "Teatinos")],
}  # fmt: skip
NOT_SERVED = {"es": ["Bilbao", "Zaragoza", "Murcia"], "mx": ["Querétaro", "Tijuana"],
              "en": ["Lisbon"]}  # fmt: skip
APPS = {
    "es": ["Glovo", "Uber Eats", "Just Eat", "Deliveroo"],
    "mx": ["Rappi", "DiDi Food", "Uber Eats"],
    "en": ["Deliveroo", "Uber Eats", "Glovo"],
}
AVAILABILITY = [AvailabilityOption.FULL_TIME] * 3 + [
    AvailabilityOption.PART_TIME,
    AvailabilityOption.PART_TIME,
    AvailabilityOption.WEEKENDS,
]
SHIFTS = [Shift.EVENING, Shift.EVENING, Shift.AFTERNOON, Shift.MORNING, Shift.FLEXIBLE]


@dataclass(frozen=True, slots=True, kw_only=True)
class Applicant:
    first: str
    last: str
    region: Region
    city: str
    zone: str | None
    has_licence: bool
    availability: frozenset[AvailabilityOption]
    shifts: frozenset[Shift]
    years: float
    platforms: tuple[str, ...]
    apps_in_first_answer: bool  # or only when asked which apps
    starts_in_days: int
    ending: Ending
    stops_at: Criterion | None  # the question they go quiet at (abandoned, in progress)
    nudged_back: Criterion | None  # the question they go quiet at, then answer after a nudge
    unsure: frozenset[Criterion]  # answers the model would mark as interpreted
    started_at: datetime

    @property
    def full_name(self) -> str:
        return f"{self.first} {self.last}"

    @property
    def language(self) -> Language:
        return Language.ENGLISH if self.region == "en" else Language.SPANISH

    def start_date(self) -> date:
        return (self.started_at + timedelta(days=self.starts_in_days)).date()


def applicants(now: datetime, *, seed: int = 7) -> list[Applicant]:
    """The demo applicants, oldest screening first, started over the three weeks before now."""
    rng = random.Random(seed)
    endings = [ending for ending, n in ENDINGS for _ in range(n)]
    rng.shuffle(endings)
    people: list[Applicant] = []
    used: set[str] = set()
    for ending in endings:
        region = rng.choices(REGIONS, weights=[6, 4, 1])[0]
        first, last = _name(rng, region, used)
        city, zone = rng.choice(PLACES[region])
        if ending == "outside_area":
            city, zone = rng.choice(NOT_SERVED[region]), None
        years = rng.choice([0, 0, 0.5, 1, 1, 2, 2, 3, 4, 6])
        apps = APPS[region]
        platforms = tuple(sorted(rng.sample(apps, k=rng.randint(1, 2)))) if years else ()
        started_at = _start(rng, now, ending)
        people.append(
            Applicant(
                first=first,
                last=last,
                region=region,
                city=city,
                zone=zone,
                has_licence=ending != "no_licence",
                availability=frozenset({rng.choice(AVAILABILITY)}),
                shifts=frozenset(rng.sample(SHIFTS, k=rng.choice([1, 1, 2]))),
                years=years,
                platforms=platforms,
                apps_in_first_answer=rng.random() < 0.6,
                starts_in_days=rng.choice([1, 2, 3, 7, 7, 14]),
                ending=ending,
                stops_at=rng.choice(STOPS) if ending in ("abandoned", "in_progress") else None,
                nudged_back=(
                    rng.choice(STOPS[1:]) if ending == "qualified" and rng.random() < 0.2 else None
                ),
                unsure=frozenset(
                    {rng.choice([Criterion.AVAILABILITY, Criterion.START_DATE, Criterion.LOCATION])}
                )
                if ending == "qualified" and rng.random() < 0.15
                else frozenset(),
                started_at=started_at,
            )
        )
    return sorted(people, key=lambda a: a.started_at)


def _name(rng: random.Random, region: Region, used: set[str]) -> tuple[str, str]:
    while True:
        first = rng.choice(FIRST[region])
        # Spanish and Mexican names carry two surnames, never the same one twice.
        last = " ".join(rng.sample(LAST[region], k=1 if region == "en" else 2))
        if f"{first} {last}" not in used:
            used.add(f"{first} {last}")
            return first, last


def _start(rng: random.Random, now: datetime, ending: Ending) -> datetime:
    """Daytime starts; drop-offs at least four days ago, so their nudges and abandonment have
    happened by now, and open screenings in the last few hours."""
    if ending == "in_progress":
        return now - timedelta(minutes=rng.randint(30, 300))
    earliest = 4 if ending == "abandoned" else 1
    day = (now - timedelta(days=rng.randint(earliest, 21))).replace(
        hour=rng.randint(8, 19), minute=rng.randint(0, 59), second=0, microsecond=0
    )
    return min(day, now - timedelta(days=earliest))


# ── what they write ────────────────────────────────────────────────────────────────────────

AVAILABILITY_TEXT = {
    "es": {"full_time": "Jornada completa", "part_time": "Media jornada",
           "weekends": "Solo fines de semana"},
    "mx": {"full_time": "Tiempo completo", "part_time": "Medio tiempo",
           "weekends": "Nada más fines de semana"},
    "en": {"full_time": "Full time", "part_time": "Part time", "weekends": "Weekends only"},
}  # fmt: skip
SHIFT_TEXT = {
    "es": {"morning": "mañanas", "afternoon": "tardes", "evening": "noches",
           "flexible": "me adapto a cualquiera"},
    "mx": {"morning": "en la mañana", "afternoon": "en la tarde", "evening": "en la noche",
           "flexible": "el que sea, soy flexible"},
    "en": {"morning": "mornings", "afternoon": "afternoons", "evening": "evenings",
           "flexible": "any, I'm flexible"},
}  # fmt: skip
WEEKDAYS = {
    "es": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
}
HEDGE = {"es": "Creo que ", "mx": "Pues creo que ", "en": "I think "}


def message(applicant: Applicant, action: NextAction) -> tuple[str, Extraction]:
    """What the applicant writes in answer to ``action``, and how the extractor reads it."""
    a, r, lang = applicant, applicant.region, applicant.language
    match action:
        case AskConsent():
            if a.ending == "opted_out":
                text = {
                    "es": "No, prefiero que no guardéis mis datos",
                    "mx": "No, gracias, prefiero que no",
                    "en": "No thanks, I'd rather not",
                }[r]
                return text, Extraction(written_in=lang, gives_consent=False)
            text = {"es": "Sí, acepto", "mx": "Sí, claro, acepto", "en": "Yes, that's fine"}[r]
            return text, Extraction(written_in=lang, gives_consent=True)
        case Ask(criterion=Criterion.FULL_NAME):
            text = {"es": f"Me llamo {a.full_name}", "mx": f"Soy {a.full_name}",
                    "en": f"I'm {a.full_name}"}[r]  # fmt: skip
            return _answer(a, text, NameProposal(a.full_name), Criterion.FULL_NAME)
        case Ask(criterion=Criterion.DRIVERS_LICENCE) if a.ending == "wants_human":
            text = {"es": "Antes de seguir, ¿puedo hablar con una persona de RRHH?",
                    "mx": "¿Me puede atender una persona, por favor?",
                    "en": "Could I speak to a person from the team first?"}[r]  # fmt: skip
            return text, Extraction(written_in=lang, wants_human=True)
        case Ask(criterion=Criterion.DRIVERS_LICENCE):
            if a.has_licence:
                text = {"es": "Sí, tengo el B desde hace años", "mx": "Sí, tengo licencia vigente",
                        "en": "Yes, a full licence"}[r]  # fmt: skip
            else:
                text = {"es": "No, me lo estoy sacando ahora", "mx": "No, todavía no tengo",
                        "en": "Not yet, I'm still learning"}[r]  # fmt: skip
            return _answer(a, text, LicenceProposal(a.has_licence), Criterion.DRIVERS_LICENCE)
        case Ask(criterion=Criterion.LOCATION):
            place = a.zone or a.city
            text = {"es": f"Vivo en {place}", "mx": f"Por {place}", "en": f"In {place}"}[r]
            if a.zone and r == "mx":
                text = f"En {a.city}, por la {a.zone}" if a.zone == "Roma" else f"En {a.zone}"
            return _answer(a, text, LocationProposal(place), Criterion.LOCATION)
        case Ask(criterion=Criterion.AVAILABILITY):
            text = ", ".join(AVAILABILITY_TEXT[r][o] for o in sorted(a.availability))
            return _answer(a, text, AvailabilityProposal(a.availability), Criterion.AVAILABILITY)
        case Ask(criterion=Criterion.SCHEDULE):
            joiner = " and " if r == "en" else " y "
            text = joiner.join(SHIFT_TEXT[r][s] for s in sorted(a.shifts))
            text = text[0].upper() + text[1:]
            return _answer(a, text, ScheduleProposal(a.shifts), Criterion.SCHEDULE)
        case Ask(criterion=Criterion.EXPERIENCE):
            mentions_apps = a.apps_in_first_answer or not a.platforms
            text = _experience_text(a, with_apps=mentions_apps)
            proposal = ExperienceProposal(a.years, a.platforms if mentions_apps else None)
            return _answer(a, text, proposal, Criterion.EXPERIENCE)
        case AskPlatforms():
            text = " y ".join(a.platforms) if r != "en" else " and ".join(a.platforms)
            return text, Extraction(written_in=lang, platforms=PlatformsProposal(a.platforms, text))
        case Ask(criterion=Criterion.START_DATE):
            on = a.start_date()
            day_name = WEEKDAYS["en" if r == "en" else "es"][on.weekday()]
            text = {"es": f"Puedo empezar el {day_name} {on.day}",
                    "mx": f"Desde el {day_name} {on.day}",
                    "en": f"From {day_name} the {on.day}th"}[r]  # fmt: skip
            return _answer(a, text, StartDateProposal(on), Criterion.START_DATE)
        case Clarify(criterion=criterion):  # asked again: this time they're clear
            return message(replace(a, unsure=frozenset()), Ask(criterion))
        case ConfirmRecap():
            text = {"es": "Sí, todo correcto", "mx": "Sí, todo bien, gracias",
                    "en": "Yes, all correct"}[r]  # fmt: skip
            return text, Extraction(written_in=lang, confirms_recap=True)
        case _:
            msg = f"the demo script has no answer to {action}"
            raise ValueError(msg)


def _experience_text(a: Applicant, *, with_apps: bool) -> str:
    r = a.region
    if a.years == 0:
        return {"es": "Nunca he trabajado de repartidor", "mx": "No, nunca he repartido",
                "en": "None, this would be my first delivery job"}[r]  # fmt: skip
    years = {0.5: {"es": "Unos seis meses", "mx": "Como seis meses", "en": "About six months"}}
    if a.years in years:
        lead = years[a.years][r]
    else:
        n = int(a.years)
        lead = (
            f"{n} {'year' if n == 1 else 'years'}"
            if r == "en"
            else f"{n} {'año' if n == 1 else 'años'}"
        )
    if not with_apps:
        return lead
    apps = " y ".join(a.platforms) if r != "en" else " and ".join(a.platforms)
    return f"{lead} con {apps}" if r != "en" else f"{lead} with {apps}"


def _answer(
    a: Applicant, text: str, proposal: Proposal, criterion: Criterion
) -> tuple[str, Extraction]:
    unsure = criterion in a.unsure
    if unsure:
        text = HEDGE[a.region] + text[0].lower() + text[1:]
    answer = ProposedAnswer(proposal, text, Confidence.LOW if unsure else Confidence.HIGH)
    return text, Extraction(written_in=a.language, answers=(answer,))

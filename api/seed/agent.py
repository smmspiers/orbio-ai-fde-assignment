"""Stand-ins for the three LLM calls, so seeding needs no API key and costs nothing.

The extractor hands back the reading the script prepared for each message; the reply writer and
summariser write plain, fixed wording from what the code decided. Everything else (the flow,
validation, the service-area directory, persistence, the candidate pipeline) is the real thing.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from sazon.screening.application.dto import Extraction, ExtractionContext, ReplyContext
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.flow import (
    Ask,
    AskConsent,
    AskPlatforms,
    Clarify,
    Close,
    ConfirmRecap,
    NextAction,
)
from sazon.screening.domain.outcome import OutcomeKind
from sazon.screening.domain.screening import Screening
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language
from seed.applicants import AVAILABILITY_TEXT, SHIFT_TEXT, Applicant

ES = Language.SPANISH

QUESTIONS: Mapping[Language, Mapping[Criterion, str]] = {
    Language.SPANISH: {
        Criterion.FULL_NAME: "¿Me dices tu nombre y apellidos?",
        Criterion.DRIVERS_LICENCE: "¿Tienes carnet de conducir vigente?",
        Criterion.LOCATION: "¿En qué ciudad o barrio te gustaría repartir?",
        Criterion.AVAILABILITY: "¿Qué disponibilidad tienes: jornada completa, media jornada "
        "o fines de semana?",
        Criterion.SCHEDULE: "¿Qué turnos prefieres: mañana, tarde, noche o flexible?",
        Criterion.EXPERIENCE: "¿Cuántos años de experiencia tienes en reparto?",
        Criterion.START_DATE: "¿Cuándo podrías empezar?",
    },
    Language.ENGLISH: {
        Criterion.FULL_NAME: "What's your full name?",
        Criterion.DRIVERS_LICENCE: "Do you have a valid driving licence?",
        Criterion.LOCATION: "Which city or neighbourhood would you like to deliver in?",
        Criterion.AVAILABILITY: "What's your availability: full time, part time or weekends?",
        Criterion.SCHEDULE: "Which shifts suit you: morning, afternoon, evening or flexible?",
        Criterion.EXPERIENCE: "How many years of delivery experience do you have?",
        Criterion.START_DATE: "When could you start?",
    },
}
ACK = {Language.SPANISH: "¡Gracias! ", Language.ENGLISH: "Thanks! "}
CLOSINGS = {
    (OutcomeKind.QUALIFIED, ES): "¡Genial, gracias! Un reclutador te escribirá pronto.",
    (OutcomeKind.QUALIFIED, Language.ENGLISH): "Great, thanks! A recruiter will be in touch soon.",
    (OutcomeKind.ESCALATED, ES): "Claro, un compañero del equipo te responderá por aquí.",
    (OutcomeKind.ESCALATED, Language.ENGLISH): "Of course, a colleague will reply here.",
    (OutcomeKind.OPTED_OUT, ES): "Entendido, no guardaremos tus datos ni te escribiremos más.",
    (
        OutcomeKind.OPTED_OUT,
        Language.ENGLISH,
    ): "Understood: we won't keep your data or write again.",
}
DISQUALIFIED = {
    ("no_licence", ES): "Para este puesto hace falta carnet; cuando lo tengas, vuelve a "
    "escribirnos.",
    ("no_licence", Language.ENGLISH): "This job needs a driving licence; do apply again once "
    "you have one.",
    ("outside_service_area", ES): "Por ahora no repartimos en tu zona, lo sentimos.",
    ("outside_service_area", Language.ENGLISH): "We don't deliver in your area yet, sorry.",
}


@dataclass
class ScriptedExtractor:
    """Returns the reading queued for the next message."""

    queued: list[Extraction] = field(default_factory=list)

    async def extract(self, context: ExtractionContext) -> Extraction:
        return self.queued.pop(0)


@dataclass
class PlainReplyWriter:
    """Fixed wording for each next action. Keeps the last one per screening for the driver."""

    applicants: dict[ScreeningId, Applicant] = field(default_factory=dict)
    next_actions: dict[ScreeningId, NextAction] = field(default_factory=dict)

    async def write(self, context: ReplyContext) -> str:
        self.next_actions[context.screening_id] = context.next_action
        lang = context.language
        match context.next_action:
            case Ask(criterion=criterion):
                return ACK[lang] + QUESTIONS[lang][criterion]
            case AskPlatforms():
                return (
                    "¿Con qué apps de reparto has trabajado?"
                    if lang is ES
                    else "Which delivery apps have you worked with?"
                )
            case Clarify(criterion=criterion):
                sorry = (
                    "Perdona, no te he entendido. " if lang is ES else "Sorry, I didn't get that. "
                )
                return sorry + QUESTIONS[lang][criterion]
            case ConfirmRecap():
                return self._recap(self.applicants[context.screening_id], lang)
            case Close(outcome=outcome) if outcome.kind is OutcomeKind.DISQUALIFIED:
                reason = outcome.disqualification_reason
                return DISQUALIFIED[(reason.value if reason else "no_licence", lang)]
            case Close(outcome=outcome):
                return CLOSINGS.get((outcome.kind, lang), "Gracias.")
            case AskConsent():
                return "¿Aceptas que guardemos tus respuestas?"

    @staticmethod
    def _recap(a: Applicant, lang: Language) -> str:
        texts = "en" if lang is Language.ENGLISH else "es"
        availability = AVAILABILITY_TEXT[texts][next(iter(a.availability))].lower()
        shifts = " y ".join(SHIFT_TEXT[texts][s] for s in sorted(a.shifts))
        place = f"{a.zone}, {a.city}" if a.zone else a.city
        if lang is Language.ENGLISH:
            return (
                f"So, {a.full_name}: {availability}, {shifts}, in {place}, starting "
                f"{a.start_date():%d %B}, with a licence. Is that all correct?"
            )
        return (
            f"Entonces, {a.full_name}: {availability}, {shifts}, en {place}, desde el "
            f"{a.start_date().day}, con carnet. ¿Está todo bien?"
        )


@dataclass
class PlainSummariser:
    """A recruiter-facing summary in Spanish, as the real summariser writes it."""

    applicants: dict[ScreeningId, Applicant]

    async def summarise(self, screening: Screening) -> str:
        a = self.applicants[screening.id]
        place = f"{a.zone} ({a.city})" if a.zone else a.city
        availability = AVAILABILITY_TEXT["es"][next(iter(a.availability))].lower()
        shifts = " y ".join(SHIFT_TEXT["es"][s] for s in sorted(a.shifts))
        if a.years == 0:
            experience = "No tiene experiencia previa en reparto."
        else:
            apps = f" con {' y '.join(a.platforms)}" if a.platforms else ""
            span = (
                "seis meses" if a.years < 1 else f"{a.years:g} {'año' if a.years == 1 else 'años'}"
            )
            experience = f"Tiene {span} de experiencia en reparto{apps}."
        unsure = " Conviene confirmar alguna respuesta que dio con dudas." if a.unsure else ""
        return (
            f"{a.full_name} busca {availability} ({shifts}) en {place} y tiene carnet vigente. "
            f"{experience} Puede empezar el {a.start_date():%d/%m}.{unsure}"
        )

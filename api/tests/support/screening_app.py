"""The Screening use cases wired to fakes, like bootstrap wires them to real adapters.

Each use case is held as its inbound port, so ty checks every implementation satisfies its port.
"""

from dataclasses import dataclass, field
from datetime import date

from sazon.screening.application.dto import (
    ApplicantMessage,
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
    StartScreeningRequest,
)
from sazon.screening.application.ports.inbound import (
    EraseApplicantDataPort,
    GetConversationPort,
    HandleApplicantMessagePort,
    HandleSpokenMessagePort,
    SendDueNudgesPort,
    SpeakAgentMessagePort,
    StartScreeningPort,
)
from sazon.screening.application.queries.get_conversation import GetConversation
from sazon.screening.application.use_cases.erase_applicant_data import EraseApplicantData
from sazon.screening.application.use_cases.handle_applicant_message import (
    HandleApplicantMessage,
)
from sazon.screening.application.use_cases.handle_spoken_message import HandleSpokenMessage
from sazon.screening.application.use_cases.send_due_nudges import SendDueNudges
from sazon.screening.application.use_cases.speak_agent_message import SpeakAgentMessage
from sazon.screening.application.use_cases.start_screening import StartScreening
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.screening import Screening
from sazon.screening.domain.values import (
    AvailabilityOption,
    Confidence,
    Country,
    Location,
    Shift,
)
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language
from support.fakes import (
    FakeDirectory,
    FakeKnowledge,
    FakeSpeechToText,
    FakeSummariser,
    FakeTemplates,
    FakeTextToSpeech,
    FakeUnitOfWork,
    FixedClock,
    InMemoryConversations,
    InMemoryPipeline,
    InMemoryScreenings,
    RecordingMessenger,
    RecordingReplyWriter,
    ScriptedExtractor,
    SequentialIds,
    Store,
)
from support.screening_builders import NOW

PLACES = {
    "vallecas": Location("Madrid", served=True, country=Country.SPAIN, zone="Vallecas"),
    "narvarte": Location("Ciudad de México", served=True, country=Country.MEXICO, zone="Narvarte"),
    "lisboa": Location("Lisboa", served=False),
}


@dataclass
class ScreeningApp:
    clock: FixedClock = field(default_factory=lambda: FixedClock(NOW))
    extractor: ScriptedExtractor = field(default_factory=ScriptedExtractor)
    reply_writer: RecordingReplyWriter = field(default_factory=RecordingReplyWriter)
    summariser: FakeSummariser = field(default_factory=FakeSummariser)
    messenger: RecordingMessenger = field(default_factory=RecordingMessenger)
    knowledge: FakeKnowledge = field(default_factory=FakeKnowledge)
    store: Store = field(default_factory=Store)
    speech_to_text: FakeSpeechToText = field(default_factory=FakeSpeechToText)

    def __post_init__(self) -> None:
        self.uow = FakeUnitOfWork(self.store)
        directory, templates = FakeDirectory(dict(PLACES)), FakeTemplates()
        self.screenings = InMemoryScreenings(self.store)
        self.candidates = InMemoryPipeline(self.store)
        self.start: StartScreeningPort = StartScreening(
            screenings=self.screenings, clock=self.clock, ids=SequentialIds(), templates=templates
        )
        self.handle: HandleApplicantMessagePort = HandleApplicantMessage(
            screenings=self.screenings,
            candidates=self.candidates,
            uow=self.uow,
            clock=self.clock,
            extractor=self.extractor,
            reply_writer=self.reply_writer,
            summariser=self.summariser,
            directory=directory,
            knowledge=self.knowledge,
            templates=templates,
        )
        self.send_due_nudges: SendDueNudgesPort = SendDueNudges(
            screenings=self.screenings,
            clock=self.clock,
            directory=directory,
            templates=templates,
            messenger=self.messenger,
        )
        self.erase: EraseApplicantDataPort = EraseApplicantData(
            screenings=self.screenings, candidates=self.candidates, uow=self.uow, clock=self.clock
        )
        self.conversation: GetConversationPort = GetConversation(
            conversations=InMemoryConversations(self.store)
        )
        self.spoken_message: HandleSpokenMessagePort = HandleSpokenMessage(
            speech_to_text=self.speech_to_text, messages=self.handle
        )
        self.speak: SpeakAgentMessagePort = SpeakAgentMessage(
            screenings=self.screenings, text_to_speech=FakeTextToSpeech()
        )

    async def new_screening(self) -> ScreeningId:
        return (await self.start.execute(StartScreeningRequest())).screening_id

    async def say(self, screening_id: ScreeningId, text: str) -> str:
        return (await self.handle.execute(ApplicantMessage(screening_id, text))).reply

    def stored(self, screening_id: ScreeningId) -> Screening:
        return self.store.screenings[screening_id]

    async def turn(self, screening_id: ScreeningId, text: str, extraction: Extraction) -> str:
        """One turn in which the extractor reads ``text`` as ``extraction``."""
        self.extractor.next = extraction
        return await self.say(screening_id, text)


def proposed(
    proposal: Proposal, raw_quote: str = "…", confidence: Confidence = Confidence.HIGH
) -> ProposedAnswer:
    return ProposedAnswer(proposal, raw_quote, confidence)


def extraction(
    *answers: ProposedAnswer,
    language: Language | None = Language.SPANISH,
    asks_for_language: Language | None = None,
    gives_consent: bool | None = None,
    not_understood: tuple[Criterion, ...] = (),
    confirms_recap: bool = False,
    question: str | None = None,
    wants_human: bool = False,
    wants_to_stop: bool = False,
    wants_data_deleted: bool = False,
    abusive: bool = False,
    platforms: PlatformsProposal | None = None,
) -> Extraction:
    """What the extractor read from one message; Spanish unless said otherwise."""
    return Extraction(
        written_in=language,
        asks_for_language=asks_for_language,
        gives_consent=gives_consent,
        answers=answers,
        platforms=platforms,
        not_understood=not_understood,
        confirms_recap=confirms_recap,
        question=question,
        wants_human=wants_human,
        wants_to_stop=wants_to_stop,
        wants_data_deleted=wants_data_deleted,
        abusive=abusive,
    )


EVERYTHING = extraction(
    proposed(NameProposal("Ana García"), "Ana García"),
    proposed(LicenceProposal(held=True), "sí"),
    proposed(LocationProposal("Vallecas"), "Vallecas"),
    proposed(AvailabilityProposal(frozenset({AvailabilityOption.FULL_TIME})), "completa"),
    proposed(ScheduleProposal(frozenset({Shift.EVENING})), "noches"),
    proposed(ExperienceProposal(2, ("glovo",)), "2 años en Glovo"),
    proposed(StartDateProposal(date(2026, 12, 14)), "el lunes"),
    gives_consent=True,
)


async def qualify(app: ScreeningApp) -> ScreeningId:
    screening_id = await app.new_screening()
    await app.turn(
        screening_id, "sí; Ana García, carnet sí, Vallecas, completa, noches…", EVERYTHING
    )
    await app.turn(screening_id, "sí, todo bien", extraction(confirms_recap=True))
    return screening_id

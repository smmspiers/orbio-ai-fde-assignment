"""Inbound ports: the use cases, as the inbound adapters (HTTP, scheduler, evals) see them.

Each port is implemented by the class of the same name without the ``Port`` suffix, in
``use_cases/`` (commands) or ``queries/`` (reads). Adapters depend on the port; ``bootstrap``
wires in the implementation.
"""

from typing import Protocol

from sazon.screening.application.dto import (
    AgentReplyResult,
    ApplicantMessage,
    NudgeReport,
    SpeechRequest,
    SpokenMessage,
    SpokenReplyResult,
    StartScreeningRequest,
)
from sazon.screening.application.queries.views import (
    ConversationView,
    ScreeningStatsView,
    StatsPeriod,
)
from sazon.shared_kernel.ids import ScreeningId


class StartScreeningPort(Protocol):
    async def execute(self, request: StartScreeningRequest) -> AgentReplyResult: ...


class HandleApplicantMessagePort(Protocol):
    async def execute(self, message: ApplicantMessage) -> AgentReplyResult: ...


class HandleSpokenMessagePort(Protocol):
    async def execute(self, message: SpokenMessage) -> SpokenReplyResult:
        """Raises ``UnreadableAudio`` or ``NothingHeard``, and whatever a typed message can."""
        ...


class SpeakAgentMessagePort(Protocol):
    async def execute(self, request: SpeechRequest) -> bytes:
        """A WAV. Raises ``ScreeningNotFound`` or ``NotAnAgentMessage``."""
        ...


class SendDueNudgesPort(Protocol):
    async def execute(self) -> NudgeReport: ...


class EraseApplicantDataPort(Protocol):
    async def execute(self, screening_id: ScreeningId) -> None: ...


class GetConversationPort(Protocol):
    async def execute(self, screening_id: ScreeningId) -> ConversationView:
        """Raises ``ScreeningNotFound``."""
        ...


class GetScreeningStatsPort(Protocol):
    async def execute(self, period: StatsPeriod | None = None) -> ScreeningStatsView: ...

"""StartScreening: open a screening and greet the applicant.

The greeting is a fixed template, not generated: it carries the AI disclosure and the consent
request, which must be worded exactly as approved.
"""

from sazon.screening.application.dto import AgentReplyResult, StartScreeningRequest
from sazon.screening.application.ports.outbound import (
    Clock,
    IdGenerator,
    MessageTemplates,
    ScreeningRepository,
)
from sazon.screening.domain.screening import Screening


class StartScreening:
    def __init__(
        self,
        *,
        screenings: ScreeningRepository,
        clock: Clock,
        ids: IdGenerator,
        templates: MessageTemplates,
    ) -> None:
        self._screenings = screenings
        self._clock = clock
        self._ids = ids
        self._templates = templates

    async def execute(self, request: StartScreeningRequest) -> AgentReplyResult:
        now = self._clock.now()
        screening_id = self._ids.new_screening_id()
        screening = Screening.start(
            screening_id, now=now, language=request.language, country=request.country
        )
        greeting = self._templates.greeting(request.language)
        screening.reply(greeting, now=now)
        await self._screenings.add(screening)
        return AgentReplyResult(screening.id, greeting, screening.current_stage, outcome=None)

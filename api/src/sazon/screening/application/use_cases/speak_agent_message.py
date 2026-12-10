"""SpeakAgentMessage: one of Sofía's messages, read aloud in the applicant's voice of Spanish.

Only the agent's own messages can be spoken, so the endpoint can't be used to voice arbitrary
text. Spanish applicants who are in Mexico hear a Mexican voice; everyone else in Spanish hears
one from Spain.
"""

from sazon.screening.application.dto import SpeechRequest, Voice
from sazon.screening.application.errors import NotAnAgentMessage
from sazon.screening.application.ports.outbound import ScreeningRepository, TextToSpeech
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.screening import Role
from sazon.screening.domain.values import Location


class SpeakAgentMessage:
    def __init__(self, *, screenings: ScreeningRepository, text_to_speech: TextToSpeech) -> None:
        self._screenings = screenings
        self._text_to_speech = text_to_speech

    async def execute(self, request: SpeechRequest) -> bytes:
        screening = await self._screenings.get(request.screening_id)
        transcript = screening.transcript
        if not 0 <= request.position < len(transcript):
            raise NotAnAgentMessage
        message = transcript[request.position]
        if message.role is not Role.AGENT:
            raise NotAnAgentMessage
        location = screening.answers.get(Criterion.LOCATION)
        country = (
            location.value.country if location and isinstance(location.value, Location) else None
        )
        return await self._text_to_speech.speak(message.text, Voice(message.language, country))

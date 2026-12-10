"""HandleSpokenMessage: a voice message becomes an ordinary turn.

Speech is only a way in. The recording is transcribed, and the transcript goes through the same
use case as a typed message, flagged as spoken so the extractor knows names may be misheard
("Lobo" for Glovo) and marks such readings unsure. The applicant sees the transcript in the chat,
and the recap shows only recorded values, so a mishearing can be caught before it reaches a
recruiter.
"""

from sazon.screening.application.dto import ApplicantMessage, SpokenMessage, SpokenReplyResult
from sazon.screening.application.errors import NothingHeard
from sazon.screening.application.ports.inbound import HandleApplicantMessagePort
from sazon.screening.application.ports.outbound import SpeechToText

MAX_TRANSCRIPT_CHARS = 2000  # a typed message's limit


class HandleSpokenMessage:
    def __init__(
        self, *, speech_to_text: SpeechToText, messages: HandleApplicantMessagePort
    ) -> None:
        self._speech_to_text = speech_to_text
        self._messages = messages

    async def execute(self, message: SpokenMessage) -> SpokenReplyResult:
        transcript = (await self._speech_to_text.transcribe(message.wav)).strip()
        if not transcript:
            raise NothingHeard
        transcript = transcript[:MAX_TRANSCRIPT_CHARS]
        turn = await self._messages.execute(
            ApplicantMessage(message.screening_id, transcript, spoken=True)
        )
        return SpokenReplyResult(transcript=transcript, turn=turn)

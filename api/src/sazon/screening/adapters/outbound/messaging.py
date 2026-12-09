"""``ApplicantMessenger`` for the web chat: the transcript is the delivery, so sending is a no-op.

A nudge is saved to the transcript by the use case; the chat shows it the next time the page
loads the conversation. The WhatsApp adapter will call the Business API here instead.
"""

import logging

from sazon.shared_kernel.ids import ScreeningId

log = logging.getLogger(__name__)


class WebChatMessenger:
    async def send(self, screening_id: ScreeningId, text: str) -> None:
        log.info("nudge for screening %s is in its transcript", screening_id)

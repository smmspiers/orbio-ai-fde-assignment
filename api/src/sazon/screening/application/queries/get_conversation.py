"""GetConversation: the applicant's chat as it stands, for reopening the page and for showing the
nudges the scheduler adds while the applicant is away."""

from sazon.screening.application.errors import ScreeningNotFound
from sazon.screening.application.ports.outbound import ConversationReadModel
from sazon.screening.application.queries.views import ConversationView
from sazon.shared_kernel.ids import ScreeningId


class GetConversation:
    def __init__(self, *, conversations: ConversationReadModel) -> None:
        self._conversations = conversations

    async def execute(self, screening_id: ScreeningId) -> ConversationView:
        view = await self._conversations.find(screening_id)
        if view is None:
            raise ScreeningNotFound(screening_id)
        return view

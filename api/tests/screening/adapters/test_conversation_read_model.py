"""The SQL conversation read model against a migrated SQLite database."""

from pathlib import Path
from uuid import UUID

from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.adapters.outbound.read_model.conversation import SqlConversationReadModel
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.screening import Role
from sazon.shared_kernel.ids import ScreeningId
from support.database import migrated_sessions
from support.screening_builders import NOW, new_screening


async def test_a_conversation_reads_back_in_order(tmp_path: Path) -> None:
    sessions = migrated_sessions(tmp_path)
    screening = new_screening()
    screening.reply("Hola, ¿aceptas?", now=NOW)
    screening.receive("sí", now=NOW)
    await SqlScreeningRepository(sessions).add(screening)

    view = await SqlConversationReadModel(sessions).find(screening.id)

    assert view is not None
    assert view.stage is Stage.FULL_NAME  # the builder has consent already
    assert view.outcome is None
    assert [(m.role, m.text) for m in view.messages] == [
        (Role.AGENT, "Hola, ¿aceptas?"),
        (Role.APPLICANT, "sí"),
    ]


async def test_an_unknown_screening_has_no_conversation(tmp_path: Path) -> None:
    model = SqlConversationReadModel(migrated_sessions(tmp_path))
    assert await model.find(ScreeningId(UUID(int=1))) is None

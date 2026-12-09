from sazon.screening.application.dto import StartScreeningRequest
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.screening import Role
from sazon.shared_kernel.language import Language
from support.screening_app import ScreeningApp


async def test_opens_a_screening_with_the_fixed_greeting() -> None:
    app = ScreeningApp()
    result = await app.start.execute(StartScreeningRequest(Language.ENGLISH))

    assert result.reply == "greeting[en]"
    assert result.stage is Stage.CONSENT
    stored = app.stored(result.screening_id)
    assert [(m.role, m.text) for m in stored.transcript] == [(Role.AGENT, "greeting[en]")]
    assert stored.language is Language.ENGLISH

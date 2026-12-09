from sazon.screening.domain.screening import ERASED_TEXT
from support.screening_app import ScreeningApp, qualify


async def test_erases_the_screening_and_its_candidate_together() -> None:
    app = ScreeningApp()
    screening_id = await qualify(app)
    assert screening_id in app.store.candidates

    await app.erase.execute(screening_id)

    stored = app.stored(screening_id)
    assert stored.erased_at is not None
    assert stored.answers == {}
    assert all(m.text == ERASED_TEXT for m in stored.transcript)
    assert screening_id not in app.store.candidates

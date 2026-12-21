import pytest
from scripts.test_skip_cooldown import deck  # noqa:F401
from database import alert_center as c
from database.models import User

@pytest.mark.asyncio
async def test_paused_alert(deck):
    db,_=deck
    user=await db.get(User,1)
    user.deactivated=True
    await db.commit()
    assert not await c.immediate(db,1,'messages')

def test_head():
    from database.migrations import ALEMBIC_SYNC_STATEMENT
    assert '065_academy_events' in ALEMBIC_SYNC_STATEMENT

"""Additional restrictions only: a missing row preserves legacy consent and visibility."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import case, exists, or_, select

from database.models import DiscoverySettings as Settings, User, Swipe, ModeEnum
from database.models import Profile, UserPrivacy


class NotReady(ValueError):
    pass

CHANNELS = {'dating': 'Знакомства', 'career': 'Карьера',
            'projects': 'Приглашения в проекты', 'employers': 'Работодатели'}
PERIODS = {'24h': '24 часа', '7d': '7 дней', 'indefinite': 'Без срока', 'resume': 'Возобновить'}


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    visible: StrictBool | None = None
    dating: StrictBool | None = None
    career: StrictBool | None = None
    projects: StrictBool | None = None
    employers: StrictBool | None = None
    pause: Literal['24h', '7d', 'indefinite', 'resume'] | None = None


def permitted(channel, uid=User.id):
    if channel == 'incoming':
        enabled = case((Swipe.mode == ModeEnum.career, Settings.career),
                       (Swipe.mode == ModeEnum.projects, Settings.projects), else_=Settings.dating)
    else:
        enabled = getattr(Settings, channel or 'dating')
    return ~exists().where(Settings.user_id == uid, or_(
        enabled.is_(False), Settings.indefinite.is_(True),
        Settings.until > datetime.now(timezone.utc))).correlate_except(Settings)


async def allowed(db, uid, channel):
    return await db.scalar(select(permitted(channel, uid)))


async def settings(db, uid, change=None):
    if change:
        # Serialize first writes and partial edits across clients.
        await db.scalar(select(User.id).where(User.id == uid).with_for_update())
    row = await db.get(Settings, uid, populate_existing=True)
    if change and change.visible is not None:
        profile = await db.scalar(select(Profile).where(Profile.user_id == uid).with_for_update().execution_options(populate_existing=True))
        if not profile:
            raise NotReady('Сначала заполните анкету.')
        if change.visible:
            hidden = await db.scalar(select(UserPrivacy.private_photos).where(UserPrivacy.user_id == uid)) or []
            photos = profile.photos or [profile.avatar_file_id]
            if not profile.is_complete or not photos[0] or photos[0] in hidden:
                raise NotReady('Заполните анкету и выберите открытое главное фото.')
        profile.is_visible = change.visible
    if change:
        if row is None:
            row = Settings(user_id=uid)
            db.add(row)
        for key in CHANNELS:
            value = getattr(change, key)
            if value is not None:
                setattr(row, key, value)
        if change.pause:
            row.indefinite = change.pause == 'indefinite'
            days = {'24h': 1, '7d': 7}.get(change.pause)
            row.until = datetime.now(timezone.utc) + timedelta(days=days) if days else None
        await db.commit()
        await db.refresh(row)
    until = row.until.replace(tzinfo=timezone.utc) if row and row.until else None
    if until and until <= datetime.now(timezone.utc):
        until = None
    visible = await db.scalar(select(Profile.is_visible).where(Profile.user_id == uid))
    return {'visible': bool(visible), **{key: getattr(row, key, True) for key in CHANNELS},
            'paused': bool(until or (row and row.indefinite)),
            'until': until.isoformat() if until else None}

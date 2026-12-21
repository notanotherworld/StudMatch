"""Personal text messages only. Replies reference the source, never a saved quote."""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from database.models import ChatMessage, Match


class Edit(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class Reaction(BaseModel):
    emoji: Literal['👍', '❤️', '😂', '🔥', '😢', '👏'] | None = Field(...)


DELETED = 'Сообщение удалено'
PATH = '/api/webapp/matches/{match_id}/messages/{message_id}'


def _messages(mid):
    return select(ChatMessage).where(ChatMessage.match_id == mid, ChatMessage.msg_type == 'text')


async def prepare(db, match_uuid, student_id, payload):
    # The send route already checks membership, blocks and message permissions.
    if not payload.reply_to_id:
        return {}
    target = await db.scalar(_messages(match_uuid).where(
        ChatMessage.id == payload.reply_to_id, ChatMessage.deleted_at.is_(None)
    ).with_for_update())
    if target is None:
        raise HTTPException(404, 'Исходное сообщение недоступно')
    return {'reply_to_id': target.id}


def _apply(msg, data, source):
    data.update(edited_at=msg.edited_at.isoformat() if msg.edited_at else None,
                deleted_at=msg.deleted_at.isoformat() if msg.deleted_at else None,
                reactions=msg.reactions or {}, reply=None, reply_to_id=None)
    if msg.deleted_at:
        data.update(text=DELETED, reactions={}, edited_at=None)
    elif msg.reply_to_id:
        data['reply_to_id'] = str(msg.reply_to_id)
        data['reply'] = {'text': DELETED if not source or source.deleted_at else source.text[:140]}


async def decorate(db, msg, data):
    source = None
    if msg.reply_to_id and not msg.deleted_at:
        source = await db.scalar(_messages(msg.match_id).where(ChatMessage.id == msg.reply_to_id))
    _apply(msg, data, source)


async def enrich(db, match_id, user_id, messages):
    if not messages:
        return
    items = {UUID(str(item['id'])): item for item in messages if item.get('msg_type', 'text') == 'text'}
    if not items:
        return
    query = _messages(UUID(str(match_id)))
    rows = {m.id: m for m in await db.scalars(query.where(ChatMessage.id.in_(items)))}
    missing = {m.reply_to_id for m in rows.values() if m.reply_to_id} - rows.keys()
    if missing:
        rows.update((m.id, m) for m in await db.scalars(query.where(ChatMessage.id.in_(missing))))
    for key, data in items.items():
        msg = rows.get(key)
        if msg:
            _apply(msg, data, rows.get(msg.reply_to_id))


def install(router):
    from web.routers import webapp as api

    async def change(match_id, message_id, student, db, payload):
        uid = student.id
        await api.check_webapp_rate_limit(uid, 'chat_action', limit=6, window_seconds=1.0)
        match = await db.get(Match, match_id)
        if not match or uid not in (match.user1_id, match.user2_id):
            raise HTTPException(403, 'Чат недоступен')
        peer = match.user2_id if uid == match.user1_id else match.user1_id
        if not await api.contact_allowed(db, uid, peer):
            raise HTTPException(403, 'Чат недоступен')
        if payload is not None:
            privacy = await api.get_or_create_user_privacy(db, peer)
            if privacy.message_permission == 'nobody' or (
                privacy.message_permission == 'verified_only' and not student.email_verified
            ):
                raise HTTPException(403, 'Сообщения ограничены')
        msg = await db.scalar(_messages(match_id).where(
            ChatMessage.id == message_id, ChatMessage.deleted_at.is_(None)
        ).with_for_update().execution_options(populate_existing=True))
        if not msg:
            raise HTTPException(404, 'Сообщение недоступно')
        if isinstance(payload, Reaction):
            reactions = dict(msg.reactions or {})
            if payload.emoji:
                reactions[str(uid)] = payload.emoji
            else:
                reactions.pop(str(uid), None)
            msg.reactions = reactions
        elif msg.sender_id != uid:
            raise HTTPException(403, 'Это не ваше сообщение')
        elif isinstance(payload, Edit):
            if not payload.text.strip():
                raise HTTPException(400, 'Сообщение не может быть пустым')
            msg.text = payload.text.strip()
            msg.edited_at = datetime.now(timezone.utc)
        else:
            msg.text = DELETED
            msg.deleted_at = datetime.now(timezone.utc)
            msg.reactions = msg.reply_to_id = None
        fields = {}
        if payload is None:
            fields.update(text=DELETED, deleted_at=msg.deleted_at.isoformat(), reactions={}, reply=None)
        elif isinstance(payload, Edit):
            fields.update(text=msg.text, edited_at=msg.edited_at.isoformat())
        else:
            fields.update(reactions=msg.reactions)
        await db.commit()
        event = dict(fields=fields, type='message_changed', message_id=str(message_id), match_id=str(match_id),
                     deleted=payload is None)
        await api.chat_manager.broadcast_to_match(str(match_id), event)
        return {'status': 'ok', **event}

    @router.patch(PATH)
    async def edit_message(match_id: UUID, message_id: UUID, payload: Edit,
                           student=Depends(api.get_current_student), db=Depends(api.get_db)):
        return await change(match_id, message_id, student, db, payload)

    @router.delete(PATH)
    async def delete_message(match_id: UUID, message_id: UUID,
                             student=Depends(api.get_current_student), db=Depends(api.get_db)):
        return await change(match_id, message_id, student, db, None)

    @router.put(PATH + '/reaction')
    async def react_message(match_id: UUID, message_id: UUID, payload: Reaction,
                            student=Depends(api.get_current_student), db=Depends(api.get_db)):
        return await change(match_id, message_id, student, db, payload)

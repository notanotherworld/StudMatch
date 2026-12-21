"""Bounded work for the personal chat API."""
import asyncio
import logging

from sqlalchemy import func, select

from database.models import ChatMessage, Match


async def chat_summaries(db, match_ids, reader_id):
    # Index seek per conversation instead of ranking all historical message bodies.
    latest = (select(ChatMessage.id).where(ChatMessage.match_id == Match.id)
              .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
              .correlate(Match).limit(1).scalar_subquery())
    unread = (select(func.count()).select_from(ChatMessage)
              .where(ChatMessage.match_id == Match.id, ChatMessage.is_read.is_(False),
                     ChatMessage.sender_id != reader_id)
              .correlate(Match).scalar_subquery())
    summaries = {}
    for start in range(0, len(match_ids), 500):
        rows = await db.execute(
            select(Match.id, ChatMessage, unread).select_from(Match)
            .outerjoin(ChatMessage, ChatMessage.id == latest)
            .where(Match.id.in_(match_ids[start:start + 500])))
        summaries.update((mid, (msg, count)) for mid, msg, count in rows)
    return summaries


logger = logging.getLogger(__name__)
_pending = set()
_MAX_PENDING = 32
_TIMEOUT = 10


def schedule_notification(send, *args):
    """Best effort only: no queue or retries after an ambiguous Telegram send."""
    if len(_pending) >= _MAX_PENDING:
        logger.warning('Chat notification skipped: worker at capacity')
        return False

    async def deliver():
        try:
            async with asyncio.timeout(_TIMEOUT):
                await send(*args)
        except Exception as exc:
            logger.warning('Chat notification failed: %s', type(exc).__name__)

    task = asyncio.create_task(deliver())
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return True

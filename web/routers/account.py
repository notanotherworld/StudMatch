"""Self-service only. Account deletion is reviewed in Admin → Support."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Response, Request
from pydantic import BaseModel
from sqlalchemy import select
from database.models import AccountBlock, User, Profile, UserPrivacy, SupportTicket, TicketStatus


class Confirmation(BaseModel):
    confirmation: Literal['УДАЛИТЬ']


async def snapshot(db, user):
    blocked = await db.scalars(select(AccountBlock.target_id).where(
        AccountBlock.owner_id == user.id).order_by(AccountBlock.target_id))
    ticket = await db.scalar(select(SupportTicket.id).where(
        SupportTicket.user_id == user.id, SupportTicket.category == 'account_deletion',
        SupportTicket.status.in_([TicketStatus.open, TicketStatus.in_progress])))
    return dict(blocked=blocked.all(), deactivated=user.deactivated, deletion_pending=ticket is not None)


def routes(authenticate, session):
    router = APIRouter(prefix='/api/webapp/account')

    async def owner(request: Request, response: Response, student=Depends(authenticate), db=Depends(session)):
        response.headers['Cache-Control'] = 'private, no-store'
        if request.method == 'GET':
            return student
        user = await db.scalar(select(User).where(User.id == student.id).with_for_update()
                               .execution_options(populate_existing=True))
        if not user or not user.is_active:
            raise HTTPException(403, 'Аккаунт недоступен')
        return user

    @router.get('')
    async def state(user=Depends(owner), db=Depends(session)):
        return await snapshot(db, user)

    @router.put('/blocks/{target}')
    @router.delete('/blocks/{target}')
    async def block(request: Request, target: int, user=Depends(owner), db=Depends(session)):
        if target == user.id or not 0 < target < 2**63:
            raise HTTPException(400, 'Укажите ID другого пользователя')
        row = await db.get(AccountBlock, (user.id, target))
        if request.method == 'PUT' and not row:
            if not await db.get(User, target):
                raise HTTPException(404, 'Пользователь не найден')
            db.add(AccountBlock(owner_id=user.id, target_id=target))
        elif request.method == 'DELETE' and row:
            await db.delete(row)
        await db.commit()
        return await snapshot(db, user)

    @router.post('/deactivate')
    async def deactivate(user=Depends(owner), db=Depends(session)):
        from database.alert_center import discard_pending
        user.deactivated = True
        await discard_pending(db, user.id)
        await db.commit()
        return await snapshot(db, user)

    @router.post('/reactivate')
    async def reactivate(user=Depends(owner), db=Depends(session)):
        if user.deactivated:
            # Accounts paused before queue cleanup was introduced.
            from database.alert_center import discard_pending
            await discard_pending(db, user.id)
        user.deactivated = False
        await db.commit()
        return await snapshot(db, user)

    @router.post('/deletion')
    async def deletion(payload: Confirmation, user=Depends(owner), db=Depends(session)):
        if not (await snapshot(db, user))['deletion_pending']:
            db.add(SupportTicket(user_id=user.id, category='account_deletion',
                subject='Запрос на удаление аккаунта',
                message='Владелец подтвердил запрос на удаление аккаунта и персональных данных в Mini App.'))
            await db.commit()
        return await snapshot(db, user)

    @router.get('/export')
    async def export(response: Response, user=Depends(owner), db=Depends(session)):
        response.headers['Content-Disposition'] = 'attachment; filename="studmatch.json"'
        result = await snapshot(db, user)
        result['user'] = {k: getattr(user, k) for k in (
            'id', 'tg_username', 'email', 'email_verified', 'university_id', 'mode',
            'consent_given', 'consent_at', 'created_at', 'credits_balance', 'premium_until')}
        for name, model in [('profile', Profile), ('privacy', UserPrivacy)]:
            row = await db.scalar(select(model).where(model.user_id == user.id))
            result[name] = {col.name: getattr(row, col.name) for col in model.__table__.columns} if row else None
        return result

    return router
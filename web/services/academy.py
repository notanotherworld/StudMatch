"""Authenticated Mini App adapter for the shared Academy service."""
from typing import Literal
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from database.models import AcademyEvent, Profile
from services import academy_core as core
from services.academy_core import Action, GuideAction


class Visit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['launch', 'welcome', 'signup_start', 'seen']
    version: str | None = None


def install(router):
    from web.routers import webapp

    @router.post('/api/webapp/academy/visit')
    async def visit(body: Visit, student=Depends(webapp.get_current_student), db=Depends(webapp.get_db)):
        uid = student.id
        if body.kind == 'seen':
            if body.version != core.RELEASE:
                raise HTTPException(409, 'Обнови страницу')
            await core.milestones(db, uid, 'mini', ('seen',core.RELEASE))
        else:
            await core.milestones(db, uid, 'mini', (body.kind,''))
        news = False
        if body.kind == 'launch':
            complete = await db.scalar(select(Profile.is_complete).where(Profile.user_id == uid))
            if complete:
                news = not await db.scalar(select(AcademyEvent.id).where(AcademyEvent.user_id == uid,
                    AcademyEvent.event_key.in_(['seen:'+core.RELEASE, 'new:'+core.RELEASE])).limit(1))
            else:
                await core.milestones(db, uid, 'mini', ('new',core.RELEASE))
        await db.commit()
        return {'news':news,'version':core.RELEASE}

    @router.get('/api/webapp/academy/guide')
    async def guide_status(student=Depends(webapp.get_current_student), db=Depends(webapp.get_db)):
        return await core.guide_status(student, db, channel='mini')

    @router.post('/api/webapp/academy/guide')
    async def guide_action(body: GuideAction, student=Depends(webapp.get_current_student), db=Depends(webapp.get_db)):
        return await core.guide_action(body, student, db, channel='mini')

    @router.get('/api/webapp/academy')
    async def academy_status(student=Depends(webapp.get_current_student), db=Depends(webapp.get_db)):
        return await core.academy_status(student, db, channel='mini')

    @router.post('/api/webapp/academy')
    async def academy_action(body: Action, student=Depends(webapp.get_current_student), db=Depends(webapp.get_db)):
        return await core.academy_action(body, student, db, channel='mini')

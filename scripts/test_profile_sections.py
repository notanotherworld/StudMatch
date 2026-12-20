import pytest
from sqlalchemy import select
from database.models import Profile
from database.crud import update_career_profile, update_profile
from test_webapp_signup import mini, photo, FIELDS

URL = "/api/webapp/profile"
pytestmark = pytest.mark.asyncio


async def test_age_and_independent_changes(mini):
    client, sessions, _ = mini
    assert (await client.post("/api/webapp/signup", data=FIELDS, files=photo())).is_success
    for age in (17, 61):
        assert (await client.post(URL, json={"age": age})).status_code in (400, 422)
    for age in (18, 60):
        assert (await client.post(URL, json={"age": age})).is_success
    assert (await client.post(URL, json={"major": " "})).json()["profile"]["is_complete"] is False


async def test_stale_edit_rejected_atomically(mini):
    client, sessions, _ = mini
    assert (await client.post(URL, json={"career_goal": "A"})).is_success
    stale = {"career_goal": "B", "project_role": "QA", "expected": {"career_goal": "old", "project_role": None}}
    assert (await client.post(URL, json=stale)).status_code == 409
    async with sessions() as db:
        profile = await db.scalar(select(Profile))
        assert profile.career_goal == "A" and not profile.project_role


async def test_career_partial_complete_and_clear(mini):
    client, sessions, _ = mini
    for patch, ready in [({}, False), ({"career_goal": "QA"}, False),
                         ({"career_custom_skills": "SQL"}, False), ({"career_work_format": "Офис"}, True),
                         ({"career_goal": "  "}, False)]:
        res = await client.post(URL + "/career", json=patch)
        assert res.json()["profile"]["career_is_complete"] is ready
    async with sessions() as db:
        assert not (await update_career_profile(db, 401, career_is_complete=True)).career_is_complete
        assert (await update_profile(db, 401, project_role="QA", project_bio="Test")).project_is_complete
    assert (await client.post(URL, json={"project_bio": ""})).is_success
    async with sessions() as db:
        assert not (await db.scalar(select(Profile))).project_is_complete


from test_quick_signup import signup
from bot.handlers import profile as bot_profile
from bot.states.fsm import CareerProfileState


async def test_bot_required_steps(signup):
    msg, cb, state, user, db = signup
    await state.set_state(CareerProfileState.waiting_career_skills)
    cb.data = "cskill:done"
    await bot_profile.process_career_skill_callback(cb, state)
    assert await state.get_state() == CareerProfileState.waiting_career_skills.state
    await state.set_state(CareerProfileState.waiting_career_work_format)
    cb.data = "wformat:skip"
    await bot_profile.process_career_work_format(cb, state, user)
    assert await state.get_state() == CareerProfileState.waiting_career_work_format.state


async def test_bot_project_stale_edit(signup):
    msg, cb, state, user, db = signup
    user.profile = Profile(user_id=user.id, name="Анна", project_role="QA", project_skills="SQL")
    await db.commit()
    await bot_profile.start_project_profile_creation(cb, state, user, db)
    await state.update_data(project_role="QA", project_skills="JS")
    await update_profile(db, user.id, project_skills="Python")
    msg.text = "Био"
    await bot_profile.process_project_bio_text(msg, state, user, db)
    assert (await db.scalar(select(Profile))).project_skills == "Python"


async def test_explicit_null_and_cross_editor_conflict(mini):
    client, sessions, _ = mini
    career = {"career_goal": "Работа", "career_custom_skills": "SQL", "career_work_format": "Офис"}
    assert (await client.post(URL, json=career)).json()["profile"]["career_is_complete"]
    clear = {"career_custom_skills": None, "expected": {"career_custom_skills": "SQL"}}
    assert not (await client.post(URL + "/career", json=clear)).json()["profile"]["career_is_complete"]
    assert (await client.post(URL, json=clear)).status_code == 409
    assert (await client.post(URL + "/project", json={"project_role": "QA", "project_bio": "Тест"})).json()["project_is_complete"]
    assert not (await client.post(URL + "/project", json={"project_bio": None})).json()["project_is_complete"]

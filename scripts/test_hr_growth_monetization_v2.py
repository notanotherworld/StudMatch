"""
Комплексный интеграционный и E2E-сьют для релиза «HR Growth & Monetization v2»:
1. Student PDF Resume & Career Onboarding (private storage, magic-byte validation, privacy auth, delete).
2. Employer Self-Registration with Admin Moderation (Web + Mini App, superadmin approve/reject, auto owner recruiter, login).
3. Silent-by-Default Kanban Notifications & Vacancy Funnel Analytics (silent default, explicit notify + custom message, CSV sanitization).
4. HR B2B Tariffs & Likes Boost via YooKassa (checkout, idempotent webhook upgrade, +50 bonus likes today, refund rollback, Admin tariffs/payments).
"""
from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_HR_GROWTH_V2")
os.environ.setdefault("EXTRA_BOT_TOKENS", "")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("TESTING", "true")

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import pytest
from scripts.http_fixtures import cookie_headers
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.compiler import compiles

from bot.config import settings
from bot.utils import dynamic_settings, minio_client, multi_bot
from database import models as db_models
from database import session as db_session_mod
from database.migrations import ensure_database_schema
from database.models import (
    Admin,
    AdminAuditLog,
    AdminRole,
    Employer,
    EmployerPayment,
    EmployerProfileAccess,
    EmployerRecruiter,
    EmployerRegistrationRequest,
    ModeEnum,
    Profile,
    University,
    User,
    UserPrivacy,
    Vacancy,
    VacancyChatMessage,
    VacancyMatch,
    VacancySwipe,
)
from services import hr_registration as hr_reg_svc
from services import vacancy_matching as vacancy_matching_svc
from web import dependencies as web_deps
from web.dependencies import create_token, generate_csrf_token, get_db, hash_password
from web.main import app
from web.routers import vacancies_api as vac_api_mod
from web.routers import webapp as web_webapp_mod
from web.routers.webapp import create_student_token
from web.services import vacancy_ws

sqlite3.register_adapter(list, json.dumps)
sqlite3.register_converter("JSON", json.loads)


@compiles(ARRAY, "sqlite")
def _compile_array_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(PG_UUID, "sqlite")
def _compile_uuid_sqlite(type_, compiler, **kw):
    return "VARCHAR(36)"


def _attach_sqlite_listeners(sync_engine) -> None:
    @event.listens_for(sync_engine, "connect")
    def _on_connect(dbapi_connection, _rec):
        def _date_trunc(_part, val):
            if val is None:
                return None
            try:
                return datetime.fromisoformat(str(val)).strftime("%Y-%m-%d 00:00:00")
            except Exception:
                return str(val)[:10]

        dbapi_connection.create_function("date_trunc", 2, _date_trunc)
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


def _reset_local_security_state() -> None:
    web_deps._login_attempts_local.clear()
    web_deps._revoked_jtis_local.clear()
    web_deps._pwd_changed_local.clear()
    dynamic_settings._redis_pool = None
    dynamic_settings._redis_disabled_until = 0.0


@pytest_asyncio.fixture
async def v2_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _reset_local_security_state()

    db_file = tmp_path / "hr_growth_v2.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(db_url, poolclass=NullPool, connect_args={"timeout": 30})
    _attach_sqlite_listeners(engine.sync_engine)

    TestSession = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async def _override_get_db():
        async with TestSession() as session:
            yield session

    resume_dir = tmp_path / "resumes"
    resume_dir.mkdir(parents=True, exist_ok=True)

    mock_push = AsyncMock(return_value=SimpleNamespace(message_id=2026))

    app.dependency_overrides[get_db] = _override_get_db
    monkeypatch.setattr(db_session_mod, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(dynamic_settings, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(multi_bot, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(vacancy_ws, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(web_deps, "_get_auth_redis", lambda: None)
    monkeypatch.setattr(dynamic_settings, "get_redis_client", lambda: None)
    monkeypatch.setattr(web_webapp_mod, "PRIVATE_RESUME_DIR", str(resume_dir))
    monkeypatch.setattr(vac_api_mod, "_PRIVATE_RESUME_DIR", str(resume_dir))
    monkeypatch.setattr(multi_bot, "send_message_to_user", mock_push)
    if hasattr(vacancy_matching_svc, "send_message_to_user"):
        monkeypatch.setattr(vacancy_matching_svc, "send_message_to_user", mock_push)
    if hasattr(hr_reg_svc, "send_message_to_user"):
        monkeypatch.setattr(hr_reg_svc, "send_message_to_user", mock_push)
    monkeypatch.setattr(
        minio_client,
        "upload_document",
        AsyncMock(side_effect=RuntimeError("MinIO disabled in isolated test")),
    )

    await ensure_database_schema(engine)

    async with TestSession() as db:
        uni = (await db.scalars(select(University).where(University.short_name == "РУДН"))).one()
        superadmin = Admin(
            login="superadmin_v2",
            password_hash=hash_password("SuperPass123!"),
            role=AdminRole.superadmin,
            is_active=True,
        )
        employer = Employer(
            company_name="Acme Tech",
            contact_name="HR Анна",
            login="acme_hr",
            password_hash=hash_password("AcmePass123!"),
            is_active=True,
            tariff_name="free",
            max_active_vacancies=3,
            daily_likes_limit=30,
        )
        student_a = User(
            id=910001,
            tg_username="student_pdf",
            university_id=uni.id,
            is_active=True,
            mode=ModeEnum.career,
        )
        student_b = User(
            id=910002,
            tg_username="student_other",
            university_id=uni.id,
            is_active=True,
            mode=ModeEnum.career,
        )
        db.add_all([superadmin, employer, student_a, student_b])
        await db.flush()

        db.add_all([
            Profile(
                user_id=student_a.id,
                name="Иван Петров",
                age=21,
                year=3,
                major="Программная инженерия",
                goal="Ищу стажировку",
                career_goal="Backend Python разработчик",
                career_custom_skills="Python, FastAPI, PostgreSQL",
                career_work_format="Удалённо",
                career_is_complete=True,
                rating_score=140,
                is_visible=True,
            ),
            Profile(
                user_id=student_b.id,
                name="Олег Сидоров",
                age=22,
                year=4,
                major="Аналитика",
                goal="Ищу работу",
                career_goal="Data Analyst",
                career_custom_skills="SQL, Python",
                career_work_format="Гибрид",
                career_is_complete=True,
                rating_score=90,
                is_visible=True,
            ),
            UserPrivacy(user_id=student_a.id, allow_employer_access=True),
            UserPrivacy(user_id=student_b.id, allow_employer_access=True),
        ])
        await db.commit()
        await db.refresh(employer)
        await db.refresh(superadmin)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://stud-match.ru") as client:
        yield SimpleNamespace(
            session_factory=TestSession,
            engine=engine,
            client=client,
            mock_push=mock_push,
            resume_dir=resume_dir,
            employer_id=employer.id,
            employer_login=employer.login,
            admin_id=superadmin.id,
            student_a_id=student_a.id,
            student_b_id=student_b.id,
        )

    app.dependency_overrides.pop(get_db, None)
    _reset_local_security_state()
    await engine.dispose()


def _student_headers(user_id: int) -> Dict[str, str]:
    return {"Authorization": f"Bearer {create_student_token(user_id)}"}


def _employer_cookie(employer_id: int) -> Dict[str, str]:
    tok = create_token({"employer_id": employer_id, "role": "employer"})
    return {"employer_token": tok}


def _admin_cookie(admin_id: int) -> Dict[str, str]:
    tok = create_token({"admin_id": admin_id, "role": "superadmin"})
    return {"admin_token": tok}


# ─────────────────────────────────────────────────────────────
# 1. Student PDF Resume Upload / Privacy Download / Delete
# ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_student_pdf_resume_lifecycle_and_privacy(v2_env):
    c: AsyncClient = v2_env.client
    headers_a = _student_headers(v2_env.student_a_id)
    headers_b = _student_headers(v2_env.student_b_id)
    emp_cookies = _employer_cookie(v2_env.employer_id)

    # Reject non-PDF magic bytes
    bad_resp = await c.post(
        "/api/webapp/profile/career/resume",
        headers=headers_a,
        files={"file": ("not_a_pdf.pdf", b"HELLO WORLD NOT PDF", "application/pdf")},
    )
    assert bad_resp.status_code == 400

    # Reject >10 MB
    too_big = b"%PDF-1.4\n" + (b"0" * (10 * 1024 * 1024 + 64))
    big_resp = await c.post(
        "/api/webapp/profile/career/resume",
        headers=headers_a,
        files={"file": ("huge.pdf", too_big, "application/pdf")},
    )
    assert big_resp.status_code in (400, 413)

    # Upload valid PDF
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
    up_resp = await c.post(
        "/api/webapp/profile/career/resume",
        headers=headers_a,
        files={"file": ("ivan_cv.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_resp.status_code == 200, up_resp.text
    up_data = up_resp.json()
    assert up_data["status"] == "ok"
    assert up_data["has_career_resume"] is True
    assert up_data["career_resume_filename"] == "ivan_cv.pdf"
    assert len(list(v2_env.resume_dir.iterdir())) == 1
    assert not any(Path("web/static").rglob("*ivan_cv*"))

    # Profile endpoint reflects PDF presence
    prof_resp = await c.get("/api/webapp/profile", headers=headers_a)
    assert prof_resp.status_code == 200
    assert prof_resp.json()["user"]["has_career_resume"] is True
    assert prof_resp.json()["user"]["career_resume_filename"] == "ivan_cv.pdf"

    # Authorized download: self & HR
    dl_self = await c.get(f"/api/vacancies/resume/{v2_env.student_a_id}", headers=headers_a)
    assert dl_self.status_code == 200
    assert dl_self.content == pdf_bytes
    assert dl_self.headers["content-type"].startswith("application/pdf")

    dl_hr = await c.get(f"/api/vacancies/resume/{v2_env.student_a_id}", headers=cookie_headers(emp_cookies))
    assert dl_hr.status_code == 200
    assert dl_hr.content == pdf_bytes

    # Unauthorized other student gets 403
    dl_other = await c.get(f"/api/vacancies/resume/{v2_env.student_a_id}", headers=headers_b)
    assert dl_other.status_code == 403

    # Student disables employer access -> HR gets 403
    async with v2_env.session_factory() as db:
        priv = (
            await db.execute(select(UserPrivacy).where(UserPrivacy.user_id == v2_env.student_a_id))
        ).scalar_one()
        priv.allow_employer_access = False
        await db.commit()

    dl_hr_blocked = await c.get(f"/api/vacancies/resume/{v2_env.student_a_id}", headers=cookie_headers(emp_cookies))
    assert dl_hr_blocked.status_code == 403

    # Re-enable access and verify HR candidate feed includes resume metadata
    async with v2_env.session_factory() as db:
        priv = (
            await db.execute(select(UserPrivacy).where(UserPrivacy.user_id == v2_env.student_a_id))
        ).scalar_one()
        priv.allow_employer_access = True
        vac = Vacancy(
            employer_id=v2_env.employer_id,
            title="Python Intern",
            direction="it",
            employment_type="internship",
            work_format="remote",
            short_pitch="Backend стажировка",
            description="FastAPI + PostgreSQL",
            required_skills=["Python", "FastAPI"],
            status="active",
        )
        db.add(vac)
        await db.commit()
        await db.refresh(vac)
        vac_id = vac.id

    feed_resp = await c.get(
        f"/api/hr/vacancies/{vac_id}/feed",
        headers=_student_headers(v2_env.student_b_id),
    )
    assert feed_resp.status_code == 403  # random student cannot access HR feed

    hr_feed_resp = await c.get(f"/api/hr/vacancies/{vac_id}/feed", headers=cookie_headers(emp_cookies))
    assert hr_feed_resp.status_code == 200
    cand_a = next((i for i in hr_feed_resp.json()["items"] if i["user_id"] == v2_env.student_a_id), None)
    assert cand_a is not None
    assert cand_a["has_resume"] is True
    assert cand_a["resume_url"] == f"/api/vacancies/resume/{v2_env.student_a_id}"

    # Delete PDF
    del_resp = await c.delete("/api/webapp/profile/career/resume", headers=headers_a)
    assert del_resp.status_code == 200
    assert del_resp.json()["has_career_resume"] is False
    assert len(list(v2_env.resume_dir.iterdir())) == 0
    assert (await c.get(f"/api/vacancies/resume/{v2_env.student_a_id}", headers=headers_a)).status_code == 404


# ─────────────────────────────────────────────────────────────
# 2. Employer Self-Registration & Admin Moderation
# ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_employer_self_registration_and_superadmin_moderation(v2_env):
    c: AsyncClient = v2_env.client
    admin_cookies = _admin_cookie(v2_env.admin_id)
    csrf = generate_csrf_token(admin_cookies["admin_token"])

    # Web register page renders
    reg_page = await c.get("/employer/register")
    assert reg_page.status_code == 200
    assert "Регистрация компании" in reg_page.text

    # Web register rejects duplicate login
    dup_resp = await c.post(
        "/employer/register",
        data={
            "company_name": "Dup Co",
            "contact_name": "Борис",
            "desired_login": v2_env.employer_login,
            "password": "StrongPass123",
            "agree_terms": "1",
        },
    )
    assert dup_resp.status_code == 409

    # Mini App registration creates pending request tied to student_a TG user
    headers_a = _student_headers(v2_env.student_a_id)
    app_reg = await c.post(
        "/api/webapp/hr/register",
        headers=headers_a,
        json={
            "company_name": "Vector Robotics",
            "contact_name": "Иван Петров",
            "desired_login": "vector_hr",
            "password": "VectorPass123!",
            "inn": "7701234567",
            "website": "https://vector.example",
            "contact_email": "hr@vector.example",
            "company_description": "Робототехника и ML",
        },
    )
    assert app_reg.status_code == 200, app_reg.text
    reg_id = app_reg.json()["registration"]["id"]
    assert app_reg.json()["registration"]["status"] == "pending"

    status_resp = await c.get("/api/webapp/hr/register/status", headers=headers_a)
    assert status_resp.status_code == 200
    assert status_resp.json()["registration"]["status"] == "pending"

    # Web registration creates second request for reject path
    web_reg = await c.post(
        "/employer/register",
        data={
            "company_name": "Reject Co",
            "contact_name": "Сергей",
            "desired_login": "reject_hr",
            "password": "RejectPass123!",
            "agree_terms": "1",
        },
    )
    assert web_reg.status_code == 200

    # Admin list page renders both
    adm_list = await c.get("/admin/employers", headers=cookie_headers(admin_cookies))
    assert adm_list.status_code == 200
    assert "Vector Robotics" in adm_list.text
    assert "Reject Co" in adm_list.text

    # Superadmin approves Vector Robotics
    v2_env.mock_push.reset_mock()
    app_res = await c.post(
        f"/admin/employers/registrations/{reg_id}/approve",
        headers=cookie_headers(admin_cookies),
        data={"csrf_token": csrf, "moderation_note": "Проверено"},
        follow_redirects=False,
    )
    assert app_res.status_code == 302

    async with v2_env.session_factory() as db:
        emp = (await db.execute(select(Employer).where(Employer.login == "vector_hr"))).scalar_one_or_none()
        assert emp is not None
        assert emp.is_active is True
        rec = (
            await db.execute(
                select(EmployerRecruiter).where(
                    EmployerRecruiter.employer_id == emp.id,
                    EmployerRecruiter.tg_user_id == v2_env.student_a_id,
                )
            )
        ).scalar_one_or_none()
        assert rec is not None
        assert rec.role == "owner"
        assert rec.linked_via == "self_register"
        audit = (
            await db.execute(
                select(AdminAuditLog).where(AdminAuditLog.action == "approve_employer_registration")
            )
        ).scalar_one_or_none()
        assert audit is not None

    assert v2_env.mock_push.await_count >= 1

    # Approved company can log in to /employer/login
    login_resp = await c.post(
        "/employer/login",
        data={"login": "vector_hr", "password": "VectorPass123!"},
        follow_redirects=False,
    )
    assert login_resp.status_code == 302
    assert "employer_token" in login_resp.cookies

    # Reject second request
    async with v2_env.session_factory() as db:
        rej_req = (
            await db.execute(
                select(EmployerRegistrationRequest).where(
                    EmployerRegistrationRequest.desired_login == "reject_hr"
                )
            )
        ).scalar_one()
        rej_id = rej_req.id

    rej_res = await c.post(
        f"/admin/employers/registrations/{rej_id}/reject",
        headers=cookie_headers(admin_cookies),
        data={"csrf_token": csrf, "moderation_note": "Недостаточно данных"},
        follow_redirects=False,
    )
    assert rej_res.status_code == 302

    async with v2_env.session_factory() as db:
        assert (await db.execute(select(Employer).where(Employer.login == "reject_hr"))).scalar_one_or_none() is None
        upd_req = (
            await db.execute(select(EmployerRegistrationRequest).where(EmployerRegistrationRequest.id == rej_id))
        ).scalar_one()
        assert upd_req.status == "rejected"


# ─────────────────────────────────────────────────────────────
# 3. Silent-by-Default Kanban & Funnel Analytics
# ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_silent_kanban_and_funnel_analytics(v2_env):
    c: AsyncClient = v2_env.client
    emp_cookies = _employer_cookie(v2_env.employer_id)
    emp_csrf = generate_csrf_token(emp_cookies["employer_token"])
    admin_cookies = _admin_cookie(v2_env.admin_id)

    async with v2_env.session_factory() as db:
        vac = Vacancy(
            employer_id=v2_env.employer_id,
            title="=SUM(1+1) Analytics Vac",
            direction="it",
            employment_type="internship",
            work_format="remote",
            short_pitch="ML стажировка",
            description="Python",
            required_skills=["Python"],
            status="active",
        )
        db.add(vac)
        await db.flush()

        rec = EmployerRecruiter(
            employer_id=v2_env.employer_id,
            tg_user_id=v2_env.student_b_id,
            role="recruiter",
            display_name="HR Олег",
            linked_via="test",
            is_active=True,
        )
        db.add(rec)

        now = datetime.now(timezone.utc)
        db.add_all([
            VacancySwipe(
                vacancy_id=vac.id,
                employer_id=v2_env.employer_id,
                candidate_user_id=v2_env.student_a_id,
                actor_side="candidate",
                action="like",
                created_at=now - timedelta(hours=6),
            ),
            VacancySwipe(
                vacancy_id=vac.id,
                employer_id=v2_env.employer_id,
                candidate_user_id=v2_env.student_a_id,
                actor_side="hr",
                action="like",
                created_at=now - timedelta(hours=1),
            ),
        ])

        prof_a = (await db.execute(select(Profile).where(Profile.user_id == v2_env.student_a_id))).scalar_one()
        vm = VacancyMatch(
            vacancy_id=vac.id,
            employer_id=v2_env.employer_id,
            candidate_user_id=v2_env.student_a_id,
            status="active",
            created_at=now,
        )
        db.add(vm)
        await db.flush()

        access = EmployerProfileAccess(
            employer_id=v2_env.employer_id,
            profile_id=prof_a.id,
            status="new",
            source="vacancy_match",
            vacancy_id=vac.id,
            vacancy_match_id=vm.id,
        )
        db.add(access)
        await db.commit()
        match_id = vm.id
        access_id = access.id

    hr_headers = _student_headers(v2_env.student_b_id)
    v2_env.mock_push.reset_mock()

    # 1) Silent by default via API
    st_silent = await c.post(
        f"/api/vacancy-matches/{match_id}/stage?role=hr",
        headers=hr_headers,
        json={"status": "screening"},
    )
    assert st_silent.status_code == 200, st_silent.text
    assert st_silent.json()["kanban_status"] == "screening"
    assert st_silent.json()["notified_student"] is False
    assert st_silent.json()["system_message"] is None
    assert v2_env.mock_push.await_count == 0

    # 2) Silent by default via Web /employer/profiles/{id}/status
    web_silent = await c.post(
        f"/employer/profiles/{access_id}/status",
        headers=cookie_headers(emp_cookies, {"X-CSRF-Token": emp_csrf}),
        json={"status": "interview"},
    )
    assert web_silent.status_code == 200
    assert web_silent.json()["status"] == "interview"
    assert web_silent.json()["notified_student"] is False
    assert v2_env.mock_push.await_count == 0

    async with v2_env.session_factory() as db:
        msgs = (
            await db.execute(select(VacancyChatMessage).where(VacancyChatMessage.match_id == match_id))
        ).scalars().all()
        assert len(msgs) == 0

    # 3) Explicit notify_student=True with custom message sends system msg & TG push
    st_notify = await c.post(
        f"/api/vacancy-matches/{match_id}/stage?role=hr",
        headers=hr_headers,
        json={
            "status": "offer",
            "notify_student": True,
            "notify_message": "Готовы обсудить оффер завтра в 15:00!",
        },
    )
    assert st_notify.status_code == 200
    assert st_notify.json()["notified_student"] is True
    assert "Готовы обсудить оффер" in st_notify.json()["system_message"]["text"]
    assert v2_env.mock_push.await_count >= 1

    # 4) Funnel analytics API + Web + CSV sanitization + Admin funnel
    ana_api = await c.get("/api/hr/analytics?days=30", headers=hr_headers)
    assert ana_api.status_code == 200
    summary = ana_api.json()["summary"]
    assert summary["candidate_likes"] == 1
    assert summary["hr_likes"] == 1
    assert summary["matches_count"] == 1
    assert (summary["stages"]["offer"] + summary["stages"]["hired"]) == 1
    assert summary["median_match_hours"] == 6.0

    ana_page = await c.get("/employer/analytics?days=30", headers=cookie_headers(emp_cookies))
    assert ana_page.status_code == 200
    assert "Воронка" in ana_page.text

    csv_resp = await c.get("/employer/analytics/export/csv?days=30", headers=cookie_headers(emp_cookies))
    assert csv_resp.status_code == 200
    assert "'=SUM(1+1)" in csv_resp.text  # Formula injection sanitized

    adm_vac = await c.get("/admin/vacancies?days=30", headers=cookie_headers(admin_cookies))
    assert adm_vac.status_code == 200
    assert "Платформенная воронка HR" in adm_vac.text


# ─────────────────────────────────────────────────────────────
# 4. HR B2B Tariffs & Likes Boost via YooKassa + Refund Rollback
# ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_hr_b2b_billing_checkout_webhook_boost_and_refund(v2_env, monkeypatch: pytest.MonkeyPatch):
    c: AsyncClient = v2_env.client
    emp_cookies = _employer_cookie(v2_env.employer_id)
    admin_cookies = _admin_cookie(v2_env.admin_id)
    adm_csrf = generate_csrf_token(admin_cookies["admin_token"])

    async with v2_env.session_factory() as db:
        db.add(
            EmployerRecruiter(
                employer_id=v2_env.employer_id,
                tg_user_id=v2_env.student_b_id,
                role="owner",
                display_name="HR Олег",
                linked_via="test",
                is_active=True,
            )
        )
        await db.commit()

    hr_headers = _student_headers(v2_env.student_b_id)

    tariffs_resp = await c.get("/api/hr/billing/tariffs", headers=hr_headers)
    assert tariffs_resp.status_code == 200
    codes = [t["code"] for t in tariffs_resp.json()["tariffs"]]
    assert "hr_pro_30d" in codes
    assert "hr_likes_boost_50" in codes
    assert "hr_free" not in codes

    # Mock YooKassa SDK
    monkeypatch.setattr(settings, "YOOKASSA_SHOP_ID", "123456")
    monkeypatch.setattr(settings, "YOOKASSA_SECRET_KEY", "test_secret_key")

    yk_counter = {"n": 0}
    yk_registry: Dict[str, Any] = {}

    def _fake_create(payload, idempotency_key=None):
        yk_counter["n"] += 1
        pid = f"yk_hr_pay_{yk_counter['n']}"
        obj = SimpleNamespace(
            id=pid,
            status="pending",
            paid=False,
            confirmation=SimpleNamespace(confirmation_url=f"https://yookassa.mock/pay/{pid}"),
            amount=SimpleNamespace(value=payload["amount"]["value"], currency="RUB"),
            refunded_amount=SimpleNamespace(value="0.00"),
        )
        yk_registry[pid] = obj
        return obj

    def _fake_find_one(pid):
        return yk_registry[pid]

    import yookassa

    monkeypatch.setattr(yookassa.Payment, "create", _fake_create)
    monkeypatch.setattr(yookassa.Payment, "find_one", _fake_find_one)

    # 1) Checkout PRO tariff
    co_pro = await c.post(
        "/api/hr/billing/checkout",
        headers=hr_headers,
        json={"tariff_code": "hr_pro_30d"},
    )
    assert co_pro.status_code == 200, co_pro.text
    yk_pro_id = co_pro.json()["payment"]["yookassa_payment_id"]
    assert co_pro.json()["confirmation_url"].endswith(yk_pro_id)

    # YooKassa confirms payment via webhook
    yk_registry[yk_pro_id].status = "succeeded"
    yk_registry[yk_pro_id].paid = True
    wh_pro = await c.post(
        "/admin/payments/webhook",
        json={
            "event": "payment.succeeded",
            "object": {
                "id": yk_pro_id,
                "status": "succeeded",
                "amount": {"value": yk_registry[yk_pro_id].amount.value, "currency": "RUB"},
            },
        },
    )
    assert wh_pro.status_code == 200
    assert wh_pro.json()["status"] == "ok"

    # Idempotency replay
    wh_pro_replay = await c.post(
        "/admin/payments/webhook",
        json={
            "event": "payment.succeeded",
            "object": {
                "id": yk_pro_id,
                "status": "succeeded",
                "amount": {"value": yk_registry[yk_pro_id].amount.value, "currency": "RUB"},
            },
        },
    )
    assert wh_pro_replay.status_code == 200

    async with v2_env.session_factory() as db:
        emp = (await db.execute(select(Employer).where(Employer.id == v2_env.employer_id))).scalar_one()
        assert emp.tariff_name == "pro"
        assert emp.max_active_vacancies == 10
        assert emp.daily_likes_limit == 100

    # 2) Checkout +50 likes boost and confirm
    co_boost = await c.post(
        "/api/hr/billing/checkout",
        headers=hr_headers,
        json={"tariff_code": "hr_likes_boost_50"},
    )
    assert co_boost.status_code == 200
    yk_boost_id = co_boost.json()["payment"]["yookassa_payment_id"]
    yk_pro_id_done = yk_boost_id
    yk_registry[yk_pro_id_done].status = "succeeded"
    yk_registry[yk_pro_id_done].paid = True
    wh_boost = await c.post(
        "/admin/payments/webhook",
        json={
            "event": "payment.succeeded",
            "object": {
                "id": yk_boost_id,
                "status": "succeeded",
                "amount": {"value": yk_registry[yk_boost_id].amount.value, "currency": "RUB"},
            },
        },
    )
    assert wh_boost.status_code == 200

    async with v2_env.session_factory() as db:
        emp = (await db.execute(select(Employer).where(Employer.id == v2_env.employer_id))).scalar_one()
        assert emp.bonus_likes_today == 50
        likes_stat = await vacancy_matching_svc.get_hr_daily_likes_status(db, emp)
        assert likes_stat["limit"] == 150
        assert likes_stat["bonus_likes_today"] == 50

    # 3) Refund PRO payment -> rolls back to free (and preserves/restores snapshot)
    # First refund boost, then PRO cleanly tests both snapshot rollbacks
    yk_registry[yk_boost_id].status = "canceled"
    yk_registry[yk_boost_id].refunded_amount = SimpleNamespace(value=yk_registry[yk_boost_id].amount.value)
    wh_ref_boost = await c.post(
        "/admin/payments/webhook",
        json={"event": "refund.succeeded", "object": {"id": yk_boost_id, "payment_id": yk_boost_id}},
    )
    assert wh_ref_boost.status_code == 200

    yk_registry[yk_pro_id].status = "canceled"
    yk_registry[yk_pro_id].refunded_amount = SimpleNamespace(value=yk_registry[yk_pro_id].amount.value)
    wh_ref_pro = await c.post(
        "/admin/payments/webhook",
        json={"event": "refund.succeeded", "object": {"id": yk_pro_id, "payment_id": yk_pro_id}},
    )
    assert wh_ref_pro.status_code == 200

    async with v2_env.session_factory() as db:
        emp = (await db.execute(select(Employer).where(Employer.id == v2_env.employer_id))).scalar_one()
        assert emp.tariff_name == "free"
        assert emp.max_active_vacancies == 3
        assert emp.daily_likes_limit == 30
        assert emp.bonus_likes_today == 0

    # 4) Web & Admin billing pages render cleanly
    assert (await c.get("/employer/billing", headers=cookie_headers(emp_cookies))).status_code == 200
    assert (await c.get("/employer/dashboard", headers=cookie_headers(emp_cookies))).status_code == 200
    assert (await c.get("/employer/profiles?view=kanban", headers=cookie_headers(emp_cookies))).status_code == 200
    assert (await c.get("/employer/swipe", headers=cookie_headers(emp_cookies))).status_code == 200
    assert (await c.get("/admin/tariffs", headers=cookie_headers(admin_cookies))).status_code == 200
    assert (await c.get("/admin/payments", headers=cookie_headers(admin_cookies))).status_code == 200

    save_ht = await c.post(
        "/admin/tariffs/hr/save",
        headers=cookie_headers(admin_cookies),
        data={
            "csrf_token": adm_csrf,
            "code": "hr_pro_30d",
            "name": "PRO HR Updated",
            "price_rub": "5990",
            "duration_days": "30",
            "max_active_vacancies": "12",
            "daily_likes_limit": "120",
            "bonus_likes": "0",
            "description": "Updated desc",
        },
        follow_redirects=False,
    )
    assert save_ht.status_code == 302
    assert (await c.get("/admin/payments/hr/export/csv", headers=cookie_headers(admin_cookies))).status_code == 200


# ─────────────────────────────────────────────────────────────
# 5. Alembic 035 Upgrade & Telegram Bot PDF Resume Handler
# ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_alembic_035_upgrade_and_bot_pdf_resume(v2_env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import asyncio
    from bot.handlers.vacancies import cb_hr_candidate_resume
    from bot.keyboards.swipe import hr_candidate_swipe_keyboard

    # 1) Alembic 035 upgrade from 033 -> 034 -> 035
    mig_db = tmp_path / "alembic_035.db"
    conn = sqlite3.connect(str(mig_db))
    try:
        conn.executescript(
            """
            CREATE TABLE alembic_version (version_num VARCHAR(64) NOT NULL PRIMARY KEY);
            INSERT INTO alembic_version (version_num) VALUES ('033_multi_bot_source_bot_id');
            CREATE TABLE admins (id INTEGER PRIMARY KEY AUTOINCREMENT, login VARCHAR(64) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL);
            CREATE TABLE system_settings (key VARCHAR(100) PRIMARY KEY, value TEXT, description TEXT, updated_at DATETIME);
            CREATE TABLE universities (id INTEGER PRIMARY KEY, name TEXT, short_name TEXT,
                                      city TEXT, email_domains TEXT, is_active BOOLEAN);
            CREATE TABLE users (id BIGINT PRIMARY KEY, university_id INTEGER);
            CREATE TABLE profiles (id VARCHAR(36) PRIMARY KEY, user_id BIGINT UNIQUE);
            CREATE TABLE employers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_name VARCHAR(200) NOT NULL,
                contact_name VARCHAR(100) NOT NULL,
                login VARCHAR(64) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                created_by INTEGER,
                company_description TEXT,
                vacancies_description TEXT,
                tg_contact VARCHAR(100),
                website VARCHAR(200),
                is_active BOOLEAN DEFAULT 1,
                created_at DATETIME
            );
            CREATE TABLE employer_profile_access (
                id VARCHAR(36) PRIMARY KEY,
                employer_id INTEGER NOT NULL,
                profile_id VARCHAR(36) NOT NULL,
                granted_by INTEGER,
                note TEXT,
                status VARCHAR(20) DEFAULT 'new',
                hr_comment TEXT,
                hr_rating INTEGER DEFAULT 0,
                hr_recommendation VARCHAR(20) DEFAULT 'neutral',
                hr_tags VARCHAR(500),
                viewed_at DATETIME,
                granted_at DATETIME,
                CONSTRAINT uq_employer_profile_access_pair UNIQUE (employer_id, profile_id)
            );
            """
        )
        conn.commit()
    finally:
        conn.close()

    old_db_url = settings.DATABASE_URL
    norm_root = os.path.normcase(os.path.abspath(ROOT_DIR))
    orig_sys_path = list(sys.path)
    try:
        sys.path[:] = [
            p for p in sys.path
            if p not in ("", ".") and os.path.normcase(os.path.abspath(p)) != norm_root
        ]
        for k in [k for k in sys.modules if k == "alembic" or k.startswith("alembic.")]:
            mod_file = getattr(sys.modules[k], "__file__", "") or ""
            if not mod_file or os.path.normcase(os.path.abspath(mod_file)).startswith(norm_root):
                sys.modules.pop(k, None)
        from alembic.config import Config
        from alembic import command

        settings.DATABASE_URL = f"sqlite+aiosqlite:///{mig_db.as_posix()}"
        cfg = Config(os.path.join(ROOT_DIR, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(ROOT_DIR, "alembic"))
        # The minimal 033 fixture covers HR and campuses, not later swipe migrations.
        await asyncio.to_thread(command.upgrade, cfg, "035_hr_growth_monetization_v2")
        with sqlite3.connect(str(mig_db)) as checkpoint:
            assert checkpoint.execute("SELECT version_num FROM alembic_version").fetchall() == [("035_hr_growth_monetization_v2",)]
        checkpoint.close()
        await asyncio.to_thread(command.upgrade, cfg, "036_campuses")
    finally:
        settings.DATABASE_URL = old_db_url
        sys.path[:] = orig_sys_path

    chk = sqlite3.connect(str(mig_db))
    try:
        ver = chk.execute("SELECT version_num FROM alembic_version").fetchall()
        assert ver == [("036_campuses",)]
        assert chk.execute("SELECT 1 FROM universities WHERE aliases LIKE '%Пироговка%'").fetchone() == (1,)
        tables = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"employer_registration_requests", "employer_payments"}.issubset(tables)
        prof_cols = {r[1] for r in chk.execute("PRAGMA table_info(profiles)").fetchall()}
        assert {"career_resume_url", "career_resume_filename", "career_resume_uploaded_at"}.issubset(prof_cols)
        assert {"filter_university_id", "filter_years"}.issubset(prof_cols)
        emp_cols = {r[1] for r in chk.execute("PRAGMA table_info(employers)").fetchall()}
        assert {"bonus_likes_today", "bonus_likes_date"}.issubset(emp_cols)
    finally:
        chk.close()

    # 2) Bot keyboard & callback handler for HR PDF resume
    vac_uuid = uuid.uuid4()
    kb = hr_candidate_swipe_keyboard(vac_uuid, v2_env.student_a_id, has_resume=True)
    cbs = [btn.callback_data for row in kb.inline_keyboard for btn in row if btn.callback_data]
    resume_cb = next((cb for cb in cbs if cb.startswith("hrswipe:resume:")), None)
    assert resume_cb is not None
    assert len(resume_cb.encode("utf-8")) <= 64

    local_dir = tmp_path / "uploads" / "resumes"
    local_dir.mkdir(parents=True, exist_ok=True)
    pdf_bytes = b"%PDF-1.4\n%BotTest\n%%EOF\n"
    (local_dir / "bot_cv.pdf").write_bytes(pdf_bytes)
    monkeypatch.chdir(tmp_path)

    async with v2_env.session_factory() as db:
        vac = Vacancy(
            id=vac_uuid,
            employer_id=v2_env.employer_id,
            title="Bot Resume Vac",
            direction="it",
            employment_type="internship",
            work_format="remote",
            short_pitch="Bot pitch",
            description="Bot desc",
            status="active",
        )
        db.add(vac)
        db.add(
            EmployerRecruiter(
                employer_id=v2_env.employer_id,
                tg_user_id=v2_env.student_b_id,
                role="recruiter",
                display_name="HR Oleg",
                linked_via="test",
                is_active=True,
            )
        )
        prof_a = (await db.execute(select(Profile).where(Profile.user_id == v2_env.student_a_id))).scalar_one()
        prof_a.career_resume_url = "local_resume:bot_cv.pdf"
        prof_a.career_resume_filename = "ivan_bot.pdf"
        hr_user = (await db.execute(select(User).where(User.id == v2_env.student_b_id))).scalar_one()
        await db.commit()

        cb_mock = SimpleNamespace(
            data=resume_cb,
            answer=AsyncMock(),
            message=SimpleNamespace(answer_document=AsyncMock()),
        )
        await cb_hr_candidate_resume(cb_mock, hr_user, db)
        assert cb_mock.message.answer_document.await_count == 1
        doc_kw = cb_mock.message.answer_document.await_args.kwargs
        assert doc_kw["document"].filename == "ivan_bot.pdf"
        assert doc_kw["document"].data == pdf_bytes

        # Privacy off blocks download
        priv_a = (await db.execute(select(UserPrivacy).where(UserPrivacy.user_id == v2_env.student_a_id))).scalar_one()
        priv_a.allow_employer_access = False
        await db.commit()

        cb_blocked = SimpleNamespace(
            data=resume_cb,
            answer=AsyncMock(),
            message=SimpleNamespace(answer_document=AsyncMock()),
        )
        await cb_hr_candidate_resume(cb_blocked, hr_user, db)
        assert cb_blocked.message.answer_document.await_count == 0
        assert cb_blocked.answer.await_args.kwargs.get("show_alert") is True

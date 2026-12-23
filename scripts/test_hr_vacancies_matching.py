"""
Комплексный E2E-сьют (4 уровня: Tier 1..Tier 4) для двусторонней системы мэтчинга
«Вакансии (HR) <-> Соискатели» в StudMatch.

Независим от conftest.py. Все новые M1..M6 символы импортируются внутри фикстур/тестов,
чтобы `pytest --collect-only` проходил чисто до слияния M1..M6, а отсутствующие символы
в M7 падали явно (без skip).
"""
from __future__ import annotations

import ast
import asyncio
import csv
import hashlib
import hmac
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

# ── Окружение до импорта модулей приложения ────────────────────────
os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_HR_VACANCIES_E2E")
os.environ.setdefault("EXTRA_BOT_TOKENS", "")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("TESTING", "true")

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import pytest
from scripts.http_fixtures import cookie_headers
import pytest_asyncio
from PIL import Image
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PG_UUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import selectinload
from sqlalchemy.pool import NullPool
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey

from bot.config import settings
from bot.utils import dynamic_settings, multi_bot
from database import migrations as db_migrations
from database import models as db_models
from database import session as db_session_mod
from database.migrations import ALEMBIC_SYNC_STATEMENT, MIGRATION_STATEMENTS, ensure_database_schema
from database.models import (
    Admin,
    AdminAuditLog,
    AdminRole,
    Base,
    Employer,
    EmployerProfileAccess,
    EmployerRequest,
    ModeEnum,
    Profile,
    ReportStatus,
    SystemSetting,
    University,
    User,
    UserPrivacy,
)
from web import dependencies as web_deps
from web.dependencies import (
    create_token,
    generate_csrf_token,
    get_db,
    hash_password,
)
from web.main import app
from web.routers.webapp import create_student_token
from web.utils import uploads as upload_utils

# SQLite компиляторы и адаптеры (гарантируем совместимость до любых engine.begin)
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
    def _on_connect(dbapi_connection, connection_record):
        def _date_trunc(part, val):
            if val is None:
                return None
            try:
                d = datetime.fromisoformat(str(val))
                return d.strftime("%Y-%m-%d 00:00:00")
            except Exception:
                return str(val)[:10]

        dbapi_connection.create_function("date_trunc", 2, _date_trunc)
        try:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
        except Exception:
            pass


def _reset_local_security_state() -> None:
    web_deps._login_attempts_local.clear()
    web_deps._revoked_jtis_local.clear()
    web_deps._pwd_changed_local.clear()
    dynamic_settings._redis_pool = None
    dynamic_settings._redis_disabled_until = 0.0


@pytest_asyncio.fixture
async def test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Изолированный файл SQLite (NullPool + date_trunc) + ASGI HTTP/WS + мок пушей и upload dir."""
    _reset_local_security_state()

    db_file = tmp_path / "hr_matching_e2e.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(
        db_url,
        poolclass=NullPool,
        connect_args={"timeout": 30},
    )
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

    upload_dir = tmp_path / "avatars"
    upload_dir.mkdir(parents=True, exist_ok=True)

    # Импорт M1..M6 модулей внутри фикстуры (безопасно для --collect-only до M7)
    from services import vacancy_matching as vacancy_matching_svc
    from web.services import vacancy_ws

    mock_push = AsyncMock(return_value=SimpleNamespace(message_id=1001))

    app.dependency_overrides[get_db] = _override_get_db
    monkeypatch.setattr(db_session_mod, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(dynamic_settings, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(multi_bot, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(vacancy_ws, "AsyncSessionLocal", TestSession)
    monkeypatch.setattr(web_deps, "_get_auth_redis", lambda: None)
    monkeypatch.setattr(dynamic_settings, "get_redis_client", lambda: None)
    monkeypatch.setattr(upload_utils, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(multi_bot, "send_message_to_user", mock_push)
    if hasattr(vacancy_matching_svc, "send_message_to_user"):
        monkeypatch.setattr(vacancy_matching_svc, "send_message_to_user", mock_push)

    # Важно: синхронизируем также UPLOAD_DIR если роутер импортировал его напрямую
    try:
        from web.routers.employer import settings as emp_settings_mod
        if hasattr(emp_settings_mod, "UPLOAD_DIR"):
            monkeypatch.setattr(emp_settings_mod, "UPLOAD_DIR", str(upload_dir))
    except Exception:
        pass

    await ensure_database_schema(engine)

    async with TestSession() as seed_db:
        uni = (await seed_db.scalars(select(University).where(University.short_name == "РУДН"))).one()
        uni2 = (await seed_db.scalars(select(University).where(University.short_name == "МГУ"))).one()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://stud-match.ru") as client:
        yield SimpleNamespace(
            session_factory=TestSession,
            engine=engine,
            db_file=db_file,
            db_url=db_url,
            client=client,
            mock_push=mock_push,
            upload_dir=upload_dir,
            uni_id=uni.id,
            uni2_id=uni2.id,
            tmp_path=tmp_path,
        )

    app.dependency_overrides.pop(get_db, None)
    _reset_local_security_state()
    await engine.dispose()


# ── Хелперы для создания сущностей, токенов и запросов ──────────────

def sign_init_data(user_dict: Dict[str, Any], bot_token: Optional[str] = None, auth_date: Optional[int] = None) -> str:
    tok = bot_token or settings.BOT_TOKEN
    ts = auth_date or int(datetime.now(timezone.utc).timestamp())
    params = {
        "auth_date": str(ts),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(user_dict, separators=(",", ":"), ensure_ascii=False),
    }
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret_key = hmac.new(b"WebAppData", tok.encode("utf-8"), hashlib.sha256).digest()
    params["hash"] = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    return urlencode(params)


def student_headers(user_id: int, tg_username: Optional[str] = None) -> Dict[str, str]:
    tok = create_student_token(user_id=user_id, tg_username=tg_username)
    return {"Authorization": f"Bearer {tok}"}


def employer_cookies_and_csrf(employer_id: int) -> Tuple[Dict[str, str], Dict[str, str]]:
    tok = create_token({"employer_id": employer_id})
    csrf = generate_csrf_token(tok)
    return {"employer_token": tok}, {"X-CSRF-Token": csrf}


def admin_cookies_and_csrf(admin_id: int, role: str = "superadmin") -> Tuple[Dict[str, str], Dict[str, str], str]:
    tok = create_token({"admin_id": admin_id, "role": role})
    csrf = generate_csrf_token(tok)
    return {"admin_token": tok}, {"X-CSRF-Token": csrf}, csrf


def make_test_png_bytes(color: Tuple[int, int, int] = (99, 102, 241)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=color).save(buf, format="PNG")
    return buf.getvalue()


async def create_student_with_profile(
    db: AsyncSession,
    *,
    user_id: int,
    name: str = "Иван Петров",
    tg_username: Optional[str] = "ivan_dev",
    email: Optional[str] = None,
    email_verified: bool = True,
    university_id: Optional[int] = None,
    age: Optional[int] = 21,
    year: Optional[int] = 3,
    major: str = "Прикладная математика",
    career_skills: str = "Python, FastAPI, SQL",
    career_work_format: str = "remote",
    career_is_complete: bool = True,
    is_complete: bool = True,
    is_visible: bool = True,
    is_active: bool = True,
    consent_given: bool = True,
    rating_score: float = 120.0,
    premium_until: Optional[datetime] = None,
    photos: Optional[List[str]] = None,
    allow_employer_access: Optional[bool] = True,
    hide_age: bool = False,
    hide_course: bool = False,
    hide_email: bool = False,
    private_photos: Optional[List[str]] = None,
    create_privacy_row: bool = True,
) -> Tuple[User, Profile]:
    u_email = email if email is not None else f"u{user_id}@rudn.ru"
    user = User(
        id=user_id,
        tg_username=tg_username,
        email=u_email,
        email_verified=email_verified,
        university_id=university_id,
        consent_given=consent_given,
        is_active=is_active,
        mode=ModeEnum.career,
        premium_until=premium_until,
        last_active_at=datetime.now(timezone.utc),
    )
    db.add(user)
    await db.flush()

    photo_list = photos if photos is not None else [f"photo_{user_id}_0", f"photo_{user_id}_1"]
    profile = Profile(
        id=uuid.uuid4(),
        user_id=user_id,
        name=name,
        age=age,
        year=year,
        major=major,
        goal="Ищу крутую стажировку",
        avatar_file_id=photo_list[0] if photo_list else None,
        photos=photo_list,
        rating_score=rating_score,
        is_visible=is_visible,
        is_complete=is_complete,
        career_avatar_file_id=photo_list[0] if photo_list else None,
        career_goal="Backend Python / FastAPI стажировка",
        career_custom_skills=career_skills,
        career_portfolio_url="https://github.com/student-dev",
        career_work_format=career_work_format,
        career_is_complete=career_is_complete,
    )
    db.add(profile)
    await db.flush()

    if create_privacy_row:
        priv = UserPrivacy(
            id=uuid.uuid4(),
            user_id=user_id,
            allow_employer_access=True if allow_employer_access is None else allow_employer_access,
            hide_age=hide_age,
            hide_course=hide_course,
            hide_email=hide_email,
            private_photos=private_photos or [],
        )
        db.add(priv)

    await db.commit()
    await db.refresh(profile)
    user = (
        await db.execute(
            select(User)
            .options(
                selectinload(User.profile),
                selectinload(User.privacy),
                selectinload(User.university),
            )
            .where(User.id == user_id)
        )
    ).scalar_one()
    return user, profile


async def create_employer_entity(
    db: AsyncSession,
    *,
    company_name: str = "Acme Tech",
    contact_name: str = "HR Анна",
    login: Optional[str] = None,
    password: str = "StrongPass123",
    tg_contact: Optional[str] = None,
    is_active: bool = True,
    max_active_vacancies: int = 3,
    daily_likes_limit: int = 30,
    tariff_name: str = "free",
    tariff_until: Optional[datetime] = None,
) -> Employer:
    emp = Employer(
        company_name=company_name,
        contact_name=contact_name,
        login=login or f"hr_{uuid.uuid4().hex[:8]}",
        password_hash=hash_password(password),
        tg_contact=tg_contact,
        is_active=is_active,
        max_active_vacancies=max_active_vacancies,
        daily_likes_limit=daily_likes_limit,
        tariff_name=tariff_name,
        tariff_until=tariff_until,
    )
    db.add(emp)
    await db.commit()
    await db.refresh(emp)
    return emp


async def create_admin_entity(
    db: AsyncSession,
    *,
    login: Optional[str] = None,
    role: AdminRole = AdminRole.superadmin,
    tg_user_id: Optional[int] = 999001,
) -> Admin:
    adm = Admin(
        login=login or f"adm_{uuid.uuid4().hex[:6]}",
        password_hash=hash_password("AdminPass123"),
        role=role,
        tg_user_id=tg_user_id,
        is_active=True,
    )
    db.add(adm)
    await db.commit()
    await db.refresh(adm)
    return adm


async def create_vacancy_entity(
    db: AsyncSession,
    employer_id: int,
    *,
    title: str = "Стажёр Python / FastAPI",
    direction: str = "it",
    employment_type: str = "internship",
    work_format: str = "remote",
    city: Optional[str] = "Москва",
    salary_min: Optional[int] = 50000,
    salary_max: Optional[int] = 80000,
    is_paid: bool = True,
    required_skills: Optional[List[str]] = None,
    target_min_year: Optional[int] = 2,
    target_max_year: Optional[int] = 5,
    short_pitch: str = "Разработка высоконагруженных API",
    description: str = "Пишем сервисы на Python/FastAPI и PostgreSQL.",
    status: str = "active",
    responsible_recruiter_id: Optional[uuid.UUID] = None,
):
    from database.models import Vacancy

    vac = Vacancy(
        id=uuid.uuid4(),
        employer_id=employer_id,
        responsible_recruiter_id=responsible_recruiter_id,
        title=title,
        direction=direction,
        employment_type=employment_type,
        work_format=work_format,
        city=city,
        salary_min=salary_min,
        salary_max=salary_max,
        is_paid=is_paid,
        required_skills=required_skills if required_skills is not None else ["Python", "FastAPI"],
        target_min_year=target_min_year,
        target_max_year=target_max_year,
        short_pitch=short_pitch,
        description=description,
        status=status,
        published_at=datetime.now(timezone.utc) if status == "active" else None,
    )
    db.add(vac)
    await db.commit()
    await db.refresh(vac)
    return vac


async def create_invite_token_entity(
    db: AsyncSession,
    employer_id: int,
    *,
    token: Optional[str] = None,
    max_uses: int = 1,
    uses_count: int = 0,
    expires_at: Optional[datetime] = None,
    is_active: bool = True,
    created_by_admin_id: Optional[int] = None,
):
    from database.models import EmployerInviteToken

    inv = EmployerInviteToken(
        id=uuid.uuid4(),
        employer_id=employer_id,
        token=token or uuid.uuid4().hex[:16],
        created_by_admin_id=created_by_admin_id,
        max_uses=max_uses,
        uses_count=uses_count,
        expires_at=expires_at or (datetime.now(timezone.utc) + timedelta(days=2)),
        is_active=is_active,
    )
    db.add(inv)
    await db.commit()
    await db.refresh(inv)
    return inv


async def link_recruiter_entity(
    db: AsyncSession,
    employer_id: int,
    tg_user_id: int,
    *,
    display_name: str = "Рекрутер Мария",
    role: str = "recruiter",
    is_active: bool = True,
    linked_via: str = "invite",
):
    from database.models import EmployerRecruiter

    rec = EmployerRecruiter(
        id=uuid.uuid4(),
        employer_id=employer_id,
        tg_user_id=tg_user_id,
        display_name=display_name,
        role=role,
        is_active=is_active,
        linked_via=linked_via,
    )
    db.add(rec)
    await db.commit()
    await db.refresh(rec)
    return rec


def _vacancy_payload(**overrides) -> Dict[str, Any]:
    data = {
        "title": "Junior Python Developer",
        "direction": "it",
        "employment_type": "internship",
        "work_format": "remote",
        "city": "Москва",
        "salary_min": 60000,
        "salary_max": 90000,
        "is_paid": True,
        "salary_comment": "На руки",
        "required_skills": ["Python", "FastAPI", "SQL"],
        "target_min_year": 2,
        "target_max_year": 4,
        "short_pitch": "Стажировка в продуктовой команде",
        "description": "Разработка API, тестов и интеграций.",
    }
    data.update(overrides)
    return data


def _extract_items(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "vacancies", "candidates", "matches", "messages", "feed", "data", "results"):
            val = payload.get(key)
            if isinstance(val, list):
                return val
    raise AssertionError(f"Unexpected list payload shape: {payload!r}")


def _extract_id(obj: Dict[str, Any]) -> str:
    for key in ("id", "vacancy_id", "match_id", "user_id", "candidate_user_id"):
        if obj.get(key) is not None:
            return str(obj[key])
    raise AssertionError(f"Could not extract ID from {obj!r}")


def _extract_matched(body: Dict[str, Any]) -> bool:
    assert "matched" in body or "is_match" in body, f"Expected 'matched' or 'is_match' in swipe response: {body!r}"
    return bool(body.get("matched", body.get("is_match")))


def _recv_until_type(ws: Any, target_type: str, max_frames: int = 6) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    seen: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = ws.receive_json()
        seen.append(frame)
        if isinstance(frame, dict) and frame.get("type") == target_type:
            return frame, seen
    raise AssertionError(f"Did not receive WS frame type={target_type!r} within {max_frames} frames; seen={seen!r}")


def _recv_until_text(ws: Any, needle: str, max_frames: int = 6) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    seen: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = ws.receive_json()
        seen.append(frame)
        if needle in json.dumps(frame, ensure_ascii=False):
            return frame, seen
    raise AssertionError(f"Did not receive WS frame containing {needle!r} within {max_frames} frames; seen={seen!r}")


def _collect_bot_outputs(bot_mock: Any, msg: Any = None) -> str:
    parts: List[str] = []

    def _harvest(call_obj: Any) -> None:
        for arg in getattr(call_obj, "args", ()):
            for attr in ("text", "caption", "reply_markup"):
                val = getattr(arg, attr, None)
                if val is not None:
                    parts.append(str(val))
            if isinstance(arg, str):
                parts.append(arg)
        for k, v in getattr(call_obj, "kwargs", {}).items():
            if k in ("text", "caption", "reply_markup") and v is not None:
                parts.append(str(v))

    for target in (
        bot_mock,
        getattr(bot_mock, "send_message", None),
        getattr(bot_mock, "send_photo", None),
        getattr(bot_mock, "edit_message_text", None),
        getattr(bot_mock, "edit_message_caption", None),
    ):
        if target is not None and hasattr(target, "await_args_list"):
            for c in target.await_args_list:
                _harvest(c)

    if msg is not None:
        for attr in ("answer", "edit_text", "answer_photo", "edit_caption"):
            m = getattr(msg, attr, None)
            if m is not None and hasattr(m, "await_args_list"):
                for c in m.await_args_list:
                    _harvest(c)

    return " ".join(parts)


def _find_vacancy_admin_form(html_text: str, vac_id: Any, action_kw: str) -> str:
    direct = re.search(rf'action="(/admin/vacancies/{vac_id}/[^"]*{action_kw}[^"]*)"', html_text, re.I)
    if direct:
        return direct.group(1)
    for m in re.finditer(rf'<form\b[^>]*action="(/admin/vacancies/{vac_id}/[^"]*)"[^>]*>(.*?)</form>', html_text, re.S | re.I):
        action_url, body = m.group(1), m.group(2)
        if re.search(rf'(?:value|data-action)=["\']{action_kw}["\']|{action_kw}', body, re.I):
            return action_url
    fallback = re.search(rf'action="(/admin/vacancies/{vac_id}/(?:status|moderate)[^"]*)"', html_text, re.I)
    if fallback:
        return fallback.group(1)
    raise AssertionError(f"Admin vacancy form for {vac_id} action={action_kw!r} not found")


def _find_report_admin_form(html_text: str, rep_id: Any, action_kw: str = "resolve") -> str:
    direct = re.search(rf'action="(/admin/vacancies/(?:reports/)?[^"]*{rep_id}[^"]*{action_kw}[^"]*)"', html_text, re.I)
    if direct:
        return direct.group(1)
    for m in re.finditer(rf'<form\b[^>]*action="(/admin/vacancies/[^"]*{rep_id}[^"]*)"[^>]*>(.*?)</form>', html_text, re.S | re.I):
        action_url, body = m.group(1), m.group(2)
        if re.search(rf'(?:value|data-action)=["\']{action_kw}["\']|{action_kw}', body, re.I):
            return action_url
    fallback = re.search(rf'action="(/admin/vacancies/[^"]*{rep_id}[^"]*)"', html_text, re.I)
    if fallback:
        return fallback.group(1)
    raise AssertionError(f"Admin report form for {rep_id} action={action_kw!r} not found")


# ═══════════════════════════════════════════════════════════════════════
# TIER 1 — FUNCTIONAL & REQUIREMENT COVERAGE (F1..F12, 68 checks)
# ═══════════════════════════════════════════════════════════════════════

# ── F1: DB Schema, Alembic 034 & SQLite/PG Migration Parity (6) ────────

def test_t1_f1_01_alembic_034_metadata_and_ddl():
    mig_path = Path(ROOT_DIR) / "alembic" / "versions" / "034_hr_vacancies_matching.py"
    assert mig_path.exists(), f"Missing migration file: {mig_path}"
    src = mig_path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    func_names = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert {"upgrade", "downgrade"}.issubset(func_names)

    norm_root = os.path.normcase(os.path.abspath(ROOT_DIR))
    orig_sys_path = list(sys.path)
    sys.path[:] = [
        p for p in sys.path
        if p not in ("", ".") and os.path.normcase(os.path.abspath(p)) != norm_root
    ]
    for k in [k for k in sys.modules if k == "alembic" or k.startswith("alembic.")]:
        mod_file = getattr(sys.modules[k], "__file__", "") or ""
        if not mod_file or os.path.normcase(os.path.abspath(mod_file)).startswith(norm_root):
            sys.modules.pop(k, None)
    try:
        spec = importlib.util.spec_from_file_location("mig_034_hr_vacancies", str(mig_path))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = orig_sys_path

    assert mod.revision == "034_hr_vacancies_matching"
    assert mod.down_revision == "033_multi_bot_source_bot_id"
    assert "uq_employer_profile_access_pair" in src
    for tbl in (
        "employer_recruiters",
        "employer_invite_tokens",
        "vacancies",
        "vacancy_swipes",
        "vacancy_matches",
        "vacancy_chat_messages",
        "vacancy_reports",
    ):
        assert tbl in src, f"Missing table {tbl} in 034 migration"

    all_ddl = "\n".join(MIGRATION_STATEMENTS) + "\n" + ALEMBIC_SYNC_STATEMENT
    assert "UPDATE alembic_version SET version_num = '070_shadow_payout'" in ALEMBIC_SYNC_STATEMENT
    assert "INSERT INTO alembic_version (version_num) VALUES ('070_shadow_payout')" in ALEMBIC_SYNC_STATEMENT
    assert "vacancy_id IS NULL" in all_ddl and "vacancy_id IS NOT NULL" in all_ddl


@pytest.mark.asyncio
async def test_t1_f1_02_fresh_sqlite_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "fresh_034.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", poolclass=NullPool)
    _attach_sqlite_listeners(engine.sync_engine)
    TestSession = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_mod, "AsyncSessionLocal", TestSession)
    try:
        await ensure_database_schema(engine)
        async with engine.connect() as conn:
            tables_res = await conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
            tables = {r[0] for r in tables_res.fetchall()}
            expected_tables = {
                "employers",
                "employer_profile_access",
                "employer_recruiters",
                "employer_invite_tokens",
                "vacancies",
                "vacancy_swipes",
                "vacancy_matches",
                "vacancy_chat_messages",
                "vacancy_reports",
                "system_settings",
            }
            assert expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}"

            emp_cols = {r[1] for r in (await conn.execute(text("PRAGMA table_info('employers')"))).fetchall()}
            assert {"max_active_vacancies", "daily_likes_limit", "tariff_name", "tariff_until", "logo_url"}.issubset(emp_cols)

            epa_cols = {r[1] for r in (await conn.execute(text("PRAGMA table_info('employer_profile_access')"))).fetchall()}
            assert {"vacancy_id", "vacancy_match_id", "source"}.issubset(epa_cols)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_t1_f1_03_pre034_sqlite_migration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "pre034_legacy.db"
    raw_conn = sqlite3.connect(str(db_file))
    try:
        raw_conn.executescript(
            """
            CREATE TABLE universities (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, short_name VARCHAR(20) NOT NULL, email_domains TEXT NOT NULL, city VARCHAR(100) NOT NULL, is_active BOOLEAN DEFAULT 1);
            CREATE TABLE admins (id INTEGER PRIMARY KEY AUTOINCREMENT, login VARCHAR(64) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL, role VARCHAR(20) DEFAULT 'moderator', tg_user_id BIGINT, last_login DATETIME, is_active BOOLEAN DEFAULT 1, created_at DATETIME);
            CREATE TABLE users (id BIGINT PRIMARY KEY, tg_username VARCHAR(64), source_bot_id BIGINT, email VARCHAR(255), email_verified BOOLEAN DEFAULT 0, university_id INTEGER, referrer_id BIGINT, referral_rewarded BOOLEAN DEFAULT 0, consent_given BOOLEAN DEFAULT 0, consent_at DATETIME, is_active BOOLEAN DEFAULT 1, is_fake BOOLEAN DEFAULT 0, auto_match_mode VARCHAR(20), mode VARCHAR(20) DEFAULT 'dating', superlike_balance INTEGER DEFAULT 0, credits_balance INTEGER DEFAULT 0, streak_days INTEGER DEFAULT 0, last_streak_date DATETIME, streak_freeze_count INTEGER DEFAULT 0, today_swipes_count INTEGER DEFAULT 0, last_activity_date DATETIME, streak_broken_at DATETIME, streak_repair_available BOOLEAN DEFAULT 0, streak_milestones_claimed JSON, equipped_frame VARCHAR(50), boost_until DATETIME, premium_until DATETIME, has_bought_starter_pack BOOLEAN DEFAULT 0, last_fortune_spin_at DATETIME, fortune_spins_count INTEGER DEFAULT 0, flood_ban_count INTEGER DEFAULT 0, is_flagged_spammer BOOLEAN DEFAULT 0, last_banned_at DATETIME, last_active_at DATETIME, created_at DATETIME);
            CREATE TABLE profiles (id VARCHAR(36) PRIMARY KEY, user_id BIGINT UNIQUE, name VARCHAR(100), age INTEGER, year INTEGER, major VARCHAR(200), interest_ids JSON, custom_interests TEXT, goal TEXT, gender VARCHAR(20), target_gender VARCHAR(20), filter_min_age INTEGER, filter_max_age INTEGER, filter_min_year INTEGER, filter_max_year INTEGER, filter_major VARCHAR(200), avatar_file_id VARCHAR(200), photos JSON, video_file_id VARCHAR(200), rating_score FLOAT DEFAULT 0, is_visible BOOLEAN DEFAULT 1, is_complete BOOLEAN DEFAULT 0, career_avatar_file_id VARCHAR(200), career_goal TEXT, career_skills JSON, career_custom_skills TEXT, career_portfolio_url VARCHAR(300), career_work_format VARCHAR(50), career_is_complete BOOLEAN DEFAULT 0, project_role VARCHAR(100), project_skills TEXT, project_bio TEXT, project_is_complete BOOLEAN DEFAULT 0, updated_at DATETIME);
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
                hr_recommendation VARCHAR(30),
                hr_tags TEXT,
                granted_at DATETIME,
                viewed_at DATETIME
            );
            CREATE UNIQUE INDEX uq_employer_profile_access_pair ON employer_profile_access (employer_id, profile_id);
            CREATE TABLE system_settings (key VARCHAR(100) PRIMARY KEY, value TEXT NOT NULL, description VARCHAR(255), updated_at DATETIME);
            INSERT INTO employers (company_name, contact_name, login, password_hash, is_active) VALUES ('Legacy Co', 'HR', 'legacy_hr', 'hash', 1);
            """
        )
        raw_conn.commit()
    finally:
        raw_conn.close()

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", poolclass=NullPool)
    _attach_sqlite_listeners(engine.sync_engine)
    TestSession = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_mod, "AsyncSessionLocal", TestSession)
    try:
        await ensure_database_schema(engine)
        async with engine.connect() as conn:
            idxs = {
                r[0]
                for r in (
                    await conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='employer_profile_access'")
                    )
                ).fetchall()
            }
            assert "uq_employer_profile_access_pair" not in idxs, f"Legacy unique index still present: {idxs}"
            assert {"uq_epa_legacy_pair", "uq_epa_vacancy_pair"}.issubset(idxs), f"Missing partial indexes: {idxs}"

        async with TestSession() as session:
            emp = (await session.execute(select(Employer).where(Employer.login == "legacy_hr"))).scalar_one()
            assert emp.max_active_vacancies == 3
            assert emp.daily_likes_limit == 30
            assert emp.tariff_name == "free"

            _, prof = await create_student_with_profile(session, user_id=10103)
            v1 = await create_vacancy_entity(session, emp.id, title="Pre034 Vac 1")
            v2 = await create_vacancy_entity(session, emp.id, title="Pre034 Vac 2")
            session.add_all([
                EmployerProfileAccess(id=uuid.uuid4(), employer_id=emp.id, profile_id=prof.id, vacancy_id=v1.id, source="vacancy_match"),
                EmployerProfileAccess(id=uuid.uuid4(), employer_id=emp.id, profile_id=prof.id, vacancy_id=v2.id, source="vacancy_match"),
            ])
            await session.commit()

            session.add(
                EmployerProfileAccess(id=uuid.uuid4(), employer_id=emp.id, profile_id=prof.id, vacancy_id=v1.id, source="vacancy_match")
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_t1_f1_04_required_skills_list_roundtrip(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as s1:
        emp = await create_employer_entity(s1)
        v1 = await create_vacancy_entity(s1, emp.id, required_skills=["Python", "FastAPI", "SQL"])
        v2 = await create_vacancy_entity(s1, emp.id, title="Empty skills", required_skills=[])
        v1_id, v2_id = v1.id, v2.id

    async with test_env.session_factory() as s2:
        got1 = (await s2.execute(select(Vacancy).where(Vacancy.id == v1_id))).scalar_one()
        got2 = (await s2.execute(select(Vacancy).where(Vacancy.id == v2_id))).scalar_one()
        assert isinstance(got1.required_skills, list)
        assert got1.required_skills == ["Python", "FastAPI", "SQL"]
        assert isinstance(got2.required_skills, list)
        assert got2.required_skills == []


@pytest.mark.asyncio
async def test_t1_f1_05_system_settings_seeded(test_env):
    expected = {
        "vacancies_premoderation": "false",
        "default_hr_max_active_vacancies": "3",
        "default_hr_daily_likes_limit": "30",
        "student_daily_vacancy_likes_limit": "10",
    }
    async with test_env.session_factory() as db:
        rows = (await db.execute(select(SystemSetting).where(SystemSetting.key.in_(list(expected.keys()))))).scalars().all()
        found = {r.key: r.value for r in rows}
    assert found == expected
    for k, v in expected.items():
        assert await dynamic_settings.get_system_setting(k) == v


@pytest.mark.asyncio
async def test_t1_f1_06_partial_unique_indexes(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        _, prof = await create_student_with_profile(db, user_id=10101, university_id=test_env.uni_id)
        vac1 = await create_vacancy_entity(db, emp.id, title="V1")
        vac2 = await create_vacancy_entity(db, emp.id, title="V2")
        emp_id, prof_id, vac1_id, vac2_id = emp.id, prof.id, vac1.id, vac2.id

        acc_v1 = EmployerProfileAccess(
            id=uuid.uuid4(),
            employer_id=emp_id,
            profile_id=prof_id,
            vacancy_id=vac1_id,
            source="vacancy_match",
        )
        acc_v2 = EmployerProfileAccess(
            id=uuid.uuid4(),
            employer_id=emp_id,
            profile_id=prof_id,
            vacancy_id=vac2_id,
            source="vacancy_match",
        )
        acc_legacy = EmployerProfileAccess(
            id=uuid.uuid4(),
            employer_id=emp_id,
            profile_id=prof_id,
            vacancy_id=None,
            source="admin_grant",
        )
        db.add_all([acc_v1, acc_v2, acc_legacy])
        await db.commit()

        # Дубликат с тем же vacancy_id должен падать по uq_epa_vacancy_pair
        db.add(
            EmployerProfileAccess(
                id=uuid.uuid4(),
                employer_id=emp_id,
                profile_id=prof_id,
                vacancy_id=vac1_id,
                source="vacancy_match",
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()

        # Дубликат legacy (vacancy_id IS NULL) должен падать по uq_epa_legacy_pair
        db.add(
            EmployerProfileAccess(
                id=uuid.uuid4(),
                employer_id=emp_id,
                profile_id=prof_id,
                vacancy_id=None,
                source="admin_grant",
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


# ── F2: Recruiter Linking, Auth, Brute-Force & Company Isolation (7) ───

@pytest.mark.asyncio
async def test_t1_f2_01_link_via_invite_token(test_env):
    from database.models import EmployerInviteToken, EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Invite Corp")
        s1, _ = await create_student_with_profile(db, user_id=20101, university_id=test_env.uni_id)
        inv = await create_invite_token_entity(db, emp.id, max_uses=2)

    resp = await test_env.client.post(
        "/api/webapp/hr/link-invite",
        json={"token": inv.token},
        headers=student_headers(s1.id, s1.tg_username),
    )
    assert resp.status_code == 200, resp.text

    async with test_env.session_factory() as db:
        rec = (
            await db.execute(
                select(EmployerRecruiter).where(
                    EmployerRecruiter.employer_id == emp.id,
                    EmployerRecruiter.tg_user_id == s1.id,
                )
            )
        ).scalar_one()
        assert rec.is_active is True
        assert rec.linked_via == "invite"
        inv_db = (await db.execute(select(EmployerInviteToken).where(EmployerInviteToken.id == inv.id))).scalar_one()
        assert inv_db.uses_count == 1


@pytest.mark.asyncio
async def test_t1_f2_02_link_via_hr_credentials(test_env):
    from database.models import EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, login="cred_hr", password="SecretPassword1")
        s2, _ = await create_student_with_profile(db, user_id=20102, university_id=test_env.uni_id)

    headers = student_headers(s2.id, s2.tg_username)
    r1 = await test_env.client.post(
        "/api/webapp/hr/link-credentials",
        json={"login": "cred_hr", "password": "SecretPassword1"},
        headers=headers,
    )
    assert r1.status_code == 200, r1.text

    # Повторный вызов идемпотентен и не создаёт дубль
    r2 = await test_env.client.post(
        "/api/webapp/hr/link-credentials",
        json={"login": "cred_hr", "password": "SecretPassword1"},
        headers=headers,
    )
    assert r2.status_code == 200, r2.text

    async with test_env.session_factory() as db:
        recs = (
            await db.execute(
                select(EmployerRecruiter).where(
                    EmployerRecruiter.employer_id == emp.id,
                    EmployerRecruiter.tg_user_id == s2.id,
                )
            )
        ).scalars().all()
        assert len(recs) == 1
        assert recs[0].linked_via == "password"
        assert recs[0].is_active is True


@pytest.mark.asyncio
async def test_t1_f2_03_multi_recruiter_same_company(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Team Co", login="team_hr", password="TeamPassword1")
        s1, _ = await create_student_with_profile(db, user_id=20103, name="Recruiter One", university_id=test_env.uni_id)
        s2, _ = await create_student_with_profile(db, user_id=20104, name="Recruiter Two", university_id=test_env.uni_id)
        cand, _ = await create_student_with_profile(db, user_id=20105, name="Candidate A", university_id=test_env.uni_id)
        inv = await create_invite_token_entity(db, emp.id, max_uses=2)

    assert (await test_env.client.post("/api/webapp/hr/link-invite", json={"token": inv.token}, headers=student_headers(s1.id))).status_code == 200
    assert (await test_env.client.post("/api/webapp/hr/link-credentials", json={"login": "team_hr", "password": "TeamPassword1"}, headers=student_headers(s2.id))).status_code == 200

    c_resp = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Shared Role"), headers=student_headers(s1.id))
    assert c_resp.status_code in (200, 201), c_resp.text
    vac_id = _extract_id(c_resp.json().get("vacancy", c_resp.json()))

    list_s2 = await test_env.client.get("/api/hr/vacancies", headers=student_headers(s2.id))
    assert list_s2.status_code == 200
    assert any(_extract_id(v) == vac_id for v in _extract_items(list_s2.json()))

    swipe_s2 = await test_env.client.post(
        f"/api/hr/vacancies/{vac_id}/swipe",
        json={"candidate_user_id": cand.id, "action": "like", "comment": "Привет от второго рекрутера"},
        headers=student_headers(s2.id),
    )
    assert swipe_s2.status_code == 200, swipe_s2.text


@pytest.mark.asyncio
async def test_t1_f2_04_hr_status_and_unlink(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Unlink Co")
        s1, _ = await create_student_with_profile(db, user_id=20106, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, s1.id)

    h = student_headers(s1.id)
    st = await test_env.client.get("/api/webapp/hr/status", headers=h)
    assert st.status_code == 200
    assert "Unlink Co" in json.dumps(st.json(), ensure_ascii=False)

    un = await test_env.client.post("/api/webapp/hr/unlink", json={"employer_id": emp.id}, headers=h)
    assert un.status_code == 200, un.text

    after = await test_env.client.get("/api/hr/vacancies", headers=h)
    assert after.status_code == 403


@pytest.mark.asyncio
async def test_t1_f2_05_multi_company_x_employer_id(test_env):
    async with test_env.session_factory() as db:
        emp_a = await create_employer_entity(db, company_name="Alpha LLC")
        emp_b = await create_employer_entity(db, company_name="Beta LLC")
        s1, _ = await create_student_with_profile(db, user_id=20107, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp_a.id, s1.id)
        await link_recruiter_entity(db, emp_b.id, s1.id)
        await create_vacancy_entity(db, emp_a.id, title="Alpha Vac")
        await create_vacancy_entity(db, emp_b.id, title="Beta Vac")

    h = student_headers(s1.id)
    ambiguous = await test_env.client.get("/api/hr/vacancies", headers=h)
    assert ambiguous.status_code in (400, 403, 422), f"Expected ambiguous company error, got {ambiguous.status_code}"

    ra = await test_env.client.get("/api/hr/vacancies", headers={**h, "X-Employer-Id": str(emp_a.id)})
    assert ra.status_code == 200
    titles_a = {v["title"] for v in _extract_items(ra.json())}
    assert titles_a == {"Alpha Vac"}

    rb = await test_env.client.get("/api/hr/vacancies", headers={**h, "X-Employer-Id": str(emp_b.id)})
    assert rb.status_code == 200
    titles_b = {v["title"] for v in _extract_items(rb.json())}
    assert titles_b == {"Beta Vac"}


@pytest.mark.asyncio
async def test_t1_f2_06_strict_cross_company_isolation(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        emp_a = await create_employer_entity(db, company_name="Iso A")
        emp_b = await create_employer_entity(db, company_name="Iso B")
        cand, _ = await create_student_with_profile(db, user_id=20108, university_id=test_env.uni_id)
        vac_a = await create_vacancy_entity(db, emp_a.id, title="Secret A Vacancy")

    # Создаём матч у компании A
    ck_a, _ = employer_cookies_and_csrf(emp_a.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac_a.id), "action": "like"}, headers=student_headers(cand.id))
    m_res = await test_env.client.post(f"/api/hr/vacancies/{vac_a.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck_a))
    match_id = m_res.json()["match_id"]

    # Компания B пытается читать/менять/удалять/свайпать/читать чат компании A
    ck_b, _ = employer_cookies_and_csrf(emp_b.id)
    checks = [
        await test_env.client.put(f"/api/hr/vacancies/{vac_a.id}", json=_vacancy_payload(title="Hacked"), headers=cookie_headers(ck_b)),
        await test_env.client.post(f"/api/hr/vacancies/{vac_a.id}/status", json={"status": "closed"}, headers=cookie_headers(ck_b)),
        await test_env.client.delete(f"/api/hr/vacancies/{vac_a.id}", headers=cookie_headers(ck_b)),
        await test_env.client.get(f"/api/hr/vacancies/{vac_a.id}/feed", headers=cookie_headers(ck_b)),
        await test_env.client.post(f"/api/hr/vacancies/{vac_a.id}/swipe", json={"candidate_user_id": cand.id, "action": "skip"}, headers=cookie_headers(ck_b)),
        await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", headers=cookie_headers(ck_b)),
        await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "hack"}, headers=cookie_headers(ck_b)),
    ]
    for r in checks:
        assert r.status_code in (403, 404), f"Cross-company access leaked: {r.request.url} -> {r.status_code}"

    async with test_env.session_factory() as db:
        vac_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac_a.id))).scalar_one()
        assert vac_db.title == "Secret A Vacancy"
        assert vac_db.status == "active"


@pytest.mark.asyncio
async def test_t1_f2_07_dual_auth_bearer_no_csrf(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        rec_user, _ = await create_student_with_profile(db, user_id=20109, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_user.id)

    # Bearer токен без cookies и без X-CSRF-Token не должен блокироваться CSRF
    r_bearer = await test_env.client.post(
        "/api/hr/vacancies",
        json=_vacancy_payload(title="Bearer Created"),
        headers=student_headers(rec_user.id),
    )
    assert r_bearer.status_code in (200, 201), r_bearer.text

    # Cookie employer_token также работает на том же эндпоинте
    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    r_cookie = await test_env.client.post(
        "/api/hr/vacancies",
        json=_vacancy_payload(title="Cookie Created"),
        headers=cookie_headers(ck_emp),
    )
    assert r_cookie.status_code in (200, 201), r_cookie.text


# ── F3: Vacancy CRUD, Status Transitions & Quota Request (5) ──────────

@pytest.mark.asyncio
async def test_t1_f3_01_create_vacancy(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)

    ck, _ = employer_cookies_and_csrf(emp.id)
    resp = await test_env.client.post(
        "/api/hr/vacancies",
        json=_vacancy_payload(title="Backend Python Intern", required_skills=["Python", "FastAPI"]),
        headers=cookie_headers(ck),
    )
    assert resp.status_code in (200, 201), resp.text
    vac_id = uuid.UUID(_extract_id(resp.json().get("vacancy", resp.json())))

    async with test_env.session_factory() as db:
        v = (await db.execute(select(Vacancy).where(Vacancy.id == vac_id))).scalar_one()
        assert v.title == "Backend Python Intern"
        assert v.status == "active"
        assert v.published_at is not None
        assert v.required_skills == ["Python", "FastAPI"]


@pytest.mark.asyncio
async def test_t1_f3_02_list_vacancies_with_counters(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        c1, _ = await create_student_with_profile(db, user_id=20301, university_id=test_env.uni_id)
        c2, _ = await create_student_with_profile(db, user_id=20302, university_id=test_env.uni_id)
        v_active = await create_vacancy_entity(db, emp.id, title="Active Role", status="active")
        await create_vacancy_entity(db, emp.id, title="Paused Role", status="paused")

    ck, _ = employer_cookies_and_csrf(emp.id)
    # 1 отклик кандидата c1 (и мэтч с c1) + 1 лайк HR к c2
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_active.id), "action": "like"}, headers=student_headers(c1.id))
    await test_env.client.post(f"/api/hr/vacancies/{v_active.id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=cookie_headers(ck))
    await test_env.client.post(f"/api/hr/vacancies/{v_active.id}/swipe", json={"candidate_user_id": c2.id, "action": "like"}, headers=cookie_headers(ck))

    resp = await test_env.client.get("/api/hr/vacancies", headers=cookie_headers(ck))
    assert resp.status_code == 200
    payload = resp.json()
    items = _extract_items(payload)
    assert len(items) == 2
    active_item = next(x for x in items if _extract_id(x) == str(v_active.id))
    assert active_item["responses_count"] >= 1
    assert active_item["hr_likes_count"] >= 2
    assert active_item["matches_count"] == 1
    if isinstance(payload, dict) and "quota" in payload:
        q = payload["quota"]
        assert "active_count" in q or "used" in q, f"Expected active_count/used in quota: {q!r}"
        assert q.get("active_count", q.get("used")) == 1
        assert q["limit"] == 3


@pytest.mark.asyncio
async def test_t1_f3_03_update_vacancy(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id, title="Old Title", salary_max=70000)

    ck, _ = employer_cookies_and_csrf(emp.id)
    resp = await test_env.client.put(
        f"/api/hr/vacancies/{vac.id}",
        json=_vacancy_payload(
            title="Updated Title",
            salary_max=110000,
            required_skills=["Python", "Docker"],
            work_format="hybrid",
        ),
        headers=cookie_headers(ck),
    )
    assert resp.status_code == 200, resp.text

    async with test_env.session_factory() as db:
        v = (await db.execute(select(Vacancy).where(Vacancy.id == vac.id))).scalar_one()
        assert v.title == "Updated Title"
        assert v.salary_max == 110000
        assert v.work_format == "hybrid"
        assert v.required_skills == ["Python", "Docker"]


@pytest.mark.asyncio
async def test_t1_f3_04_status_transitions_and_delete(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=1)
        v1 = await create_vacancy_entity(db, emp.id, title="Lifecycle Vac", status="active")

    ck, _ = employer_cookies_and_csrf(emp.id)
    for target_status in ("paused", "active", "closed"):
        r = await test_env.client.post(
            f"/api/hr/vacancies/{v1.id}/status",
            json={"status": target_status},
            headers=cookie_headers(ck),
        )
        assert r.status_code == 200, r.text
        async with test_env.session_factory() as db:
            v_db = (await db.execute(select(Vacancy).where(Vacancy.id == v1.id))).scalar_one()
            assert v_db.status == target_status

    # Создаём ещё одну вакансию (слот свободен после closed) и удаляем через DELETE
    r_create = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="To Delete"), headers=cookie_headers(ck))
    assert r_create.status_code in (200, 201)
    v2_id = _extract_id(r_create.json().get("vacancy", r_create.json()))

    r_del = await test_env.client.delete(f"/api/hr/vacancies/{v2_id}", headers=cookie_headers(ck))
    assert r_del.status_code == 200, r_del.text

    # После удаления слот должен быть свободен
    r_after = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="After Delete"), headers=cookie_headers(ck))
    assert r_after.status_code in (200, 201), r_after.text


@pytest.mark.asyncio
async def test_t1_f3_05_quota_expansion_request(test_env, monkeypatch: pytest.MonkeyPatch):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Growth Co")
        adm = await create_admin_entity(db, tg_user_id=998001)

    monkeypatch.setattr(settings, "ADMIN_TG_IDS", str(adm.tg_user_id))
    test_env.mock_push.reset_mock()
    ck, _ = employer_cookies_and_csrf(emp.id)
    resp = await test_env.client.post(
        "/api/hr/quota-request",
        json={"message": "Нужен тариф Pro на 10 вакансий"},
        headers=cookie_headers(ck),
    )
    assert resp.status_code == 200, resp.text
    assert test_env.mock_push.await_count >= 1
    notified_ids = [c.args[0] if c.args else c.kwargs.get("user_id") for c in test_env.mock_push.await_args_list]
    assert adm.tg_user_id in notified_ids
    texts = " ".join(str(c.args[1] if len(c.args) > 1 else c.kwargs.get("text", "")) for c in test_env.mock_push.await_args_list)
    assert "Growth Co" in texts


# ── F4: HR & Student Feeds, Smart Scoring, Filters & Swipes (6) ───────

@pytest.mark.asyncio
async def test_t1_f4_01_hr_candidate_feed_filters(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id, required_skills=["Python", "SQL"])
        u1, _ = await create_student_with_profile(
            db, user_id=20401, name="RUDN Y2", university_id=test_env.uni_id,
            year=2, career_work_format="remote", email_verified=True, rating_score=150.0, career_skills="Python, FastAPI"
        )
        u2, _ = await create_student_with_profile(
            db, user_id=20402, name="MSU Y4", university_id=test_env.uni2_id,
            year=4, career_work_format="office", email_verified=False, rating_score=50.0, career_skills="Figma, UI"
        )

    ck, _ = employer_cookies_and_csrf(emp.id)
    r_uni = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?university_id={test_env.uni_id}", headers=cookie_headers(ck))
    assert [int(x["user_id"]) for x in _extract_items(r_uni.json())] == [u1.id]

    r_year = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?min_year=3&max_year=5", headers=cookie_headers(ck))
    assert [int(x["user_id"]) for x in _extract_items(r_year.json())] == [u2.id]

    r_fmt = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?work_format=remote", headers=cookie_headers(ck))
    assert [int(x["user_id"]) for x in _extract_items(r_fmt.json())] == [u1.id]

    r_ver = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?only_verified=true&min_rating=100", headers=cookie_headers(ck))
    assert [int(x["user_id"]) for x in _extract_items(r_ver.json())] == [u1.id]

    r_skill = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?skills_q=Figma", headers=cookie_headers(ck))
    assert [int(x["user_id"]) for x in _extract_items(r_skill.json())] == [u2.id]


@pytest.mark.asyncio
async def test_t1_f4_02_hr_feed_smart_scoring_and_incoming_top(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id, work_format="remote", required_skills=["Python", "SQL"])
        # Кандидат 1: без совпадения навыков, но откликнулся сам -> должен быть №1
        c1, _ = await create_student_with_profile(
            db, user_id=20403, name="Incoming Cand", university_id=test_env.uni_id,
            career_skills="Marketing", career_work_format="office", rating_score=10.0,
        )
        # Кандидат 2: идеальный стек + формат
        c2, _ = await create_student_with_profile(
            db, user_id=20404, name="Perfect Match", university_id=test_env.uni_id,
            career_skills="Python, SQL, Docker", career_work_format="remote", rating_score=200.0,
        )
        # Кандидат 3: нет совпадений
        c3, _ = await create_student_with_profile(
            db, user_id=20405, name="Zero Match", university_id=test_env.uni_id,
            career_skills="Accounting", career_work_format="office", rating_score=20.0,
        )

    await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like", "comment": "Хочу к вам!"},
        headers=student_headers(c1.id),
    )

    ck, _ = employer_cookies_and_csrf(emp.id)
    resp = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    assert resp.status_code == 200
    items = _extract_items(resp.json())
    assert [int(i["user_id"]) for i in items] == [c1.id, c2.id, c3.id]
    assert items[0]["has_candidate_response"] is True
    assert items[0]["candidate_comment"] == "Хочу к вам!"
    assert 0 <= items[1]["match_score"] <= 100
    assert items[1]["match_score"] >= items[2]["match_score"]


@pytest.mark.asyncio
async def test_t1_f4_03_student_vacancy_feed_filters(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="FinTech Lab")
        emp_off = await create_employer_entity(db, company_name="Disabled Co", is_active=False)
        stud, _ = await create_student_with_profile(db, user_id=20406, university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Data Intern", direction="data", work_format="remote", employment_type="internship", is_paid=True, required_skills=["SQL"])
        v2 = await create_vacancy_entity(db, emp.id, title="Design Volunteer", direction="design", work_format="office", employment_type="part_time", is_paid=False, required_skills=["Figma"])
        await create_vacancy_entity(db, emp.id, title="Paused", status="paused")
        await create_vacancy_entity(db, emp_off.id, title="Inactive Emp", status="active")

    h = student_headers(stud.id)
    r_all = await test_env.client.get("/api/webapp/vacancies/feed", headers=h)
    assert {_extract_id(v) for v in _extract_items(r_all.json())} == {str(v1.id), str(v2.id)}

    r_dir = await test_env.client.get("/api/webapp/vacancies/feed?direction=data&work_format=remote&employment_type=internship&only_paid=true", headers=h)
    assert [_extract_id(v) for v in _extract_items(r_dir.json())] == [str(v1.id)]

    r_q = await test_env.client.get("/api/webapp/vacancies/feed?q=Figma", headers=h)
    assert [_extract_id(v) for v in _extract_items(r_q.json())] == [str(v2.id)]


@pytest.mark.asyncio
async def test_t1_f4_04_student_feed_incoming_invite_top(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=20407, career_skills="Python, FastAPI", career_work_format="remote", university_id=test_env.uni_id)
        v_invite = await create_vacancy_entity(db, emp.id, title="Low Match Invite", direction="law", work_format="office", required_skills=["1C"])
        v_high = await create_vacancy_entity(db, emp.id, title="High Match", direction="it", work_format="remote", required_skills=["Python", "FastAPI"])

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post(
        f"/api/hr/vacancies/{v_invite.id}/swipe",
        json={"candidate_user_id": stud.id, "action": "like", "comment": "Приглашаем на стажировку"},
        headers=cookie_headers(ck),
    )

    resp = await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))
    items = _extract_items(resp.json())
    assert [_extract_id(v) for v in items] == [str(v_invite.id), str(v_high.id)]
    assert items[0]["has_hr_invite"] is True
    assert items[0]["hr_invite_comment"] == "Приглашаем на стажировку"


@pytest.mark.asyncio
async def test_t1_f4_05_swipes_skip_like_comment_and_pushes(test_env):
    from database.models import VacancySwipe

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Push Co")
        rec_u, _ = await create_student_with_profile(db, user_id=20408, university_id=test_env.uni_id)
        rec = await link_recruiter_entity(db, emp.id, rec_u.id)
        c1, _ = await create_student_with_profile(db, user_id=20409, name="Skip Me", university_id=test_env.uni_id)
        c2, _ = await create_student_with_profile(db, user_id=20410, name="Like Me", university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Vac 1")
        v2 = await create_vacancy_entity(db, emp.id, title="Vac 2")

    test_env.mock_push.reset_mock()
    # HR (linked recruiter) skips c1 and likes c2 with comment on v1
    r_hr_skip = await test_env.client.post(
        f"/api/hr/vacancies/{v1.id}/swipe",
        json={"candidate_user_id": c1.id, "action": "skip"},
        headers=student_headers(rec_u.id),
    )
    assert r_hr_skip.status_code == 200
    r_hr_like = await test_env.client.post(
        f"/api/hr/vacancies/{v1.id}/swipe",
        json={"candidate_user_id": c2.id, "action": "like", "comment": "Отличный профиль"},
        headers=student_headers(rec_u.id),
    )
    assert r_hr_like.status_code == 200

    # Student c1 skips v1 and likes v2 with cover note
    r_st_skip = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(v1.id), "action": "skip"},
        headers=student_headers(c1.id),
    )
    assert r_st_skip.status_code == 200
    r_st_like = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(v2.id), "action": "like", "comment": "Моё сопроводительное"},
        headers=student_headers(c1.id),
    )
    assert r_st_like.status_code == 200

    # Пропали из последующих фидов
    hr_feed = await test_env.client.get(f"/api/hr/vacancies/{v1.id}/feed", headers=student_headers(rec_u.id))
    hr_ids = {int(x["user_id"]) for x in _extract_items(hr_feed.json())}
    assert c1.id not in hr_ids and c2.id not in hr_ids

    st_feed = await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(c1.id))
    st_ids = {_extract_id(x) for x in _extract_items(st_feed.json())}
    assert str(v1.id) not in st_ids and str(v2.id) not in st_ids

    # Проверяем записи в БД
    async with test_env.session_factory() as db:
        sw = (
            await db.execute(
                select(VacancySwipe).where(
                    VacancySwipe.vacancy_id == v1.id,
                    VacancySwipe.candidate_user_id == c2.id,
                    VacancySwipe.actor_side == "hr",
                )
            )
        ).scalar_one()
        assert sw.action == "like"
        assert sw.comment == "Отличный профиль"
        assert sw.actor_recruiter_id == rec.id

    # Проверяем пуши с deep-link startapp
    serialized_pushes = json.dumps(
        [
            {
                "uid": c.args[0] if c.args else c.kwargs.get("user_id"),
                "text": c.args[1] if len(c.args) > 1 else c.kwargs.get("text"),
                "markup": str(c.kwargs.get("reply_markup")),
            }
            for c in test_env.mock_push.await_args_list
        ],
        ensure_ascii=False,
    )
    assert f"vacancy_{v1.id}" in serialized_pushes
    assert f"hr_vac_{v2.id}" in serialized_pushes


@pytest.mark.asyncio
async def test_t1_f4_06_vacancy_report(test_env):
    from database.models import VacancyReport

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=20411, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    resp = await test_env.client.post(
        f"/api/webapp/vacancies/{vac.id}/report",
        json={"reason": "Фейковая зарплата"},
        headers=student_headers(stud.id),
    )
    assert resp.status_code in (200, 201), resp.text

    async with test_env.session_factory() as db:
        rep = (await db.execute(select(VacancyReport).where(VacancyReport.vacancy_id == vac.id))).scalar_one()
        assert rep.reporter_user_id == stud.id
        assert rep.reason == "Фейковая зарплата"
        assert rep.status == ReportStatus.pending


# ── F5: Atomic Bidirectional Matching & Kanban Sync (5) ───────────────

@pytest.mark.asyncio
async def test_t1_f5_01_mutual_match_db_artifacts(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(db, user_id=20501, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like", "comment": "Сопроводительное"},
        headers=student_headers(cand.id),
    )
    ck, _ = employer_cookies_and_csrf(emp.id)
    r_match = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/swipe",
        json={"candidate_user_id": cand.id, "action": "like", "comment": "Ждём на созвон"},
        headers=cookie_headers(ck),
    )
    assert r_match.status_code == 200
    body = r_match.json()
    assert _extract_matched(body) is True
    match_uuid = uuid.UUID(body["match_id"])

    async with test_env.session_factory() as db:
        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.id == match_uuid))).scalar_one()
        assert m.vacancy_id == vac.id
        assert m.employer_id == emp.id
        assert m.candidate_user_id == cand.id
        assert m.status == "active"

        acc = (
            await db.execute(
                select(EmployerProfileAccess).where(
                    EmployerProfileAccess.employer_id == emp.id,
                    EmployerProfileAccess.profile_id == prof.id,
                    EmployerProfileAccess.vacancy_id == vac.id,
                )
            )
        ).scalar_one()
        assert acc.source == "vacancy_match"
        assert acc.vacancy_match_id == m.id
        assert acc.status == "new"


@pytest.mark.asyncio
async def test_t1_f5_02_initial_system_and_cover_note_messages(test_env):
    from database.models import VacancyChatMessage

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20502, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like", "comment": "Мой опыт Python 2 года"},
        headers=student_headers(cand.id),
    )
    ck, _ = employer_cookies_and_csrf(emp.id)
    r = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/swipe",
        json={"candidate_user_id": cand.id, "action": "like", "comment": "Приглашаем на тех. интервью"},
        headers=cookie_headers(ck),
    )
    match_uuid = uuid.UUID(r.json()["match_id"])

    async with test_env.session_factory() as db:
        msgs = (
            await db.execute(
                select(VacancyChatMessage)
                .where(VacancyChatMessage.match_id == match_uuid)
                .order_by(VacancyChatMessage.created_at)
            )
        ).scalars().all()
        types = {m.msg_type for m in msgs}
        assert "system" in types
        assert "cover_note" in types
        all_text = " | ".join(m.text for m in msgs)
        assert "Мой опыт Python 2 года" in all_text
        assert "Приглашаем на тех. интервью" in all_text


@pytest.mark.asyncio
async def test_t1_f5_03_daily_quest_and_streak_tracking(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20503, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    r_cand = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like"},
        headers=student_headers(cand.id),
    )
    assert r_cand.status_code == 200
    assert _extract_matched(r_cand.json()) is True

    async with test_env.session_factory() as db:
        u = (await db.execute(select(User).where(User.id == cand.id))).scalar_one()
        assert u.last_activity_date is not None or u.streak_days >= 1


@pytest.mark.asyncio
async def test_t1_f5_04_push_notifications_on_mutual_match(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        rec_u, _ = await create_student_with_profile(db, user_id=20504, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        cand, _ = await create_student_with_profile(db, user_id=20505, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    test_env.mock_push.reset_mock()

    r = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/swipe",
        json={"candidate_user_id": cand.id, "action": "like"},
        headers=student_headers(rec_u.id),
    )
    match_id = r.json()["match_id"]
    notified_uids = {c.args[0] if c.args else c.kwargs.get("user_id") for c in test_env.mock_push.await_args_list}
    assert {cand.id, rec_u.id}.issubset(notified_uids)
    markups = " ".join(str(c.kwargs.get("reply_markup")) for c in test_env.mock_push.await_args_list)
    assert f"vchat_{match_id}" in markups


@pytest.mark.asyncio
async def test_t1_f5_05_multi_recruiter_push_routing(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        r1_u, _ = await create_student_with_profile(db, user_id=20506, university_id=test_env.uni_id)
        r2_u, _ = await create_student_with_profile(db, user_id=20507, university_id=test_env.uni_id)
        r1 = await link_recruiter_entity(db, emp.id, r1_u.id, display_name="R1")
        await link_recruiter_entity(db, emp.id, r2_u.id, display_name="R2")
        cand, _ = await create_student_with_profile(db, user_id=20508, university_id=test_env.uni_id)
        v_assigned = await create_vacancy_entity(db, emp.id, title="Assigned R1", responsible_recruiter_id=r1.id)
        v_shared = await create_vacancy_entity(db, emp.id, title="Shared All", responsible_recruiter_id=None)

    # Case A: responsible_recruiter_id = R1 -> уведомляет R1 (и не шлёт R2)
    test_env.mock_push.reset_mock()
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_assigned.id), "action": "like"}, headers=student_headers(cand.id))
    uids_a = {c.args[0] if c.args else c.kwargs.get("user_id") for c in test_env.mock_push.await_args_list}
    assert r1_u.id in uids_a and r2_u.id not in uids_a

    # Case B: responsible_recruiter_id = None -> уведомляет всех активных рекрутеров (R1 и R2)
    test_env.mock_push.reset_mock()
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_shared.id), "action": "like"}, headers=student_headers(cand.id))
    uids_b = {c.args[0] if c.args else c.kwargs.get("user_id") for c in test_env.mock_push.await_args_list}
    assert {r1_u.id, r2_u.id}.issubset(uids_b)


# ── F6: Privacy Filters (5) ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_t1_f6_01_allow_employer_access_false_excluded(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        hidden, _ = await create_student_with_profile(db, user_id=20601, allow_employer_access=False, university_id=test_env.uni_id)
        open_c, _ = await create_student_with_profile(db, user_id=20602, allow_employer_access=True, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    feed = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    assert [int(x["user_id"]) for x in _extract_items(feed.json())] == [open_c.id]

    direct = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": hidden.id, "action": "like"}, headers=cookie_headers(ck))
    assert direct.status_code in (403, 404)


@pytest.mark.asyncio
async def test_t1_f6_02_career_is_complete_false_excluded(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        await create_student_with_profile(db, user_id=20603, is_complete=True, career_is_complete=False, university_id=test_env.uni_id)
        ready, _ = await create_student_with_profile(db, user_id=20604, career_is_complete=True, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    feed = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    assert [int(x["user_id"]) for x in _extract_items(feed.json())] == [ready.id]


@pytest.mark.asyncio
async def test_t1_f6_03_hide_course_omission_and_filter_block(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        cand, _ = await create_student_with_profile(db, user_id=20605, year=3, hide_course=True, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    unfiltered = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    items = _extract_items(unfiltered.json())
    assert len(items) == 1 and int(items[0]["user_id"]) == cand.id
    assert items[0].get("year") is None

    filtered = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?min_year=1&max_year=4", headers=cookie_headers(ck))
    assert _extract_items(filtered.json()) == []


@pytest.mark.asyncio
async def test_t1_f6_04_hide_age_omission(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        await create_student_with_profile(db, user_id=20606, age=21, hide_age=True, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    feed = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    items = _extract_items(feed.json())
    assert len(items) == 1
    assert items[0].get("age") is None


@pytest.mark.asyncio
async def test_t1_f6_05_private_photos_masking_before_match(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        await create_student_with_profile(
            db, user_id=20607,
            photos=["p0_public", "p1_secret"],
            private_photos=["p1_secret"],
            university_id=test_env.uni_id,
        )

    ck, _ = employer_cookies_and_csrf(emp.id)
    feed = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    assert feed.status_code == 200
    item = _extract_items(feed.json())[0]
    photos_json = json.dumps(item.get("photos") or [], ensure_ascii=False)
    assert "p0_public" in photos_json
    assert "p1_secret" not in photos_json
    photos_meta = item.get("photos_meta") or []
    assert any(isinstance(pm, dict) and pm.get("is_private") is True for pm in photos_meta), f"Expected is_private=True in {photos_meta!r}"
    non_private_meta = [pm for pm in photos_meta if not (isinstance(pm, dict) and pm.get("is_private"))]
    assert "p1_secret" not in json.dumps(non_private_meta, ensure_ascii=False)
    assert "p1_secret" not in json.dumps(item, ensure_ascii=False)


# ── F7: Match List, Telegram Mutual Unlock & Unmatch (5) ──────────────

@pytest.mark.asyncio
async def test_t1_f7_01_get_vacancy_matches_student_and_hr(test_env):
    async with test_env.session_factory() as db:
        emp_a = await create_employer_entity(db, company_name="Comp A")
        emp_b = await create_employer_entity(db, company_name="Comp B")
        rec_a, _ = await create_student_with_profile(db, user_id=20700, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp_a.id, rec_a.id)
        cand, _ = await create_student_with_profile(
            db, user_id=20701, tg_username="cand_secret_tg", email="cand_secret@rudn.ru", university_id=test_env.uni_id
        )
        v1 = await create_vacancy_entity(db, emp_a.id, title="Vac A1")
        v2 = await create_vacancy_entity(db, emp_b.id, title="Vac B1")

    ck_a, _ = employer_cookies_and_csrf(emp_a.id)
    ck_b, _ = employer_cookies_and_csrf(emp_b.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v1.id), "action": "like"}, headers=student_headers(cand.id))
    await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck_a))
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v2.id), "action": "like"}, headers=student_headers(cand.id))
    await test_env.client.post(f"/api/hr/vacancies/{v2.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck_b))

    r_stud = await test_env.client.get("/api/vacancy-matches", headers=student_headers(cand.id))
    assert r_stud.status_code == 200
    assert len(_extract_items(r_stud.json())) == 2

    r_hr_cookie = await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck_a))
    assert r_hr_cookie.status_code == 200
    items_a = _extract_items(r_hr_cookie.json())
    assert len(items_a) == 1
    assert "cand_secret_tg" not in json.dumps(items_a, ensure_ascii=False)
    assert "cand_secret@rudn.ru" not in json.dumps(items_a, ensure_ascii=False)

    r_hr_rec = await test_env.client.get(f"/api/vacancy-matches?role=hr&vacancy_id={v1.id}", headers=student_headers(rec_a.id))
    assert r_hr_rec.status_code == 200
    assert len(_extract_items(r_hr_rec.json())) == 1


@pytest.mark.asyncio
async def test_t1_f7_02_request_telegram_single_vs_mutual_unlock(test_env):
    from database.models import VacancyChatMessage, VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20702, tg_username="unlocked_tg", email="unlocked@rudn.ru", university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    m_resp = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    match_id = m_resp.json()["match_id"]

    # Шаг 1: только студент одобрил
    r1 = await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=student_headers(cand.id))
    assert r1.status_code == 200
    async with test_env.session_factory() as db:
        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.id == uuid.UUID(match_id)))).scalar_one()
        assert m.candidate_tg_approved is True
        assert m.hr_tg_approved is False
        assert m.tg_unlocked_at is None
        msg_types = {x.msg_type for x in (await db.execute(select(VacancyChatMessage).where(VacancyChatMessage.match_id == m.id))).scalars().all()}
        assert "tg_request" in msg_types
    assert "unlocked_tg" not in json.dumps((await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))).json())

    # Шаг 2: HR также одобрил -> обоюдное раскрытие
    r2 = await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck))
    assert r2.status_code == 200
    async with test_env.session_factory() as db:
        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.id == uuid.UUID(match_id)))).scalar_one()
        assert m.hr_tg_approved is True
        assert m.tg_unlocked_at is not None
        msg_types = {x.msg_type for x in (await db.execute(select(VacancyChatMessage).where(VacancyChatMessage.match_id == m.id))).scalars().all()}
        assert "tg_approved" in msg_types
    assert "unlocked_tg" in json.dumps((await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))).json())


@pytest.mark.asyncio
async def test_t1_f7_03_request_telegram_idempotency(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20703, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    r1 = await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=student_headers(cand.id))
    r2 = await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=student_headers(cand.id))
    assert r1.status_code == 200
    assert r2.status_code == 200
    async with test_env.session_factory() as db:
        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.id == uuid.UUID(match_id)))).scalar_one()
        assert m.candidate_tg_approved is True
        assert m.hr_tg_approved is False
        assert m.tg_unlocked_at is None


@pytest.mark.asyncio
async def test_t1_f7_04_unmatch_blocks_messages(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20704, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    unm = await test_env.client.post(f"/api/vacancy-matches/{match_id}/unmatch", headers=student_headers(cand.id))
    assert unm.status_code == 200

    async with test_env.session_factory() as db:
        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.id == uuid.UUID(match_id)))).scalar_one()
        assert m.status == "unmatched"

    active_list = _extract_items((await test_env.client.get("/api/vacancy-matches", headers=student_headers(cand.id))).json())
    assert all(_extract_id(x) != match_id for x in active_list)

    send_after = await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "ping"}, headers=student_headers(cand.id))
    assert send_after.status_code in (400, 403)


@pytest.mark.asyncio
async def test_t1_f7_05_unauthorized_match_access_forbidden(test_env):
    async with test_env.session_factory() as db:
        emp_a = await create_employer_entity(db)
        emp_b = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20705, university_id=test_env.uni_id)
        stranger, _ = await create_student_with_profile(db, user_id=20706, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp_a.id)

    ck_a, _ = employer_cookies_and_csrf(emp_a.id)
    ck_b, _ = employer_cookies_and_csrf(emp_b.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck_a))).json()["match_id"]

    for kwargs in (
        {"headers": student_headers(stranger.id)},
        {"headers": cookie_headers(ck_b)},
    ):
        assert (await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", **kwargs)).status_code in (403, 404)
        assert (await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", **kwargs)).status_code in (403, 404)
        assert (await test_env.client.post(f"/api/vacancy-matches/{match_id}/unmatch", **kwargs)).status_code in (403, 404)


# ── F8: Vacancy Chat (REST + WS + CSWSH) (6) ──────────────────────────

@pytest.mark.asyncio
async def test_t1_f8_01_rest_chat_send_and_read(test_env):
    from database.models import VacancyChatMessage

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20801, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    r1 = await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "Здравствуйте!"}, headers=student_headers(cand.id))
    assert r1.status_code in (200, 201)
    r2 = await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "Привет! Когда удобно созвониться?"}, headers=cookie_headers(ck))
    assert r2.status_code in (200, 201)

    g_hr = await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", headers=cookie_headers(ck))
    g_cand = await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", headers=student_headers(cand.id))
    assert g_hr.status_code == 200 and g_cand.status_code == 200
    all_texts = [m["text"] for m in _extract_items(g_cand.json())]
    assert "Здравствуйте!" in all_texts
    assert "Привет! Когда удобно созвониться?" in all_texts

    async with test_env.session_factory() as db:
        msgs = (await db.execute(select(VacancyChatMessage).where(VacancyChatMessage.match_id == uuid.UUID(match_id), VacancyChatMessage.msg_type == "text"))).scalars().all()
        by_side = {m.sender_side: m for m in msgs}
        assert by_side["candidate"].is_read_by_hr is True
        assert by_side["hr"].is_read_by_candidate is True


@pytest.mark.asyncio
async def test_t1_f8_02_ws_chat_student_token_query(test_env):
    from database.models import VacancyChatMessage

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20802, university_id=test_env.uni_id)
        stranger, _ = await create_student_with_profile(db, user_id=20803, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    stud_tok = create_student_token(cand.id, cand.tg_username)
    stranger_tok = create_student_token(stranger.id, stranger.tg_username)

    def _run_ws():
        ws_client = TestClient(app)
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with ws_client.websocket_connect(
                f"/api/ws/vacancy-chat/{match_id}?token={stranger_tok}",
                headers={"Origin": "https://stud-match.ru"},
            ):
                pass
        assert exc_info.value.code == 1008

        with ws_client.websocket_connect(
            f"/api/ws/vacancy-chat/{match_id}?token={stud_tok}",
            headers={"Origin": "https://stud-match.ru"},
        ) as ws:
            online_frame, _ = _recv_until_type(ws, "user_online")
            assert online_frame.get("actor_side") == "candidate"

            ws.send_json({"type": "ping"})
            pong, _ = _recv_until_type(ws, "pong")
            assert pong.get("type") == "pong"

            ws.send_json({"type": "typing"})
            typing_frame, _ = _recv_until_type(ws, "typing")
            assert typing_frame.get("actor_side") == "candidate"

            post_resp = ws_client.post(
                f"/api/vacancy-matches/{match_id}/messages",
                json={"text": "WS Hello from student"},
                headers={"Authorization": f"Bearer {stud_tok}"},
            )
            assert post_resp.status_code in (200, 201), post_resp.text
            _recv_until_text(ws, "WS Hello from student")

            ws.send_json({"type": "read"})
            read_frame, _ = _recv_until_type(ws, "read")
            assert read_frame.get("reader_side") == "candidate"

    await asyncio.to_thread(_run_ws)

    async with test_env.session_factory() as db:
        msgs = (await db.execute(select(VacancyChatMessage).where(VacancyChatMessage.match_id == uuid.UUID(match_id)))).scalars().all()
        assert any(m.text == "WS Hello from student" and m.sender_side == "candidate" for m in msgs)


@pytest.mark.asyncio
async def test_t1_f8_03_ws_chat_employer_cookie(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20804, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, csrf_hdr = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]
    stud_tok = create_student_token(cand.id, cand.tg_username)

    def _run_dual_ws():
        c_hr = TestClient(app)
        c_hr.cookies.set("employer_token", ck["employer_token"])
        c_stud = TestClient(app)
        with c_hr.websocket_connect(
            f"/api/ws/vacancy-chat/{match_id}",
            headers={"Origin": "https://hr.stud-match.ru"},
        ) as ws_hr, c_stud.websocket_connect(
            f"/api/ws/vacancy-chat/{match_id}?token={stud_tok}",
            headers={"Origin": "https://stud-match.ru"},
        ) as ws_stud:
            hr_online, _ = _recv_until_type(ws_hr, "user_online")
            assert hr_online.get("actor_side") == "hr"
            stud_online, _ = _recv_until_type(ws_stud, "user_online")
            assert stud_online.get("actor_side") == "candidate"

            ws_hr.send_json({"type": "typing"})
            typing_f, _ = _recv_until_type(ws_stud, "typing")
            assert typing_f.get("actor_side") == "hr"

            post_r = c_hr.post(
                f"/api/vacancy-matches/{match_id}/messages",
                json={"text": "HR Cookie WS Ping"},
                headers=csrf_hdr,
            )
            assert post_r.status_code in (200, 201), post_r.text
            _recv_until_text(ws_stud, "HR Cookie WS Ping")

            ws_stud.send_json({"type": "read"})
            read_f, _ = _recv_until_type(ws_hr, "read")
            assert read_f.get("reader_side") == "candidate"

    await asyncio.to_thread(_run_dual_ws)


@pytest.mark.asyncio
async def test_t1_f8_04_ws_cswsh_evil_origin_rejected(test_env, monkeypatch: pytest.MonkeyPatch):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20805, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]
    stud_tok = create_student_token(cand.id, cand.tg_username)

    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("TESTING", "false")
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql+asyncpg://prod/db")

    def _run_evil():
        ws_client = TestClient(app)
        for bad_origin in ("https://evil-attacker.com", "http://localhost:3000"):
            with pytest.raises(WebSocketDisconnect) as exc_info:
                with ws_client.websocket_connect(
                    f"/api/ws/vacancy-chat/{match_id}?token={stud_tok}",
                    headers={"Origin": bad_origin},
                ):
                    pass
            assert exc_info.value.code == 1008, f"Origin {bad_origin!r} should be rejected with 1008"

    await asyncio.to_thread(_run_evil)


@pytest.mark.asyncio
async def test_t1_f8_05_ws_allowed_origins(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20806, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]
    stud_tok = create_student_token(cand.id, cand.tg_username)

    def _check_origins():
        ws_client = TestClient(app)
        for origin in ("https://hr.stud-match.ru", "https://web.telegram.org", "https://t.me"):
            with ws_client.websocket_connect(
                f"/api/ws/vacancy-chat/{match_id}?token={stud_tok}",
                headers={"Origin": origin},
            ) as ws:
                online_frame, _ = _recv_until_type(ws, "user_online")
                assert online_frame.get("actor_side") == "candidate"
                ws.send_json({"type": "ping"})
                pong, _ = _recv_until_type(ws, "pong")
                assert pong.get("type") == "pong"

    await asyncio.to_thread(_check_origins)


@pytest.mark.asyncio
async def test_t1_f8_06_chat_rejects_empty_text(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=20807, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    resp = await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "   "}, headers=student_headers(cand.id))
    assert resp.status_code in (400, 422)


# ── F9: HR Web Portal (/employer/*) (6) ───────────────────────────────

@pytest.mark.asyncio
async def test_t1_f9_01_new_hr_portal_pages_render_and_nav(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Portal Co")

    ck, _ = employer_cookies_and_csrf(emp.id)
    for path in ("/employer/vacancies", "/employer/swipe", "/employer/chats", "/employer/requests"):
        resp = await test_env.client.get(path, headers=cookie_headers(ck))
        assert resp.status_code == 200, f"{path} -> {resp.status_code}"
        html = resp.text
        for link in (
            "/employer/vacancies",
            "/employer/swipe",
            "/employer/chats",
            "/employer/profiles",
            "/employer/requests",
            "/employer/settings",
            "/employer/dashboard",
        ):
            assert link in html, f"Missing sidebar link {link} on {path}"


@pytest.mark.asyncio
async def test_t1_f9_02_unauthenticated_hr_pages_redirect(test_env):
    for path in ("/employer/vacancies", "/employer/swipe", "/employer/chats"):
        resp = await test_env.client.get(path, follow_redirects=False)
        assert resp.status_code == 302
        assert "/employer/login" in resp.headers["location"]


@pytest.mark.asyncio
async def test_t1_f9_03_employer_profiles_vacancy_id_and_kanban(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        c1, p1 = await create_student_with_profile(db, user_id=20901, name="Cand One", university_id=test_env.uni_id)
        c2, p2 = await create_student_with_profile(db, user_id=20902, name="Cand Two", university_id=test_env.uni_id)
        _, p3 = await create_student_with_profile(db, user_id=20903, name="Legacy Cand", university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Role V1")
        v2 = await create_vacancy_entity(db, emp.id, title="Role V2")
        db.add(EmployerProfileAccess(id=uuid.uuid4(), employer_id=emp.id, profile_id=p3.id, vacancy_id=None, source="admin_grant"))
        await db.commit()

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v1.id), "action": "like"}, headers=student_headers(c1.id))
    await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=cookie_headers(ck))
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v2.id), "action": "like"}, headers=student_headers(c2.id))
    await test_env.client.post(f"/api/hr/vacancies/{v2.id}/swipe", json={"candidate_user_id": c2.id, "action": "like"}, headers=cookie_headers(ck))

    r_list = await test_env.client.get(f"/employer/profiles?vacancy_id={v1.id}", headers=cookie_headers(ck))
    assert r_list.status_code == 200
    assert "Cand One" in r_list.text
    assert "Cand Two" not in r_list.text
    assert "Legacy Cand" not in r_list.text
    assert f"vacancy_id={v1.id}" in r_list.text

    r_kanban = await test_env.client.get(f"/employer/profiles?vacancy_id={v1.id}&view=kanban", headers=cookie_headers(ck))
    assert r_kanban.status_code == 200
    assert "Cand One" in r_kanban.text
    assert "Cand Two" not in r_kanban.text


@pytest.mark.asyncio
async def test_t1_f9_04_employer_dashboard_kpis(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=3, daily_likes_limit=30)
        c1, _ = await create_student_with_profile(db, user_id=20904, university_id=test_env.uni_id)
        c2, _ = await create_student_with_profile(db, user_id=20905, university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Dash V1")
        await create_vacancy_entity(db, emp.id, title="Dash V2")

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v1.id), "action": "like"}, headers=student_headers(c1.id))
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v1.id), "action": "like"}, headers=student_headers(c2.id))
    await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=cookie_headers(ck))

    dash = await test_env.client.get("/employer/dashboard", headers=cookie_headers(ck))
    assert dash.status_code == 200
    visible_html = re.sub(r"<style\b[^>]*>.*?</style>", "", dash.text, flags=re.S | re.I)
    visible_html = re.sub(r"<script\b[^>]*>.*?</script>", "", visible_html, flags=re.S | re.I)
    visible_text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", visible_html))
    assert re.search(
        r"(?:2\s*(?:/|из)\s*3|ваканси[йяи][^0-9]{0,60}2[^0-9]{0,40}3)",
        visible_text,
        re.I,
    ), f"Expected contextual vacancy quota KPI (2/3) in dashboard visible text"
    assert "/employer/vacancies" in dash.text


@pytest.mark.asyncio
async def test_t1_f9_05_employer_settings_logo_upload_and_recruiter_revoke(test_env):
    from database.models import EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Logo Co")
        rec_u, _ = await create_student_with_profile(db, user_id=20906, name="Recruiter Revoke", university_id=test_env.uni_id)
        rec = await link_recruiter_entity(db, emp.id, rec_u.id, display_name="Recruiter Revoke")

    ck, csrf_hdr = employer_cookies_and_csrf(emp.id)
    page = await test_env.client.get("/employer/settings", headers=cookie_headers(ck))
    assert page.status_code == 200
    assert "Recruiter Revoke" in page.text

    # Находим форму загрузки логотипа в HTML
    logo_form = re.search(r'<form[^>]*action="(/employer/settings/[^"]*logo[^"]*)"[^>]*>', page.text, re.I)
    assert logo_form is not None, "Logo upload form action not found on /employer/settings"
    logo_action = logo_form.group(1)

    png_bytes = make_test_png_bytes()
    up_resp = await test_env.client.post(
        logo_action,
        files={"logo": ("company_logo.png", png_bytes, "image/png")},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert up_resp.status_code in (200, 302, 303), up_resp.text

    async with test_env.session_factory() as db:
        emp_db = (await db.execute(select(Employer).where(Employer.id == emp.id))).scalar_one()
        assert emp_db.logo_url and emp_db.logo_url.startswith("/static/uploads/avatars/")

    dash = await test_env.client.get("/employer/dashboard", headers=cookie_headers(ck))
    assert emp_db.logo_url in dash.text

    # Отзыв рекрутера со страницы настроек
    rev_form = re.search(rf'<form[^>]*action="(/employer/settings/[^"]*{rec.id}[^"]*)"', page.text)
    if not rev_form:
        rev_form = re.search(r'<form[^>]*action="(/employer/settings/[^"]*recruiter[^"]*)"', page.text, re.I)
    assert rev_form is not None, "Recruiter revoke form action not found on /employer/settings"
    rev_action = rev_form.group(1)
    rev_resp = await test_env.client.post(
        rev_action,
        data={"recruiter_id": str(rec.id), "csrf_token": csrf_hdr["X-CSRF-Token"]},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert rev_resp.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        rec_db = (await db.execute(select(EmployerRecruiter).where(EmployerRecruiter.id == rec.id))).scalar_one()
        assert rec_db.is_active is False

    assert (await test_env.client.get("/api/hr/vacancies", headers=student_headers(rec_u.id))).status_code == 403


@pytest.mark.asyncio
async def test_t1_f9_06_kanban_stage_update_on_vacancy_match(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(db, user_id=20907, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, csrf_hdr = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))

    async with test_env.session_factory() as db:
        acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one()

    st_resp = await test_env.client.post(
        f"/employer/profiles/{acc.id}/status",
        json={"status": "interview"},
        headers=cookie_headers(ck, csrf_hdr),
    )
    assert st_resp.status_code == 200
    assert st_resp.json().get("success") is True

    async with test_env.session_factory() as db:
        acc_after = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.id == acc.id))).scalar_one()
        assert acc_after.status == "interview"


# ── F10: Telegram Mini App (/app, auth & profile bootstrap) (5) ────────

@pytest.mark.asyncio
async def test_t1_f10_01_webapp_auth_returns_hr_profiles_and_career_complete(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Bootstrap Co")
        rec_u, _ = await create_student_with_profile(db, user_id=21001, career_is_complete=True, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        plain_u, _ = await create_student_with_profile(db, user_id=21002, career_is_complete=False, university_id=test_env.uni_id)

    init_rec = sign_init_data({"id": rec_u.id, "first_name": "Rec", "username": rec_u.tg_username})
    r1 = await test_env.client.post("/api/webapp/auth", json={"init_data": init_rec})
    assert r1.status_code == 200, r1.text
    u1 = r1.json()["user"]
    assert u1["career_is_complete"] is True
    assert isinstance(u1["hr_profiles"], list) and len(u1["hr_profiles"]) == 1
    assert u1["hr_profiles"][0]["employer_id"] == emp.id or u1["hr_profiles"][0].get("id") == emp.id

    init_plain = sign_init_data({"id": plain_u.id, "first_name": "Stud", "username": plain_u.tg_username})
    r2 = await test_env.client.post("/api/webapp/auth", json={"init_data": init_plain})
    assert r2.status_code == 200
    u2 = r2.json()["user"]
    assert u2["career_is_complete"] is False
    assert u2["hr_profiles"] == []


@pytest.mark.asyncio
async def test_t1_f10_02_webapp_profile_bootstrap_parity(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Parity Co")
        rec_u, _ = await create_student_with_profile(db, user_id=21003, career_is_complete=True, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)

    r = await test_env.client.get("/api/webapp/profile", headers=student_headers(rec_u.id, rec_u.tg_username))
    assert r.status_code == 200, r.text
    body = r.json()
    u = body.get("user", body)
    assert u.get("career_is_complete") is True
    hr_profiles = u.get("hr_profiles") or body.get("hr_profiles")
    assert isinstance(hr_profiles, list) and len(hr_profiles) == 1


@pytest.mark.asyncio
async def test_t1_f10_03_webapp_html_career_and_hr_markers(test_env):
    resp = await test_env.client.get("/app")
    assert resp.status_code == 200
    html = resp.text
    for marker in ("careerSubnavToggle", "Вакансии", "Нетворкинг", "Свайпы", "Чаты", "рекрутер"):
        assert marker.lower() in html.lower(), f"Missing Mini App HTML marker: {marker}"


def test_t1_f10_04_webapp_js_deeplinks_and_node_syntax():
    js_path = Path(ROOT_DIR) / "web" / "static" / "webapp" / "webapp.js"
    assert js_path.exists()
    node_bin = shutil.which("node")
    assert node_bin is not None, "node binary is required for JS syntax verification"
    proc = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
    assert proc.returncode == 0, f"node --check failed:\n{proc.stderr}"

    js_text = js_path.read_text(encoding="utf-8")
    for prefix in ("vacancy_", "hr_vac_", "vchat_", "hr_invite_"):
        assert prefix in js_text, f"Missing startapp deep-link prefix {prefix} in webapp.js"
    for endpoint in ("/api/webapp/vacancies/feed", "/api/hr/vacancies", "/api/vacancy-matches", "/api/ws/vacancy-chat/"):
        assert endpoint in js_text, f"Missing API endpoint {endpoint} in webapp.js"


@pytest.mark.asyncio
async def test_t1_f10_05_webapp_link_credentials_refreshes_hr_profiles(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Fresh Link Co", login="fresh_hr", password="FreshPassword1")
        stud, _ = await create_student_with_profile(db, user_id=21004, university_id=test_env.uni_id)

    init_d = sign_init_data({"id": stud.id, "first_name": "Stud", "username": stud.tg_username})
    auth_r = await test_env.client.post("/api/webapp/auth", json={"init_data": init_d})
    assert auth_r.status_code == 200
    token = auth_r.json()["token"]
    assert auth_r.json()["user"]["hr_profiles"] == []

    headers = {"Authorization": f"Bearer {token}"}
    link_r = await test_env.client.post(
        "/api/webapp/hr/link-credentials",
        json={"login": "fresh_hr", "password": "FreshPassword1"},
        headers=headers,
    )
    assert link_r.status_code == 200

    prof_r = await test_env.client.get("/api/webapp/profile", headers=headers)
    assert prof_r.status_code == 200
    body = prof_r.json()
    hr_profiles = (body.get("user") or body).get("hr_profiles") or body.get("hr_profiles") or []
    assert len(hr_profiles) == 1
    assert "Fresh Link Co" in json.dumps(hr_profiles, ensure_ascii=False)


# ── F11: Telegram Bot (bot/) (6) ──────────────────────────────────────

def _make_tg_message(user_id: int, username: str = "tg_user", text_val: str = "/start") -> MagicMock:
    msg = AsyncMock()
    msg.text = text_val
    msg.chat = SimpleNamespace(id=user_id, type="private")
    msg.from_user = SimpleNamespace(id=user_id, username=username, first_name="Test", full_name="Test User")
    msg.bot = AsyncMock()
    msg.answer = AsyncMock()
    msg.edit_text = AsyncMock()
    msg.edit_reply_markup = AsyncMock()
    return msg


def _make_tg_callback(user_id: int, data: str, username: str = "tg_user") -> MagicMock:
    cb = AsyncMock()
    cb.data = data
    cb.from_user = SimpleNamespace(id=user_id, username=username, first_name="Test", full_name="Test User")
    cb.message = _make_tg_message(user_id, username=username)
    cb.bot = AsyncMock()
    cb.answer = AsyncMock()
    return cb


@pytest.mark.asyncio
async def test_t1_f11_01_bot_start_hr_token_consented(test_env):
    from bot.handlers.start import cmd_start
    from database.models import EmployerInviteToken, EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Bot Invite Co")
        user, _ = await create_student_with_profile(db, user_id=21101, consent_given=True, university_id=test_env.uni_id)
        inv = await create_invite_token_entity(db, emp.id, max_uses=1)

        msg = _make_tg_message(user.id, text_val=f"/start hr_{inv.token}")
        state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=123456, chat_id=user.id, user_id=user.id))
        cmd = CommandObject(prefix="/", command="start", args=f"hr_{inv.token}")

        await cmd_start(msg, cmd, state, user, db)

        rec = (
            await db.execute(
                select(EmployerRecruiter).where(EmployerRecruiter.employer_id == emp.id, EmployerRecruiter.tg_user_id == user.id)
            )
        ).scalar_one()
        assert rec.is_active is True
        assert rec.linked_via == "invite"
        inv_db = (await db.execute(select(EmployerInviteToken).where(EmployerInviteToken.id == inv.id))).scalar_one()
        assert inv_db.uses_count == 1
        assert msg.answer.await_count >= 1
        all_markups = " ".join(str(c.kwargs.get("reply_markup")) for c in msg.answer.await_args_list)
        assert "WebAppInfo" in all_markups or "hr_" in all_markups


@pytest.mark.asyncio
async def test_t1_f11_02_bot_start_hr_token_unconsented_fsm_consent(test_env):
    from bot.handlers.start import cmd_start, consent_accepted
    from bot.states.fsm import ConsentState
    from database.models import EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Consent HR Co")
        user = User(id=21102, tg_username="new_hr_user", consent_given=False, is_active=True, mode=ModeEnum.career)
        db.add(user)
        await db.commit()
        user = (
            await db.execute(
                select(User).options(selectinload(User.profile)).where(User.id == 21102)
            )
        ).scalar_one()
        inv = await create_invite_token_entity(db, emp.id, max_uses=1)

        storage = MemoryStorage()
        state = FSMContext(storage=storage, key=StorageKey(bot_id=123456, chat_id=user.id, user_id=user.id))
        msg = _make_tg_message(user.id, text_val=f"/start hr_{inv.token}")
        cmd = CommandObject(prefix="/", command="start", args=f"hr_{inv.token}")

        await cmd_start(msg, cmd, state, user, db)
        assert await state.get_state() == ConsentState.waiting_consent.state

        cb = _make_tg_callback(user.id, "consent:accept", username="new_hr_user")
        await consent_accepted(cb, state, user, db)

        await db.refresh(user)
        assert user.consent_given is True
        rec = (
            await db.execute(
                select(EmployerRecruiter).where(EmployerRecruiter.employer_id == emp.id, EmployerRecruiter.tg_user_id == user.id)
            )
        ).scalar_one()
        assert rec.is_active is True


def test_t1_f11_03_bot_router_order_vacancies_before_browse():
    bot_main_path = Path(ROOT_DIR) / "bot" / "main.py"
    src = bot_main_path.read_text(encoding="utf-8")
    idx_vac = src.find("vacancies.router")
    idx_browse = src.find("browse.router")
    assert idx_vac != -1, "vacancies.router must be included in bot/main.py"
    assert idx_browse != -1
    assert idx_vac < idx_browse, "vacancies.router must be registered BEFORE browse.router"


@pytest.mark.asyncio
async def test_t1_f11_04_bot_student_inline_vacancy_swipes(test_env):
    from aiogram import Dispatcher
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from bot.handlers import vacancies as vac_handlers
    from database.models import VacancySwipe

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Bot Vac Co")
        stud, _ = await create_student_with_profile(db, user_id=21104, university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Bot Vac 1", direction="it", work_format="remote")
        v2 = await create_vacancy_entity(db, emp.id, title="Bot Vac 2", direction="design", work_format="office")
        v3 = await create_vacancy_entity(db, emp.id, title="Bot Vac 3", direction="it", work_format="remote")

        from bot.keyboards.swipe import vacancy_swipe_keyboard
        kb = vacancy_swipe_keyboard(v1.id)
        for row in kb.inline_keyboard:
            for btn in row:
                if btn.callback_data:
                    assert len(btn.callback_data.encode("utf-8")) <= 64
                    assert btn.callback_data.startswith(("vswipe:", "vfilter:", "vreport:")) or "vac" in btn.callback_data

        dp = Dispatcher(storage=MemoryStorage())
        prev_parent = vac_handlers.router.parent_router
        vac_handlers.router._parent_router = None
        dp.include_router(vac_handlers.router)
        bot_mock = AsyncMock()
        bot_mock.id = 123456
        try:
            like_data = next(
                btn.callback_data
                for row in kb.inline_keyboard
                for btn in row
                if btn.callback_data and btn.callback_data.startswith("vswipe:like:")
            )
            tg_user = TgUser(id=stud.id, is_bot=False, first_name="Stud")
            chat = Chat(id=stud.id, type="private")
            msg = Message(message_id=10, date=datetime.now(timezone.utc), chat=chat, from_user=tg_user, text="card")
            cb = CallbackQuery(id="cb1", from_user=tg_user, chat_instance="ci1", message=msg, data=like_data)
            await dp.feed_update(bot_mock, Update(update_id=1, callback_query=cb), user=stud, db=db)

            kb2 = vacancy_swipe_keyboard(v2.id)
            skip_data = next(
                btn.callback_data
                for row in kb2.inline_keyboard
                for btn in row
                if btn.callback_data and btn.callback_data.startswith("vswipe:skip:")
            )
            cb2 = CallbackQuery(id="cb2", from_user=tg_user, chat_instance="ci1", message=msg, data=skip_data)
            await dp.feed_update(bot_mock, Update(update_id=2, callback_query=cb2), user=stud, db=db)

            # Сопроводительное письмо через vswipe:letter:<hex> + FSM Message
            kb3 = vacancy_swipe_keyboard(v3.id)
            letter_data = next(
                btn.callback_data
                for row in kb3.inline_keyboard
                for btn in row
                if btn.callback_data and btn.callback_data.startswith("vswipe:letter:")
            )
            cb3 = CallbackQuery(id="cb3", from_user=tg_user, chat_instance="ci1", message=msg, data=letter_data)
            await dp.feed_update(bot_mock, Update(update_id=3, callback_query=cb3), user=stud, db=db)
            letter_msg = Message(
                message_id=11,
                date=datetime.now(timezone.utc),
                chat=chat,
                from_user=tg_user,
                text="Сопроводительное письмо из бота",
            )
            await dp.feed_update(bot_mock, Update(update_id=4, message=letter_msg), user=stud, db=db)

            # Фильтр вакансий через vfilter:
            bot_mock.reset_mock()
            vfilter_data = next(
                (
                    btn.callback_data
                    for row in kb.inline_keyboard
                    for btn in row
                    if btn.callback_data and btn.callback_data.startswith("vfilter:")
                ),
                "vfilter:menu",
            )
            cb_flt = CallbackQuery(id="cb_flt", from_user=tg_user, chat_instance="ci1", message=msg, data=vfilter_data)
            await dp.feed_update(bot_mock, Update(update_id=5, callback_query=cb_flt), user=stud, db=db)
            flt_out = _collect_bot_outputs(bot_mock)
            assert flt_out.strip() != "", "vfilter: callback produced no bot output"
        finally:
            vac_handlers.router._parent_router = prev_parent

        swipes = (
            await db.execute(select(VacancySwipe).where(VacancySwipe.candidate_user_id == stud.id, VacancySwipe.actor_side == "candidate"))
        ).scalars().all()
        by_vac = {s.vacancy_id: s for s in swipes}
        assert by_vac[v1.id].action == "like"
        assert by_vac[v2.id].action == "skip"
        assert by_vac[v3.id].action == "like"
        assert "Сопроводительное письмо из бота" in (by_vac[v3.id].comment or "")


@pytest.mark.asyncio
async def test_t1_f11_05_bot_hr_inline_candidate_swipes(test_env):
    from aiogram import Dispatcher
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from bot.handlers import vacancies as vac_handlers
    from bot.keyboards.swipe import hr_candidate_swipe_keyboard
    from database.models import VacancyMatch, VacancySwipe

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Bot HR Co")
        rec_u, _ = await create_student_with_profile(db, user_id=21105, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        cand, _ = await create_student_with_profile(
            db, user_id=21106, name="Иван Петров", tg_username="bot_secret_tg", email="bot_secret@rudn.ru", university_id=test_env.uni_id
        )
        cand_skip, _ = await create_student_with_profile(
            db, user_id=21107, name="Пётр Пропуск", university_id=test_env.uni_id
        )
        cand_letter, _ = await create_student_with_profile(
            db, user_id=21108, name="Анна Письмо", university_id=test_env.uni_id
        )
        vac = await create_vacancy_entity(db, emp.id, title="Bot HR Role")

        # Кандидат уже лайкнул вакансию (поднимается первым в колоду HR)
        db.add(VacancySwipe(id=uuid.uuid4(), vacancy_id=vac.id, employer_id=emp.id, candidate_user_id=cand.id, actor_side="candidate", action="like"))
        await db.commit()

        # Проверка <= 64 байт на 12-значном Telegram ID (999999999999)
        kb_12digit = hr_candidate_swipe_keyboard(vac.id, 999999999999)
        for row in kb_12digit.inline_keyboard:
            for btn in row:
                if btn.callback_data:
                    assert len(btn.callback_data.encode("utf-8")) <= 64, f"callback_data > 64 bytes: {btn.callback_data!r}"
                    assert btn.callback_data.startswith(("hrswipe:", "hrvac:"))

        kb = hr_candidate_swipe_keyboard(vac.id, cand.id)

        dp = Dispatcher(storage=MemoryStorage())
        prev_parent = vac_handlers.router.parent_router
        vac_handlers.router._parent_router = None
        dp.include_router(vac_handlers.router)
        bot_mock = AsyncMock()
        bot_mock.id = 123456
        try:
            tg_user = TgUser(id=rec_u.id, is_bot=False, first_name="HR")
            chat = Chat(id=rec_u.id, type="private")
            msg = Message(message_id=20, date=datetime.now(timezone.utc), chat=chat, from_user=tg_user, text="card")

            # Выбор вакансии и показ карточки не должны раскрывать tg_username/email
            cb_vac = CallbackQuery(id="cbv", from_user=tg_user, chat_instance="ci2", message=msg, data=f"hrvac:{vac.id.hex}")
            await dp.feed_update(bot_mock, Update(update_id=10, callback_query=cb_vac), user=rec_u, db=db)
            card_outputs = _collect_bot_outputs(bot_mock)
            assert card_outputs.strip() != "", "hrvac: handler produced no output"
            assert "Иван Петров" in card_outputs, f"Expected candidate name in card output; got: {card_outputs!r}"
            assert "bot_secret_tg" not in card_outputs
            assert "bot_secret@rudn.ru" not in card_outputs

            # hrswipe:like: -> мэтч с cand
            like_data = next(
                btn.callback_data
                for row in kb.inline_keyboard
                for btn in row
                if btn.callback_data and btn.callback_data.startswith("hrswipe:like:")
            )
            cb_like = CallbackQuery(id="cbh", from_user=tg_user, chat_instance="ci2", message=msg, data=like_data)
            await dp.feed_update(bot_mock, Update(update_id=11, callback_query=cb_like), user=rec_u, db=db)

            # hrswipe:skip: -> skip cand_skip
            kb_skip = hr_candidate_swipe_keyboard(vac.id, cand_skip.id)
            skip_data = next(
                btn.callback_data
                for row in kb_skip.inline_keyboard
                for btn in row
                if btn.callback_data and btn.callback_data.startswith("hrswipe:skip:")
            )
            cb_skip = CallbackQuery(id="cbskip", from_user=tg_user, chat_instance="ci2", message=msg, data=skip_data)
            await dp.feed_update(bot_mock, Update(update_id=12, callback_query=cb_skip), user=rec_u, db=db)

            # hrswipe:letter: -> FSM приглашение с комментарием для cand_letter
            kb_let = hr_candidate_swipe_keyboard(vac.id, cand_letter.id)
            let_data = next(
                btn.callback_data
                for row in kb_let.inline_keyboard
                for btn in row
                if btn.callback_data and btn.callback_data.startswith("hrswipe:letter:")
            )
            cb_let = CallbackQuery(id="cblet", from_user=tg_user, chat_instance="ci2", message=msg, data=let_data)
            await dp.feed_update(bot_mock, Update(update_id=13, callback_query=cb_let), user=rec_u, db=db)
            invite_msg = Message(
                message_id=21,
                date=datetime.now(timezone.utc),
                chat=chat,
                from_user=tg_user,
                text="Приглашаем на стажировку в Bot HR Co!",
            )
            await dp.feed_update(bot_mock, Update(update_id=14, message=invite_msg), user=rec_u, db=db)
        finally:
            vac_handlers.router._parent_router = prev_parent

        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.vacancy_id == vac.id, VacancyMatch.candidate_user_id == cand.id))).scalar_one()
        assert m.status == "active"

        hr_swipes = (
            await db.execute(select(VacancySwipe).where(VacancySwipe.vacancy_id == vac.id, VacancySwipe.actor_side == "hr"))
        ).scalars().all()
        hr_by_cand = {s.candidate_user_id: s for s in hr_swipes}
        assert hr_by_cand[cand_skip.id].action == "skip"
        assert hr_by_cand[cand_letter.id].action == "like"
        assert "Приглашаем на стажировку" in (hr_by_cand[cand_letter.id].comment or "")


def test_t1_f11_06_bot_main_menu_keyboard_compat():
    from bot.keyboards.swipe import main_menu_keyboard

    kb_default = main_menu_keyboard()
    assert kb_default.keyboard

    kb_hr = main_menu_keyboard(is_hr=True)
    all_btn_texts = [btn.text for row in kb_hr.keyboard for btn in row]
    assert any("HR" in txt for txt in all_btn_texts)


# ── F12: Admin Panel (/admin/*) (6) ───────────────────────────────────

@pytest.mark.asyncio
async def test_t1_f12_01_admin_employer_tariff_and_quota_update(test_env):
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    detail = await test_env.client.get(f"/admin/employers/{emp.id}", headers=cookie_headers(ck))
    assert detail.status_code == 200
    form_match = re.search(rf'<form[^>]*action="(/admin/employers/{emp.id}/[^"]*(?:tariff|quota)[^"]*)"', detail.text, re.I)
    assert form_match is not None, "Tariff/quota form not found on /admin/employers/{id}"

    future_str = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d")
    resp = await test_env.client.post(
        form_match.group(1),
        data={
            "csrf_token": csrf_val,
            "tariff_name": "pro",
            "max_active_vacancies": "10",
            "daily_likes_limit": "100",
            "tariff_until": future_str,
        },
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert resp.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        emp_db = (await db.execute(select(Employer).where(Employer.id == emp.id))).scalar_one()
        assert emp_db.tariff_name == "pro"
        assert emp_db.max_active_vacancies == 10
        assert emp_db.daily_likes_limit == 100
        assert emp_db.tariff_until is not None
        logs = (await db.execute(select(AdminAuditLog).where(AdminAuditLog.target_id == str(emp.id)))).scalars().all()
        assert len(logs) >= 1


@pytest.mark.asyncio
async def test_t1_f12_02_admin_employer_invite_gen_and_revoke(test_env):
    from database.models import EmployerInviteToken, EmployerRecruiter

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)
        rec_u, _ = await create_student_with_profile(db, user_id=21201, university_id=test_env.uni_id)
        rec = await link_recruiter_entity(db, emp.id, rec_u.id, display_name="Admin Revoke Me")

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    detail = await test_env.client.get(f"/admin/employers/{emp.id}", headers=cookie_headers(ck))
    assert detail.status_code == 200
    inv_form = re.search(rf'<form[^>]*action="(/admin/employers/{emp.id}/[^"]*invite[^"]*)"', detail.text, re.I)
    assert inv_form is not None, "Invite generation form not found on /admin/employers/{id}"

    inv_resp = await test_env.client.post(
        inv_form.group(1),
        data={"csrf_token": csrf_val, "max_uses": "1", "expires_hours": "48"},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert inv_resp.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        inv = (await db.execute(select(EmployerInviteToken).where(EmployerInviteToken.employer_id == emp.id))).scalar_one()
        assert inv.uses_count == 0 and inv.is_active is True

    detail2 = await test_env.client.get(f"/admin/employers/{emp.id}", headers=cookie_headers(ck))
    assert f"hr_{inv.token}" in detail2.text or inv.token in detail2.text

    rev_form = re.search(rf'<form[^>]*action="(/admin/employers/{emp.id}/[^"]*(?:revoke|recruiter)[^"]*)"', detail2.text, re.I)
    assert rev_form is not None, "Recruiter revoke form not found on /admin/employers/{id}"
    rev_resp = await test_env.client.post(
        rev_form.group(1),
        data={"csrf_token": csrf_val, "recruiter_id": str(rec.id)},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert rev_resp.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        rec_db = (await db.execute(select(EmployerRecruiter).where(EmployerRecruiter.id == rec.id))).scalar_one()
        assert rec_db.is_active is False


@pytest.mark.asyncio
async def test_t1_f12_03_admin_legacy_grant_coexistence(test_env):
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(db, user_id=21202, name="Coexist Student", university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    # Сначала создаём vacancy_match
    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck_emp))

    # Админ ищет кандидата и выдаёт legacy доступ (vacancy_id IS NULL)
    ck_adm, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    search_page = await test_env.client.get(f"/admin/employers/{emp.id}?q=Coexist", headers=cookie_headers(ck_adm))
    assert search_page.status_code == 200
    assert "Coexist Student" in search_page.text

    grant_resp = await test_env.client.post(
        f"/admin/employers/{emp.id}/grant",
        data={"csrf_token": csrf_val, "profile_id": str(prof.id), "note": "Legacy VIP"},
        headers=cookie_headers(ck_adm, csrf_hdr),
        follow_redirects=False,
    )
    assert grant_resp.status_code == 302
    assert "error=" not in grant_resp.headers["location"]

    async with test_env.session_factory() as db:
        rows = (
            await db.execute(
                select(EmployerProfileAccess).where(
                    EmployerProfileAccess.employer_id == emp.id,
                    EmployerProfileAccess.profile_id == prof.id,
                )
            )
        ).scalars().all()
        assert len(rows) == 2
        sources = {r.source for r in rows}
        assert sources == {"vacancy_match", "admin_grant"}


@pytest.mark.asyncio
async def test_t1_f12_04_admin_vacancies_list_and_filters(test_env):
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.moderator)
        emp = await create_employer_entity(db)
        await create_vacancy_entity(db, emp.id, title="Pending Vac", status="pending_review")
        await create_vacancy_entity(db, emp.id, title="Active Vac", status="active")
        await create_vacancy_entity(db, emp.id, title="Paused Vac", status="paused")

    ck, _, _ = admin_cookies_and_csrf(adm.id, adm.role.value)
    r_all = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck))
    assert r_all.status_code == 200
    assert "/admin/vacancies" in r_all.text
    assert "Pending Vac" in r_all.text and "Active Vac" in r_all.text

    r_filt = await test_env.client.get("/admin/vacancies?status=pending_review", headers=cookie_headers(ck))
    assert r_filt.status_code == 200
    assert "Pending Vac" in r_filt.text
    assert "Active Vac" not in r_filt.text


@pytest.mark.asyncio
async def test_t1_f12_05_admin_vacancies_moderation_and_report_audit(test_env):
    from database.models import Vacancy, VacancyReport

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=21203, university_id=test_env.uni_id)
        v_pend = await create_vacancy_entity(db, emp.id, title="Mod Approve", status="pending_review")
        v_rep = await create_vacancy_entity(db, emp.id, title="Reported Vac", status="active")
        rep = VacancyReport(id=uuid.uuid4(), vacancy_id=v_rep.id, reporter_user_id=stud.id, reason="Скам", status=ReportStatus.pending)
        db.add(rep)
        await db.commit()

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck))
    assert page.status_code == 200

    # Одобряем pending_review -> active
    app_action = _find_vacancy_admin_form(page.text, v_pend.id, "approve")
    r_app = await test_env.client.post(
        app_action,
        data={"csrf_token": csrf_val, "status": "active", "action": "approve"},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert r_app.status_code in (200, 302, 303)

    # Закрываем жалобу VacancyReport
    rep_action = _find_report_admin_form(page.text, rep.id, "resolve")
    r_rep = await test_env.client.post(
        rep_action,
        data={"csrf_token": csrf_val, "status": "resolved", "action": "resolve"},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert r_rep.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == v_pend.id))).scalar_one()
        assert v_db.status == "active"
        rep_db = (await db.execute(select(VacancyReport).where(VacancyReport.id == rep.id))).scalar_one()
        assert rep_db.status in (ReportStatus.resolved, ReportStatus.dismissed)
        assert rep_db.resolved_by == adm.id
        audits = (await db.execute(select(AdminAuditLog))).scalars().all()
        assert len(audits) >= 2


@pytest.mark.asyncio
async def test_t1_f12_06_admin_settings_new_vacancy_keys(test_env):
    async with test_env.session_factory() as db:
        super_adm = await create_admin_entity(db, role=AdminRole.superadmin)
        mod_adm = await create_admin_entity(db, role=AdminRole.moderator)

    ck_mod, csrf_mod, val_mod = admin_cookies_and_csrf(mod_adm.id, mod_adm.role.value)
    r_denied = await test_env.client.post(
        "/admin/settings",
        data={"csrf_token": val_mod, "vacancies_premoderation": "true"},
        headers=cookie_headers(ck_mod, csrf_mod),
    )
    assert r_denied.status_code == 403

    ck_sup, csrf_sup, val_sup = admin_cookies_and_csrf(super_adm.id, super_adm.role.value)
    r_ok = await test_env.client.post(
        "/admin/settings",
        data={
            "csrf_token": val_sup,
            "vacancies_premoderation": "true",
            "default_hr_max_active_vacancies": "5",
            "default_hr_daily_likes_limit": "40",
            "student_daily_vacancy_likes_limit": "15",
        },
        headers=cookie_headers(ck_sup, csrf_sup),
        follow_redirects=False,
    )
    assert r_ok.status_code == 302

    assert await dynamic_settings.get_system_setting("vacancies_premoderation") == "true"
    assert await dynamic_settings.get_system_setting("default_hr_max_active_vacancies") == "5"
    assert await dynamic_settings.get_system_setting("default_hr_daily_likes_limit") == "40"
    assert await dynamic_settings.get_system_setting("student_daily_vacancy_likes_limit") == "15"


# ═══════════════════════════════════════════════════════════════════════
# TIER 2 — BOUNDARY & CORNER CASES (45 checks)
# ═══════════════════════════════════════════════════════════════════════

# ── F1 Boundaries (6) ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_t2_f1_01_required_skills_empty_and_special_chars(test_env):
    from database.models import Vacancy

    special = ["C++", "C#", "React/Next.js", "Аналитика (SQL)"]
    async with test_env.session_factory() as s1:
        emp = await create_employer_entity(s1)
        v_empty = await create_vacancy_entity(s1, emp.id, title="Empty", required_skills=[])
        v_spec = await create_vacancy_entity(s1, emp.id, title="Special", required_skills=special)
        e_id, sp_id = v_empty.id, v_spec.id

    async with test_env.session_factory() as s2:
        g_empty = (await s2.execute(select(Vacancy).where(Vacancy.id == e_id))).scalar_one()
        g_spec = (await s2.execute(select(Vacancy).where(Vacancy.id == sp_id))).scalar_one()
        assert g_empty.required_skills == []
        assert g_spec.required_skills == special


@pytest.mark.asyncio
async def test_t2_f1_02_ensure_database_schema_idempotency(test_env):
    await ensure_database_schema(test_env.engine)
    await ensure_database_schema(test_env.engine)
    async with test_env.session_factory() as db:
        rows = (await db.execute(select(SystemSetting))).scalars().all()
        assert any(r.key == "vacancies_premoderation" for r in rows)


@pytest.mark.asyncio
async def test_t2_f1_03_vacancy_swipe_unique_per_side(test_env):
    from database.models import VacancySwipe

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=22103, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

        db.add(VacancySwipe(id=uuid.uuid4(), vacancy_id=vac.id, employer_id=emp.id, candidate_user_id=cand.id, actor_side="candidate", action="like"))
        db.add(VacancySwipe(id=uuid.uuid4(), vacancy_id=vac.id, employer_id=emp.id, candidate_user_id=cand.id, actor_side="hr", action="like"))
        await db.commit()

        db.add(VacancySwipe(id=uuid.uuid4(), vacancy_id=vac.id, employer_id=emp.id, candidate_user_id=cand.id, actor_side="candidate", action="skip"))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


@pytest.mark.asyncio
async def test_t2_f1_04_vacancy_match_unique_per_vacancy_candidate(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=22104, university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="M1")
        v2 = await create_vacancy_entity(db, emp.id, title="M2")

        db.add(VacancyMatch(id=uuid.uuid4(), vacancy_id=v1.id, employer_id=emp.id, candidate_user_id=cand.id))
        db.add(VacancyMatch(id=uuid.uuid4(), vacancy_id=v2.id, employer_id=emp.id, candidate_user_id=cand.id))
        await db.commit()

        db.add(VacancyMatch(id=uuid.uuid4(), vacancy_id=v1.id, employer_id=emp.id, candidate_user_id=cand.id))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


@pytest.mark.asyncio
async def test_t2_f1_05_employer_recruiter_unique_per_pair(test_env):
    from database.models import EmployerRecruiter

    async with test_env.session_factory() as db:
        e1 = await create_employer_entity(db, company_name="E1")
        e2 = await create_employer_entity(db, company_name="E2")
        u, _ = await create_student_with_profile(db, user_id=22105, university_id=test_env.uni_id)

        db.add(EmployerRecruiter(id=uuid.uuid4(), employer_id=e1.id, tg_user_id=u.id, display_name="Rec"))
        db.add(EmployerRecruiter(id=uuid.uuid4(), employer_id=e2.id, tg_user_id=u.id, display_name="Rec"))
        await db.commit()

        db.add(EmployerRecruiter(id=uuid.uuid4(), employer_id=e1.id, tg_user_id=u.id, display_name="Dup"))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


@pytest.mark.asyncio
async def test_t2_f1_06_alembic_034_cli_upgrade_pre034_sqlite(tmp_path: Path):
    db_file = tmp_path / "alembic_034.db"
    conn = sqlite3.connect(str(db_file))
    try:
        conn.executescript(
            """
            CREATE TABLE alembic_version (version_num VARCHAR(64) NOT NULL PRIMARY KEY);
            INSERT INTO alembic_version (version_num) VALUES ('033_multi_bot_source_bot_id');
            CREATE TABLE admins (id INTEGER PRIMARY KEY AUTOINCREMENT, login VARCHAR(64) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL);
            CREATE TABLE users (id BIGINT PRIMARY KEY);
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
                hr_recommendation VARCHAR(30),
                hr_tags TEXT,
                granted_at DATETIME,
                viewed_at DATETIME
            );
            CREATE UNIQUE INDEX uq_employer_profile_access_pair ON employer_profile_access (employer_id, profile_id);
            CREATE TABLE system_settings (key VARCHAR(100) PRIMARY KEY, value TEXT NOT NULL, description VARCHAR(255), updated_at DATETIME);
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Убираем локальный каталог из sys.path и кэша sys.modules, чтобы импортировать реальный пакет alembic
    norm_root = os.path.normcase(os.path.abspath(ROOT_DIR))
    orig_sys_path = list(sys.path)
    old_db_url = settings.DATABASE_URL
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

        settings.DATABASE_URL = f"sqlite+aiosqlite:///{db_file.as_posix()}"
        cfg = Config(os.path.join(ROOT_DIR, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(ROOT_DIR, "alembic"))
        await asyncio.to_thread(command.upgrade, cfg, "034_hr_vacancies_matching")
    finally:
        settings.DATABASE_URL = old_db_url
        sys.path[:] = orig_sys_path

    check_conn = sqlite3.connect(str(db_file))
    try:
        ver = check_conn.execute("SELECT version_num FROM alembic_version").fetchall()
        assert ver == [("034_hr_vacancies_matching",)]
        tables = {r[0] for r in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"vacancies", "vacancy_swipes", "vacancy_matches", "vacancy_chat_messages", "vacancy_reports", "employer_recruiters", "employer_invite_tokens"}.issubset(tables)

        idxs = {
            r[0]
            for r in check_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='employer_profile_access'"
            ).fetchall()
        }
        assert "uq_employer_profile_access_pair" not in idxs, f"Legacy index still present: {idxs}"
        assert {"uq_epa_legacy_pair", "uq_epa_vacancy_pair"}.issubset(idxs), f"Missing partial indexes: {idxs}"

        check_conn.execute("INSERT INTO users (id) VALUES (1);")
        prof_id = str(uuid.uuid4())
        check_conn.execute("INSERT INTO profiles (id, user_id) VALUES (?, 1);", (prof_id,))
        check_conn.execute(
            "INSERT INTO employers (id, company_name, contact_name, login, password_hash) VALUES (1, 'Alembic Co', 'HR', 'alembic_hr', 'h');"
        )
        v1_id, v2_id = str(uuid.uuid4()), str(uuid.uuid4())
        check_conn.execute(
            "INSERT INTO vacancies (id, employer_id, title, short_pitch, description) VALUES (?, 1, 'V1', 'P', 'D');",
            (v1_id,),
        )
        check_conn.execute(
            "INSERT INTO vacancies (id, employer_id, title, short_pitch, description) VALUES (?, 1, 'V2', 'P', 'D');",
            (v2_id,),
        )
        check_conn.execute(
            "INSERT INTO employer_profile_access (id, employer_id, profile_id, vacancy_id, source) VALUES (?, 1, ?, ?, 'vacancy_match');",
            (str(uuid.uuid4()), prof_id, v1_id),
        )
        check_conn.execute(
            "INSERT INTO employer_profile_access (id, employer_id, profile_id, vacancy_id, source) VALUES (?, 1, ?, ?, 'vacancy_match');",
            (str(uuid.uuid4()), prof_id, v2_id),
        )
        check_conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            check_conn.execute(
                "INSERT INTO employer_profile_access (id, employer_id, profile_id, vacancy_id, source) VALUES (?, 1, ?, ?, 'vacancy_match');",
                (str(uuid.uuid4()), prof_id, v1_id),
            )
    finally:
        check_conn.close()


# ── F2 Boundaries (6) ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_t2_f2_01_expired_invite_token_naive_datetime(test_env):
    from database.models import EmployerInviteToken, EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=22201, university_id=test_env.uni_id)
        naive_past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
        inv = await create_invite_token_entity(db, emp.id, expires_at=naive_past)

    resp = await test_env.client.post("/api/webapp/hr/link-invite", json={"token": inv.token}, headers=student_headers(stud.id))
    assert resp.status_code in (400, 403)
    async with test_env.session_factory() as db:
        inv_db = (await db.execute(select(EmployerInviteToken).where(EmployerInviteToken.id == inv.id))).scalar_one()
        assert inv_db.uses_count == 0
        recs = (await db.execute(select(EmployerRecruiter).where(EmployerRecruiter.tg_user_id == stud.id))).scalars().all()
        assert recs == []


@pytest.mark.asyncio
async def test_t2_f2_02_deactivated_invite_token(test_env):
    from database.models import EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=22202, university_id=test_env.uni_id)
        inv = await create_invite_token_entity(db, emp.id, is_active=False)

    resp = await test_env.client.post("/api/webapp/hr/link-invite", json={"token": inv.token}, headers=student_headers(stud.id))
    assert resp.status_code in (400, 403)
    async with test_env.session_factory() as db:
        assert (await db.execute(select(EmployerRecruiter).where(EmployerRecruiter.tg_user_id == stud.id))).scalars().all() == []


@pytest.mark.asyncio
async def test_t2_f2_03_invite_max_uses_exhausted(test_env):
    from database.models import EmployerInviteToken

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        s1, _ = await create_student_with_profile(db, user_id=22203, university_id=test_env.uni_id)
        s2, _ = await create_student_with_profile(db, user_id=22204, university_id=test_env.uni_id)
        inv = await create_invite_token_entity(db, emp.id, max_uses=1)

    r1 = await test_env.client.post("/api/webapp/hr/link-invite", json={"token": inv.token}, headers=student_headers(s1.id))
    assert r1.status_code == 200
    r2 = await test_env.client.post("/api/webapp/hr/link-invite", json={"token": inv.token}, headers=student_headers(s2.id))
    assert r2.status_code in (400, 403)
    async with test_env.session_factory() as db:
        inv_db = (await db.execute(select(EmployerInviteToken).where(EmployerInviteToken.id == inv.id))).scalar_one()
        assert inv_db.uses_count == 1


@pytest.mark.asyncio
async def test_t2_f2_04_revoked_recruiter_immediately_blocked(test_env):
    from database.models import EmployerRecruiter

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        rec_u, _ = await create_student_with_profile(db, user_id=22205, university_id=test_env.uni_id)
        cand, _ = await create_student_with_profile(db, user_id=22206, university_id=test_env.uni_id)
        rec = await link_recruiter_entity(db, emp.id, rec_u.id)
        vac = await create_vacancy_entity(db, emp.id)

        rec.is_active = False
        await db.commit()

    h = student_headers(rec_u.id)
    assert (await test_env.client.get("/api/hr/vacancies", headers=h)).status_code == 403
    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=h)).status_code == 403
    assert (await test_env.client.get("/api/vacancy-matches?role=hr", headers=h)).status_code == 403


@pytest.mark.asyncio
async def test_t2_f2_05_inactive_employer_blocked_both_tokens(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, is_active=False)
        rec_u, _ = await create_student_with_profile(db, user_id=22207, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    r_cookie = await test_env.client.get("/api/hr/vacancies", headers=cookie_headers(ck))
    assert r_cookie.status_code in (302, 401, 403)
    r_rec = await test_env.client.get("/api/hr/vacancies", headers=student_headers(rec_u.id))
    assert r_rec.status_code in (401, 403)


@pytest.mark.asyncio
async def test_t2_f2_06_brute_force_rate_limit_link_credentials(test_env):
    async with test_env.session_factory() as db:
        await create_employer_entity(db, login="bf_login", password="CorrectPassword1")
        stud, _ = await create_student_with_profile(db, user_id=22208, university_id=test_env.uni_id)

    h = student_headers(stud.id)
    for _ in range(5):
        r = await test_env.client.post(
            "/api/webapp/hr/link-credentials",
            json={"login": "bf_login", "password": "WrongPassword9"},
            headers=h,
        )
        assert r.status_code == 401

    # 6-я попытка (даже с верным паролем) должна блокироваться 429
    r_6 = await test_env.client.post(
        "/api/webapp/hr/link-credentials",
        json={"login": "bf_login", "password": "CorrectPassword1"},
        headers=h,
    )
    assert r_6.status_code == 429


# ── F3 Boundaries (6) ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_t2_f3_01_active_vacancy_quota_boundary(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=3)

    ck, _ = employer_cookies_and_csrf(emp.id)
    for idx in (1, 2, 3):
        r = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title=f"Vac {idx}"), headers=cookie_headers(ck))
        assert r.status_code in (200, 201), r.text

    r4 = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Vac 4"), headers=cookie_headers(ck))
    assert r4.status_code in (403, 429)


@pytest.mark.asyncio
async def test_t2_f3_02_pending_review_counts_and_pause_close_free_slot(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=3)
        await create_vacancy_entity(db, emp.id, title="V1", status="active")
        await create_vacancy_entity(db, emp.id, title="V2", status="pending_review")
        v3 = await create_vacancy_entity(db, emp.id, title="V3", status="active")

    ck, _ = employer_cookies_and_csrf(emp.id)
    # 2 active + 1 pending_review = 3 -> 4-я запрещена
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="V4_blocked"), headers=cookie_headers(ck))).status_code in (403, 429)

    # Пауза V3 освобождает слот
    assert (await test_env.client.post(f"/api/hr/vacancies/{v3.id}/status", json={"status": "paused"}, headers=cookie_headers(ck))).status_code == 200
    r4 = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="V4"), headers=cookie_headers(ck))
    assert r4.status_code in (200, 201)
    v4_id = _extract_id(r4.json().get("vacancy", r4.json()))

    # Закрытие V4 снова освобождает слот
    assert (await test_env.client.post(f"/api/hr/vacancies/{v4_id}/status", json={"status": "closed"}, headers=cookie_headers(ck))).status_code == 200
    r5 = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="V5"), headers=cookie_headers(ck))
    assert r5.status_code in (200, 201)


@pytest.mark.asyncio
async def test_t2_f3_03_cannot_reactivate_paused_over_quota(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=3)
        for i in range(3):
            await create_vacancy_entity(db, emp.id, title=f"Act {i}", status="active")
        v_paused = await create_vacancy_entity(db, emp.id, title="Paused", status="paused")

    ck, _ = employer_cookies_and_csrf(emp.id)
    r = await test_env.client.post(f"/api/hr/vacancies/{v_paused.id}/status", json={"status": "active"}, headers=cookie_headers(ck))
    assert r.status_code in (403, 429)
    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == v_paused.id))).scalar_one()
        assert v_db.status == "paused"


@pytest.mark.asyncio
async def test_t2_f3_04_expired_tariff_until_rollback_naive_dt(test_env):
    await dynamic_settings.set_system_setting("default_hr_max_active_vacancies", "2")
    await dynamic_settings.set_system_setting("default_hr_daily_likes_limit", "1")
    naive_past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(
            db,
            max_active_vacancies=10,
            daily_likes_limit=100,
            tariff_name="pro",
            tariff_until=naive_past,
        )
        v1 = await create_vacancy_entity(db, emp.id, title="V1", status="active")
        await create_vacancy_entity(db, emp.id, title="V2", status="active")
        c1, _ = await create_student_with_profile(db, user_id=22301, university_id=test_env.uni_id)
        c2, _ = await create_student_with_profile(db, user_id=22302, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    # 3-я вакансия отклонена, т.к. tariff_until истёк -> откат к default 2
    r_vac = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="V3"), headers=cookie_headers(ck))
    assert r_vac.status_code in (403, 429)

    # Дневной лимит лайков также откатился к default 1
    assert (await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=cookie_headers(ck))).status_code == 200
    r_like2 = await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": c2.id, "action": "like"}, headers=cookie_headers(ck))
    assert r_like2.status_code == 429


@pytest.mark.asyncio
async def test_t2_f3_05_vacancies_premoderation_on_create_and_edit(test_env):
    from database.models import Vacancy

    await dynamic_settings.set_system_setting("vacancies_premoderation", "true")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=22303, university_id=test_env.uni_id)
        v2 = await create_vacancy_entity(db, emp.id, title="Already Active", status="active")

    ck, _ = employer_cookies_and_csrf(emp.id)
    r_create = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Premod New"), headers=cookie_headers(ck))
    assert r_create.status_code in (200, 201)
    v1_id = uuid.UUID(_extract_id(r_create.json().get("vacancy", r_create.json())))

    # Редактирование активной вакансии также отправляет её на премодерацию
    r_edit = await test_env.client.put(f"/api/hr/vacancies/{v2.id}", json=_vacancy_payload(title="Edited Active"), headers=cookie_headers(ck))
    assert r_edit.status_code == 200

    async with test_env.session_factory() as db:
        v1_db = (await db.execute(select(Vacancy).where(Vacancy.id == v1_id))).scalar_one()
        v2_db = (await db.execute(select(Vacancy).where(Vacancy.id == v2.id))).scalar_one()
        assert v1_db.status == "pending_review"
        assert v2_db.status == "pending_review"

    feed = await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))
    assert _extract_items(feed.json()) == []


@pytest.mark.asyncio
async def test_t2_f3_06_invalid_vacancy_salary_year_validation(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)

    ck, _ = employer_cookies_and_csrf(emp.id)
    bad_payloads = [
        _vacancy_payload(salary_min=100000, salary_max=50000),
        _vacancy_payload(salary_min=-100),
        _vacancy_payload(target_min_year=4, target_max_year=2),
        _vacancy_payload(target_min_year=9),
    ]
    for p in bad_payloads:
        r = await test_env.client.post("/api/hr/vacancies", json=p, headers=cookie_headers(ck))
        assert r.status_code in (400, 422), f"Expected validation error for {p}, got {r.status_code}"


# ── F4 Boundaries (8) ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_t2_f4_01_hr_daily_likes_quota_boundary(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, daily_likes_limit=2)
        vac = await create_vacancy_entity(db, emp.id)
        c1, _ = await create_student_with_profile(db, user_id=22401, university_id=test_env.uni_id)
        c2, _ = await create_student_with_profile(db, user_id=22402, university_id=test_env.uni_id)
        c3, _ = await create_student_with_profile(db, user_id=22403, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=cookie_headers(ck))).status_code == 200
    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": c2.id, "action": "like"}, headers=cookie_headers(ck))).status_code == 200

    r3 = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": c3.id, "action": "like"}, headers=cookie_headers(ck))
    assert r3.status_code == 429
    err_str = json.dumps(r3.json(), ensure_ascii=False)
    assert "QUOTA_EXCEEDED" in err_str or "лимит" in err_str.lower() or "квот" in err_str.lower()


@pytest.mark.asyncio
async def test_t2_f4_02_hr_skip_does_not_consume_quota(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, daily_likes_limit=2)
        vac = await create_vacancy_entity(db, emp.id)
        cands = []
        for idx in range(6):
            u, _ = await create_student_with_profile(db, user_id=22410 + idx, university_id=test_env.uni_id)
            cands.append(u)

    ck, _ = employer_cookies_and_csrf(emp.id)
    for c in cands[:3]:
        assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": c.id, "action": "skip"}, headers=cookie_headers(ck))).status_code == 200

    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cands[3].id, "action": "like"}, headers=cookie_headers(ck))).status_code == 200
    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cands[4].id, "action": "like"}, headers=cookie_headers(ck))).status_code == 200
    # На 2/2 skip всё ещё разрешён, а 3-й like возвращает 429
    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cands[5].id, "action": "skip"}, headers=cookie_headers(ck))).status_code == 200


@pytest.mark.asyncio
async def test_t2_f4_03_hr_daily_quota_shared_across_recruiters_and_vacancies(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, daily_likes_limit=2)
        r1, _ = await create_student_with_profile(db, user_id=22420, university_id=test_env.uni_id)
        r2, _ = await create_student_with_profile(db, user_id=22421, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, r1.id)
        await link_recruiter_entity(db, emp.id, r2.id)
        v1 = await create_vacancy_entity(db, emp.id, title="V1")
        v2 = await create_vacancy_entity(db, emp.id, title="V2")
        c1, _ = await create_student_with_profile(db, user_id=22422, university_id=test_env.uni_id)

    assert (await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=student_headers(r1.id))).status_code == 200
    assert (await test_env.client.post(f"/api/hr/vacancies/{v2.id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=student_headers(r2.id))).status_code == 200
    c2, _ = (None, None)
    async with test_env.session_factory() as db:
        c2, _ = await create_student_with_profile(db, user_id=22423, university_id=test_env.uni_id)

    r3 = await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": c2.id, "action": "like"}, headers=student_headers(r1.id))
    assert r3.status_code == 429


@pytest.mark.asyncio
async def test_t2_f4_04_student_daily_likes_quota_boundary(test_env):
    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "2")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=22430, university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="V1")
        v2 = await create_vacancy_entity(db, emp.id, title="V2")
        v3 = await create_vacancy_entity(db, emp.id, title="V3")

    h = student_headers(stud.id)
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v1.id), "action": "like"}, headers=h)).status_code == 200
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v2.id), "action": "like"}, headers=h)).status_code == 200

    r3 = await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v3.id), "action": "like"}, headers=h)
    assert r3.status_code == 429
    assert "QUOTA_EXCEEDED" in json.dumps(r3.json(), ensure_ascii=False) or "лимит" in json.dumps(r3.json(), ensure_ascii=False).lower()


@pytest.mark.asyncio
async def test_t2_f4_05_student_premium_unlimited_likes(test_env):
    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "2")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=10)
        prem, _ = await create_student_with_profile(
            db,
            user_id=22435,
            premium_until=datetime.now(timezone.utc) + timedelta(days=10),
            university_id=test_env.uni_id,
        )
        vacs = [await create_vacancy_entity(db, emp.id, title=f"PV{i}") for i in range(4)]

    h = student_headers(prem.id)
    feed = (await test_env.client.get("/api/webapp/vacancies/feed", headers=h)).json()
    if isinstance(feed, dict) and "quota" in feed:
        assert feed["quota"].get("unlimited") is True
    elif isinstance(feed, dict) and "unlimited" in feed:
        assert feed["unlimited"] is True

    for v in vacs:
        assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v.id), "action": "like"}, headers=h)).status_code == 200


@pytest.mark.asyncio
async def test_t2_f4_06_student_response_to_incoming_invite_free_at_limit(test_env):
    from database.models import VacancySwipe

    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "2")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=5)
        stud, _ = await create_student_with_profile(db, user_id=22440, university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Out 1")
        v2 = await create_vacancy_entity(db, emp.id, title="Out 2")
        v_inv = await create_vacancy_entity(db, emp.id, title="Incoming Inv")

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post(f"/api/hr/vacancies/{v_inv.id}/swipe", json={"candidate_user_id": stud.id, "action": "like"}, headers=cookie_headers(ck))

    h = student_headers(stud.id)
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v1.id), "action": "like"}, headers=h)).status_code == 200
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v2.id), "action": "like"}, headers=h)).status_code == 200

    # Студент на лимите 2/2, но ответ на входящее приглашение не тратит квоту и даёт мэтч
    r_free = await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_inv.id), "action": "like"}, headers=h)
    assert r_free.status_code == 200, r_free.text
    assert _extract_matched(r_free.json()) is True

    async with test_env.session_factory() as db:
        sw = (
            await db.execute(
                select(VacancySwipe).where(
                    VacancySwipe.vacancy_id == v_inv.id,
                    VacancySwipe.candidate_user_id == stud.id,
                    VacancySwipe.actor_side == "candidate",
                )
            )
        ).scalar_one()
        assert sw.is_response_to_incoming is True


@pytest.mark.asyncio
async def test_t2_f4_07_student_skip_does_not_consume_quota(test_env):
    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "2")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=10)
        stud, _ = await create_student_with_profile(db, user_id=22445, university_id=test_env.uni_id)
        vacs = [await create_vacancy_entity(db, emp.id, title=f"SV{i}") for i in range(5)]

    h = student_headers(stud.id)
    for v in vacs[:3]:
        assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v.id), "action": "skip"}, headers=h)).status_code == 200
    for v in vacs[3:]:
        assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v.id), "action": "like"}, headers=h)).status_code == 200


@pytest.mark.asyncio
async def test_t2_f4_08_skip_permanence_both_sides(test_env):
    from database.models import VacancySwipe

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=22450, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    h = student_headers(stud.id)

    # HR skip -> не возвращается в фид и нельзя перезаписать на like
    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": stud.id, "action": "skip"}, headers=cookie_headers(ck))).status_code == 200
    assert _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))).json()) == []
    r_hr_retry = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": stud.id, "action": "like"}, headers=cookie_headers(ck))
    assert r_hr_retry.status_code in (400, 409)

    # Student skip -> не возвращается в фид и нельзя перезаписать на like
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "skip"}, headers=h)).status_code == 200
    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=h)).json()) == []
    r_st_retry = await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=h)
    assert r_st_retry.status_code in (400, 409)

    async with test_env.session_factory() as db:
        swipes = (await db.execute(select(VacancySwipe).where(VacancySwipe.vacancy_id == vac.id))).scalars().all()
        assert {s.actor_side: s.action for s in swipes} == {"hr": "skip", "candidate": "skip"}


# ── F6 Boundaries (6) ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_t2_f6_01_user_privacy_row_absent_defaults_open(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        cand, _ = await create_student_with_profile(
            db, user_id=22601, year=2, age=20, create_privacy_row=False, university_id=test_env.uni_id
        )

    ck, _ = employer_cookies_and_csrf(emp.id)
    items = _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))).json())
    assert len(items) == 1 and int(items[0]["user_id"]) == cand.id
    assert items[0]["year"] == 2
    assert items[0]["age"] == 20


@pytest.mark.asyncio
async def test_t2_f6_02_hide_course_single_min_or_max_year_filter(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        await create_student_with_profile(db, user_id=22602, year=3, hide_course=True, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    assert _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?min_year=1", headers=cookie_headers(ck))).json()) == []
    assert _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?max_year=5", headers=cookie_headers(ck))).json()) == []
    assert _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?min_year=3&max_year=3", headers=cookie_headers(ck))).json()) == []


@pytest.mark.asyncio
async def test_t2_f6_03_hide_email_respected_even_after_tg_unlock(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(
            db, user_id=22603, tg_username="open_tg", email="private_mail@rudn.ru", hide_email=True, university_id=test_env.uni_id
        )
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]
    await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=student_headers(cand.id))
    await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck))

    matches_json = json.dumps((await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))).json(), ensure_ascii=False)
    assert "open_tg" in matches_json
    assert "private_mail@rudn.ru" not in matches_json

    async with test_env.session_factory() as db:
        acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one()
    qv = (await test_env.client.get(f"/employer/profiles/{acc.id}/json", headers=cookie_headers(ck))).json()
    assert qv["tg_username"] == "open_tg"
    assert qv["email"] is None


@pytest.mark.asyncio
async def test_t2_f6_04_private_photos_index_0_masked_before_match(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        await create_student_with_profile(
            db, user_id=22604,
            photos=["main_photo_0", "extra_photo_1"],
            private_photos=["main_photo_0", "extra_photo_1"],
            university_id=test_env.uni_id,
        )

    ck, _ = employer_cookies_and_csrf(emp.id)
    feed = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    assert feed.status_code == 200
    item = _extract_items(feed.json())[0]
    photos_json = json.dumps(item.get("photos") or [], ensure_ascii=False)
    assert "main_photo_0" not in json.dumps(item, ensure_ascii=False)
    fallback = "/static/webapp/assets/default_avatar.jpg"
    assert item["photos"] == [fallback, fallback]
    assert item["photos_meta"] == [
        {"id": f"private_{idx}", "url": fallback, "is_private": True}
        for idx in range(2)
    ]
    assert "extra_photo_1" not in photos_json
    photos_meta = item.get("photos_meta") or []
    assert any(isinstance(pm, dict) and pm.get("is_private") is True for pm in photos_meta), f"Expected is_private=True in {photos_meta!r}"
    non_private_meta = [pm for pm in photos_meta if not (isinstance(pm, dict) and pm.get("is_private"))]
    assert "extra_photo_1" not in json.dumps(non_private_meta, ensure_ascii=False)
    assert "extra_photo_1" not in json.dumps(item, ensure_ascii=False)


@pytest.mark.asyncio
async def test_t2_f6_05_inactive_or_hidden_user_excluded_everywhere(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        u_off, p_off = await create_student_with_profile(db, user_id=22605, is_active=False, university_id=test_env.uni_id)
        u_hid, _ = await create_student_with_profile(db, user_id=22606, is_visible=False, university_id=test_env.uni_id)
        acc = EmployerProfileAccess(id=uuid.uuid4(), employer_id=emp.id, profile_id=p_off.id, vacancy_id=vac.id, source="vacancy_match")
        db.add(acc)
        await db.commit()

    ck, _ = employer_cookies_and_csrf(emp.id)
    items = _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))).json())
    assert items == []
    qv = (await test_env.client.get(f"/employer/profiles/{acc.id}/json", headers=cookie_headers(ck))).json()
    assert qv.get("success") is False


@pytest.mark.asyncio
async def test_t2_f6_06_swipe_comment_max_length_handling(test_env):
    from database.models import VacancySwipe

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=22607, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    long_comment = "A" * 350
    resp = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like", "comment": long_comment},
        headers=student_headers(stud.id),
    )
    assert resp.status_code in (200, 400, 422)
    if resp.status_code == 200:
        async with test_env.session_factory() as db:
            sw = (
                await db.execute(
                    select(VacancySwipe).where(
                        VacancySwipe.vacancy_id == vac.id,
                        VacancySwipe.candidate_user_id == stud.id,
                        VacancySwipe.actor_side == "candidate",
                    )
                )
            ).scalar_one()
            assert sw.comment is not None
            assert len(sw.comment) <= 300


# ── F7 & F8 Boundaries (7) ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_t2_f7_01_only_candidate_tg_approved_keeps_masked(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(
            db, user_id=22701, name="Masked Cand", tg_username="only_cand_tg", email="only_cand@rudn.ru", university_id=test_env.uni_id
        )
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))).status_code == 200
    m_r = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    assert m_r.status_code == 200
    match_id = m_r.json()["match_id"]
    req_r = await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=student_headers(cand.id))
    assert req_r.status_code == 200

    async with test_env.session_factory() as db:
        acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one()

    for url in (
        "/api/vacancy-matches",
        f"/api/vacancy-matches/{match_id}/messages",
        f"/employer/profiles/{acc.id}/json",
        f"/employer/profiles/{acc.id}",
        "/employer/profiles/export/csv",
    ):
        resp = await test_env.client.get(url, headers=cookie_headers(ck))
        assert resp.status_code == 200, f"{url} -> {resp.status_code}"
        txt = resp.text
        assert "Masked Cand" in txt, f"Expected candidate name on {url}"
        assert "only_cand_tg" not in txt
        assert "only_cand@rudn.ru" not in txt


@pytest.mark.asyncio
async def test_t2_f7_02_only_hr_tg_approved_keeps_masked(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Mask HR Co", tg_contact="hr_secret_tg")
        cand, prof = await create_student_with_profile(
            db, user_id=22702, name="Mask Cand Two", tg_username="only_hr_cand_tg", email="only_hr@rudn.ru", university_id=test_env.uni_id
        )
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))).status_code == 200
    m_r = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    assert m_r.status_code == 200
    match_id = m_r.json()["match_id"]
    req_r = await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck))
    assert req_r.status_code == 200

    r_hr_m = await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))
    assert r_hr_m.status_code == 200
    assert "Mask Cand Two" in r_hr_m.text
    assert "only_hr_cand_tg" not in r_hr_m.text and "only_hr@rudn.ru" not in r_hr_m.text

    r_csv = await test_env.client.get("/employer/profiles/export/csv", headers=cookie_headers(ck))
    assert r_csv.status_code == 200
    assert "Mask Cand Two" in r_csv.text
    assert "only_hr_cand_tg" not in r_csv.text and "only_hr@rudn.ru" not in r_csv.text

    r_st_m = await test_env.client.get("/api/vacancy-matches", headers=student_headers(cand.id))
    assert r_st_m.status_code == 200
    assert "Mask HR Co" in r_st_m.text
    assert "hr_secret_tg" not in r_st_m.text

    r_st_msg = await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", headers=student_headers(cand.id))
    assert r_st_msg.status_code == 200
    assert "Mask HR Co" in r_st_msg.text
    assert "hr_secret_tg" not in r_st_msg.text


@pytest.mark.asyncio
async def test_t2_f7_03_request_telegram_on_unmatched_rejected(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=22703, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    await test_env.client.post(f"/api/vacancy-matches/{match_id}/unmatch", headers=student_headers(cand.id))
    r = await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck))
    assert r.status_code in (400, 403, 404)
    async with test_env.session_factory() as db:
        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.id == uuid.UUID(match_id)))).scalar_one()
        assert m.tg_unlocked_at is None


@pytest.mark.asyncio
async def test_t2_f8_01_send_message_on_unmatched_rejected_rest_and_ws(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=22801, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    await test_env.client.post(f"/api/vacancy-matches/{match_id}/unmatch", headers=student_headers(cand.id))
    assert (await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "hello"}, headers=student_headers(cand.id))).status_code in (400, 403)

    stud_tok = create_student_token(cand.id, cand.tg_username)

    def _ws_unmatched():
        ws_client = TestClient(app)
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with ws_client.websocket_connect(
                f"/api/ws/vacancy-chat/{match_id}?token={stud_tok}",
                headers={"Origin": "https://stud-match.ru"},
            ):
                pass
        assert exc_info.value.code == 1008

    await asyncio.to_thread(_ws_unmatched)


@pytest.mark.asyncio
async def test_t2_f8_02_malformed_uuid_path_params_no_500(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=22802, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    r1 = await test_env.client.get("/api/hr/vacancies/not-a-uuid/feed", headers=cookie_headers(ck))
    r2 = await test_env.client.get("/api/vacancy-matches/bad-uuid/messages", headers=student_headers(cand.id))
    r3 = await test_env.client.get("/employer/profiles/bad-uuid/json", headers=cookie_headers(ck))
    assert r1.status_code in (400, 404, 422)
    assert r2.status_code in (400, 404, 422)
    assert r3.status_code == 200 and r3.json().get("error")


@pytest.mark.asyncio
async def test_t2_f8_03_yesterday_swipes_do_not_count_today(test_env):
    from database.models import VacancySwipe

    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "1")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, daily_likes_limit=1)
        stud, _ = await create_student_with_profile(db, user_id=22803, university_id=test_env.uni_id)
        v_old = await create_vacancy_entity(db, emp.id, title="Yesterday Vac")
        v_today = await create_vacancy_entity(db, emp.id, title="Today Vac")

        yesterday_utc = datetime.now(timezone.utc) - timedelta(days=1, hours=1)
        db.add(VacancySwipe(id=uuid.uuid4(), vacancy_id=v_old.id, employer_id=emp.id, candidate_user_id=stud.id, actor_side="hr", action="like", created_at=yesterday_utc))
        db.add(VacancySwipe(id=uuid.uuid4(), vacancy_id=v_old.id, employer_id=emp.id, candidate_user_id=stud.id, actor_side="candidate", action="like", created_at=yesterday_utc))
        await db.commit()

    ck, _ = employer_cookies_and_csrf(emp.id)
    assert (await test_env.client.post(f"/api/hr/vacancies/{v_today.id}/swipe", json={"candidate_user_id": stud.id, "action": "like"}, headers=cookie_headers(ck))).status_code == 200
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_today.id), "action": "like"}, headers=student_headers(stud.id))).status_code == 200


@pytest.mark.asyncio
async def test_t2_f8_04_ws_missing_or_revoked_token_rejected_1008(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=22804, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    await web_deps.revoke_jwt_token(ck["employer_token"])

    def _ws_reject():
        ws_client = TestClient(app)
        with pytest.raises(WebSocketDisconnect) as e1:
            with ws_client.websocket_connect(f"/api/ws/vacancy-chat/{match_id}", headers={"Origin": "https://stud-match.ru"}):
                pass
        assert e1.value.code == 1008

        ws_rev = TestClient(app)
        ws_rev.cookies.set("employer_token", ck["employer_token"])
        with pytest.raises(WebSocketDisconnect) as e2:
            with ws_rev.websocket_connect(f"/api/ws/vacancy-chat/{match_id}", headers={"Origin": "https://hr.stud-match.ru"}):
                pass
        assert e2.value.code == 1008

    await asyncio.to_thread(_ws_reject)


# ── F12 Boundaries (6) ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_t2_f12_01_admin_invalid_status_or_nonexistent_target(test_env):
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    r_emp = await test_env.client.get("/admin/employers/999999", headers=cookie_headers(ck), follow_redirects=False)
    assert r_emp.status_code in (302, 404)

    r_vac = await test_env.client.post(
        f"/admin/vacancies/{uuid.uuid4()}/status",
        data={"csrf_token": csrf_val, "status": "bogus_status"},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert r_vac.status_code in (302, 400, 404, 422)


@pytest.mark.asyncio
async def test_t2_f12_02_premoderation_toggle_immediate_effect(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db, max_active_vacancies=10)

    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    ck_emp, _ = employer_cookies_and_csrf(emp.id)

    await test_env.client.post("/admin/settings", data={"csrf_token": val_adm, "vacancies_premoderation": "true"}, headers=cookie_headers(ck_adm, csrf_adm))
    r1 = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="V_Pre"), headers=cookie_headers(ck_emp))
    v1_id = uuid.UUID(_extract_id(r1.json().get("vacancy", r1.json())))

    await test_env.client.post("/admin/settings", data={"csrf_token": val_adm, "vacancies_premoderation": "false"}, headers=cookie_headers(ck_adm, csrf_adm))
    r2 = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="V_Act"), headers=cookie_headers(ck_emp))
    v2_id = uuid.UUID(_extract_id(r2.json().get("vacancy", r2.json())))

    async with test_env.session_factory() as db:
        v1 = (await db.execute(select(Vacancy).where(Vacancy.id == v1_id))).scalar_one()
        v2 = (await db.execute(select(Vacancy).where(Vacancy.id == v2_id))).scalar_one()
        assert v1.status == "pending_review"
        assert v2.status == "active"


@pytest.mark.asyncio
async def test_t2_f12_03_admin_reject_vacancy_with_moderation_note(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=22901, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id, title="Reject Me", status="pending_review")

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck))
    assert page.status_code == 200
    rej_action = _find_vacancy_admin_form(page.text, vac.id, "reject")

    resp = await test_env.client.post(
        rej_action,
        data={"csrf_token": csrf_val, "status": "rejected", "action": "reject", "moderation_note": "Нарушение правил"},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert resp.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac.id))).scalar_one()
        assert v_db.status == "rejected"
        assert "Нарушение" in (v_db.moderation_note or "")
        assert (await db.execute(select(AdminAuditLog))).scalars().first() is not None

    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()) == []


@pytest.mark.asyncio
async def test_t2_f12_04_admin_resolves_duplicate_reports_on_vacancy(test_env):
    from database.models import VacancyReport

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)
        s1, _ = await create_student_with_profile(db, user_id=22902, university_id=test_env.uni_id)
        s2, _ = await create_student_with_profile(db, user_id=22903, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id, status="active")
        r1 = VacancyReport(id=uuid.uuid4(), vacancy_id=vac.id, reporter_user_id=s1.id, reason="Спам 1", status=ReportStatus.pending)
        r2 = VacancyReport(id=uuid.uuid4(), vacancy_id=vac.id, reporter_user_id=s2.id, reason="Спам 2", status=ReportStatus.pending)
        db.add_all([r1, r2])
        await db.commit()

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck))
    assert page.status_code == 200
    for rep_id in (r1.id, r2.id):
        rep_action = _find_report_admin_form(page.text, rep_id, "resolve")
        resp = await test_env.client.post(
            rep_action,
            data={"csrf_token": csrf_val, "status": "resolved", "action": "resolve"},
            headers=cookie_headers(ck, csrf_hdr),
            follow_redirects=False,
        )
        assert resp.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        rows = (await db.execute(select(VacancyReport).where(VacancyReport.vacancy_id == vac.id))).scalars().all()
        assert all(r.status != ReportStatus.pending for r in rows)


@pytest.mark.asyncio
async def test_t2_f12_05_admin_clears_tariff_until_to_none(test_env):
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(
            db, tariff_name="pro", max_active_vacancies=8, tariff_until=datetime.now(timezone.utc) + timedelta(days=10)
        )

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(adm.id, adm.role.value)
    detail = await test_env.client.get(f"/admin/employers/{emp.id}", headers=cookie_headers(ck))
    t_form = re.search(rf'<form[^>]*action="(/admin/employers/{emp.id}/[^"]*(?:tariff|quota)[^"]*)"', detail.text, re.I)
    assert t_form is not None

    resp = await test_env.client.post(
        t_form.group(1),
        data={"csrf_token": csrf_val, "tariff_name": "pro", "max_active_vacancies": "8", "daily_likes_limit": "30", "tariff_until": ""},
        headers=cookie_headers(ck, csrf_hdr),
        follow_redirects=False,
    )
    assert resp.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        emp_db = (await db.execute(select(Employer).where(Employer.id == emp.id))).scalar_one()
        assert emp_db.tariff_until is None


@pytest.mark.asyncio
async def test_t2_f12_06_moderator_blocked_from_admin_settings_post(test_env):
    async with test_env.session_factory() as db:
        mod = await create_admin_entity(db, role=AdminRole.moderator)

    ck, csrf_hdr, csrf_val = admin_cookies_and_csrf(mod.id, mod.role.value)
    resp = await test_env.client.post(
        "/admin/settings",
        data={"csrf_token": csrf_val, "vacancies_premoderation": "true"},
        headers=cookie_headers(ck, csrf_hdr),
    )
    assert resp.status_code == 403


# ═══════════════════════════════════════════════════════════════════════
# TIER 3 — CROSS-FEATURE COMBINATIONS & CONCURRENCY (15 scenarios)
# ═══════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_t3_01_like_order_candidate_then_hr(test_env):
    from database.models import VacancyChatMessage, VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        rec_u, _ = await create_student_with_profile(db, user_id=23001, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        cand, prof = await create_student_with_profile(db, user_id=23002, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    r1 = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like", "comment": "Ready to work"},
        headers=student_headers(cand.id),
    )
    assert r1.status_code == 200 and _extract_matched(r1.json()) is False

    test_env.mock_push.reset_mock()
    r2 = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/swipe",
        json={"candidate_user_id": cand.id, "action": "like", "comment": "Welcome"},
        headers=student_headers(rec_u.id),
    )
    assert r2.status_code == 200 and _extract_matched(r2.json()) is True
    match_id = uuid.UUID(r2.json()["match_id"])

    async with test_env.session_factory() as db:
        matches = (await db.execute(select(VacancyMatch).where(VacancyMatch.vacancy_id == vac.id, VacancyMatch.candidate_user_id == cand.id))).scalars().all()
        assert len(matches) == 1
        accesses = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id, EmployerProfileAccess.vacancy_id == vac.id))).scalars().all()
        assert len(accesses) == 1 and accesses[0].source == "vacancy_match" and accesses[0].vacancy_match_id == match_id
        msgs = (await db.execute(select(VacancyChatMessage).where(VacancyChatMessage.match_id == match_id))).scalars().all()
        assert any(m.msg_type == "system" for m in msgs)
        assert any(m.msg_type == "cover_note" and "Ready to work" in m.text for m in msgs)

    notified = {c.args[0] if c.args else c.kwargs.get("user_id") for c in test_env.mock_push.await_args_list}
    assert {cand.id, rec_u.id}.issubset(notified)


@pytest.mark.asyncio
async def test_t3_02_like_order_hr_then_candidate_zero_student_quota(test_env):
    from database.models import VacancyChatMessage, VacancyMatch, VacancySwipe

    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "1")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(db, user_id=23003, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)
        v_other = await create_vacancy_entity(db, emp.id, title="Other")

    ck, _ = employer_cookies_and_csrf(emp.id)
    r_hr_inv = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like", "comment": "Invite"}, headers=cookie_headers(ck))
    assert r_hr_inv.status_code == 200 and _extract_matched(r_hr_inv.json()) is False
    r_cand = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like", "comment": "Accepted"},
        headers=student_headers(cand.id),
    )
    assert r_cand.status_code == 200 and _extract_matched(r_cand.json()) is True

    # Квота 1 исходящего лайка студента осталась нетронутой -> может лайкнуть ещё v_other
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_other.id), "action": "like"}, headers=student_headers(cand.id))).status_code == 200

    async with test_env.session_factory() as db:
        sw = (await db.execute(select(VacancySwipe).where(VacancySwipe.vacancy_id == vac.id, VacancySwipe.candidate_user_id == cand.id, VacancySwipe.actor_side == "candidate"))).scalar_one()
        assert sw.is_response_to_incoming is True
        assert (await db.execute(select(func.count()).select_from(VacancyMatch).where(VacancyMatch.vacancy_id == vac.id))).scalar_one() == 1
        assert (await db.execute(select(func.count()).select_from(EmployerProfileAccess).where(EmployerProfileAccess.vacancy_id == vac.id))).scalar_one() == 1
        msgs = (await db.execute(select(VacancyChatMessage).where(VacancyChatMessage.match_id == uuid.UUID(r_cand.json()["match_id"])))).scalars().all()
        assert any(m.msg_type == "system" for m in msgs) and any(m.msg_type == "cover_note" for m in msgs)


@pytest.mark.asyncio
async def test_t3_03_concurrent_simultaneous_likes_atomic_single_match(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(db, user_id=23004, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    h = student_headers(cand.id)

    r_stud, r_hr = await asyncio.gather(
        test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=h),
        test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck)),
    )
    assert r_stud.status_code == 200, r_stud.text
    assert r_hr.status_code == 200, r_hr.text
    assert _extract_matched(r_stud.json()) or _extract_matched(r_hr.json())

    async with test_env.session_factory() as db:
        m_cnt = (await db.execute(select(func.count()).select_from(VacancyMatch).where(VacancyMatch.vacancy_id == vac.id, VacancyMatch.candidate_user_id == cand.id))).scalar_one()
        a_cnt = (await db.execute(select(func.count()).select_from(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id, EmployerProfileAccess.vacancy_id == vac.id))).scalar_one()
        assert m_cnt == 1
        assert a_cnt == 1


@pytest.mark.asyncio
async def test_t3_04_concurrent_double_swipe_same_side(test_env):
    from database.models import VacancySwipe

    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "2")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=23005, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)
        vac2 = await create_vacancy_entity(db, emp.id, title="Second")

    h = student_headers(stud.id)
    r1, r2 = await asyncio.gather(
        test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=h),
        test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=h),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses[0] == 200 and statuses[1] in (200, 400, 409)

    async with test_env.session_factory() as db:
        cnt = (await db.execute(select(func.count()).select_from(VacancySwipe).where(VacancySwipe.vacancy_id == vac.id, VacancySwipe.candidate_user_id == stud.id, VacancySwipe.actor_side == "candidate"))).scalar_one()
        assert cnt == 1

    # Потрачен ровно 1 лайк из 2 -> vac2 ещё можно лайкнуть
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac2.id), "action": "like"}, headers=h)).status_code == 200


@pytest.mark.asyncio
async def test_t3_05_strict_per_vacancy_separation(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=23006, university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Vac A")
        v2 = await create_vacancy_entity(db, emp.id, title="Vac B")

    ck, _ = employer_cookies_and_csrf(emp.id)
    h = student_headers(cand.id)
    r_s = await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v1.id), "action": "like"}, headers=h)
    r_h = await test_env.client.post(f"/api/hr/vacancies/{v2.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    assert r_s.status_code == 200 and _extract_matched(r_s.json()) is False
    assert r_h.status_code == 200 and _extract_matched(r_h.json()) is False

    async with test_env.session_factory() as db:
        assert (await db.execute(select(func.count()).select_from(VacancyMatch))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(EmployerProfileAccess))).scalar_one() == 0

    st_feed = _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=h)).json())
    assert [_extract_id(x) for x in st_feed] == [str(v2.id)] and st_feed[0]["has_hr_invite"] is True

    hr_feed = _extract_items((await test_env.client.get(f"/api/hr/vacancies/{v1.id}/feed", headers=cookie_headers(ck))).json())
    assert [int(x["user_id"]) for x in hr_feed] == [cand.id] and hr_feed[0]["has_candidate_response"] is True


@pytest.mark.asyncio
async def test_t3_06_same_candidate_matched_on_two_vacancies_same_company(test_env):
    from database.models import VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(db, user_id=23007, name="Dual Match Student", university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Backend Role")
        v2 = await create_vacancy_entity(db, emp.id, title="Data Role")

    ck, _ = employer_cookies_and_csrf(emp.id)
    h = student_headers(cand.id)
    for vac in (v1, v2):
        assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=h)).status_code == 200
        r_m = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
        assert r_m.status_code == 200 and _extract_matched(r_m.json()) is True

    async with test_env.session_factory() as db:
        assert (await db.execute(select(func.count()).select_from(VacancyMatch).where(VacancyMatch.candidate_user_id == cand.id))).scalar_one() == 2
        assert (await db.execute(select(func.count()).select_from(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one() == 2

    p1 = (await test_env.client.get(f"/employer/profiles?vacancy_id={v1.id}", headers=cookie_headers(ck))).text
    p2 = (await test_env.client.get(f"/employer/profiles?vacancy_id={v2.id}", headers=cookie_headers(ck))).text
    assert "Dual Match Student" in p1 and "Backend Role" in p1
    assert "Dual Match Student" in p2 and "Data Role" in p2


@pytest.mark.asyncio
async def test_t3_07_coexistence_legacy_admin_grant_and_vacancy_match(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(
            db, user_id=23008, name="Legacy Plus Match", tg_username="coexist_tg", email="coexist@rudn.ru", university_id=test_env.uni_id
        )
        vac = await create_vacancy_entity(db, emp.id, title="Match Role")
        legacy_acc = EmployerProfileAccess(id=uuid.uuid4(), employer_id=emp.id, profile_id=prof.id, vacancy_id=None, source="admin_grant", note="Admin VIP")
        db.add(legacy_acc)
        await db.commit()

    ck, _ = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))

    async with test_env.session_factory() as db:
        match_acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id, EmployerProfileAccess.vacancy_id == vac.id))).scalar_one()

    # Legacy grant видит контакты, а vacancy_match — маскирует до взаимного TG unlock
    qv_legacy = (await test_env.client.get(f"/employer/profiles/{legacy_acc.id}/json", headers=cookie_headers(ck))).json()
    qv_match = (await test_env.client.get(f"/employer/profiles/{match_acc.id}/json", headers=cookie_headers(ck))).json()
    assert qv_legacy["tg_username"] == "coexist_tg"
    assert qv_match["tg_username"] is None
    assert qv_match["email"] is None


@pytest.mark.asyncio
async def test_t3_08_full_surface_contact_masking_matrix(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Matrix HR Co", tg_contact="hr_matrix_tg")
        cand, prof = await create_student_with_profile(
            db, user_id=23009, name="Secret Contact", tg_username="secret_tg", email="secret@rudn.ru", hide_email=False, university_id=test_env.uni_id
        )
        vac = await create_vacancy_entity(db, emp.id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    # 1. До мэтча — в HR swipe feed контактов нет (статус 200 + кандидат присутствует)
    r_feed = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))
    assert r_feed.status_code == 200
    assert "Secret Contact" in r_feed.text
    assert "secret_tg" not in r_feed.text and "secret@rudn.ru" not in r_feed.text

    # Создаём мэтч
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))).status_code == 200
    m_r = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    assert m_r.status_code == 200
    match_id = m_r.json()["match_id"]
    async with test_env.session_factory() as db:
        acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one()

    # 2..7 Все поверхности до TG unlock (и после одностороннего одобрения студентом)
    assert (await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=student_headers(cand.id))).status_code == 200
    surface_urls = [
        "/api/vacancy-matches",
        f"/api/vacancy-matches/{match_id}/messages",
        "/employer/profiles",
        "/employer/profiles?view=kanban",
        f"/employer/profiles/{acc.id}/json",
        f"/employer/profiles/{acc.id}",
        "/employer/profiles/export/csv",
    ]
    for idx, url in enumerate(surface_urls, start=1):
        resp = await test_env.client.get(url, headers=cookie_headers(ck))
        assert resp.status_code == 200, f"Surface #{idx} ({url}) -> {resp.status_code}"
        body = resp.text
        assert "Secret Contact" in body, f"Candidate name missing on surface #{idx} ({url})"
        assert "secret_tg" not in body, f"tg_username leaked on surface #{idx} before mutual unlock"
        assert "secret@rudn.ru" not in body, f"email leaked on surface #{idx} before mutual unlock"

    # Студенческая сторона также не видит hr_matrix_tg до обоюдного согласия
    for st_url in ("/api/vacancy-matches", f"/api/vacancy-matches/{match_id}/messages"):
        st_r = await test_env.client.get(st_url, headers=student_headers(cand.id))
        assert st_r.status_code == 200
        assert "Matrix HR Co" in st_r.text
        assert "hr_matrix_tg" not in st_r.text

    # Вторая сторона одобряет -> контакты раскрываются обеим сторонам
    assert (await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck))).status_code == 200
    r_m_after = await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))
    assert r_m_after.status_code == 200 and "secret_tg" in r_m_after.text
    r_qv_after = await test_env.client.get(f"/employer/profiles/{acc.id}/json", headers=cookie_headers(ck))
    assert r_qv_after.status_code == 200
    qv_after = r_qv_after.json()
    assert qv_after["tg_username"] == "secret_tg" and qv_after["email"] == "secret@rudn.ru"
    r_det_after = await test_env.client.get(f"/employer/profiles/{acc.id}", headers=cookie_headers(ck))
    assert r_det_after.status_code == 200 and "secret_tg" in r_det_after.text
    r_csv_after = await test_env.client.get("/employer/profiles/export/csv", headers=cookie_headers(ck))
    assert r_csv_after.status_code == 200 and "secret_tg" in r_csv_after.text
    r_st_after = await test_env.client.get("/api/vacancy-matches", headers=student_headers(cand.id))
    assert r_st_after.status_code == 200 and "hr_matrix_tg" in r_st_after.text


@pytest.mark.asyncio
async def test_t3_09_closing_vacancy_preserves_matches_chats_and_kanban(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=1)
        cand, prof = await create_student_with_profile(db, user_id=23010, name="Preserved Cand", university_id=test_env.uni_id)
        other_stud, _ = await create_student_with_profile(db, user_id=23011, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id, title="Closing Role")

    ck, csrf_hdr = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]
    await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "Важное сообщение"}, headers=student_headers(cand.id))

    async with test_env.session_factory() as db:
        acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one()
    await test_env.client.post(f"/employer/profiles/{acc.id}/status", json={"status": "interview"}, headers=cookie_headers(ck, csrf_hdr))

    # Закрываем вакансию
    assert (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/status", json={"status": "closed"}, headers=cookie_headers(ck))).status_code == 200

    # 1) Пропадает из студенческого фида
    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(other_stud.id))).json()) == []
    # 2) Слот освобождён -> можно создать новую вакансию
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Replacement Role"), headers=cookie_headers(ck))).status_code in (200, 201)
    # 3) Мэтч, сообщения, отправка в чат и Канбан сохранены
    matches = _extract_items((await test_env.client.get("/api/vacancy-matches", headers=student_headers(cand.id))).json())
    assert len(matches) == 1
    msgs_r = await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", headers=cookie_headers(ck))
    assert "Важное сообщение" in msgs_r.text
    assert (await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "После закрытия"}, headers=cookie_headers(ck))).status_code in (200, 201)
    kanban_html = (await test_env.client.get("/employer/profiles?view=kanban", headers=cookie_headers(ck))).text
    assert "Preserved Cand" in kanban_html


@pytest.mark.asyncio
async def test_t3_10_premoderation_and_admin_approval_feed_visibility(test_env):
    from database.models import Vacancy

    await dynamic_settings.set_system_setting("vacancies_premoderation", "true")
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db, max_active_vacancies=1)
        stud, _ = await create_student_with_profile(db, user_id=23012, university_id=test_env.uni_id)

    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    r_create = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Moderated Role"), headers=cookie_headers(ck_emp))
    v_id = uuid.UUID(_extract_id(r_create.json().get("vacancy", r_create.json())))

    # До одобрения: pending_review, занимает слот, скрыта от студентов
    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()) == []
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Over Quota"), headers=cookie_headers(ck_emp))).status_code in (403, 429)

    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    assert page.status_code == 200
    app_action = _find_vacancy_admin_form(page.text, v_id, "approve")
    r_app = await test_env.client.post(app_action, data={"csrf_token": val_adm, "status": "active", "action": "approve"}, headers=cookie_headers(ck_adm, csrf_adm))
    assert r_app.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        assert (await db.execute(select(Vacancy).where(Vacancy.id == v_id))).scalar_one().status == "active"

    feed_after = _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json())
    assert [_extract_id(x) for x in feed_after] == [str(v_id)]


@pytest.mark.asyncio
async def test_t3_11_vacancy_report_admin_resolution_and_audit(test_env):
    from database.models import Vacancy, VacancyReport

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=23013, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id, title="Abusive Vac")

    await test_env.client.post(f"/api/webapp/vacancies/{vac.id}/report", json={"reason": "Мошенничество"}, headers=student_headers(stud.id))

    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    assert "Мошенничество" in page.text

    async with test_env.session_factory() as db:
        rep = (await db.execute(select(VacancyReport).where(VacancyReport.vacancy_id == vac.id))).scalar_one()

    rep_action = _find_report_admin_form(page.text, rep.id, "resolve")
    vac_action = _find_vacancy_admin_form(page.text, vac.id, "pause")

    assert (await test_env.client.post(rep_action, data={"csrf_token": val_adm, "status": "resolved", "action": "resolve"}, headers=cookie_headers(ck_adm, csrf_adm))).status_code in (200, 302, 303)
    assert (await test_env.client.post(vac_action, data={"csrf_token": val_adm, "status": "paused", "action": "pause"}, headers=cookie_headers(ck_adm, csrf_adm))).status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        assert (await db.execute(select(VacancyReport).where(VacancyReport.id == rep.id))).scalar_one().status == ReportStatus.resolved
        assert (await db.execute(select(Vacancy).where(Vacancy.id == vac.id))).scalar_one().status == "paused"
        assert (await db.execute(select(func.count()).select_from(AdminAuditLog))).scalar_one() >= 2

    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()) == []


@pytest.mark.asyncio
async def test_t3_12_live_cross_surface_ws_sync_and_tg_unlock(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, _ = await create_student_with_profile(db, user_id=23014, tg_username="ws_sync_tg", university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

    ck, csrf_hdr = employer_cookies_and_csrf(emp.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    match_id = (await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]
    stud_tok = create_student_token(cand.id, cand.tg_username)

    def _run_sync():
        c_stud = TestClient(app)
        c_hr = TestClient(app)
        c_hr.cookies.set("employer_token", ck["employer_token"])
        with c_stud.websocket_connect(
            f"/api/ws/vacancy-chat/{match_id}?token={stud_tok}",
            headers={"Origin": "https://stud-match.ru"},
        ) as ws_s, c_hr.websocket_connect(
            f"/api/ws/vacancy-chat/{match_id}",
            headers={"Origin": "https://hr.stud-match.ru"},
        ) as ws_h:
            assert _recv_until_type(ws_s, "user_online")[0].get("actor_side") == "candidate"
            assert _recv_until_type(ws_h, "user_online")[0].get("actor_side") == "hr"

            ws_s.send_json({"type": "typing"})
            assert _recv_until_type(ws_h, "typing")[0].get("actor_side") == "candidate"

            r_s_msg = c_stud.post(
                f"/api/vacancy-matches/{match_id}/messages",
                json={"text": "От студента в WS"},
                headers={"Authorization": f"Bearer {stud_tok}"},
            )
            assert r_s_msg.status_code in (200, 201), r_s_msg.text
            _recv_until_text(ws_h, "От студента в WS")

            r_h_msg = c_hr.post(
                f"/api/vacancy-matches/{match_id}/messages",
                json={"text": "От HR в WS"},
                headers=csrf_hdr,
            )
            assert r_h_msg.status_code in (200, 201), r_h_msg.text
            _recv_until_text(ws_s, "От HR в WS")

            ws_s.send_json({"type": "read"})
            assert _recv_until_type(ws_h, "read")[0].get("reader_side") == "candidate"

    await asyncio.to_thread(_run_sync)

    await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=student_headers(cand.id))
    await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck))
    msgs = (await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", headers=student_headers(cand.id))).text
    assert "От студента в WS" in msgs and "От HR в WS" in msgs and "ws_sync_tg" in (await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))).text


@pytest.mark.asyncio
async def test_t3_13_expired_tariff_and_multi_recruiter_quota_interaction(test_env):
    await dynamic_settings.set_system_setting("default_hr_max_active_vacancies", "2")
    await dynamic_settings.set_system_setting("default_hr_daily_likes_limit", "2")
    past = datetime.now(timezone.utc) - timedelta(days=1)

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=10, daily_likes_limit=50, tariff_name="pro", tariff_until=past)
        r1, _ = await create_student_with_profile(db, user_id=23015, university_id=test_env.uni_id)
        r2, _ = await create_student_with_profile(db, user_id=23016, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, r1.id)
        await link_recruiter_entity(db, emp.id, r2.id)
        c1, _ = await create_student_with_profile(db, user_id=23017, university_id=test_env.uni_id)
        c2, _ = await create_student_with_profile(db, user_id=23018, university_id=test_env.uni_id)
        c3, _ = await create_student_with_profile(db, user_id=23019, university_id=test_env.uni_id)

    v1_r = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="R1 V1"), headers=student_headers(r1.id))
    v2_r = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="R2 V2"), headers=student_headers(r2.id))
    assert v1_r.status_code in (200, 201) and v2_r.status_code in (200, 201)
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="R1 V3 Blocked"), headers=student_headers(r1.id))).status_code in (403, 429)

    v1_id = _extract_id(v1_r.json().get("vacancy", v1_r.json()))
    assert (await test_env.client.post(f"/api/hr/vacancies/{v1_id}/swipe", json={"candidate_user_id": c1.id, "action": "like"}, headers=student_headers(r1.id))).status_code == 200
    assert (await test_env.client.post(f"/api/hr/vacancies/{v1_id}/swipe", json={"candidate_user_id": c2.id, "action": "like"}, headers=student_headers(r2.id))).status_code == 200
    assert (await test_env.client.post(f"/api/hr/vacancies/{v1_id}/swipe", json={"candidate_user_id": c3.id, "action": "like"}, headers=student_headers(r1.id))).status_code == 429


@pytest.mark.asyncio
async def test_t3_14_privacy_filter_stack_combination(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(db, emp.id)
        cand_a, _ = await create_student_with_profile(db, user_id=23020, name="Cand A", hide_course=True, hide_age=True, year=3, age=21, email_verified=True, rating_score=100.0, university_id=test_env.uni_id)
        await create_student_with_profile(db, user_id=23021, name="Cand B", allow_employer_access=False, email_verified=True, university_id=test_env.uni_id)
        await create_student_with_profile(db, user_id=23022, name="Cand C", career_is_complete=False, email_verified=True, university_id=test_env.uni_id)
        cand_d, _ = await create_student_with_profile(db, user_id=23023, name="Cand D", hide_course=False, year=3, email_verified=True, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    filtered = _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed?min_year=2&max_year=4&only_verified=true", headers=cookie_headers(ck))).json())
    assert [int(x["user_id"]) for x in filtered] == [cand_d.id]

    unfiltered = _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))).json())
    assert {int(x["user_id"]) for x in unfiltered} == {cand_a.id, cand_d.id}
    a_item = next(x for x in unfiltered if int(x["user_id"]) == cand_a.id)
    assert a_item.get("year") is None and a_item.get("age") is None


@pytest.mark.asyncio
async def test_t3_15_bot_miniapp_and_hr_portal_shared_state(test_env):
    from aiogram import Dispatcher
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from bot.handlers import vacancies as vac_handlers
    from bot.keyboards.swipe import vacancy_swipe_keyboard

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        rec_u, _ = await create_student_with_profile(db, user_id=23024, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        cand, prof = await create_student_with_profile(db, user_id=23025, name="Cross Surface Cand", university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id)

        # 1. Студент лайкает вакансию в Telegram-боте
        kb = vacancy_swipe_keyboard(vac.id)
        like_data = next(b.callback_data for r in kb.inline_keyboard for b in r if b.callback_data and b.callback_data.startswith("vswipe:like:"))
        dp = Dispatcher(storage=MemoryStorage())
        prev_parent = vac_handlers.router.parent_router
        vac_handlers.router._parent_router = None
        dp.include_router(vac_handlers.router)
        bot_mock = AsyncMock()
        bot_mock.id = 123456
        try:
            tg_u = TgUser(id=cand.id, is_bot=False, first_name="Cand")
            msg = Message(message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=cand.id, type="private"), from_user=tg_u, text="card")
            cb = CallbackQuery(id="cb_cs", from_user=tg_u, chat_instance="ci_cs", message=msg, data=like_data)
            await dp.feed_update(bot_mock, Update(update_id=100, callback_query=cb), user=cand, db=db)
        finally:
            vac_handlers.router._parent_router = prev_parent

    # 2. HR видит отклик в фиде веб-кабинета и лайкает в ответ
    ck, csrf_hdr = employer_cookies_and_csrf(emp.id)
    hr_feed = _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck))).json())
    assert len(hr_feed) == 1 and hr_feed[0]["has_candidate_response"] is True

    m_resp = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    match_id = m_resp.json()["match_id"]

    # 3. Студент и рекрутер общаются в Mini App API, рекрутер меняет этап воронки
    await test_env.client.post(f"/api/vacancy-matches/{match_id}/messages", json={"text": "Привет из Mini App"}, headers=student_headers(cand.id))
    assert "Привет из Mini App" in (await test_env.client.get(f"/api/vacancy-matches/{match_id}/messages", headers=student_headers(rec_u.id))).text

    async with test_env.session_factory() as db:
        acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one()
    assert (await test_env.client.post(f"/employer/profiles/{acc.id}/status", json={"status": "offer"}, headers=cookie_headers(ck, csrf_hdr))).json()["success"] is True


# ═══════════════════════════════════════════════════════════════════════
# TIER 4 — REAL-WORLD END-TO-END WORKFLOWS (7 journeys)
# ═══════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_t4_01_full_lifecycle_admin_bot_portal_miniapp_ws_tg_kanban(test_env):
    from bot.handlers.start import cmd_start, consent_accepted
    from database.models import EmployerInviteToken

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db, company_name="E2E Corp")
        rec_u = User(id=24001, tg_username="e2e_recruiter", consent_given=False, is_active=True, mode=ModeEnum.career)
        db.add(rec_u)
        await db.commit()
        rec_u = (
            await db.execute(
                select(User).options(selectinload(User.profile)).where(User.id == 24001)
            )
        ).scalar_one()
        cand, prof = await create_student_with_profile(
            db, user_id=24002, name="E2E Candidate", tg_username="e2e_cand_tg", email="e2e_cand@rudn.ru", university_id=test_env.uni_id
        )

    # 1. Админ обновляет тариф и генерирует инвайт
    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    det = await test_env.client.get(f"/admin/employers/{emp.id}", headers=cookie_headers(ck_adm))
    assert det.status_code == 200
    t_match = re.search(rf'<form[^>]*action="(/admin/employers/{emp.id}/[^"]*(?:tariff|quota)[^"]*)"', det.text, re.I)
    i_match = re.search(rf'<form[^>]*action="(/admin/employers/{emp.id}/[^"]*invite[^"]*)"', det.text, re.I)
    assert t_match is not None and i_match is not None
    t_form, i_form = t_match.group(1), i_match.group(1)
    await test_env.client.post(t_form, data={"csrf_token": val_adm, "tariff_name": "pro", "max_active_vacancies": "5", "daily_likes_limit": "50"}, headers=cookie_headers(ck_adm, csrf_adm))
    await test_env.client.post(i_form, data={"csrf_token": val_adm, "max_uses": "1", "expires_hours": "48"}, headers=cookie_headers(ck_adm, csrf_adm))

    async with test_env.session_factory() as db:
        inv = (await db.execute(select(EmployerInviteToken).where(EmployerInviteToken.employer_id == emp.id))).scalar_one()
        rec_u = (
            await db.execute(
                select(User).options(selectinload(User.profile)).where(User.id == 24001)
            )
        ).scalar_one()
        # 2. Недавший согласие рекрутер переходит по /start hr_<token> и принимает согласие
        storage = MemoryStorage()
        state = FSMContext(storage=storage, key=StorageKey(bot_id=123456, chat_id=rec_u.id, user_id=rec_u.id))
        await cmd_start(_make_tg_message(rec_u.id, text_val=f"/start hr_{inv.token}"), CommandObject(prefix="/", command="start", args=f"hr_{inv.token}"), state, rec_u, db)
        await consent_accepted(_make_tg_callback(rec_u.id, "consent:accept"), state, rec_u, db)

    # 3. Компания загружает логотип в /employer/settings и создаёт вакансию V1
    ck_emp, csrf_emp = employer_cookies_and_csrf(emp.id)
    set_page = await test_env.client.get("/employer/settings", headers=cookie_headers(ck_emp))
    assert set_page.status_code == 200
    logo_match = re.search(r'<form[^>]*action="(/employer/settings/[^"]*logo[^"]*)"', set_page.text, re.I)
    assert logo_match is not None
    logo_action = logo_match.group(1)
    await test_env.client.post(logo_action, files={"logo": ("logo.png", make_test_png_bytes(), "image/png")}, headers=cookie_headers(ck_emp, csrf_emp))

    v_resp = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Python Intern E2E"), headers=student_headers(rec_u.id))
    assert v_resp.status_code in (200, 201)
    vac_id = _extract_id(v_resp.json().get("vacancy", v_resp.json()))

    # 4. Студент авторизуется в Mini App, находит V1 и откликается
    auth_r = await test_env.client.post("/api/webapp/auth", json={"init_data": sign_init_data({"id": cand.id, "first_name": "E2E", "username": cand.tg_username})})
    assert auth_r.status_code == 200 and auth_r.json()["user"]["career_is_complete"] is True
    stud_tok = auth_r.json()["token"]
    s_hdr = {"Authorization": f"Bearer {stud_tok}"}
    assert any(_extract_id(v) == vac_id for v in _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=s_hdr)).json()))
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": vac_id, "action": "like", "comment": "Готов к задачам!"}, headers=s_hdr)

    # 5. Рекрутер видит отклик (без утечки tg_username) и отвечает лайком -> мэтч
    hr_feed = _extract_items((await test_env.client.get(f"/api/hr/vacancies/{vac_id}/feed", headers=student_headers(rec_u.id))).json())
    assert hr_feed[0]["has_candidate_response"] is True and "e2e_cand_tg" not in json.dumps(hr_feed)
    m_r = await test_env.client.post(f"/api/hr/vacancies/{vac_id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=student_headers(rec_u.id))
    match_id = m_r.json()["match_id"]

    # 6. WS-чат между Mini App студента и веб-кабинетом HR
    def _ws_exchange():
        c1, c2 = TestClient(app), TestClient(app)
        c2.cookies.set("employer_token", ck_emp["employer_token"])
        with c1.websocket_connect(f"/api/ws/vacancy-chat/{match_id}?token={stud_tok}", headers={"Origin": "https://stud-match.ru"}) as ws_s, \
             c2.websocket_connect(f"/api/ws/vacancy-chat/{match_id}", headers={"Origin": "https://hr.stud-match.ru"}) as ws_h:
            assert _recv_until_type(ws_s, "user_online")[0].get("actor_side") == "candidate"
            assert _recv_until_type(ws_h, "user_online")[0].get("actor_side") == "hr"

            ws_s.send_json({"type": "typing"})
            assert _recv_until_type(ws_h, "typing")[0].get("actor_side") == "candidate"

            r_msg = c1.post(
                f"/api/vacancy-matches/{match_id}/messages",
                json={"text": "Когда интервью?"},
                headers={"Authorization": f"Bearer {stud_tok}"},
            )
            assert r_msg.status_code in (200, 201), r_msg.text
            _recv_until_text(ws_h, "Когда интервью?")

            ws_h.send_json({"type": "read"})
            assert _recv_until_type(ws_s, "read")[0].get("reader_side") == "hr"

    await asyncio.to_thread(_ws_exchange)

    # 7. Обоюдное раскрытие Telegram -> проверка Quick View, detail, CSV
    async with test_env.session_factory() as db:
        acc = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.employer_id == emp.id, EmployerProfileAccess.profile_id == prof.id))).scalar_one()
    assert "e2e_cand_tg" not in (await test_env.client.get(f"/employer/profiles/{acc.id}/json", headers=cookie_headers(ck_emp))).text
    await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=s_hdr)
    await test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck_emp))
    assert "e2e_cand_tg" in (await test_env.client.get(f"/employer/profiles/{acc.id}/json", headers=cookie_headers(ck_emp))).text
    assert "e2e_cand_tg" in (await test_env.client.get("/employer/profiles/export/csv", headers=cookie_headers(ck_emp))).text

    # 8. Канбан: new -> interview -> hired
    for st in ("interview", "hired"):
        assert (await test_env.client.post(f"/employer/profiles/{acc.id}/status", json={"status": st}, headers=cookie_headers(ck_emp, csrf_emp))).json()["success"] is True
    async with test_env.session_factory() as db:
        assert (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.id == acc.id))).scalar_one().status == "hired"


@pytest.mark.asyncio
async def test_t4_02_proactive_hr_invite_accepted_free_by_limited_student(test_env):
    from aiogram import Dispatcher
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from bot.handlers import vacancies as vac_handlers
    from bot.keyboards.swipe import hr_candidate_swipe_keyboard

    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "2")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=5)
        rec_u, _ = await create_student_with_profile(db, user_id=24010, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        stud, _ = await create_student_with_profile(db, user_id=24011, university_id=test_env.uni_id)
        v_inv = await create_vacancy_entity(db, emp.id, title="HR Invite Target")
        v_o1 = await create_vacancy_entity(db, emp.id, title="Other 1")
        v_o2 = await create_vacancy_entity(db, emp.id, title="Other 2")
        v_o3 = await create_vacancy_entity(db, emp.id, title="Other 3")

        # 1. HR приглашает студента через бота
        kb = hr_candidate_swipe_keyboard(v_inv.id, stud.id)
        like_data = next(b.callback_data for r in kb.inline_keyboard for b in r if b.callback_data and b.callback_data.startswith("hrswipe:like:"))
        dp = Dispatcher(storage=MemoryStorage())
        prev_parent = vac_handlers.router.parent_router
        vac_handlers.router._parent_router = None
        dp.include_router(vac_handlers.router)
        bot_mock = AsyncMock()
        bot_mock.id = 123456
        try:
            tg_u = TgUser(id=rec_u.id, is_bot=False, first_name="HR")
            msg = Message(message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=rec_u.id, type="private"), from_user=tg_u, text="card")
            cb = CallbackQuery(id="cb_t42", from_user=tg_u, chat_instance="ci_t42", message=msg, data=like_data)
            await dp.feed_update(bot_mock, Update(update_id=200, callback_query=cb), user=rec_u, db=db)
        finally:
            vac_handlers.router._parent_router = prev_parent

    # 2. Студент исчерпывает лимит 2/2 исходящих откликов
    h = student_headers(stud.id)
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_o1.id), "action": "like"}, headers=h)).status_code == 200
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_o2.id), "action": "like"}, headers=h)).status_code == 200
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_o3.id), "action": "like"}, headers=h)).status_code == 429

    # 3. Входящее приглашение HR наверху фида и принимается бесплатно
    feed = _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=h)).json())
    assert _extract_id(feed[0]) == str(v_inv.id) and feed[0]["has_hr_invite"] is True
    r_acc = await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v_inv.id), "action": "like"}, headers=h)
    assert r_acc.status_code == 200 and _extract_matched(r_acc.json()) is True


@pytest.mark.asyncio
async def test_t4_03_premoderation_and_post_moderation_abuse_flow(test_env):
    from database.models import Vacancy, VacancyReport

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db, max_active_vacancies=1)
        stud, _ = await create_student_with_profile(db, user_id=24020, university_id=test_env.uni_id)

    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    ck_emp, _ = employer_cookies_and_csrf(emp.id)

    await test_env.client.post("/admin/settings", data={"csrf_token": val_adm, "vacancies_premoderation": "true"}, headers=cookie_headers(ck_adm, csrf_adm))
    v_r = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Suspect Role"), headers=cookie_headers(ck_emp))
    v_id = uuid.UUID(_extract_id(v_r.json().get("vacancy", v_r.json())))
    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()) == []

    # Одобряем -> появляется -> жалоба -> админ снимает с публикации -> слот освобождается
    p1 = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    assert p1.status_code == 200
    v_app_action = _find_vacancy_admin_form(p1.text, v_id, "approve")
    await test_env.client.post(v_app_action, data={"csrf_token": val_adm, "status": "active", "action": "approve"}, headers=cookie_headers(ck_adm, csrf_adm))
    assert len(_extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json())) == 1

    await test_env.client.post(f"/api/webapp/vacancies/{v_id}/report", json={"reason": "Подозрительная вакансия"}, headers=student_headers(stud.id))
    p2 = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    assert p2.status_code == 200
    async with test_env.session_factory() as db:
        rep = (await db.execute(select(VacancyReport).where(VacancyReport.vacancy_id == v_id))).scalar_one()
    rep_action = _find_report_admin_form(p2.text, rep.id, "resolve")
    v_pause_action = _find_vacancy_admin_form(p2.text, v_id, "pause")
    await test_env.client.post(rep_action, data={"csrf_token": val_adm, "status": "resolved", "action": "resolve"}, headers=cookie_headers(ck_adm, csrf_adm))
    await test_env.client.post(v_pause_action, data={"csrf_token": val_adm, "status": "paused", "action": "pause"}, headers=cookie_headers(ck_adm, csrf_adm))

    async with test_env.session_factory() as db:
        assert (await db.execute(select(Vacancy).where(Vacancy.id == v_id))).scalar_one().status == "paused"
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Clean Replacement"), headers=cookie_headers(ck_emp))).status_code in (200, 201)


@pytest.mark.asyncio
async def test_t4_04_multi_recruiter_and_multi_company_context_switching(test_env):
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp_a = await create_employer_entity(db, company_name="Company Alpha", login="alpha_hr", password="AlphaPassword1")
        emp_b = await create_employer_entity(db, company_name="Company Beta")
        r1_u, _ = await create_student_with_profile(db, user_id=24030, university_id=test_env.uni_id)
        r2_u, _ = await create_student_with_profile(db, user_id=24031, university_id=test_env.uni_id)
        cand, _ = await create_student_with_profile(db, user_id=24032, university_id=test_env.uni_id)
        inv_b = await create_invite_token_entity(db, emp_b.id, max_uses=1)
        inv_a = await create_invite_token_entity(db, emp_a.id, max_uses=1)

    await test_env.client.post("/api/webapp/hr/link-credentials", json={"login": "alpha_hr", "password": "AlphaPassword1"}, headers=student_headers(r1_u.id))
    await test_env.client.post("/api/webapp/hr/link-invite", json={"token": inv_b.token}, headers=student_headers(r1_u.id))
    await test_env.client.post("/api/webapp/hr/link-invite", json={"token": inv_a.token}, headers=student_headers(r2_u.id))

    prof = (await test_env.client.get("/api/webapp/profile", headers=student_headers(r1_u.id))).json()
    hr_profiles = (prof.get("user") or prof).get("hr_profiles") or prof.get("hr_profiles")
    assert len(hr_profiles) == 2

    from database.models import EmployerRecruiter
    async with test_env.session_factory() as db:
        r2_rec = (await db.execute(select(EmployerRecruiter).where(EmployerRecruiter.employer_id == emp_a.id, EmployerRecruiter.tg_user_id == r2_u.id))).scalar_one()
        r1_rec_a = (await db.execute(select(EmployerRecruiter).where(EmployerRecruiter.employer_id == emp_a.id, EmployerRecruiter.tg_user_id == r1_u.id))).scalar_one()

    va = await test_env.client.post(
        "/api/hr/vacancies",
        json=_vacancy_payload(title="Alpha Role", responsible_recruiter_id=str(r2_rec.id)),
        headers={**student_headers(r1_u.id), "X-Employer-Id": str(emp_a.id)},
    )
    vb = await test_env.client.post(
        "/api/hr/vacancies",
        json=_vacancy_payload(title="Beta Role"),
        headers={**student_headers(r1_u.id), "X-Employer-Id": str(emp_b.id)},
    )
    assert va.status_code in (200, 201) and vb.status_code in (200, 201)
    va_id = _extract_id(va.json().get("vacancy", va.json()))

    test_env.mock_push.reset_mock()
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": va_id, "action": "like"}, headers=student_headers(cand.id))
    pushed = {c.args[0] if c.args else c.kwargs.get("user_id") for c in test_env.mock_push.await_args_list}
    assert r2_u.id in pushed and r1_u.id not in pushed

    # Админ отзывает R1 из Alpha, но Beta у R1 остаётся активной
    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    det = await test_env.client.get(f"/admin/employers/{emp_a.id}", headers=cookie_headers(ck_adm))
    assert det.status_code == 200
    rev_match = re.search(rf'<form[^>]*action="(/admin/employers/{emp_a.id}/[^"]*(?:revoke|recruiter)[^"]*)"', det.text, re.I)
    assert rev_match is not None
    rev_form = rev_match.group(1)
    await test_env.client.post(rev_form, data={"csrf_token": val_adm, "recruiter_id": str(r1_rec_a.id)}, headers=cookie_headers(ck_adm, csrf_adm))

    assert (await test_env.client.get("/api/hr/vacancies", headers={**student_headers(r1_u.id), "X-Employer-Id": str(emp_a.id)})).status_code == 403
    assert (await test_env.client.get("/api/hr/vacancies", headers={**student_headers(r1_u.id), "X-Employer-Id": str(emp_b.id)})).status_code == 200


@pytest.mark.asyncio
async def test_t4_05_tariff_expiry_rollback_and_quota_request_recovery(test_env, monkeypatch: pytest.MonkeyPatch):
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin, tg_user_id=997001)
        emp = await create_employer_entity(
            db, company_name="Renew Co", max_active_vacancies=5, daily_likes_limit=50, tariff_name="pro",
            tariff_until=datetime.now(timezone.utc) + timedelta(days=1),
        )

    monkeypatch.setattr(settings, "ADMIN_TG_IDS", str(adm.tg_user_id))
    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    v_ids = []
    for i in range(4):
        r = await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title=f"Pro Vac {i}"), headers=cookie_headers(ck_emp))
        assert r.status_code in (200, 201)
        v_ids.append(_extract_id(r.json().get("vacancy", r.json())))

    # Имитируем истечение tariff_until
    async with test_env.session_factory() as db:
        emp_db = (await db.execute(select(Employer).where(Employer.id == emp.id))).scalar_one()
        emp_db.tariff_until = datetime.now(timezone.utc) - timedelta(hours=1)
        await db.commit()

    # 5-я вакансия отклонена (4 >= default 3); закрываем 2 -> остаётся 2 < 3 -> создаём 1
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Blocked 5"), headers=cookie_headers(ck_emp))).status_code in (403, 429)
    await test_env.client.post(f"/api/hr/vacancies/{v_ids[0]}/status", json={"status": "closed"}, headers=cookie_headers(ck_emp))
    await test_env.client.post(f"/api/hr/vacancies/{v_ids[1]}/status", json={"status": "closed"}, headers=cookie_headers(ck_emp))
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Slot 3"), headers=cookie_headers(ck_emp))).status_code in (200, 201)

    # Запрос расширения + продление админом -> 4-я (сверх дефолта 3) снова разрешена
    test_env.mock_push.reset_mock()
    assert (await test_env.client.post("/api/hr/quota-request", json={"message": "Продлите Pro"}, headers=cookie_headers(ck_emp))).status_code == 200
    assert test_env.mock_push.await_count >= 1
    notified_ids = [c.args[0] if c.args else c.kwargs.get("user_id") for c in test_env.mock_push.await_args_list]
    assert adm.tg_user_id in notified_ids

    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    det = await test_env.client.get(f"/admin/employers/{emp.id}", headers=cookie_headers(ck_adm))
    assert det.status_code == 200
    t_match = re.search(rf'<form[^>]*action="(/admin/employers/{emp.id}/[^"]*(?:tariff|quota)[^"]*)"', det.text, re.I)
    assert t_match is not None
    t_form = t_match.group(1)
    future_str = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d")
    await test_env.client.post(t_form, data={"csrf_token": val_adm, "tariff_name": "pro", "max_active_vacancies": "5", "daily_likes_limit": "50", "tariff_until": future_str}, headers=cookie_headers(ck_adm, csrf_adm))
    assert (await test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title="Renewed Vac"), headers=cookie_headers(ck_emp))).status_code in (200, 201)


@pytest.mark.asyncio
async def test_t4_06_unmatch_vacancy_closure_and_reswipe_prevention(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        cand, prof = await create_student_with_profile(db, user_id=24040, tg_username="never_leak_tg", university_id=test_env.uni_id)
        v1 = await create_vacancy_entity(db, emp.id, title="Unmatch Vac")
        v2 = await create_vacancy_entity(db, emp.id, title="Close Vac")

    ck, _ = employer_cookies_and_csrf(emp.id)
    h = student_headers(cand.id)
    for v in (v1, v2):
        await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v.id), "action": "like"}, headers=h)
    m1 = (await test_env.client.post(f"/api/hr/vacancies/{v1.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]
    m2 = (await test_env.client.post(f"/api/hr/vacancies/{v2.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))).json()["match_id"]

    await test_env.client.post(f"/api/vacancy-matches/{m1}/request-telegram", headers=h)
    await test_env.client.post(f"/api/vacancy-matches/{m1}/unmatch", headers=h)
    assert "never_leak_tg" not in (await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))).text
    assert (await test_env.client.post(f"/api/vacancy-matches/{m1}/messages", json={"text": "blocked"}, headers=cookie_headers(ck))).status_code in (400, 403)

    await test_env.client.post(f"/api/hr/vacancies/{v2.id}/status", json={"status": "closed"}, headers=cookie_headers(ck))
    assert (await test_env.client.post(f"/api/vacancy-matches/{m2}/messages", json={"text": "still works"}, headers=h)).status_code in (200, 201)
    assert "still works" in (await test_env.client.get(f"/api/vacancy-matches/{m2}/messages", headers=cookie_headers(ck))).text
    assert "Close Vac" in (await test_env.client.get(f"/employer/profiles?vacancy_id={v2.id}", headers=cookie_headers(ck))).text


@pytest.mark.asyncio
async def test_t4_07_bot_to_miniapp_deeplink_continuity_and_surface_integrity(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        rec_u, _ = await create_student_with_profile(db, user_id=24050, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        cand, _ = await create_student_with_profile(db, user_id=24051, name="DeepLink Cand", university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id, title="DeepLink Role")

    # 1. /app HTML & webapp.js синтаксис + startapp маркеры
    app_html = (await test_env.client.get("/app")).text
    assert "careerSubnavToggle" in app_html and "Вакансии" in app_html and "Нетворкинг" in app_html
    js_path = Path(ROOT_DIR) / "web" / "static" / "webapp" / "webapp.js"
    node_bin = shutil.which("node")
    assert node_bin is not None
    assert subprocess.run([node_bin, "--check", str(js_path)], capture_output=True).returncode == 0
    js_src = js_path.read_text(encoding="utf-8")
    for pfx in ("vacancy_", "hr_vac_", "vchat_", "hr_invite_"):
        assert pfx in js_src

    # 2. Доменные пуши содержат ?startapp=vacancy_, ?startapp=hr_vac_, ?startapp=vchat_
    test_env.mock_push.reset_mock()
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    m_r = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=student_headers(rec_u.id))
    match_id = m_r.json()["match_id"]

    all_markups = " ".join(str(c.kwargs.get("reply_markup")) for c in test_env.mock_push.await_args_list)
    assert f"startapp=hr_vac_{vac.id}" in all_markups
    assert f"startapp=vchat_{match_id}" in all_markups

    # 3. HR-портал сохраняет vacancy_id across table, kanban & CSV
    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    assert f"vacancy_id={vac.id}" in (await test_env.client.get(f"/employer/profiles?vacancy_id={vac.id}", headers=cookie_headers(ck_emp))).text
    assert "DeepLink Cand" in (await test_env.client.get(f"/employer/profiles?vacancy_id={vac.id}&view=kanban", headers=cookie_headers(ck_emp))).text
    assert "DeepLink Cand" in (await test_env.client.get(f"/employer/profiles/export/csv?vacancy_id={vac.id}", headers=cookie_headers(ck_emp))).text



# ═══════════════════════════════════════════════════════════════════════
# TIER 5: Adversarial Security, Concurrency & Contract Hardening (9)
# ═══════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_t5_01_own_recruiter_self_swipe_blocked_both_sides(test_env):
    from aiogram import Dispatcher
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from bot.handlers import vacancies as vac_handlers
    from database.models import EmployerRecruiter, VacancyMatch, VacancySwipe

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="SelfSwipe Co")
        rec_u, _ = await create_student_with_profile(db, user_id=25001, name="Own Recruiter", university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id, is_active=True)
        vac = await create_vacancy_entity(db, emp.id, title="Own Company Role")

    # 1. Вакансия собственной компании отсутствует в студенческом фиде активного рекрутера
    cand_feed = await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(rec_u.id))
    assert cand_feed.status_code == 200
    assert _extract_items(cand_feed.json()) == []

    # 2. Сам рекрутер отсутствует в HR-фиде своей компании
    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    hr_feed = await test_env.client.get(f"/api/hr/vacancies/{vac.id}/feed", headers=cookie_headers(ck_emp))
    assert hr_feed.status_code == 200
    assert _extract_items(hr_feed.json()) == []

    # 3. Прямой REST свайп со стороны HR по своему активному рекрутеру -> 403
    r_hr_craft = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/swipe",
        json={"candidate_user_id": rec_u.id, "action": "like"},
        headers=cookie_headers(ck_emp),
    )
    assert r_hr_craft.status_code == 403, r_hr_craft.text

    # 4. Прямой REST свайп со стороны кандидата по вакансии своей компании -> 403
    r_cand_craft = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like"},
        headers=student_headers(rec_u.id),
    )
    assert r_cand_craft.status_code == 403, r_cand_craft.text

    # 5. Bot callbacks hrswipe: и vswipe: на собственного рекрутера не создают свайпов/мэтчей
    async with test_env.session_factory() as db:
        rec_db = (await db.execute(select(User).options(selectinload(User.profile), selectinload(User.privacy)).where(User.id == rec_u.id))).scalar_one()
        dp = Dispatcher(storage=MemoryStorage())
        prev_parent = vac_handlers.router.parent_router
        vac_handlers.router._parent_router = None
        dp.include_router(vac_handlers.router)
        bot_mock = AsyncMock()
        bot_mock.id = 123456
        try:
            tg_user = TgUser(id=rec_u.id, is_bot=False, first_name="Rec")
            chat = Chat(id=rec_u.id, type="private")
            msg = Message(message_id=501, date=datetime.now(timezone.utc), chat=chat, from_user=tg_user, text="card")
            cb_hr = CallbackQuery(id="cb_self_hr", from_user=tg_user, chat_instance="ci_s1", message=msg, data=f"hrswipe:like:{vac.id.hex}:{rec_u.id}")
            await dp.feed_update(bot_mock, Update(update_id=501, callback_query=cb_hr), user=rec_db, db=db)

            cb_cand = CallbackQuery(id="cb_self_c", from_user=tg_user, chat_instance="ci_s1", message=msg, data=f"vswipe:like:{vac.id.hex}")
            await dp.feed_update(bot_mock, Update(update_id=502, callback_query=cb_cand), user=rec_db, db=db)
        finally:
            vac_handlers.router._parent_router = prev_parent

        sw_cnt = (await db.execute(select(func.count()).select_from(VacancySwipe).where(VacancySwipe.vacancy_id == vac.id, VacancySwipe.candidate_user_id == rec_u.id))).scalar_one()
        m_cnt = (await db.execute(select(func.count()).select_from(VacancyMatch).where(VacancyMatch.vacancy_id == vac.id, VacancyMatch.candidate_user_id == rec_u.id))).scalar_one()
        assert sw_cnt == 0
        assert m_cnt == 0

        # 6. После отзыва рекрутера (is_active=False) вакансия снова доступна ему как студенту
        rec_link = (await db.execute(select(EmployerRecruiter).where(EmployerRecruiter.employer_id == emp.id, EmployerRecruiter.tg_user_id == rec_u.id))).scalar_one()
        rec_link.is_active = False
        await db.commit()

    feed_after = await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(rec_u.id))
    assert [x["id"] for x in _extract_items(feed_after.json())] == [str(vac.id)]
    r_cand_after = await test_env.client.post(
        "/api/webapp/vacancies/swipe",
        json={"vacancy_id": str(vac.id), "action": "like"},
        headers=student_headers(rec_u.id),
    )
    assert r_cand_after.status_code == 200, r_cand_after.text


def test_t5_02_bot_startapp_vacancies_and_empty_hr_vac_deeplinks():
    js_path = Path(ROOT_DIR) / "web" / "static" / "webapp" / "webapp.js"
    js_src = js_path.read_text(encoding="utf-8")
    node_bin = shutil.which("node")
    assert node_bin is not None, "node binary is required for JS deep-link execution test"

    # Проверяем, что бот действительно генерирует startapp=vacancies и startapp=hr_vac_
    bot_vac_src = (Path(ROOT_DIR) / "bot" / "handlers" / "vacancies.py").read_text(encoding="utf-8")
    bot_kb_src = (Path(ROOT_DIR) / "bot" / "keyboards" / "swipe.py").read_text(encoding="utf-8")
    assert "startapp=vacancies" in bot_vac_src
    assert "startapp=hr_vac_" in bot_vac_src
    assert "startapp=hr_vac_" in bot_kb_src

    # Выполняем реальные функции checkStartParamDeepLink и handleHrVacancyDeepLink из webapp.js в Node
    node_script = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');

function extractFn(name) {
  const m = new RegExp(`(?:^|\\r?\\n)([ \\t]*)(?:async\\s+)?function\\s+${name}\\s*\\(`).exec(src);
  if (!m) throw new Error('Missing function ' + name);
  const indent = m[1];
  const start = m.index + (m[0].startsWith('\n') || m[0].startsWith('\r') ? (m[0].startsWith('\r\n') ? 2 : 1) : 0);
  const closeRe = new RegExp(`\\r?\\n${indent}\\}(?=\\r?\\n|$)`, 'g');
  closeRe.lastIndex = start;
  const cm = closeRe.exec(src);
  if (!cm) throw new Error('Unclosed function ' + name);
  return src.slice(start, cm.index + cm[0].length).trimStart();
}

const checkFnSrc = extractFn('checkStartParamDeepLink');
const hrFnSrc = extractFn('handleHrVacancyDeepLink');

async function runCase(startParam, hrProfiles) {
  const calls = [];
  const ctx = {
    URLSearchParams,
    console,
    setTimeout: (fn) => fn(),
    window: { location: { search: '?startapp=' + encodeURIComponent(startParam), href: 'https://stud-match.ru/app' }, history: { replaceState: () => {} } },
    tg: { initDataUnsafe: { start_param: startParam } },
    state: { currentUser: { hr_profiles: hrProfiles } },
    hrState: { activeVacancyId: '', activeTab: '', activeEmployerId: '' },
    clearStartParamFromUrl: () => {},
    openShopModal: (x) => calls.push(['openShopModal', x]),
    handleVacancyDeepLink: (v) => calls.push(['handleVacancyDeepLink', v]),
    handleVacancyChatDeepLink: (v) => calls.push(['handleVacancyChatDeepLink', v]),
    handleHrInviteDeepLink: (v) => calls.push(['handleHrInviteDeepLink', v]),
    openHrLinkModal: (tab) => calls.push(['openHrLinkModal', tab]),
    showAppToast: (m) => calls.push(['showAppToast', m]),
    switchAppRole: (r) => calls.push(['switchAppRole', r]),
    getEffectiveEmployerId: () => '',
    apiFetch: async () => ({ items: [] }),
    localStorage: { setItem: () => {} },
    openChat: (x) => calls.push(['openChat', x]),
  };
  vm.createContext(ctx);
  vm.runInContext(hrFnSrc + '\n' + checkFnSrc, ctx);
  await ctx.checkStartParamDeepLink();
  return { calls, hrState: ctx.hrState };
}

(async () => {
  const r1 = await runCase('vacancies', []);
  if (!r1.calls.some(c => c[0] === 'handleVacancyDeepLink' && c[1] === null)) {
    throw new Error('vacancies startapp did not dispatch handleVacancyDeepLink(null): ' + JSON.stringify(r1));
  }
  const r2 = await runCase('hr_vac_', []);
  if (!r2.calls.some(c => c[0] === 'openHrLinkModal' && c[1] === 'creds')) {
    throw new Error('hr_vac_ without hr_profiles did not open HR link modal: ' + JSON.stringify(r2));
  }
  const r3 = await runCase('hr_vac_', [{ employer_id: 7 }]);
  if (!r3.calls.some(c => c[0] === 'switchAppRole' && c[1] === 'hr')) {
    throw new Error('hr_vac_ with hr_profiles did not switch to HR role: ' + JSON.stringify(r3));
  }
  console.log('DEEPLINK_HARNESS_OK');
})();
"""
    proc = subprocess.run([node_bin, "-e", node_script, str(js_path)], capture_output=True, text=True)
    assert proc.returncode == 0, f"Node deep-link harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "DEEPLINK_HARNESS_OK" in proc.stdout


@pytest.mark.asyncio
async def test_t5_03_delete_matched_vacancy_with_legacy_grant_no_500(test_env):
    from database.models import Vacancy, VacancyChatMessage, VacancyMatch

    async with test_env.session_factory() as db:
        fk_on = (await db.execute(text("PRAGMA foreign_keys"))).scalar_one()
        assert fk_on == 1, "PRAGMA foreign_keys must be ON to test FK/uq_epa_legacy_pair parity"

        emp = await create_employer_entity(db, max_active_vacancies=2)
        cand, prof = await create_student_with_profile(db, user_id=25003, university_id=test_env.uni_id)
        legacy = EmployerProfileAccess(
            id=uuid.uuid4(),
            employer_id=emp.id,
            profile_id=prof.id,
            vacancy_id=None,
            source="admin_grant",
            status="screening",
        )
        db.add(legacy)
        await db.commit()
        vac = await create_vacancy_entity(db, emp.id, title="Matched With Legacy")
        vac_unmatched = await create_vacancy_entity(db, emp.id, title="Unmatched Deletable")

    ck, _ = employer_cookies_and_csrf(emp.id)
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))).status_code == 200
    m_res = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck))
    assert m_res.status_code == 200 and _extract_matched(m_res.json())

    # Попытка DELETE вакансии с мэтчем не должна падать с 500 IntegrityError (uq_epa_legacy_pair)
    r_del = await test_env.client.delete(f"/api/hr/vacancies/{vac.id}", headers=cookie_headers(ck))
    assert r_del.status_code == 409, f"Expected 409 Conflict instead of 500: {r_del.status_code} {r_del.text}"
    assert r_del.json().get("code") == "VACANCY_HAS_MATCHES"

    async with test_env.session_factory() as db:
        assert (await db.execute(select(Vacancy).where(Vacancy.id == vac.id))).scalar_one_or_none() is not None
        assert (await db.execute(select(VacancyMatch).where(VacancyMatch.vacancy_id == vac.id))).scalar_one_or_none() is not None
        assert (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.id == legacy.id))).scalar_one_or_none() is not None
        assert (await db.execute(select(func.count()).select_from(VacancyChatMessage))).scalar_one() >= 1

    # Закрытие вакансии освобождает слот и сохраняет legacy grant + match/Kanban
    r_close = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/status", json={"status": "closed"}, headers=cookie_headers(ck))
    assert r_close.status_code == 200

    # Вакансия без мэтчей удаляется cleanly (200)
    r_del_unmatched = await test_env.client.delete(f"/api/hr/vacancies/{vac_unmatched.id}", headers=cookie_headers(ck))
    assert r_del_unmatched.status_code == 200, r_del_unmatched.text


@pytest.mark.asyncio
async def test_t5_04_concurrent_quota_race_active_vacancies_and_daily_likes(test_env):
    from database.models import Vacancy, VacancySwipe

    await dynamic_settings.set_system_setting("student_daily_vacancy_likes_limit", "2")
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, max_active_vacancies=2, daily_likes_limit=2)
        await create_vacancy_entity(db, emp.id, title="Pre-existing Slot 1", status="active")
        paused_vacs = [
            await create_vacancy_entity(db, emp.id, title=f"Paused {i}", status="paused")
            for i in range(3)
        ]

        # Студенты для теста HR daily likes race
        cands = [
            (await create_student_with_profile(db, user_id=25040 + i, university_id=test_env.uni_id))[0]
            for i in range(6)
        ]
        # Дополнительные вакансии от другой компании для теста Student daily likes race
        emp2 = await create_employer_entity(db, max_active_vacancies=10)
        stud_vacs = [
            await create_vacancy_entity(db, emp2.id, title=f"Stud Race Vac {i}")
            for i in range(6)
        ]
        stud, _ = await create_student_with_profile(db, user_id=25050, university_id=test_env.uni_id)

    ck, _ = employer_cookies_and_csrf(emp.id)
    h_stud = student_headers(stud.id)

    # 1. Гонка POST /api/hr/vacancies при remaining=1 (5 одновременных запросов)
    create_resps = await asyncio.gather(
        *[
            test_env.client.post("/api/hr/vacancies", json=_vacancy_payload(title=f"Race Create {i}"), headers=cookie_headers(ck))
            for i in range(5)
        ]
    )
    create_codes = [r.status_code for r in create_resps]
    assert create_codes.count(200) == 1, f"Expected strictly 1x200, got {create_codes}"
    assert create_codes.count(429) == 4, f"Expected strictly 4x429, got {create_codes}"

    async with test_env.session_factory() as db:
        active_cnt = (
            await db.execute(
                select(func.count()).select_from(Vacancy).where(
                    Vacancy.employer_id == emp.id,
                    Vacancy.status.in_(("active", "pending_review")),
                )
            )
        ).scalar_one()
        assert active_cnt == 2

        # Освобождаем 1 слот, чтобы проверить гонку реактивации paused -> active
        created_id = uuid.UUID(_extract_id(next(r for r in create_resps if r.status_code == 200).json()["vacancy"]))

    assert (await test_env.client.post(f"/api/hr/vacancies/{created_id}/status", json={"status": "closed"}, headers=cookie_headers(ck))).status_code == 200

    react_resps = await asyncio.gather(
        *[
            test_env.client.post(f"/api/hr/vacancies/{pv.id}/status", json={"status": "active"}, headers=cookie_headers(ck))
            for pv in paused_vacs
        ]
    )
    react_codes = [r.status_code for r in react_resps]
    assert react_codes.count(200) == 1, f"Expected strictly 1x200 on reactivation race, got {react_codes}"
    assert react_codes.count(429) == 2, f"Expected strictly 2x429 on reactivation race, got {react_codes}"

    # 2. Гонка student daily likes при remaining=1 (1 уже использован, 5 одновременных)
    assert (await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(stud_vacs[0].id), "action": "like"}, headers=h_stud)).status_code == 200
    stud_race = await asyncio.gather(
        *[
            test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(v.id), "action": "like"}, headers=h_stud)
            for v in stud_vacs[1:]
        ]
    )
    stud_codes = [r.status_code for r in stud_race]
    assert stud_codes.count(200) == 1, f"Expected strictly 1x200 student likes, got {stud_codes}"
    assert stud_codes.count(429) == 4, f"Expected strictly 4x429 student likes, got {stud_codes}"

    # 3. Гонка HR daily likes при remaining=1 (1 уже использован, 5 одновременных)
    active_vac_id = next(pv.id for pv, r in zip(paused_vacs, react_resps) if r.status_code == 200)
    assert (await test_env.client.post(f"/api/hr/vacancies/{active_vac_id}/swipe", json={"candidate_user_id": cands[0].id, "action": "like"}, headers=cookie_headers(ck))).status_code == 200
    hr_race = await asyncio.gather(
        *[
            test_env.client.post(f"/api/hr/vacancies/{active_vac_id}/swipe", json={"candidate_user_id": c.id, "action": "like"}, headers=cookie_headers(ck))
            for c in cands[1:]
        ]
    )
    hr_codes = [r.status_code for r in hr_race]
    assert hr_codes.count(200) == 1, f"Expected strictly 1x200 HR likes, got {hr_codes}"
    assert hr_codes.count(429) == 4, f"Expected strictly 4x429 HR likes, got {hr_codes}"

    async with test_env.session_factory() as db:
        stud_likes = (
            await db.execute(
                select(func.count()).select_from(VacancySwipe).where(
                    VacancySwipe.candidate_user_id == stud.id,
                    VacancySwipe.actor_side == "candidate",
                    VacancySwipe.action == "like",
                )
            )
        ).scalar_one()
        hr_likes = (
            await db.execute(
                select(func.count()).select_from(VacancySwipe).where(
                    VacancySwipe.employer_id == emp.id,
                    VacancySwipe.actor_side == "hr",
                    VacancySwipe.action == "like",
                )
            )
        ).scalar_one()
        assert stud_likes == 2
        assert hr_likes == 2


@pytest.mark.asyncio
async def test_t5_05_premoderation_bypass_paused_edit_reactivate_blocked(test_env):
    from database.models import Vacancy

    await dynamic_settings.set_system_setting("vacancies_premoderation", "true")
    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db)
        stud, _ = await create_student_with_profile(db, user_id=25005, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id, title="Approved Clean Role", status="active")

    ck, _ = employer_cookies_and_csrf(emp.id)

    # 1. Ставим одобренную вакансию на паузу
    r_pause = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/status", json={"status": "paused"}, headers=cookie_headers(ck))
    assert r_pause.status_code == 200
    assert r_pause.json()["vacancy"]["status"] == "paused"

    # 2. Редактируем содержательные поля на паузе
    r_edit = await test_env.client.put(
        f"/api/hr/vacancies/{vac.id}",
        json={"title": "Sneaky Edited Title", "description": "Unmoderated scam text"},
        headers=cookie_headers(ck),
    )
    assert r_edit.status_code == 200
    assert r_edit.json()["vacancy"]["status"] == "paused"

    # 3. Попытка реактивировать должна отправить вакансию на pending_review, а не в active!
    r_react = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/status", json={"status": "active"}, headers=cookie_headers(ck))
    assert r_react.status_code == 200
    assert r_react.json()["vacancy"]["status"] == "pending_review"

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac.id))).scalar_one()
        assert v_db.status == "pending_review"

    # 4. Скрыта от студентов до одобрения администратором
    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()) == []

    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)
    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    app_action = _find_vacancy_admin_form(page.text, vac.id, "approve")
    assert (await test_env.client.post(app_action, data={"csrf_token": val_adm, "status": "active", "action": "approve"}, headers=cookie_headers(ck_adm, csrf_adm))).status_code in (200, 302, 303)
    assert [x["id"] for x in _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json())] == [str(vac.id)]


@pytest.mark.asyncio
async def test_t5_06_partial_vacancy_update_cross_field_and_int32_bounds(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db)
        vac = await create_vacancy_entity(
            db, emp.id, salary_min=50000, salary_max=100000, target_min_year=2, target_max_year=3
        )

    ck, _ = employer_cookies_and_csrf(emp.id)

    for bad_patch in (
        {"salary_min": 500000},
        {"salary_max": 10000},
        {"target_min_year": 5},
        {"target_max_year": 1},
        {"salary_max": 3_000_000_000},
        {"salary_min": 2_147_483_648},
    ):
        r_put = await test_env.client.put(f"/api/hr/vacancies/{vac.id}", json=bad_patch, headers=cookie_headers(ck))
        assert r_put.status_code == 400, f"Expected 400 for partial PUT {bad_patch!r}, got {r_put.status_code}: {r_put.text}"

    r_post_overflow = await test_env.client.post(
        "/api/hr/vacancies",
        json=_vacancy_payload(salary_min=10**12, salary_max=10**12 + 1),
        headers=cookie_headers(ck),
    )
    assert r_post_overflow.status_code == 400

    # Валидный partial PUT проходит и не ломает границы
    r_ok = await test_env.client.put(f"/api/hr/vacancies/{vac.id}", json={"salary_min": 70000}, headers=cookie_headers(ck))
    assert r_ok.status_code == 200, r_ok.text

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac.id))).scalar_one()
        assert v_db.salary_min == 70000
        assert v_db.salary_max == 100000
        assert v_db.target_min_year == 2
        assert v_db.target_max_year == 3


@pytest.mark.asyncio
async def test_t5_07_ws_cookie_precedence_with_dual_cookies_as_role_hr(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Dual Cookie Co")
        emp_other = await create_employer_entity(db, company_name="Other Co")
        cand, _ = await create_student_with_profile(db, user_id=25007, university_id=test_env.uni_id)
        unrelated_stud, _ = await create_student_with_profile(db, user_id=25008, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(db, emp.id, title="WS Cookie Role")

    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    ck_other_emp, _ = employer_cookies_and_csrf(emp_other.id)
    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac.id), "action": "like"}, headers=student_headers(cand.id))
    m_res = await test_env.client.post(f"/api/hr/vacancies/{vac.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck_emp))
    match_id = m_res.json()["match_id"]

    unrelated_student_tok = create_student_token(user_id=unrelated_stud.id, tg_username=unrelated_stud.tg_username)
    cand_tok = create_student_token(user_id=cand.id, tg_username=cand.tg_username)

    def _run_dual_cookie_ws() -> None:
        client = TestClient(app)
        # 1. Оба cookie (нерелевантный student_token + валидный employer_token) с ?as_role=hr -> подключается как HR
        with client.websocket_connect(
            f"/api/ws/vacancy-chat/{match_id}?as_role=hr",
            headers=cookie_headers({"student_token": unrelated_student_tok, "employer_token": ck_emp["employer_token"]}, {"Origin": "https://hr.stud-match.ru"}),
        ) as ws_hr:
            frame, _ = _recv_until_type(ws_hr, "user_online")
            assert frame["actor_side"] == "hr"

        # 2. Оба cookie (валидный cand student_token + чужой employer_token) с ?as_role=candidate -> подключается как candidate
        with client.websocket_connect(
            f"/api/ws/vacancy-chat/{match_id}?as_role=candidate",
            headers=cookie_headers({"student_token": cand_tok, "employer_token": ck_other_emp["employer_token"]}, {"Origin": "https://stud-match.ru"}),
        ) as ws_cand:
            frame_c, _ = _recv_until_type(ws_cand, "user_online")
            assert frame_c["actor_side"] == "candidate"

        # 3. employer_token с ?as_role=candidate -> отклоняется (1008)
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(
                f"/api/ws/vacancy-chat/{match_id}?as_role=candidate",
                headers=cookie_headers({"employer_token": ck_emp["employer_token"]}, {"Origin": "https://stud-match.ru"}),
            ):
                pass
        assert exc_info.value.code == 1008

    await asyncio.to_thread(_run_dual_cookie_ws)


@pytest.mark.asyncio
async def test_t5_08_employer_profiles_status_json_validation_idor_and_unmatched(test_env):
    from database.models import VacancyChatMessage

    async with test_env.session_factory() as db:
        emp_a = await create_employer_entity(db, company_name="Kanban Owner Co")
        emp_b = await create_employer_entity(db, company_name="Kanban Attacker Co")
        cand, prof = await create_student_with_profile(db, user_id=25009, university_id=test_env.uni_id)
        vac_a = await create_vacancy_entity(db, emp_a.id, title="Kanban Security Role")

    ck_a, csrf_a = employer_cookies_and_csrf(emp_a.id)
    ck_b, csrf_b = employer_cookies_and_csrf(emp_b.id)

    await test_env.client.post("/api/webapp/vacancies/swipe", json={"vacancy_id": str(vac_a.id), "action": "like"}, headers=student_headers(cand.id))
    m_res = await test_env.client.post(f"/api/hr/vacancies/{vac_a.id}/swipe", json={"candidate_user_id": cand.id, "action": "like"}, headers=cookie_headers(ck_a))
    match_id = uuid.UUID(m_res.json()["match_id"])

    async with test_env.session_factory() as db:
        acc_a = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.vacancy_match_id == match_id))).scalar_one()

    # 1. Недопустимый status (XSS payload) в JSON отклоняется 400 и не сохраняется в БД
    r_bad = await test_env.client.post(
        f"/employer/profiles/{acc_a.id}/status",
        json={"status": "<script>xss</script>"},
        headers=cookie_headers(ck_a, csrf_a),
    )
    assert r_bad.status_code == 400, r_bad.text
    assert r_bad.json().get("success") is False

    # 2. Cross-employer IDOR возвращается с 404 и success=False (не ложный success=True)
    r_idor = await test_env.client.post(
        f"/employer/profiles/{acc_a.id}/status",
        json={"status": "hired"},
        headers=cookie_headers(ck_b, csrf_b),
    )
    assert r_idor.status_code == 404, r_idor.text
    assert r_idor.json().get("success") is False

    # 3. Несуществующий access_id -> 404 и success=False
    r_missing = await test_env.client.post(
        f"/employer/profiles/{uuid.uuid4()}/status",
        json={"status": "hired"},
        headers=cookie_headers(ck_a, csrf_a),
    )
    assert r_missing.status_code == 404
    assert r_missing.json().get("success") is False

    async with test_env.session_factory() as db:
        acc_db = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.id == acc_a.id))).scalar_one()
        assert acc_db.status == "new"

    # 4. После unmatch смена этапа через /employer/profiles/{id}/status не пишет сообщения в разорванный чат
    assert (await test_env.client.post(f"/api/vacancy-matches/{match_id}/unmatch", headers=cookie_headers(ck_a))).status_code == 200
    async with test_env.session_factory() as db:
        msg_cnt_before = (await db.execute(select(func.count()).select_from(VacancyChatMessage).where(VacancyChatMessage.match_id == match_id))).scalar_one()

    r_unmatched_stage = await test_env.client.post(
        f"/employer/profiles/{acc_a.id}/status",
        json={"status": "offer"},
        headers=cookie_headers(ck_a, csrf_a),
    )
    assert r_unmatched_stage.status_code == 200, r_unmatched_stage.text
    assert r_unmatched_stage.json().get("success") is True

    async with test_env.session_factory() as db:
        msg_cnt_after = (await db.execute(select(func.count()).select_from(VacancyChatMessage).where(VacancyChatMessage.match_id == match_id))).scalar_one()
        assert msg_cnt_after == msg_cnt_before


@pytest.mark.asyncio
async def test_t5_09_hr_feed_rejects_or_blocks_non_active_vacancy(test_env):
    from aiogram import Dispatcher
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from bot.handlers import vacancies as vac_handlers

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Paused Feed Co")
        rec_u, _ = await create_student_with_profile(db, user_id=25010, university_id=test_env.uni_id)
        await link_recruiter_entity(db, emp.id, rec_u.id)
        cand, _ = await create_student_with_profile(db, user_id=25011, name="Candidate Hidden From Paused", university_id=test_env.uni_id)
        vac_paused = await create_vacancy_entity(db, emp.id, title="Paused Role", status="paused")
        vac_closed = await create_vacancy_entity(db, emp.id, title="Closed Role", status="closed")

    ck, _ = employer_cookies_and_csrf(emp.id)
    for bad_vac in (vac_paused, vac_closed):
        r_feed = await test_env.client.get(f"/api/hr/vacancies/{bad_vac.id}/feed", headers=cookie_headers(ck))
        assert r_feed.status_code == 400, f"Expected 400 for non-active vacancy {bad_vac.status}, got {r_feed.status_code}"
        assert r_feed.json().get("code") == "VALIDATION_ERROR"

    # Bot hrvac:<hex> для неактивной вакансии предупреждает HR и не рендерит карточку кандидата
    async with test_env.session_factory() as db:
        rec_db = (await db.execute(select(User).options(selectinload(User.profile)).where(User.id == rec_u.id))).scalar_one()
        dp = Dispatcher(storage=MemoryStorage())
        prev_parent = vac_handlers.router.parent_router
        vac_handlers.router._parent_router = None
        dp.include_router(vac_handlers.router)
        bot_mock = AsyncMock()
        bot_mock.id = 123456
        try:
            tg_user = TgUser(id=rec_u.id, is_bot=False, first_name="HR")
            chat = Chat(id=rec_u.id, type="private")
            msg = Message(message_id=509, date=datetime.now(timezone.utc), chat=chat, from_user=tg_user, text="menu")
            cb = CallbackQuery(id="cb_paused_hrvac", from_user=tg_user, chat_instance="ci_p1", message=msg, data=f"hrvac:{vac_paused.id.hex}")
            await dp.feed_update(bot_mock, Update(update_id=509, callback_query=cb), user=rec_db, db=db)
            out = _collect_bot_outputs(bot_mock)
            assert "Candidate Hidden From Paused" not in out
            assert bot_mock.send_photo.await_count == 0
        finally:
            vac_handlers.router._parent_router = prev_parent


@pytest.mark.asyncio
async def test_t5_10_concurrent_request_telegram_atomic_unlock(test_env):
    from database.models import VacancyChatMessage, VacancyMatch

    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Race TG Co", tg_contact="hr_race_tg")
        cand, _ = await create_student_with_profile(
            db,
            user_id=25012,
            name="Race Cand",
            tg_username="cand_race_tg",
            email="cand_race@rudn.ru",
            university_id=test_env.uni_id,
        )
        vac = await create_vacancy_entity(db, emp.id, title="Concurrent TG Unlock Role")

    ck, _ = employer_cookies_and_csrf(emp.id)
    h_cand = student_headers(cand.id)
    assert (
        await test_env.client.post(
            "/api/webapp/vacancies/swipe",
            json={"vacancy_id": str(vac.id), "action": "like"},
            headers=h_cand,
        )
    ).status_code == 200
    m_res = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/swipe",
        json={"candidate_user_id": cand.id, "action": "like"},
        headers=cookie_headers(ck),
    )
    assert m_res.status_code == 200
    match_id = m_res.json()["match_id"]
    test_env.mock_push.reset_mock()

    r_cand, r_hr = await asyncio.gather(
        test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=h_cand),
        test_env.client.post(f"/api/vacancy-matches/{match_id}/request-telegram", headers=cookie_headers(ck)),
    )
    assert r_cand.status_code == 200, r_cand.text
    assert r_hr.status_code == 200, r_hr.text
    d_cand = r_cand.json()
    d_hr = r_hr.json()

    unlocked_flags = [d_cand["is_tg_unlocked"], d_hr["is_tg_unlocked"]]
    assert unlocked_flags.count(True) == 1, f"Expected strictly 1 unlocked response, got {d_cand=} {d_hr=}"
    assert unlocked_flags.count(False) == 1
    if d_cand["is_tg_unlocked"]:
        assert d_cand["partner_tg_username"] == "hr_race_tg"
        assert d_hr["partner_tg_username"] is None
    else:
        assert d_hr["partner_tg_username"] == "cand_race_tg"
        assert d_cand["partner_tg_username"] is None

    async with test_env.session_factory() as db:
        m = (await db.execute(select(VacancyMatch).where(VacancyMatch.id == uuid.UUID(match_id)))).scalar_one()
        assert m.candidate_tg_approved is True
        assert m.hr_tg_approved is True
        assert m.tg_unlocked_at is not None

        msg_types = [
            x.msg_type
            for x in (
                await db.execute(
                    select(VacancyChatMessage)
                    .where(VacancyChatMessage.match_id == m.id)
                    .order_by(VacancyChatMessage.created_at.asc())
                )
            ).scalars().all()
        ]
        assert msg_types.count("tg_request") == 1, f"Expected 1 tg_request, got {msg_types}"
        assert msg_types.count("tg_approved") == 1, f"Expected 1 tg_approved, got {msg_types}"

    push_texts = [call.args[1] for call in test_env.mock_push.call_args_list if len(call.args) >= 2]
    assert any("Telegram-контакты открыты" in txt for txt in push_texts)

    # После гонки оба участника видят раскрытый мэтч в GET /api/vacancy-matches
    r_list_cand = await test_env.client.get("/api/vacancy-matches", headers=h_cand)
    r_list_hr = await test_env.client.get("/api/vacancy-matches", headers=cookie_headers(ck))
    assert r_list_cand.json()["items"][0]["is_tg_unlocked"] is True
    assert r_list_hr.json()["items"][0]["is_tg_unlocked"] is True


@pytest.mark.asyncio
async def test_t5_11_rejected_vacancy_moderation_bypass_blocked(test_env):
    from database.models import Vacancy

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db, max_active_vacancies=5)
        stud, _ = await create_student_with_profile(db, user_id=25013, university_id=test_env.uni_id)
        vac = await create_vacancy_entity(
            db,
            emp.id,
            title="Previously Active Role",
            status="active",
        )
        vac_closable = await create_vacancy_entity(
            db,
            emp.id,
            title="Closable Rejected Role",
            status="active",
        )

    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)

    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    assert page.status_code == 200
    for target_vac in (vac, vac_closable):
        rej_action = _find_vacancy_admin_form(page.text, target_vac.id, "reject")
        r_rej = await test_env.client.post(
            rej_action,
            data={
                "csrf_token": val_adm,
                "status": "rejected",
                "action": "reject",
                "moderation_note": "Нарушение правил платформы",
            },
            headers=cookie_headers(ck_adm, csrf_adm),
            follow_redirects=False,
        )
        assert r_rej.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac.id))).scalar_one()
        assert v_db.status == "rejected"
        assert v_db.published_at is None

    # 1. При premoderation=false все попытки обойти отказ (paused / draft / active) блокируются 403
    await dynamic_settings.set_system_setting("vacancies_premoderation", "false")
    for attempt_status in ("paused", "draft", "active"):
        r_try = await test_env.client.post(
            f"/api/hr/vacancies/{vac.id}/status",
            json={"status": attempt_status},
            headers=cookie_headers(ck_emp),
        )
        assert r_try.status_code == 403, f"Bypass {attempt_status} must be 403, got {r_try.status_code}: {r_try.text}"
        assert r_try.json().get("code") == "FORBIDDEN"

    # Редактирование отклонённой вакансии не сбрасывает статус rejected и не публикует её
    r_put = await test_env.client.put(
        f"/api/hr/vacancies/{vac.id}",
        json={"title": "Edited Rejected Role"},
        headers=cookie_headers(ck_emp),
    )
    assert r_put.status_code == 200
    assert r_put.json()["vacancy"]["status"] == "rejected"
    assert r_put.json()["vacancy"]["published_at"] is None

    # 2. При premoderation=true paused/draft всё ещё запрещены (403), а active переводит ТОЛЬКО в pending_review
    await dynamic_settings.set_system_setting("vacancies_premoderation", "true")
    for attempt_status in ("paused", "draft"):
        r_try = await test_env.client.post(
            f"/api/hr/vacancies/{vac.id}/status",
            json={"status": attempt_status},
            headers=cookie_headers(ck_emp),
        )
        assert r_try.status_code == 403, f"Bypass {attempt_status} with premod=true must be 403, got {r_try.status_code}"

    r_resubmit = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/status",
        json={"status": "active"},
        headers=cookie_headers(ck_emp),
    )
    assert r_resubmit.status_code == 200, r_resubmit.text
    assert r_resubmit.json()["vacancy"]["status"] == "pending_review"
    assert r_resubmit.json()["vacancy"]["published_at"] is None
    assert _extract_items((await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()) == []

    # 3. Закрытие отклонённой вакансии (rejected -> closed) разрешено
    r_close = await test_env.client.post(
        f"/api/hr/vacancies/{vac_closable.id}/status",
        json={"status": "closed"},
        headers=cookie_headers(ck_emp),
    )
    assert r_close.status_code == 200, r_close.text
    assert r_close.json()["vacancy"]["status"] == "closed"


@pytest.mark.asyncio
async def test_t5_12_employer_profiles_scorecard_validation_no_500_or_dos(test_env):
    async with test_env.session_factory() as db:
        emp = await create_employer_entity(db, company_name="Scorecard Safe Co")
        cand, prof = await create_student_with_profile(
            db, user_id=25014, name="Scorecard Cand", university_id=test_env.uni_id
        )
        vac = await create_vacancy_entity(db, emp.id, title="Scorecard Role")

    ck, csrf_hdr = employer_cookies_and_csrf(emp.id)
    assert (
        await test_env.client.post(
            "/api/webapp/vacancies/swipe",
            json={"vacancy_id": str(vac.id), "action": "like"},
            headers=student_headers(cand.id),
        )
    ).status_code == 200
    m_res = await test_env.client.post(
        f"/api/hr/vacancies/{vac.id}/swipe",
        json={"candidate_user_id": cand.id, "action": "like"},
        headers=cookie_headers(ck),
    )
    match_id = uuid.UUID(m_res.json()["match_id"])

    async with test_env.session_factory() as db:
        acc = (
            await db.execute(
                select(EmployerProfileAccess).where(EmployerProfileAccess.vacancy_match_id == match_id)
            )
        ).scalar_one()

    # 1. Невалидные значения scorecard в JSON-запросе отклоняются 400
    bad_payloads = [
        {"hr_rating": "bad_str"},
        {"hr_rating": True},
        {"hr_rating": -1},
        {"hr_rating": 6},
        {"hr_rating": 500000},
        {"hr_tags": [123, "ok"]},
        {"hr_tags": "x" * 600},
        {"hr_tags": {"bad": "dict"}},
        {"hr_recommendation": "invalid_rec"},
        {"hr_comment": "c" * 2500},
    ]
    for bad in bad_payloads:
        r_bad = await test_env.client.post(
            f"/employer/profiles/{acc.id}/status",
            json=bad,
            headers=cookie_headers(ck, csrf_hdr),
        )
        assert r_bad.status_code == 400, f"Expected 400 for {bad!r}, got {r_bad.status_code}: {r_bad.text}"
        assert r_bad.json().get("success") is False

    # 2. Невалидные значения в Form-эндпоинте /comment также отклоняются 400 (не 500/422)
    csrf_val = csrf_hdr["X-CSRF-Token"]
    for bad_form in (
        {"csrf_token": csrf_val, "hr_comment": "ok", "hr_rating": "bad_str"},
        {"csrf_token": csrf_val, "hr_comment": "ok", "hr_rating": "500000"},
        {"csrf_token": csrf_val, "hr_comment": "ok", "hr_rating": "-1"},
        {"csrf_token": csrf_val, "hr_comment": "ok", "hr_recommendation": "invalid_rec"},
    ):
        r_form_bad = await test_env.client.post(
            f"/employer/profiles/{acc.id}/comment",
            data=bad_form,
            headers=cookie_headers(ck, csrf_hdr),
        )
        assert r_form_bad.status_code == 400, f"Expected 400 for form {bad_form!r}, got {r_form_bad.status_code}"

    # 3. Валидные UI-значения принимаются и нормализуются (list[str] -> comma-joined str)
    r_ok = await test_env.client.post(
        f"/employer/profiles/{acc.id}/status",
        json={
            "status": "screening",
            "hr_rating": 4,
            "hr_recommendation": "strong_yes",
            "hr_tags": ["+ Сильный стек", "+ Высокий GPA"],
            "hr_comment": "Сильный кандидат",
        },
        headers=cookie_headers(ck, csrf_hdr),
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json().get("success") is True

    async with test_env.session_factory() as db:
        acc_db = (await db.execute(select(EmployerProfileAccess).where(EmployerProfileAccess.id == acc.id))).scalar_one()
        assert acc_db.hr_rating == 4
        assert acc_db.hr_recommendation == "strong_yes"
        assert acc_db.hr_tags == "+ Сильный стек,+ Высокий GPA"
        # Имитируем ранее повреждённое значение в БД -> шаблон должен безопасно клампить к 0..5
        acc_db.hr_rating = 500000
        await db.commit()

    for view_url in (
        "/employer/profiles",
        "/employer/profiles?view=kanban",
        f"/employer/profiles/{acc.id}",
    ):
        r_page = await test_env.client.get(view_url, headers=cookie_headers(ck))
        assert r_page.status_code == 200, f"{view_url} failed: {r_page.status_code}"
        assert len(r_page.text) < 200_000, f"Template DoS detected on {view_url}: len={len(r_page.text)}"


def test_t5_13_webapp_js_card_portfolio_url_blocks_javascript_uri():
    js_path = Path(ROOT_DIR) / "web" / "static" / "webapp" / "webapp.js"
    node_bin = shutil.which("node")
    assert node_bin is not None, "node binary is required for createCardElement XSS test"

    node_script = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');

function extractFn(name) {
  const m = new RegExp(`(?:^|\\r?\\n)([ \\t]*)(?:async\\s+)?function\\s+${name}\\s*\\(`).exec(src);
  if (!m) throw new Error('Missing function ' + name);
  const indent = m[1];
  const start = m.index + (m[0].startsWith('\n') || m[0].startsWith('\r') ? (m[0].startsWith('\r\n') ? 2 : 1) : 0);
  const closeRe = new RegExp(`\\r?\\n${indent}\\}(?=\\r?\\n|$)`, 'g');
  closeRe.lastIndex = start;
  const cm = closeRe.exec(src);
  if (!cm) throw new Error('Unclosed function ' + name);
  return src.slice(start, cm.index + cm[0].length).trimStart();
}

const safeUrlSrc = extractFn('safeUrl');
const escapeHtmlSrc = extractFn('escapeHtml');
const createCardSrc = extractFn('createCardElement');

function makeMockEl() {
  const el = {
    className: '',
    dataset: {},
    style: {},
    innerHTML: '',
    classList: { add: () => {}, remove: () => {}, toggle: () => {} },
    addEventListener: () => {},
    querySelector: () => makeMockEl(),
    querySelectorAll: () => [],
  };
  return el;
}

const ctx = {
  uiIcon: name => ({ outerHTML: `<svg data-icon="${name}"></svg>` }),
  state: { currentUser: { mode: 'career', rewind_count: 0 } },
  shopState: { overview: { rewind_count: 0 } },
  document: { createElement: () => makeMockEl() },
  triggerHaptic: () => {},
  openDetailsSheet: () => {},
  openSuperlikeModal: () => {},
  triggerRewindSwipe: () => {},
  handleSwipeAction: () => {},
  console,
};
vm.createContext(ctx);
vm.runInContext(safeUrlSrc + '\n' + escapeHtmlSrc + '\n' + createCardSrc, ctx);

const baseProfile = {
  user_id: 901,
  name: 'Career Candidate',
  photos: ['/static/webapp/assets/default_avatar.jpg'],
  career_work_format: 'remote',
  major: 'Computer Science',
  career_custom_skills: 'Python, FastAPI',
  career_goal: 'Backend Intern',
};

const cardJs = ctx.createCardElement({ ...baseProfile, career_portfolio_url: 'javascript:alert(1)' }, true);
if (/javascript:/i.test(cardJs.innerHTML) || cardJs.innerHTML.includes('career-portfolio-link')) {
  throw new Error('Unsafe javascript: URI rendered in createCardElement: ' + cardJs.innerHTML);
}

const cardData = ctx.createCardElement({ ...baseProfile, career_portfolio_url: 'data:text/html,<script>alert(1)<\/script>' }, true);
if (cardData.innerHTML.includes('career-portfolio-link') || /data:text\/html/i.test(cardData.innerHTML)) {
  throw new Error('Unsafe data: URI rendered in createCardElement');
}

const cardValid = ctx.createCardElement({ ...baseProfile, career_portfolio_url: 'https://github.com/student-dev' }, true);
if (!cardValid.innerHTML.includes('href="https://github.com/student-dev"')) {
  throw new Error('Valid https portfolio URL was not rendered in createCardElement');
}
console.log('CARD_PORTFOLIO_XSS_BLOCKED_OK');
"""
    proc = subprocess.run([node_bin, "-e", node_script, str(js_path)], capture_output=True, text=True)
    assert proc.returncode == 0, f"Node card XSS harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "CARD_PORTFOLIO_XSS_BLOCKED_OK" in proc.stdout


@pytest.mark.asyncio
async def test_t5_14_rejected_vacancy_closed_reactivate_blocked_when_premod_false(test_env):
    from database.models import Vacancy

    # Проверяем, что по умолчанию vacancies_premoderation == "false"
    premod_raw = await dynamic_settings.get_system_setting("vacancies_premoderation", default="false")
    assert str(premod_raw).strip().lower() == "false"

    async with test_env.session_factory() as db:
        adm = await create_admin_entity(db, role=AdminRole.superadmin)
        emp = await create_employer_entity(db, max_active_vacancies=5)
        stud, _ = await create_student_with_profile(db, user_id=25015, university_id=test_env.uni_id)

    ck_emp, _ = employer_cookies_and_csrf(emp.id)
    ck_adm, csrf_adm, val_adm = admin_cookies_and_csrf(adm.id, adm.role.value)

    # 1. Создаём активную вакансию при premoderation=false и убеждаемся, что она в фиде студента
    r_create = await test_env.client.post(
        "/api/hr/vacancies",
        json=_vacancy_payload(title="Scammy Job"),
        headers=cookie_headers(ck_emp),
    )
    assert r_create.status_code == 200, r_create.text
    vac_dto = r_create.json()["vacancy"]
    vac_id = uuid.UUID(vac_dto["id"])
    assert vac_dto["status"] == "active"

    feed_before = _extract_items(
        (await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()
    )
    assert [_extract_id(x) for x in feed_before] == [str(vac_id)]

    # 2. Модератор отклоняет вакансию даже без явного moderation_note -> ставится маркер, published_at=None
    page = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    assert page.status_code == 200
    rej_action = _find_vacancy_admin_form(page.text, vac_id, "reject")
    r_rej = await test_env.client.post(
        rej_action,
        data={"csrf_token": val_adm, "status": "rejected", "action": "reject"},
        headers=cookie_headers(ck_adm, csrf_adm),
        follow_redirects=False,
    )
    assert r_rej.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac_id))).scalar_one()
        assert v_db.status == "rejected"
        assert v_db.published_at is None
        assert bool((v_db.moderation_note or "").strip())

    assert _extract_items(
        (await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()
    ) == []

    # 3. Прямые переходы rejected -> active / paused / draft запрещены (403 FORBIDDEN)
    for attempt_status in ("active", "paused", "draft"):
        r_try = await test_env.client.post(
            f"/api/hr/vacancies/{vac_id}/status",
            json={"status": attempt_status},
            headers=cookie_headers(ck_emp),
        )
        assert r_try.status_code == 403, f"Expected 403 for rejected -> {attempt_status}, got {r_try.status_code}: {r_try.text}"
        assert r_try.json().get("code") == "FORBIDDEN"

    # 4. Переход rejected -> closed разрешён, но попытка closed -> active обязана уйти в pending_review (НЕ active!)
    r_close = await test_env.client.post(
        f"/api/hr/vacancies/{vac_id}/status",
        json={"status": "closed"},
        headers=cookie_headers(ck_emp),
    )
    assert r_close.status_code == 200, r_close.text
    assert r_close.json()["vacancy"]["status"] == "closed"
    assert r_close.json()["vacancy"]["published_at"] is None

    r_react = await test_env.client.post(
        f"/api/hr/vacancies/{vac_id}/status",
        json={"status": "active"},
        headers=cookie_headers(ck_emp),
    )
    assert r_react.status_code == 200, r_react.text
    assert r_react.json()["vacancy"]["status"] == "pending_review"
    assert r_react.json()["vacancy"]["published_at"] is None

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac_id))).scalar_one()
        assert v_db.status == "pending_review"
        assert v_db.published_at is None
        assert bool((v_db.moderation_note or "").strip())

    # По-прежнему скрыта из студенческого фида до одобрения модератором
    assert _extract_items(
        (await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()
    ) == []

    # 5. Повторное одобрение модератором возвращает active и очищает moderation_note
    page2 = await test_env.client.get("/admin/vacancies", headers=cookie_headers(ck_adm))
    assert page2.status_code == 200
    app_action = _find_vacancy_admin_form(page2.text, vac_id, "approve")
    r_app = await test_env.client.post(
        app_action,
        data={"csrf_token": val_adm, "status": "active", "action": "approve"},
        headers=cookie_headers(ck_adm, csrf_adm),
        follow_redirects=False,
    )
    assert r_app.status_code in (200, 302, 303)

    async with test_env.session_factory() as db:
        v_db = (await db.execute(select(Vacancy).where(Vacancy.id == vac_id))).scalar_one()
        assert v_db.status == "active"
        assert v_db.published_at is not None
        assert v_db.moderation_note is None

    feed_after = _extract_items(
        (await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()
    )
    assert [_extract_id(x) for x in feed_after] == [str(vac_id)]

    # 6. После одобрения обычное closed -> active при premoderation=false работает штатно
    r_close2 = await test_env.client.post(
        f"/api/hr/vacancies/{vac_id}/status",
        json={"status": "closed"},
        headers=cookie_headers(ck_emp),
    )
    assert r_close2.status_code == 200, r_close2.text
    assert r_close2.json()["vacancy"]["status"] == "closed"

    r_react2 = await test_env.client.post(
        f"/api/hr/vacancies/{vac_id}/status",
        json={"status": "active"},
        headers=cookie_headers(ck_emp),
    )
    assert r_react2.status_code == 200, r_react2.text
    assert r_react2.json()["vacancy"]["status"] == "active"
    assert r_react2.json()["vacancy"]["published_at"] is not None
    assert [
        _extract_id(x)
        for x in _extract_items(
            (await test_env.client.get("/api/webapp/vacancies/feed", headers=student_headers(stud.id))).json()
        )
    ] == [str(vac_id)]

"""Граничные сценарии HR v2: возвраты, приватные PDF, подбор и конверсия."""

import csv
import io
import sys
import tarfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from scripts.http_fixtures import cookie_headers
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_hr_growth_monetization_v2 import (
    _employer_cookie,
    _student_headers,
    v2_env as v2_env,
)
from bot.services.backup_service import create_media_archive, restore_media_archive
from database.crud import _to_utc_aware
from database.models import (
    Employer,
    EmployerPayment,
    InterestTag,
    ModeEnum,
    PaymentStatus,
    Profile,
    User,
    Vacancy,
    VacancyMatch,
    VacancySwipe,
)
from services import hr_billing as billing
from services import vacancy_matching as matching
from web.routers import vacancies_api, webapp


async def _buy(db, employer, code):
    # Запускаем только локальные операции с БД, без вызова платёжного шлюза.
    plans = {"pro": (10, 100), "business": (30, 300), "likes_boost": (None, None)}
    vacancies, likes = plans[code]
    payment = EmployerPayment(
        employer_id=employer.id,
        yookassa_payment_id=str(uuid.uuid4()),
        tariff_code=f"hr_{code}",
        tariff_title=code,
        amount_rub=100,
        duration_days=30,
        tariff_type="likes_boost" if code == "likes_boost" else "subscription",
        granted_max_vacancies=vacancies,
        granted_daily_likes=likes,
        granted_bonus_likes=50,
    )
    db.add(payment)
    await db.commit()
    return await billing.confirm_hr_payment(db, payment.yookassa_payment_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("second_code", ["business", "pro"])
async def test_refund_old_subscription_keeps_later_grant(v2_env, second_code):
    async with v2_env.session_factory() as db:
        employer = await db.get(Employer, v2_env.employer_id)
        first = await _buy(db, employer, "pro")
        second = await _buy(db, employer, second_code)
        await _buy(db, employer, "likes_boost")
        for _ in range(2):
            await billing.refund_hr_payment(db, first.yookassa_payment_id)
            await db.refresh(employer)
            assert first.status == PaymentStatus.refunded
            assert second.status == PaymentStatus.succeeded
            assert employer.tariff_name == second_code
            assert _to_utc_aware(employer.tariff_until) == _to_utc_aware(
                second.paid_at
            ) + timedelta(days=30)
            assert employer.max_active_vacancies == second.granted_max_vacancies
            assert employer.daily_likes_limit == second.granted_daily_likes
            assert employer.bonus_likes_today == 50
        # Второй снимок не должен воскресить уже возвращённую подписку.
        await billing.refund_hr_payment(
            db, second.yookassa_payment_id, reason="canceled"
        )
        await db.refresh(employer)
        assert (employer.tariff_name, employer.tariff_until) == ("free", None)
        assert employer.bonus_likes_today == 50


@pytest.mark.asyncio
@pytest.mark.parametrize("refund_newer_first", [False, True])
async def test_refund_legacy_renewals_with_same_paid_at(v2_env, refund_newer_first):
    async with v2_env.session_factory() as db:
        employer = await db.get(Employer, v2_env.employer_id)
        first = await _buy(db, employer, "pro")
        renewal = await _buy(db, employer, "pro")
        # В старых данных две оплаты могли иметь одинаковое время. Снимки
        # однозначно задают порядок: Free → Pro (30 дней) → Pro (60 дней).
        renewal.paid_at = first.paid_at
        await db.commit()
        payments = [renewal, first] if refund_newer_first else [first, renewal]
        paid_at = _to_utc_aware(first.paid_at)
        assert paid_at is not None
        expected_until = paid_at + timedelta(days=30)
        await billing.refund_hr_payment(db, payments[0].yookassa_payment_id)
        await db.refresh(employer)
        assert employer.tariff_name == "pro"
        assert _to_utc_aware(employer.tariff_until) == expected_until
        await billing.refund_hr_payment(db, payments[1].yookassa_payment_id)
        await db.refresh(employer)
        assert (employer.tariff_name, employer.tariff_until) == ("free", None)


@pytest.mark.asyncio
async def test_refund_latest_restores_active_plan_and_respects_manual_limits(v2_env):
    async with v2_env.session_factory() as db:
        employer = await db.get(Employer, v2_env.employer_id)
        first = await _buy(db, employer, "pro")
        until = employer.tariff_until
        second = await _buy(db, employer, "business")
        await billing.refund_hr_payment(db, second.yookassa_payment_id)
        await db.refresh(employer)
        assert (employer.tariff_name, employer.tariff_until) == ("pro", until)
        employer.tariff_name = "partner"
        employer.tariff_until = None
        employer.daily_likes_limit = 0
        await db.commit()
        await billing.refund_hr_payment(db, first.yookassa_payment_id)
        await db.refresh(employer)
        assert (employer.tariff_name, employer.daily_likes_limit) == ("partner", 0)


@pytest.mark.asyncio
async def test_refund_old_boost_does_not_spend_today(v2_env):
    async with v2_env.session_factory() as db:
        employer = await db.get(Employer, v2_env.employer_id)
        old = await _buy(db, employer, "likes_boost")
        old.paid_at = datetime.now(timezone.utc) - timedelta(days=2)
        employer.bonus_likes_date = billing.today_msk_str(old.paid_at)
        await db.commit()
        current = await _buy(db, employer, "likes_boost")
        await billing.refund_hr_payment(db, old.yookassa_payment_id)
        assert billing.get_active_bonus_likes(employer) == 50
        await billing.refund_hr_payment(db, current.yookassa_payment_id)
        assert billing.get_active_bonus_likes(employer) == 0


@pytest.mark.asyncio
async def test_pdf_recovery_outside_static(v2_env, tmp_path, monkeypatch):
    public = tmp_path / "source/web/static/uploads"
    private = tmp_path / "source/uploads/resumes"
    monkeypatch.setattr(webapp, "PRIVATE_RESUME_DIR", str(private))
    headers = _student_headers(v2_env.student_a_id)
    pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
    response = await v2_env.client.post(
        "/api/webapp/profile/career/resume",
        headers=headers,
        files={"file": ("cv.pdf", pdf, "application/pdf")},
    )
    assert response.status_code == 200
    saved = next(private.glob("*.pdf"))
    (private / "unfinished.tmp").write_bytes(b"not a resume")
    archive = tmp_path / "media.tar.gz"
    stats = create_media_archive(archive, public, include_minio=False)
    new_root = tmp_path / "recovered"
    restored = restore_media_archive(archive, new_root / "web/static/uploads")
    new_private = new_root / "uploads/resumes"
    assert (new_private / saved.name).read_bytes() == pdf
    assert stats["resumes_count"] == restored["resumes_restored"] == 1
    assert not list((new_root / "web").rglob("*.pdf"))
    with tarfile.open(archive) as tf:
        assert tf.getnames() == [f"resumes/{saved.name}"]
    monkeypatch.setattr(vacancies_api, "_PRIVATE_RESUME_DIR", str(new_private))
    download = await v2_env.client.get(
        f"/api/vacancies/resume/{v2_env.student_a_id}", headers=headers
    )
    assert download.status_code == 200 and download.content == pdf


def _vacancy(env):
    return Vacancy(
        employer_id=env.employer_id,
        title="Backend",
        short_pitch="IT",
        description="IT",
        required_skills=["Elixir"],
        status="active",
    )


@pytest.mark.asyncio
async def test_search_filters_before_shortlist(v2_env):
    async with v2_env.session_factory() as db:
        vacancy = _vacancy(v2_env)
        tag = InterestTag(name="Erlang")
        second_tag = InterestTag(name="OTP")
        users = [
            User(id=1000000 + i, is_active=True, mode=ModeEnum.career)
            for i in range(251)
        ]
        db.add_all([vacancy, tag, second_tag, *users])
        await db.flush()
        target = await db.scalar(
            select(Profile).where(Profile.user_id == v2_env.student_a_id)
        )
        target.career_custom_skills = "Elixir, Аналитика"
        target.career_skills = [tag.id, second_tag.id]
        target.rating_score = 0
        db.add_all(
            [
                Profile(
                    user_id=u.id,
                    name="QA",
                    career_is_complete=True,
                    is_visible=True,
                    career_custom_skills="Java",
                    career_work_format="Офис",
                    rating_score=600,
                )
                for u in users
            ]
        )
        await db.commit()
    for query in (
        {"skills_q": "elixir"},
        {"skills_q": "ERLANG"},
        {"skills_q": "Erlang OTP"},  # Фраза охватывает два соседних тега.
        {"skills_q": "otp elixir"},  # Тег и первый навык, введённый вручную.
        {"work_format": "remote"},
        {"skills_q": "аналитика;Rust", "work_format": "Удаленно"},
    ):
        response = await v2_env.client.get(
            f"/api/hr/vacancies/{vacancy.id}/feed",
            headers=cookie_headers(_employer_cookie(v2_env.employer_id)),
            params={**query, "limit": 1},
        )
        assert response.status_code == 200
        assert [int(r["user_id"]) for r in response.json()["items"]] == [
            v2_env.student_a_id
        ], query


@pytest.mark.asyncio
async def test_conversion_uses_first_like_cohort_and_full_time_to_match(v2_env):
    now = datetime.now(timezone.utc)
    async with v2_env.session_factory() as db:
        vac = _vacancy(v2_env)
        other = _vacancy(v2_env)
        db.add_all([vac, other])
        await db.flush()
        for uid, first, second in [
            (v2_env.student_a_id, "hr", "candidate"),
            (v2_env.student_b_id, "candidate", "hr"),
        ]:
            pair = dict(
                vacancy_id=vac.id, employer_id=v2_env.employer_id, candidate_user_id=uid
            )
            db.add_all(
                [
                    VacancySwipe(
                        **pair,
                        actor_side=first,
                        action="like",
                        created_at=now - timedelta(days=8),
                    ),
                    VacancySwipe(
                        **pair,
                        actor_side=second,
                        action="like",
                        created_at=now - timedelta(hours=1),
                    ),
                    VacancyMatch(**pair, created_at=now - timedelta(hours=1)),
                ]
            )
        await db.commit()
        data = await matching.get_employer_funnel_analytics(
            db, v2_env.employer_id, days=7
        )
        s = data["summary"]
        assert s["matches_count"] == 2
        assert s["match_rate_pct"] == 0.0 and s["first_like_pairs"] == 0
        assert s["median_match_hours"] == 191.0
        assert sum(day["matches"] for day in data["daily_series"]) == 2
        # Новая пара на второй вакансии ещё без мэтча.
        db.add(
            VacancySwipe(
                vacancy_id=other.id,
                candidate_user_id=v2_env.student_a_id,
                employer_id=v2_env.employer_id,
                actor_side="candidate",
                action="like",
                created_at=now,
            )
        )
        await db.commit()
        data = await matching.get_employer_funnel_analytics(
            db, v2_env.employer_id, days=30
        )
        admin = await matching.get_admin_hr_funnel_analytics(db, days=30)
        for summary in [admin, data["summary"]]:
            assert summary["first_like_pairs"] == 3
            assert summary["converted_pairs"] == 2
            assert summary["match_rate_pct"] == 66.7
        assert [v["match_rate_pct"] for v in data["per_vacancy"]] == [100.0, 0.0]
        admin_week = await matching.get_admin_hr_funnel_analytics(db, days=7)
        assert admin_week["matches_count"] == 2 and admin_week["match_rate_pct"] == 0.0
    export = await v2_env.client.get(
        "/employer/analytics/export/csv?days=30",
        headers=cookie_headers(_employer_cookie(v2_env.employer_id)),
    )
    rows = list(
        csv.reader(io.StringIO(export.content.decode("utf-8-sig")), delimiter=";")
    )
    assert [float(row[6]) for row in rows[1:]] == [100.0, 0.0]
    assert [row[-2:] for row in rows[1:]] == [["2", "2"], ["1", "0"]]
    page = await v2_env.client.get(
        "/employer/analytics?days=7&vacancy_id=" + str(vac.id),
        headers=cookie_headers(_employer_cookie(v2_env.employer_id)),
    )
    assert page.status_code == 200 and "Нет новых пар" in page.text
    assert "191.0 ч" in page.text

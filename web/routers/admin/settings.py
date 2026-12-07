"""
Управление системными настройками платформы и Feature Flags в админ-панели.
"""
from typing import Optional
from fastapi import APIRouter, Request, Depends, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from web.dependencies import get_db, get_current_admin, require_superadmin, check_csrf, generate_csrf_token
from database.models import SystemSetting
from bot.utils.dynamic_settings import get_system_setting, set_system_setting
from web.utils.audit import log_admin_action

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    saved: str = "",
):
    from bot.config import settings
    result = await db.execute(select(SystemSetting))
    all_settings_list = result.scalars().all()
    settings_map = {s.key: s.value for s in all_settings_list}
    settings_map.setdefault("vacancies_premoderation", "false")
    settings_map.setdefault("default_hr_max_active_vacancies", "3")
    settings_map.setdefault("default_hr_daily_likes_limit", "30")
    settings_map.setdefault("student_daily_vacancy_likes_limit", "10")

    smtp_info = {
        "host": settings.SMTP_HOST,
        "port": settings.SMTP_PORT,
        "user": settings.SMTP_USER,
        "from_email": settings.SMTP_FROM,
        "is_configured": bool(settings.SMTP_USER and settings.SMTP_PASSWORD),
    }

    token_str = generate_csrf_token(request.cookies.get("admin_token", ""))

    return templates.TemplateResponse(
        "admin/settings.html",
        {
            "request": request,
            "admin": admin,
            "cfg": settings_map,
            "smtp": smtp_info,
            "saved": saved == "1",
            "csrf_token": token_str,
        },
    )


@router.post("/settings", dependencies=[Depends(check_csrf)])
async def save_settings(
    request: Request,
    maintenance_mode: str = Form(default="false"),
    maintenance_message: str = Form(default=""),
    referral_reward_superlikes: str = Form(default="3"),
    require_email_verification: str = Form(default="true"),
    reward_score_gpa: str = Form(default="20"),
    reward_score_olympiad: str = Form(default="50"),
    reward_score_competition: str = Form(default="40"),
    reward_score_participation: str = Form(default="15"),
    auto_update_broadcast_enabled: str = Form(default="false"),
    update_broadcast_text: str = Form(default=""),
    emergency_mode: str = Form(default="false"),
    freeze_registrations: str = Form(default="false"),
    anti_flood_strict: str = Form(default="false"),
    emergency_message: str = Form(default=""),
    legal_operator_full_name: str = Form(default=""),
    legal_operator_inn: str = Form(default=""),
    legal_operator_city: str = Form(default=""),
    legal_contact_email: str = Form(default=""),
    legal_pdn_email: str = Form(default=""),
    legal_doc_effective_date: str = Form(default=""),
    yandex_metrika_id: str = Form(default=""),
    vacancies_premoderation: str = Form(default="false"),
    default_hr_max_active_vacancies: Optional[str] = Form(default=None),
    default_hr_daily_likes_limit: Optional[str] = Form(default=None),
    student_daily_vacancy_likes_limit: Optional[str] = Form(default=None),
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    from bot.services.update_broadcast import UPDATE_TEXT
    import re

    clean_ym = re.sub(r"[^0-9]", "", (yandex_metrika_id or "").strip())[:16]

    updates = {
        "maintenance_mode": "true" if maintenance_mode == "true" else "false",
        "maintenance_message": maintenance_message.strip() or "🛠 Ведутся технические работы. Некоторые функции могут быть временно недоступны на время обновления. Спасибо за понимание! ❤️",
        "emergency_mode": "true" if emergency_mode == "true" else "false",
        "freeze_registrations": "true" if freeze_registrations == "true" else "false",
        "anti_flood_strict": "true" if anti_flood_strict == "true" else "false",
        "emergency_message": emergency_message.strip() or "🚨 <b>Сервер временно недоступен</b>\n\nВключён режим защиты от перегрузки. Доступ будет восстановлен в ближайшее время!",
        "referral_reward_superlikes": referral_reward_superlikes.strip(),
        "require_email_verification": "true" if require_email_verification == "true" else "false",
        "reward_score_gpa": reward_score_gpa.strip(),
        "reward_score_olympiad": reward_score_olympiad.strip(),
        "reward_score_competition": reward_score_competition.strip(),
        "reward_score_participation": reward_score_participation.strip(),
        "auto_update_broadcast_enabled": "true" if auto_update_broadcast_enabled == "true" else "false",
        "update_broadcast_text": update_broadcast_text.strip() or UPDATE_TEXT,
        "legal_operator_full_name": legal_operator_full_name.strip(),
        "legal_operator_inn": legal_operator_inn.strip(),
        "legal_operator_city": legal_operator_city.strip(),
        "legal_contact_email": legal_contact_email.strip(),
        "legal_pdn_email": legal_pdn_email.strip(),
        "legal_doc_effective_date": legal_doc_effective_date.strip(),
        "yandex_metrika_id": clean_ym,
        "vacancies_premoderation": (
            "true"
            if str(vacancies_premoderation).strip().lower() in ("true", "1", "yes", "on")
            else "false"
        ),
    }

    for quota_key, raw_quota_val in (
        ("default_hr_max_active_vacancies", default_hr_max_active_vacancies),
        ("default_hr_daily_likes_limit", default_hr_daily_likes_limit),
        ("student_daily_vacancy_likes_limit", student_daily_vacancy_likes_limit),
    ):
        if raw_quota_val is not None and raw_quota_val.strip() != "":
            try:
                updates[quota_key] = str(min(100_000, max(0, int(raw_quota_val.strip()))))
            except ValueError:
                pass

    for k, v in updates.items():
        await set_system_setting(k, v)

    client_ip = request.client.host if request.client else None
    await log_admin_action(
        db=db,
        admin=admin,
        action="update_system_settings",
        target_type="system",
        target_id="settings",
        details="Обновлены системные настройки и цены тарифов",
        ip_address=client_ip,
    )

    return RedirectResponse("/admin/settings?saved=1", status_code=302)


@router.post("/emergency/quick-toggle", dependencies=[Depends(check_csrf)])
async def quick_toggle_emergency(
    request: Request,
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Быстрое переключение экстренных режимов защиты в 1 клик через AJAX."""
    from fastapi.responses import JSONResponse
    try:
        body = await request.json()
        key = body.get("key")
        value = "true" if str(body.get("value")).lower() in ("true", "1", "yes") else "false"

        allowed_keys = {"emergency_mode", "freeze_registrations", "anti_flood_strict", "maintenance_mode"}
        if key not in allowed_keys:
            return JSONResponse({"success": False, "error": "Недопустимый ключ настройки"}, status_code=400)

        await set_system_setting(key, value)

        client_ip = request.client.host if request.client else None
        await log_admin_action(
            db, admin, action="emergency_toggle", target_type="security", target_id=key,
            details=f"Экстренное переключение режима {key} -> {value}",
            ip_address=client_ip,
        )

        return JSONResponse({"success": True, "key": key, "value": value})
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=500)


@router.get("/emergency/status")
async def get_emergency_status(
    admin=Depends(get_current_admin),
):
    """Получение текущего статуса всех защитных механизмов."""
    from fastapi.responses import JSONResponse
    from bot.utils.dynamic_settings import get_system_setting

    status = {
        "emergency_mode": await get_system_setting("emergency_mode", "false"),
        "freeze_registrations": await get_system_setting("freeze_registrations", "false"),
        "anti_flood_strict": await get_system_setting("anti_flood_strict", "false"),
        "maintenance_mode": await get_system_setting("maintenance_mode", "false"),
    }
    return JSONResponse({"success": True, "status": status})


@router.post("/settings/test-email", dependencies=[Depends(check_csrf)])
async def test_email_action(
    request: Request,
    target_email: str = Form(...),
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Тестовая отправка письма для проверки настроек SMTP."""
    from bot.utils.email import send_test_email
    from fastapi.responses import JSONResponse

    clean_email = target_email.strip()
    if not clean_email or "@" not in clean_email:
        return JSONResponse({"success": False, "error": "Некорректный адрес email"})

    res = await send_test_email(clean_email)
    
    client_ip = request.client.host if request.client else None
    await log_admin_action(
        db, admin, action="test_smtp_email", target_type="system", target_id="smtp",
        details=f"Тест SMTP на {clean_email}: success={res.get('success')}",
        ip_address=client_ip,
    )

    return JSONResponse(res)

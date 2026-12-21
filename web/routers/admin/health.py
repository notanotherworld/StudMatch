"""
Маршрут веб-админки для диагностики и тестирования всех сервисов платформы.
"""
import asyncio
import json
from services.host_metrics import snapshot as host_snapshot
from services.prod_logs import history
from sqlalchemy import select, func
from database import feed_policy as policy
from database.models import AdminRole, AdminAuditLog, DeckDelivery, Swipe, SwipeAction, Match, ModeEnum, Profile, User, SystemSetting
from web.dependencies import require_superadmin
from fastapi.responses import RedirectResponse
from fastapi import HTTPException, APIRouter, Request, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from aiogram import Bot

from web.dependencies import get_db, get_current_admin, generate_csrf_token, check_csrf
from bot.config import settings
from bot.middlewares.retry import create_resilient_bot_session
from services.prod_health import diagnostics as run_full_diagnostics

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get('/health/services')
async def services_status(admin=Depends(get_current_admin)):
    return JSONResponse(await run_full_diagnostics(), headers={'Cache-Control': 'private, no-store'})


@router.get("/health", response_class=HTMLResponse)
async def health_page(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Страница визуальной диагностики всех сервисов платформы."""
    csrf_token = generate_csrf_token(request.cookies.get("admin_token", ""))

    from bot.services import performance
    diag, host, recent, perf = await asyncio.gather(
        run_full_diagnostics(), asyncio.to_thread(host_snapshot),
        asyncio.to_thread(history), performance.snapshot(), return_exceptions=True)
    if isinstance(diag, Exception) or not diag.get('overall_status'):
        diag = dict(overall_status='ERROR', services=[], timestamp='—', total_time_ms='—')
    if isinstance(host, Exception):
        host = None
    if isinstance(recent, Exception):
        recent = None
    if isinstance(perf, Exception):
        perf = dict(unavailable=True)
    critical, warnings = [], []
    for row in diag['services']:
        if row['status'] == 'ERROR':
            critical.append(row['name'])
    if diag['overall_status'] == 'ERROR' and not critical:
        critical.append('Диагностика недоступна')
    if not host or host['stale']:
        warnings.append('Нет свежих данных VPS')
    else:
        if not host['services']:
            warnings.append('Нет данных Docker')
        for name, _, status, *_ in host['cards']:
            if status not in ('OK', 'Отключён'):
                (critical if status == 'CRIT' else warnings).append(name)
        for name, state, _, _, status in host['services']:
            if status != 'OK':
                (critical if status == 'CRIT' else warnings).append(f'{name}: {state}')
    if perf.get('unavailable') or perf.get('stale') or not perf.get('latest'):
        warnings.append('Нет свежих замеров Telegram')
    elif perf['latest']['state'] != 'OK':
        (critical if perf['latest']['state'] == 'ERROR' else warnings).append('Качество связи Telegram')
    if recent is None:
        warnings.append('Журнал недоступен')
    state = 'ERROR' if critical else 'WARN' if warnings else diag['overall_status']

    return templates.TemplateResponse(
        request=request, name="admin/health.html",
        context={
            "recent_errors": recent, "perf": perf, "state": state, "issues": critical + warnings,
            "admin": admin,
            "csrf_token": csrf_token,
            "diag": diag,
            "host": host,
        },
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/health/run", dependencies=[Depends(check_csrf)])
async def run_health_api(
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """API точка для повторного мгновенного запуска диагностики через AJAX."""
    bot = Bot(token=settings.BOT_TOKEN, session=create_resilient_bot_session())
    try:
        diag = await run_full_diagnostics(bot, db=db)
    finally:
        await bot.session.close()

    return JSONResponse(diag)


@router.get('/performance', response_class=HTMLResponse)
async def performance_page(request: Request, admin=Depends(get_current_admin)):
    from bot.services.performance import snapshot
    return templates.TemplateResponse(request=request, name='admin/performance.html', context={
        'admin': admin, 'csrf_token': generate_csrf_token(request.cookies.get('admin_token', '')),
        'perf': await snapshot(),
    }, headers={'Cache-Control': 'private, no-store'})


@router.get('/recommendations', response_class=HTMLResponse)
async def recommendations(request: Request, mode: str = 'dating', days: int = 14, admin=Depends(get_current_admin), db=Depends(get_db)):
    if mode not in ('dating', 'career'):
        raise HTTPException(422, 'Неизвестный режим')
    from database.deck_metrics import report
    if days not in (7, 14, 30):
        raise HTTPException(422, 'Выберите 7, 14 или 30 дней')
    scope = ModeEnum(mode)
    trends = await report(db, scope, days)
    D = DeckDelivery
    total, audience, reached = (await db.execute(select(
        func.count(), func.count(func.distinct(D.viewer_id)), func.count(func.distinct(D.candidate_id))
    ).where(D.mode == mode))).one()
    complete = Profile.is_complete if scope == ModeEnum.dating else Profile.career_is_complete
    unseen = await db.scalar(select(func.count()).select_from(Profile).join(User, Profile.user_id == User.id)
        .where(complete, Profile.is_visible, User.is_active,
               ~select(D.viewer_id).where(D.mode == mode, D.candidate_id == Profile.user_id).exists()))
    counts = dict((await db.execute(select(Swipe.action, func.count()).where(
        Swipe.mode == scope, Swipe.to_project_id.is_(None)).group_by(Swipe.action))).all())
    likes = counts.get(SwipeAction.like, 0)
    stars = counts.get(SwipeAction.superlike, 0)
    skips = counts.get(SwipeAction.skip, 0)
    decisions = likes + stars + skips
    matches = await db.scalar(select(func.count()).select_from(Match).where(Match.mode == scope, Match.project_id.is_(None)))
    stats = {'Уникальные выдачи': total, 'Получатели': audience, 'Анкеты в выдаче': reached,
             'Без выдач': unseen, 'Лайки': likes, 'Суперлайки': stars, 'Пропуски': skips, 'Мэтчи': matches}
    history = (await db.scalars(select(AdminAuditLog).where(AdminAuditLog.action == 'feed_policy')
                              .order_by(AdminAuditLog.created_at.desc()).limit(5))).all()
    return templates.TemplateResponse(request=request, name='admin/recommendations.html', context={
        'admin': admin, 'edit': admin.role == AdminRole.superadmin, 'mode': mode, 'stats': stats, 'trend': trends, 'period': days,
        'rate': round(100 * (likes + stars) / decisions, 1) if decisions else None,
        'history': history, 'labels': policy.LABELS, 'slots': policy.SLOTS,
        'values': policy.decode(await db.scalar(policy.setting())),
        'csrf_token': generate_csrf_token(request.cookies.get('admin_token', '')),
    }, headers={'Cache-Control': 'private, no-store'})


@router.post('/recommendations', dependencies=[Depends(check_csrf)])
async def save_recommendations(request: Request, admin=Depends(require_superadmin), db=Depends(get_db)):
    form = await request.form()
    action = form.get('action')
    if action not in ('save', 'reset'):
        raise HTTPException(422, 'Неизвестное действие')
    try:
        values = policy.DEFAULT if action == 'reset' else policy.validate(dict(form))
    except ValueError:
        raise HTTPException(422, 'Проверьте веса, категории и интервалы: от 1 до 365 дней по возрастанию.')
    row = await db.get(SystemSetting, policy.KEY, with_for_update=True, populate_existing=True)
    before = policy.decode(row.value if row else None)
    if row is None:
        row = SystemSetting(key=policy.KEY)
        db.add(row)
    row.value = json.dumps(values)
    changes = [f'{k}: {before[k]} → {v}' for k, v in values.items() if before[k] != v]
    db.add(AdminAuditLog(admin_id=admin.id, admin_login=admin.login, action='feed_policy',
                         target_type='settings', target_id=policy.KEY,
                         details=('Сброс' if action == 'reset' else 'Настройка') + ' · ' + (', '.join(changes) or 'без изменений')))
    await db.commit()
    mode = 'career' if form.get('mode') == 'career' else 'dating'
    return RedirectResponse(f'/admin/recommendations?mode={mode}&saved=1', status_code=303)

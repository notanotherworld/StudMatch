"""
#7 Детализация монетизации: транзакции, фильтры, статистика по продуктам.
#10 Экспорт персональных данных: очередь запросов + отправка студенту.
"""
from fastapi import APIRouter, Request, Depends, Form, Query, Response, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, update
from sqlalchemy.orm import selectinload
from datetime import datetime, timezone, timedelta
import io, csv, json, os, logging, ipaddress, functools, asyncio

from bot.config import settings
from web.dependencies import get_db, get_current_admin, check_csrf
from web.utils.csv_export import sanitize_csv_row
from database.models import Payment, PaymentStatus, PaymentProduct, User, DataExportRequest, ExportStatus, EmployerPayment

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")



@router.get("/payments/export/csv")
async def export_payments_csv(
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    status: str = Query(default=""),
    product: str = Query(default=""),
):
    """Экспорт истории платежей в CSV с UTF-8 BOM для Excel."""
    filters = []
    if product and product in [p.value for p in PaymentProduct]:
        filters.append(Payment.product == PaymentProduct(product))
    if status and status in [s.value for s in PaymentStatus]:
        filters.append(Payment.status == PaymentStatus(status))

    query = (
        select(Payment)
        .options(selectinload(Payment.user))
        .where(*filters)
        .order_by(Payment.created_at.desc())
    )
    result = await db.execute(query)
    all_payments = result.scalars().all()

    output = io.StringIO()
    output.write("\ufeff")  # UTF-8 BOM
    writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    writer.writerow([
        "ID Платежа", "ID Пользователя", "Username Telegram", "Email",
        "Сумма (руб)", "Товар / Услуга", "Статус", "ID ЮKassa", "Дата и время",
    ])

    for p in all_payments:
        u = p.user
        writer.writerow(sanitize_csv_row([
            str(p.id),
            p.user_id,
            f"@{u.tg_username}" if u and u.tg_username else "",
            u.email if u else "",
            p.amount_rub,
            p.product.value if hasattr(p.product, 'value') else str(p.product),
            p.status.value if hasattr(p.status, 'value') else str(p.status),
            p.yookassa_payment_id or "",
            p.created_at.strftime("%Y-%m-%d %H:%M:%S") if p.created_at else "",
        ]))

    csv_data = output.getvalue().encode("utf-8-sig")
    return Response(
        content=csv_data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=studmatch_payments.csv"},
    )


@router.get("/payments", response_class=HTMLResponse)
async def payments_page(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    product: str = Query(default=""),
    status: str = Query(default="succeeded"),
    page: int = Query(default=1),
):
    per_page = 30
    offset = (page - 1) * per_page

    filters = []
    if product and product in [p.value for p in PaymentProduct]:
        filters.append(Payment.product == PaymentProduct(product))
    if status and status in [s.value for s in PaymentStatus]:
        filters.append(Payment.status == PaymentStatus(status))

    query = (
        select(Payment)
        .options(selectinload(Payment.user))
        .where(*filters)
        .order_by(Payment.created_at.desc())
        .offset(offset).limit(per_page)
    )
    result = await db.execute(query)
    payments = result.scalars().all()

    from bot.utils.dynamic_settings import get_payment_products_catalog
    catalog = await get_payment_products_catalog()
    catalog_map = {p["id"]: p for p in catalog}

    # Статистика по продуктам (только succeeded)
    stats_result = await db.execute(
        select(Payment.product, func.count(Payment.id), func.sum(Payment.amount_rub))
        .where(Payment.status == PaymentStatus.succeeded)
        .group_by(Payment.product)
    )
    product_stats = []
    for row in stats_result.all():
        prod_val = row[0].value if hasattr(row[0], 'value') else str(row[0])
        prod_meta = catalog_map.get(prod_val, {})
        product_stats.append({
            "product": prod_val,
            "name": prod_meta.get("name", prod_val),
            "emoji": prod_meta.get("emoji", "💰"),
            "price": prod_meta.get("price", 0),
            "count": row[1],
            "revenue": float(row[2] or 0),
        })

    # Выручка за 30 дней (портативно для PostgreSQL и SQLite)
    month_ago = datetime.now(timezone.utc) - timedelta(days=30)
    daily_revenue = []
    dialect_name = db.bind.dialect.name if db.bind is not None else "postgresql"
    if dialect_name == "postgresql":
        daily_result = await db.execute(
            select(
                func.date_trunc("day", Payment.created_at).label("day"),
                func.sum(Payment.amount_rub).label("revenue"),
            )
            .where(Payment.status == PaymentStatus.succeeded, Payment.created_at >= month_ago)
            .group_by("day")
            .order_by("day")
        )
        for row in daily_result.all():
            raw_day = row[0]
            if hasattr(raw_day, "strftime"):
                day_label = raw_day.strftime("%d.%m")
            elif isinstance(raw_day, str) and len(raw_day) >= 10:
                parts = raw_day[:10].split("-")
                day_label = f"{parts[2]}.{parts[1]}" if len(parts) == 3 else raw_day[:10]
            else:
                day_label = str(raw_day or "—")
            daily_revenue.append({"day": day_label, "revenue": float(row[1] or 0)})
    else:
        day_rows = await db.execute(
            select(Payment.created_at, Payment.amount_rub).where(
                Payment.status == PaymentStatus.succeeded,
                Payment.created_at >= month_ago,
            )
        )
        day_buckets: dict[str, float] = {}
        for created_at, amount_rub in day_rows.all():
            if created_at:
                key = created_at.strftime("%Y-%m-%d")
                day_buckets[key] = day_buckets.get(key, 0.0) + float(amount_rub or 0)
        for key in sorted(day_buckets.keys()):
            parts = key.split("-")
            daily_revenue.append({"day": f"{parts[2]}.{parts[1]}", "revenue": day_buckets[key]})

    hr_res = await db.execute(
        select(EmployerPayment)
        .options(selectinload(EmployerPayment.employer))
        .order_by(EmployerPayment.created_at.desc())
        .limit(30)
    )
    hr_payments = list(hr_res.scalars().all())
    hr_stats_row = (
        await db.execute(
            select(func.count(EmployerPayment.id), func.sum(EmployerPayment.amount_rub)).where(
                EmployerPayment.status == "succeeded"
            )
        )
    ).first()
    hr_payments_count = int((hr_stats_row[0] if hr_stats_row else 0) or 0)
    hr_payments_revenue = float((hr_stats_row[1] if hr_stats_row else 0) or 0)

    # Запросы на выгрузку данных (фича #10)
    export_result = await db.execute(
        select(DataExportRequest)
        .options(selectinload(DataExportRequest.user))
        .where(DataExportRequest.status == ExportStatus.pending)
        .order_by(DataExportRequest.created_at.desc())
    )
    export_requests = export_result.scalars().all()

    from web.dependencies import generate_csrf_token
    token_str = generate_csrf_token(request.cookies.get("admin_token", ""))

    return templates.TemplateResponse(
        "admin/payments.html",
        {
            "request": request,
            "admin": admin,
            "payments": payments,
            "product_stats": product_stats,
            "products_catalog": catalog,
            "catalog_map": catalog_map,
            "daily_revenue": daily_revenue,
            "current_product": product,
            "current_status": status,
            "page": page,
            "export_requests": export_requests,
            "hr_payments": hr_payments,
            "hr_payments_count": hr_payments_count,
            "hr_payments_revenue": hr_payments_revenue,
            "csrf_token": token_str,
        },
    )


@router.get("/payments/hr/export/csv")
async def export_hr_payments_csv(
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Экспорт B2B платежей работодателей в CSV с UTF-8 BOM."""
    res = await db.execute(
        select(EmployerPayment)
        .options(selectinload(EmployerPayment.employer))
        .order_by(EmployerPayment.created_at.desc())
    )
    rows = res.scalars().all()

    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["ID", "ID ЮKassa", "Компания", "Тариф", "Сумма ₽", "Статус", "Создан", "Оплачен"])
    for p in rows:
        p_st = p.status.value if hasattr(p.status, "value") else str(p.status)
        writer.writerow(
            sanitize_csv_row(
                [
                    p.id,
                    p.yookassa_payment_id or "",
                    p.employer.company_name if p.employer else f"#{p.employer_id}",
                    p.tariff_code,
                    f"{float(p.amount_rub or 0):.2f}",
                    p_st,
                    p.created_at.strftime("%Y-%m-%d %H:%M") if p.created_at else "",
                    p.paid_at.strftime("%Y-%m-%d %H:%M") if p.paid_at else "",
                ]
            )
        )
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=studmatch_hr_payments.csv"},
    )


@router.get("/payments/export.csv")
async def export_payments_simple_csv(
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Payment)
        .options(selectinload(Payment.user))
        .where(Payment.status == PaymentStatus.succeeded)
        .order_by(Payment.created_at.desc())
        .limit(1000)
    )
    payments = result.scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID ЮКассы", "Пользователь", "Email", "Продукт", "Сумма (₽)", "Дата"])
    for p in payments:
        writer.writerow(sanitize_csv_row([
            p.yookassa_payment_id or "—",
            f"@{p.user.tg_username}" if p.user and p.user.tg_username else str(p.user_id),
            p.user.email if p.user else "—",
            p.product.value, float(p.amount_rub),
            p.created_at.strftime("%d.%m.%Y %H:%M"),
        ]))
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=payments.csv"},
    )


# ─── #10: Экспорт персональных данных ────────────────────────────────────────
@router.post("/payments/export-data/{request_id}/send", dependencies=[Depends(check_csrf)])
async def send_user_data(
    request_id: str,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Сформировать и отправить студенту его данные через бот (ADM-H1)."""
    import uuid as _uuid
    from urllib.parse import quote_plus

    try:
        req_uuid = _uuid.UUID(str(request_id).strip())
    except ValueError:
        return RedirectResponse(
            f"/admin/payments?error={quote_plus('Некорректный ID запроса на выгрузку')}",
            status_code=302,
        )

    req_result = await db.execute(
        select(DataExportRequest)
        .options(selectinload(DataExportRequest.user))
        .where(DataExportRequest.id == req_uuid)
    )
    export_req = req_result.scalar_one_or_none()
    if not export_req or not export_req.user:
        return RedirectResponse(
            f"/admin/payments?error={quote_plus('Запрос или пользователь не найден')}",
            status_code=302,
        )

    user = export_req.user
    from sqlalchemy.orm import selectinload as sil

    # Собираем данные
    profile_res = await db.execute(
        select(User).options(sil(User.profile), sil(User.achievements)).where(User.id == user.id)
    )
    full_user = profile_res.scalar_one_or_none()

    data = {
        "telegram_id": user.id,
        "username": user.tg_username,
        "email": user.email,
        "registered": user.created_at.isoformat() if user.created_at else None,
        "consent_given": user.consent_given,
        "profile": {
            "name": full_user.profile.name if full_user and full_user.profile else None,
            "year": full_user.profile.year if full_user and full_user.profile else None,
            "major": full_user.profile.major if full_user and full_user.profile else None,
            "goal": full_user.profile.goal if full_user and full_user.profile else None,
            "rating": full_user.profile.rating_score if full_user and full_user.profile else 0,
        } if full_user else None,
        "achievements": [
            {"type": a.type.value, "title": a.title, "score": a.score, "verified": a.verified.value}
            for a in (full_user.achievements if full_user else [])
        ],
    }

    json_str = json.dumps(data, ensure_ascii=False, indent=2)

    from aiogram.types import BufferedInputFile
    from bot.utils.multi_bot import send_document_to_user

    sent_ok = False
    try:
        sent_res = await send_document_to_user(
            user.id,
            BufferedInputFile(json_str.encode("utf-8"), filename="my_data_studmatch.json"),
            caption=(
                "📦 <b>Ваши персональные данные в СтудМэч</b>\n\n"
                "Этот файл содержит все данные, хранящиеся о вас на платформе.\n"
                "Дата выгрузки: " + datetime.now(timezone.utc).strftime("%d.%m.%Y")
            ),
            source_bot_id=getattr(user, "source_bot_id", None),
            db=db,
        )
        sent_ok = sent_res is not None
    except Exception as send_err:
        logger.error(f"[DATA_EXPORT] Failed to deliver export {export_req.id} to user {user.id}: {send_err}")

    if not sent_ok:
        return RedirectResponse(
            f"/admin/payments?error={quote_plus('Не удалось отправить файл пользователю в Telegram. Запрос остался в очереди.')}",
            status_code=302,
        )

    await db.execute(
        update(DataExportRequest)
        .where(DataExportRequest.id == export_req.id)
        .values(status=ExportStatus.sent, sent_at=datetime.now(timezone.utc))
    )
    await db.commit()
    return RedirectResponse("/admin/payments?exported=1", status_code=302)


# ─── YooKassa Webhook (Безопасная обработка) ─────────────────
# Официальные подсети серверов ЮKassa (https://yookassa.ru/developers/using-api/webhooks)
YOOKASSA_IP_NETWORKS = [
    ipaddress.ip_network("185.71.76.0/27"),
    ipaddress.ip_network("185.71.77.0/27"),
    ipaddress.ip_network("77.75.153.0/25"),
    ipaddress.ip_network("77.75.156.11/32"),
    ipaddress.ip_network("77.75.156.35/32"),
]


def _is_allowed_yookassa_ip(client_ip: str, is_dev_or_test: bool) -> bool:
    if not client_ip:
        return is_dev_or_test
    try:
        ip_obj = ipaddress.ip_address(client_ip)
        if ip_obj.is_loopback and is_dev_or_test:
            return True
        return any(ip_obj in net for net in YOOKASSA_IP_NETWORKS)
    except ValueError:
        return False


@router.post("/payments/webhook")
async def yookassa_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """
    Обработка вебхуков от ЮKassa при успешной оплате.
    Защиты:
      1. Валидация IP-адреса источника по белым подсетям серверов ЮKassa.
      2. Криптографическая/API проверка статуса платежа через официальный SDK ЮKassa (find_one).
      3. Идемпотентность начисления (confirm_payment).
    """
    is_dev_or_test = (
        getattr(settings, "DEBUG", False)
        or os.getenv("DEBUG", "false").lower() == "true"
        or os.getenv("TESTING") == "true"
        or str(settings.DATABASE_URL).startswith("sqlite")
    )

    # 1. Проверяем IP-адрес источника
    # X-Real-IP устанавливается только доверенным обратным прокси Nginx ($remote_addr).
    # Никогда не берем x_forwarded_for.split(",")[0], так как первый элемент может быть подделан клиентом.
    x_real_ip = request.headers.get("x-real-ip")
    if x_real_ip:
        client_ip = x_real_ip.strip()
    elif request.client and request.client.host:
        client_ip = request.client.host.strip()
    else:
        client_ip = ""

    if not _is_allowed_yookassa_ip(client_ip, is_dev_or_test):
        logger.warning(f"[SECURITY] Unauthorized YooKassa webhook attempt from IP={client_ip!r}")
        return JSONResponse({"status": "forbidden", "detail": "IP address not allowed"}, status_code=403)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"status": "error", "detail": "Invalid JSON"}, status_code=400)

    event = body.get("event")
    obj = body.get("object", {})

    has_yk = bool(
        getattr(settings, "YOOKASSA_SHOP_ID", None)
        and getattr(settings, "YOOKASSA_SECRET_KEY", None)
        and str(settings.YOOKASSA_SHOP_ID).strip() != ""
    )

    # C5 / ADM-H8: Обработка возвратов и отмен (refund.succeeded / payment.canceled) с верификацией через SDK ЮKassa
    if event in ("refund.succeeded", "payment.canceled"):
        yk_id = obj.get("payment_id") or obj.get("id")
        if not yk_id:
            return JSONResponse({"status": "error", "detail": "Missing payment id"}, status_code=400)

        if has_yk:
            try:
                from yookassa import Configuration, Payment as YKPayment, Refund as YKRefund
                Configuration.account_id = settings.YOOKASSA_SHOP_ID
                Configuration.secret_key = settings.YOOKASSA_SECRET_KEY

                loop = asyncio.get_running_loop()
                if event == "refund.succeeded":
                    refund_id = obj.get("id")
                    if refund_id and refund_id != yk_id:
                        verified_ref = await loop.run_in_executor(None, functools.partial(YKRefund.find_one, refund_id))
                        if (
                            not verified_ref
                            or getattr(verified_ref, "status", None) != "succeeded"
                            or (getattr(verified_ref, "payment_id", None) and str(verified_ref.payment_id) != str(yk_id))
                        ):
                            logger.warning(f"[SECURITY] YooKassa refund webhook rejected for refund_id={refund_id}, yk_id={yk_id}")
                            return JSONResponse({"status": "rejected", "detail": "Refund verification mismatch"}, status_code=400)
                    else:
                        verified_pay = await loop.run_in_executor(None, functools.partial(YKPayment.find_one, yk_id))
                        refunded_amt = float(getattr(getattr(verified_pay, "refunded_amount", None), "value", 0) or 0) if verified_pay else 0.0
                        if not verified_pay or (getattr(verified_pay, "status", None) != "canceled" and refunded_amt <= 0):
                            logger.warning(f"[SECURITY] YooKassa refund payment check failed for yk_id={yk_id}")
                            return JSONResponse({"status": "rejected", "detail": "Refund payment status mismatch"}, status_code=400)
                else:
                    verified_pay = await loop.run_in_executor(None, functools.partial(YKPayment.find_one, yk_id))
                    if not verified_pay or getattr(verified_pay, "status", None) != "canceled":
                        logger.warning(
                            f"[SECURITY] YooKassa cancel webhook rejected for yk_id={yk_id}: "
                            f"status={getattr(verified_pay, 'status', None)}"
                        )
                        return JSONResponse({"status": "rejected", "detail": "Canceled payment status mismatch"}, status_code=400)
            except Exception as ver_err:
                logger.error(f"[SECURITY] Error verifying {event} for yk_id={yk_id}: {ver_err}", exc_info=True)
                return JSONResponse({"status": "error", "detail": "Upstream verification failed"}, status_code=502)
        elif not is_dev_or_test:
            logger.error(f"[SECURITY] YooKassa {event} received in production without credentials!")
            return JSONResponse({"status": "error", "detail": "Payment gateway not configured"}, status_code=503)

        from database.crud import process_payment_refund
        from services.hr_billing import refund_hr_payment
        reason = "refund" if "refund" in event else "canceled"
        refunded_payment = await process_payment_refund(db, yk_id, reason=reason)
        refunded_hr_payment = None
        if not refunded_payment:
            refunded_hr_payment = await refund_hr_payment(db, yk_id, reason=reason)

        if refunded_payment:
            logger.info(f"[PAYMENTS] Payment {yk_id} processed for {event} (user={refunded_payment.user_id})")
            if settings.SUPERADMIN_ID:
                from bot.utils.multi_bot import send_message_to_user
                try:
                    await send_message_to_user(
                        settings.SUPERADMIN_ID,
                        f"⚠️ <b>Возврат платежа / Chargeback</b> ({event})\n\n"
                        f"ID платежа: <code>{refunded_payment.id}</code>\n"
                        f"ЮKassa ID: <code>{yk_id}</code>\n"
                        f"Пользователь: <code>{refunded_payment.user_id}</code>\n"
                        f"Сумма: {refunded_payment.amount_rub} ₽\n"
                        f"Статус: <b>{refunded_payment.status.value}</b>.\n"
                        f"Все начисленные услуги/зачёты автоматически отозваны.",
                        db=db,
                    )
                except Exception as notify_err:
                    logger.warning(f"Failed to notify admin about refund: {notify_err}")
        elif refunded_hr_payment:
            logger.info(
                f"[PAYMENTS] HR payment {yk_id} processed for {event} (employer={refunded_hr_payment.employer_id})"
            )
            if settings.SUPERADMIN_ID:
                from bot.utils.multi_bot import send_message_to_user
                try:
                    await send_message_to_user(
                        settings.SUPERADMIN_ID,
                        f"⚠️ <b>Возврат B2B-платежа HR</b> ({event})\n\n"
                        f"ID платежа: <code>{refunded_hr_payment.id}</code>\n"
                        f"ЮKassa ID: <code>{yk_id}</code>\n"
                        f"Работодатель ID: <code>{refunded_hr_payment.employer_id}</code>\n"
                        f"Тариф: {refunded_hr_payment.tariff_title}\n"
                        f"Сумма: {refunded_hr_payment.amount_rub} ₽\n"
                        f"Статус: <b>{refunded_hr_payment.status.value}</b>.\n"
                        f"Квоты и тариф автоматически откачены.",
                        db=db,
                    )
                except Exception as notify_err:
                    logger.warning(f"Failed to notify admin about HR refund: {notify_err}")

        return {"status": "ok", "event": event, "processed": bool(refunded_payment or refunded_hr_payment)}

    if event != "payment.succeeded":
        # Другие события ЮKassa просто квитируем HTTP 200
        return {"status": "ok"}

    yk_id = obj.get("id")
    if not yk_id:
        return JSONResponse({"status": "error", "detail": "Missing payment id"}, status_code=400)

    # C4: Предварительно проверяем наличие платежа в БД (студент или HR B2B) и соответствие суммы
    res_p = await db.execute(select(Payment).where(Payment.yookassa_payment_id == yk_id))
    payment_record = res_p.scalar_one_or_none()
    hr_payment_record = None
    if not payment_record:
        res_hr = await db.execute(
            select(EmployerPayment).where(EmployerPayment.yookassa_payment_id == yk_id)
        )
        hr_payment_record = res_hr.scalar_one_or_none()

    target_record = payment_record or hr_payment_record
    if not target_record:
        logger.warning(f"[SECURITY] YooKassa webhook received for unknown payment yk_id={yk_id}")
        return JSONResponse({"status": "not_found", "detail": "Payment not found"}, status_code=404)

    # 2. Верификация через официальный API ЮKassa
    if has_yk:
        try:
            from yookassa import Configuration, Payment as YKPayment
            Configuration.account_id = settings.YOOKASSA_SHOP_ID
            Configuration.secret_key = settings.YOOKASSA_SECRET_KEY

            loop = asyncio.get_running_loop()
            verified = await loop.run_in_executor(None, functools.partial(YKPayment.find_one, yk_id))
            if not verified or verified.status != "succeeded" or not getattr(verified, "paid", False):
                logger.warning(
                    f"[SECURITY] YooKassa webhook rejected for yk_id={yk_id}: "
                    f"status={getattr(verified, 'status', None)}, paid={getattr(verified, 'paid', None)}"
                )
                return JSONResponse({"status": "rejected", "detail": "Payment status mismatch"}, status_code=400)

            # C4: Проверка суммы и валюты из верифицированного платежа ЮKassa
            yk_amount = float(getattr(getattr(verified, "amount", None), "value", 0))
            yk_currency = str(getattr(getattr(verified, "amount", None), "currency", "RUB")).upper()
            if yk_currency != "RUB" or abs(yk_amount - float(target_record.amount_rub)) > 0.01:
                logger.warning(
                    f"[SECURITY] YooKassa webhook rejected for yk_id={yk_id}: "
                    f"Amount/currency mismatch. YooKassa={yk_amount} {yk_currency}, expected={target_record.amount_rub} RUB"
                )
                return JSONResponse({"status": "rejected", "detail": "Payment amount mismatch"}, status_code=400)
        except Exception as e:
            logger.error(f"[SECURITY] Error verifying payment {yk_id} with YooKassa API: {e}", exc_info=True)
            return JSONResponse({"status": "error", "detail": "Upstream verification failed"}, status_code=502)
    elif is_dev_or_test:
        logger.info(f"YooKassa webhook accepted in dev/test mode for yk_id={yk_id}")
        # C4: В dev/test режиме также проверяем сумму из тела запроса, если передана
        body_amount = float(obj.get("amount", {}).get("value", 0)) if obj.get("amount") else None
        body_currency = str(obj.get("amount", {}).get("currency", "RUB")).upper() if obj.get("amount") else "RUB"
        if body_amount is not None and body_amount > 0:
            if body_currency != "RUB" or abs(body_amount - float(target_record.amount_rub)) > 0.01:
                logger.warning(
                    f"[SECURITY] YooKassa webhook rejected in dev/test for yk_id={yk_id}: "
                    f"Amount mismatch. Body={body_amount} {body_currency}, expected={target_record.amount_rub} RUB"
                )
                return JSONResponse({"status": "rejected", "detail": "Payment amount mismatch"}, status_code=400)
    else:
        logger.error("[SECURITY] YooKassa webhook received in production without YooKassa credentials configured!")
        return JSONResponse({"status": "error", "detail": "Payment gateway not configured"}, status_code=503)

    # 3. Идемпотентное подтверждение в БД и начисление бонусов/тарифов
    if hr_payment_record is not None:
        from services.hr_billing import confirm_hr_payment
        await confirm_hr_payment(db, yk_id)
        return {"status": "ok", "kind": "hr_b2b"}

    from database.crud import confirm_payment
    payment = await confirm_payment(db, yk_id)
    if payment:
        from bot.utils.multi_bot import send_message_to_user
        try:
            await send_message_to_user(
                payment.user_id,
                "🎉 <b>Оплата прошла успешно!</b>\n\n"
                "Услуга / тариф успешно активированы на вашем аккаунте. Спасибо за поддержку СтудМэч! 🤲🏻",
                db=db,
            )
        except Exception as notify_err:
            logger.warning(f"Failed to notify user {payment.user_id} about payment: {notify_err}")

    return {"status": "ok"}

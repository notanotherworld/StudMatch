"""
Управление внутренней экономикой («Зачёты» 🎓), каталогом магазина и транзакциями.
"""
from urllib.parse import urlencode
import logging
from typing import Optional
from fastapi import APIRouter, Request, Depends, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from services.shop_catalog import item_fields, packages, save_package
from database.models import AdminAuditLog, User, ShopItem, EconomyTransaction
from database.crud import (
    get_user,
    get_shop_catalog,
    get_shop_item,
    add_user_credits,
    spend_user_credits,
)
from web.dependencies import get_db, get_current_admin, require_superadmin, check_csrf
from web.utils.audit import log_admin_action

logger = logging.getLogger(__name__)
router = Router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/economy", response_class=HTMLResponse)
async def economy_dashboard_page(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    user_search: Optional[int] = Query(default=None),
    tx_type_filter: Optional[str] = Query(default=None),
    success: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
):
    """Главная страница управления экономикой и магазином."""
    # 1. Товары магазина
    items = await get_shop_catalog(db, only_active=False)

    # 2. Агрегированные метрики экономики
    total_credits_res = await db.execute(select(func.sum(User.credits_balance)))
    total_credits_in_circulation = total_credits_res.scalar_one_or_none() or 0

    active_streaks_res = await db.execute(
        select(func.count(User.id)).where(User.streak_days > 0)
    )
    active_streaks_count = active_streaks_res.scalar_one_or_none() or 0

    earned_credits_res = await db.execute(
        select(func.sum(EconomyTransaction.amount)).where(EconomyTransaction.amount > 0)
    )
    total_earned = earned_credits_res.scalar_one_or_none() or 0

    spent_credits_res = await db.execute(
        select(func.sum(EconomyTransaction.amount)).where(EconomyTransaction.amount < 0)
    )
    total_spent = abs(spent_credits_res.scalar_one_or_none() or 0)

    # 3. Транзакции
    tx_query = select(EconomyTransaction).order_by(desc(EconomyTransaction.created_at)).limit(50)
    if user_search:
        tx_query = tx_query.where(EconomyTransaction.user_id == user_search)
    if tx_type_filter:
        tx_query = tx_query.where(EconomyTransaction.tx_type == tx_type_filter)

    tx_res = await db.execute(tx_query)
    transactions = list(tx_res.scalars().all())

    return templates.TemplateResponse(
        "admin/economy.html",
        {
            "request": request,
            "admin": admin,
            "items": items,
            "packages": await packages(db, include_inactive=True),
            "total_credits": total_credits_in_circulation,
            "active_streaks": active_streaks_count,
            "total_earned": total_earned,
            "total_spent": total_spent,
            "transactions": transactions,
            "user_search": user_search,
            "tx_type_filter": tx_type_filter,
            "success": success,
            "error": error,
        },
    )


@router.get('/economy/analytics', response_class=HTMLResponse)
async def market_dashboard(request: Request, days: int = Query(30), admin=Depends(require_superadmin),
                           db: AsyncSession = Depends(get_db)):
    from fastapi import HTTPException
    from services.market_growth import report
    if days not in (7,14,30,90):
        raise HTTPException(422,'Выберите период: 7, 14, 30 или 90 дней')
    return templates.TemplateResponse(request=request, name='admin/market_growth.html',
        context={'admin':admin, 'd':await report(db,days)})


def _error(message):
    return RedirectResponse("/admin/economy?" + urlencode({"error": message}), status_code=303)


async def _commit_catalog(db, admin, action, code, details, target_type="shop_item"):
    # Catalog changes and their audit records must commit together.
    db.add(AdminAuditLog(admin_id=admin.id, admin_login=admin.login, action=action,
                         target_type=target_type, target_id=code, details=details))
    await db.commit()


@router.post("/economy/packages/edit", dependencies=[Depends(check_csrf)])
async def edit_credit_package(
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
    code: str = Form(...),
    title: str = Form(...),
    price: int = Form(...),
    credits: int = Form(...),
    bonus: int = Form(...),
    is_active: bool = Form(False),
    bundle: str = Form(''),
    sale_price: str = Form(''), sale_start: str = Form(''), sale_end: str = Form(''),
):
    try:
        if sale_price and not sale_price.isdecimal():
            raise ValueError('Укажите целую цену акции')
        fields = await save_package(db, code, title=title, price=price, credits=credits,
                                    bonus=bonus, is_active=is_active, sale_price=int(sale_price) if sale_price else None,
                                    sale_start=sale_start, sale_end=sale_end, bundle=bundle)
    except ValueError as exc:
        return _error(str(exc))
    await _commit_catalog(db, admin, "edit_credit_package", code, str(fields), "credit_package")
    return RedirectResponse("/admin/economy?success=Пакет+обновлён", status_code=303)


@router.post("/economy/items/add", dependencies=[Depends(check_csrf)])
async def add_shop_item_endpoint(
    request: Request,
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
    code: str = Form(...),
    title: str = Form(...),
    description: Optional[str] = Form(None),
    category: str = Form("consumable"),
    price_credits: int = Form(0),
    price_rub: Optional[str] = Form(None),
    icon: str = Form("🛍"),
    bonus_type: Optional[str] = Form(None),
    bonus_value: int = Form(1),
    duration_days: Optional[str] = Form(None),
    sort_order: int = Form(0),
):
    """Добавление нового товара в каталог."""

    clean_code = code.strip().lower()
    try:
        fields = item_fields(clean_code, title, description, category, price_credits, price_rub,
                             icon, bonus_type, bonus_value, duration_days, sort_order)
    except ValueError as exc:
        return _error(str(exc))
    existing = await get_shop_item(db, clean_code)
    if existing:
        return RedirectResponse("/admin/economy?error=Товар+с+таким+кодом+уже+существует", status_code=303)

    db.add(ShopItem(code=clean_code, is_active=True, **fields))
    await _commit_catalog(db, admin, "add_shop_item", clean_code, str(fields))

    return RedirectResponse("/admin/economy?success=Товар+успешно+добавлен", status_code=303)


@router.post("/economy/items/edit", dependencies=[Depends(check_csrf)])
async def edit_shop_item_endpoint(
    request: Request,
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
    item_id: int = Form(...),
    title: str = Form(...),
    description: Optional[str] = Form(None),
    category: str = Form("consumable"),
    price_credits: int = Form(0),
    price_rub: Optional[str] = Form(None),
    icon: str = Form("🛍"),
    bonus_type: Optional[str] = Form(None),
    bonus_value: int = Form(1),
    duration_days: Optional[str] = Form(None),
    sort_order: int = Form(0),
    is_active: Optional[str] = Form(None),
):
    """Редактирование параметров существующего товара."""
    res = await db.execute(select(ShopItem).where(ShopItem.id == item_id))
    item = res.scalar_one_or_none()
    if not item:
        return RedirectResponse("/admin/economy?error=Товар+не+найден", status_code=303)

    try:
        fields = item_fields(item.code, title, description, category, price_credits, price_rub,
                             icon, bonus_type, bonus_value, duration_days, sort_order)
    except ValueError as exc:
        return _error(str(exc))
    fields["is_active"] = is_active in ("true", "1", "on", "yes", True)
    for key, value in fields.items():
        setattr(item, key, value)
    await _commit_catalog(db, admin, "edit_shop_item", item.code, str(fields))

    return RedirectResponse("/admin/economy?success=Товар+успешно+обновлён", status_code=303)


@router.post("/economy/items/toggle", dependencies=[Depends(check_csrf)])
async def toggle_shop_item_endpoint(
    request: Request,
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
    item_id: int = Form(...),
):
    """Быстрое переключение активности товара."""
    res = await db.execute(select(ShopItem).where(ShopItem.id == item_id))
    item = res.scalar_one_or_none()
    if not item:
        return RedirectResponse("/admin/economy?error=Товар+не+найден", status_code=303)

    if not item.is_active:
        try:
            item_fields(item.code, item.title, item.description, item.category, item.price_credits,
                        item.price_rub, item.icon, item.bonus_type, item.bonus_value,
                        item.duration_days, item.sort_order)
        except ValueError as exc:
            return _error(str(exc))
    item.is_active = not item.is_active
    await _commit_catalog(db, admin, "toggle_shop_item", item.code, f"is_active={item.is_active}")

    return RedirectResponse("/admin/economy?success=Статус+товара+изменён", status_code=303)


@router.post("/economy/users/adjust", dependencies=[Depends(check_csrf)])
async def adjust_user_credits_endpoint(
    request: Request,
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
    user_id: int = Form(...),
    amount: int = Form(...),
    reason: str = Form("Корректировка администратором"),
):
    """Ручное начисление или списание «Зачётов» студента администратором."""

    user = await get_user(db, user_id)
    if not user:
        return RedirectResponse("/admin/economy?error=Студент+не+найден", status_code=303)

    if amount > 0:
        new_bal = await add_user_credits(
            db,
            user_id=user_id,
            amount=amount,
            tx_type="admin",
            description=f"Админ {admin.login}: {reason}",
            reference_id=f"admin_{admin.id}",
        )
        act = f"Начислено +{amount} 🎓"
    elif amount < 0:
        success, new_bal = await spend_user_credits(
            db,
            user_id=user_id,
            amount=abs(amount),
            tx_type="admin",
            description=f"Админ {admin.login}: {reason}",
            reference_id=f"admin_{admin.id}",
        )
        if not success:
            return RedirectResponse("/admin/economy?error=Недостаточно+средств+для+списания", status_code=303)
        act = f"Списано {amount} 🎓"
    else:
        return RedirectResponse("/admin/economy", status_code=303)

    await log_admin_action(
        db,
        admin=admin,
        action="adjust_credits",
        target_type="user",
        target_id=str(user_id),
        details=f"{act}. Причина: {reason}. Новый баланс: {new_bal} 🎓",
    )

    return RedirectResponse(f"/admin/economy?success=Баланс+пользователя+{user_id}+обновлён", status_code=303)
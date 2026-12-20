from datetime import datetime, timezone
from sqlalchemy import select
from database.models import (
    EconomyTransaction,
    Payment,
    Project,
    ProjectBoost,
    UserInventoryItem,
    ShopItem,
)
from database.project_boost import utc


async def history(db, user, mode, offset):
    uid = user.id
    now = datetime.now(timezone.utc)
    active = []

    def add(title, end):
        if end and utc(end) > now:
            active.append(dict(title=title, end=utc(end).isoformat()))

    add("Premium", user.premium_until)
    add("Буст анкеты", user.boost_until)
    for title, end in await db.execute(
        select(Project.title, ProjectBoost.expires)
        .join(Project, Project.id == ProjectBoost.project_id)
        .where(
            ProjectBoost.user_id == uid,
            Project.user_id == uid,
            ProjectBoost.expires > now,
        )
    ):
        add("Продвижение · " + title, end)
    for title, code, end in await db.execute(
        select(
            ShopItem.title, UserInventoryItem.item_code, UserInventoryItem.expires_at
        )
        .outerjoin(ShopItem, ShopItem.code == UserInventoryItem.item_code)
        .where(
            UserInventoryItem.user_id == uid,
            UserInventoryItem.quantity > 0,
            UserInventoryItem.expires_at > now,
        )
    ):
        add(title or code, end)
    model = Payment if mode == "payments" else EconomyTransaction
    entries = (
        await db.scalars(
            select(model)
            .where(model.user_id == uid)
            .order_by(model.created_at.desc(), model.id.desc())
            .offset(offset)
            .limit(13)
        )
    ).all()
    rows = []
    for x in entries[:12]:
        row = dict(id=str(x.id), date=utc(x.created_at).isoformat())
        if mode == "payments":
            row.update(
                title=(x.snapshot or {}).get("title")
                or x.product_code
                or x.product.value,
                amount=str(x.amount_rub),
                state=x.status.value,
            )
        else:
            row.update(title=x.description, amount=x.amount, balance=x.balance_after)
        rows.append(row)
    return dict(
        status="success",
        rows=rows,
        more=len(entries) > 12,
        active=sorted(active, key=lambda x: x["end"]),
        server_time=now.isoformat(),
    )

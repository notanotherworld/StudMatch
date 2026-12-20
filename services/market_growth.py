"""Client interactions are advisory. Only server receipts and payments count as purchases."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, func, case, and_, or_
from database.models import (
    MarketEvent as E,
    Payment as P,
    PaymentStatus as S,
    ShopReceipt as R,
    User,
    WheelWin,
    EconomyTransaction as T,
)


class Touch(BaseModel):
    visit: UUID
    stage: Literal["open", "view", "click", "confirm"]
    source: Literal["shop", "smart", "catalog", "packs", "plus", "advisor", "boost"]
    code: str = Field("", max_length=64, pattern=r"^[A-Za-z0-9_-]*$")
    request_id: UUID | None = None

    @model_validator(mode="after")
    def valid(self):
        if (
            (self.stage == "confirm") != (self.request_id is not None)
            or (self.stage == "open") != (not self.code)
            or (self.stage == "open") != (self.source == "shop")
        ):
            raise ValueError("Invalid event")
        return self


async def track(db, user, event):
    if user.is_fake:
        return
    if db.get_bind().dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    stmt = (
        insert(E).values(user_id=user.id, **event.model_dump()).on_conflict_do_nothing()
    )
    await db.execute(stmt)
    await db.commit()


async def report(db, days):
    now = datetime.now(timezone.utc)
    since = now.astimezone(timezone(timedelta(hours=3))).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(days=days - 1)
    start = since.astimezone(timezone.utc)

    def base(model, *fields):
        return (
            select(*fields)
            .select_from(model)
            .join(User, User.id == model.user_id)
            .where(
                User.is_fake.is_(False),
                model.created_at >= start,
                model.created_at <= now,
            )
        )

    zero = Decimal(0)
    net = refunds = zero
    orders = waiting = 0
    for status, n, value in await db.execute(
        base(P, P.status, func.count(), func.sum(P.amount_rub)).group_by(P.status)
    ):
        if status == S.succeeded:
            net = value
            orders = n
        if status == S.refunded:
            refunds = value
        if status == S.pending:
            waiting = n
    earned = func.sum(case((T.amount > 0, T.amount), else_=0))
    used = func.sum(case((T.amount < 0, -T.amount), else_=0))
    flows = (
        await db.execute(
            base(T, T.tx_type, earned, used).group_by(T.tx_type).order_by(T.tx_type)
        )
    ).all()
    spins = (
        await db.execute(
            base(
                WheelWin,
                WheelWin.title,
                func.count(),
                func.sum(case((WheelWin.cost == 0, 1), else_=0)),
            )
            .group_by(WheelWin.title)
            .order_by(func.count().desc())
        )
    ).all()
    # Cohort = openings in the period. One observation per visit, placement and SKU.
    opened = base(E, E.user_id, E.visit).where(E.stage == "open").subquery()
    visits = await db.scalar(select(func.count()).select_from(opened))

    def flag(expr):
        return func.max(case((expr, 1), else_=0))

    touch = select(
        E.user_id,
        E.visit,
        E.source,
        E.code,
        flag(E.stage == "view").label("seen"),
        flag(E.stage == "click").label("clicked"),
        flag(E.stage == "confirm").label("intent"),
        flag(or_(R.price.is_not(None), P.status == S.succeeded)).label("won"),
    )
    touch = (
        touch.select_from(E)
        .join(opened, and_(opened.c.user_id == E.user_id, opened.c.visit == E.visit))
        .outerjoin(
            P,
            and_(
                E.user_id == P.user_id,
                E.request_id == P.request_id,
                E.code == P.product_code,
                P.created_at >= start,
            ),
        )
        .outerjoin(
            R,
            and_(
                E.user_id == R.user_id,
                E.request_id == R.request_id,
                E.code == R.code,
                R.created_at >= start,
            ),
        )
        .where(E.stage != "open")
        .group_by(E.user_id, E.visit, E.source, E.code)
        .cte("touch")
    )
    x = touch.c

    def aggregate(by):
        return (
            select(
                *by,
                func.max(x.seen).label("views"),
                func.max(x.seen * x.clicked).label("clicks"),
                func.max(x.seen * x.clicked * x.intent).label("intents"),
                func.max(x.seen * x.clicked * x.intent * x.won).label("wins"),
            )
            .group_by(*by)
            .subquery()
        )

    def totals(q):
        return [
            func.coalesce(func.sum(q.c[k]), 0).label(k)
            for k in ("views", "clicks", "intents", "wins")
        ]

    group = aggregate([x.user_id, x.visit])
    seen, clicks, intents, paid_visits = (
        await db.execute(select(*totals(group)))
    ).one()
    g = aggregate([x.user_id, x.visit, x.source, x.code])
    offers = (
        (
            await db.execute(
                select(g.c.source, g.c.code, *totals(g))
                .group_by(g.c.source, g.c.code)
                .order_by(func.sum(g.c.views).desc())
                .limit(100)
            )
        )
        .mappings()
        .all()
    )
    promotion = case(
        (P.snapshot["on_sale"].as_boolean().is_(True), "Акция"),
        (P.snapshot["regular_price"].as_integer().is_not(None), "Обычная цена"),
        else_="Без отметки",
    )
    sales = (
        await db.execute(
            base(
                P,
                P.product_code,
                promotion,
                func.count(),
                func.sum(case((P.status == S.succeeded, 1), else_=0)),
                func.sum(case((P.status == S.succeeded, P.amount_rub), else_=0)),
            )
            .group_by(P.product_code, promotion)
            .order_by(func.count().desc())
            .limit(100)
        )
    ).all()
    return dict(
        days=days,
        since=since.strftime("%d.%m.%Y"),
        net=net,
        gross=net + refunds,
        refunds=refunds,
        orders=orders,
        waiting=waiting,
        issued=sum(x[1] for x in flows),
        spent=sum(x[2] for x in flows),
        flows=flows,
        spins=spins,
        visits=visits,
        seen=seen,
        clicks=clicks,
        intents=intents,
        paid_visits=paid_visits,
        offers=offers,
        sales=sales,
    )

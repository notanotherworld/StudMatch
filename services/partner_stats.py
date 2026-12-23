"""Current outcomes of direct referral cohorts. No payment or user details leave SQL."""

from datetime import UTC, datetime, timedelta
from sqlalchemy import select, func, case
from database.models import (
    GrowthEntry as E,
    GrowthReferral as R,
    GrowthPartner as Partner,
    User,
    University,
    Payment,
    Profile,
)
from services.growth import eligible

FIELDS = ("registered", "active", "buyers", "gross", "refund", "earned", "reversal")


def bucket(label):
    return dict.fromkeys(FIELDS, 0) | {"label": label}


def finish(row):
    row["net"] = row["gross"] - row["refund"]
    row["commission"] = row["earned"] - row["reversal"]
    row["conversion"] = (
        f"{100 * row['active'] / row['registered']:.1f}%" if row["registered"] else "—"
    )
    return row


async def report(db, days):
    now = datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
        days=days - 1
    )
    # Collapse cumulative refunds before summing repeat purchases by the same buyer.
    payments = (
        select(
            E.partner_id.label("pid"),
            Payment.user_id.label("uid"),
            E.payment_id,
            func.max(E.gross).label("gross"),
            func.max(E.refunded).label("refund"),
            func.sum(case((E.refunded == 0, E.delta), else_=0)).label("earned"),
            func.sum(case((E.refunded > 0, -E.delta), else_=0)).label("reversal"),
        )
        .join(Payment, Payment.id == E.payment_id)
        .where(E.paid >= start, E.paid <= now)
        .group_by(E.partner_id, Payment.user_id, E.payment_id)
        .subquery()
    )
    cash = (
        select(
            payments.c.pid,
            payments.c.uid,
            *(func.sum(payments.c[k]).label(k) for k in FIELDS[3:]),
        )
        .group_by(payments.c.pid, payments.c.uid)
        .subquery()
    )
    stamp = (
        func.timezone("UTC", R.joined)
        if db.get_bind().dialect.name == "postgresql"
        else R.joined
    )
    day = func.date(stamp)
    current = eligible() & User.consent_given & (User.referrer_id == R.partner_id)
    active = (
        (R.activated_at <= now)
        & User.email_verified
        & select(Profile.user_id)
        .where(Profile.user_id == User.id, Profile.is_complete)
        .exists()
    )
    query = (
        select(
            R.partner_id,
            University.id,
            University.name,
            day,
            func.count().filter(current),
            func.count().filter(current & active),
            func.count(cash.c.uid),
            *(func.sum(cash.c[k]) for k in FIELDS[3:]),
        )
        .select_from(R)
        .join(User, User.id == R.buyer_id)
        .outerjoin(University, current & (University.id == User.university_id))
        .outerjoin(cash, (cash.c.pid == R.partner_id) & (cash.c.uid == R.buyer_id))
        .where(
            R.joined.between(start, now),
            current | cash.c.uid.is_not(None),
        )
        .group_by(R.partner_id, University.id, University.name, day)
    )
    partners = {
        uid: bucket(str(uid)) for uid in await db.scalars(select(Partner.user_id))
    }
    schools = {}
    total = bucket("Всего")
    daily = {}
    for i in range(days):
        date = (start + timedelta(days=i)).date()
        daily[str(date)] = bucket(date.strftime("%d.%m"))
    for pid, sid, name, date, *values in await db.execute(query):
        school = schools.setdefault(sid, bucket(name or "Вуз не указан"))
        for row in (
            partners.setdefault(pid, bucket(str(pid))),
            school,
            total,
            daily[str(date)],
        ):
            for k, v in zip(FIELDS, values):
                row[k] += int(v or 0)

    def rank(rows):
        return sorted(
            map(finish, rows), key=lambda r: (-r["active"], -r["net"], r["label"])
        )

    unknown = schools.pop(None, None)
    return dict(
        total=finish(total),
        partners=rank(partners.values()),
        schools=rank(schools.values()) + ([finish(unknown)] if unknown else []),
        daily=list(map(finish, reversed(daily.values()))),
    )

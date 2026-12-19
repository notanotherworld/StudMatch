"""Project-only reputation. Current confirmed team membership is the source of truth."""

from sqlalchemy import select, delete, func, or_, union
from sqlalchemy.orm import aliased
from .models import (
    User,
    Project as P,
    ProjectApplication as A,
    ProjectReview as R,
    ProjectReputationOptIn as Opt,
)
from .applications import _lock
from .project_metrics import state_column


def roster(ids=None, pid=None):
    member = aliased(User)
    base = (
        select(
            P.id.label("pid"), P.user_id.label("owner"), A.candidate_id.label("peer")
        )
        .select_from(P)
        .join(A, A.project_id == P.id)
        .join(User, User.id == P.user_id)
        .join(member, member.id == A.candidate_id)
        .where(
            A.status == "joined",
            A.candidate_id != P.user_id,
            state_column() == "completed",
            User.is_active.is_(True),
            User.is_fake.is_not(True),
            member.is_active.is_(True),
            member.is_fake.is_not(True),
        )
    )
    if pid is not None:
        base = base.where(P.id == pid)
    if ids is not None:
        projects = select(A.project_id).where(
            A.candidate_id.in_(ids), A.status == "joined"
        )
        base = base.where(or_(P.user_id.in_(ids), P.id.in_(projects)))
    base = base.cte()
    return union(
        select(base.c.pid, base.c.owner.label("uid"), base.c.owner),
        select(base.c.pid, base.c.peer.label("uid"), base.c.owner),
    ).cte()


def approved(group):
    a = group.alias()
    b = group.alias()
    return (
        select(R)
        .join(a, (a.c.pid == R.project_id) & (a.c.uid == R.author))
        .join(b, (b.c.pid == R.project_id) & (b.c.uid == R.recipient))
        .where(R.status == "approved")
    )


async def review(db, uid, pid, target, score, note=""):
    if uid == target or type(score) != int or not 1 <= score <= 5 or len(note) > 400:
        raise ValueError("Проверьте оценку и участника")
    await _lock(db, pid)
    g = roster(pid=pid)
    ids = set(
        await db.scalars(
            select(g.c.uid).where(g.c.pid == pid, g.c.uid.in_([uid, target]))
        )
    )
    if len(ids) != 2:
        raise ValueError("Отзывы доступны только участникам завершённого проекта")
    if await db.scalar(
        select(R.id).where(R.project_id == pid, R.author == uid, R.recipient == target)
    ):
        raise ValueError("Вы уже отправили отзыв")
    row = R(
        project_id=pid, author=uid, recipient=target, score=score, note=note.strip()
    )
    db.add(row)
    await db.flush()
    rid = row.id
    await db.commit()
    return rid


async def moderate(db, rid, action):
    row = await db.scalar(
        select(R)
        .where(R.id == rid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not row or (row.status, action) not in [
        ("pending", "approve"),
        ("pending", "reject"),
        ("approved", "hide"),
    ]:
        raise ValueError("Обновите список")
    row.status = "approved" if action == "approve" else "rejected"
    await db.commit()


async def visibility(db, uid, enabled):
    await db.scalar(select(User.id).where(User.id == uid).with_for_update())
    if enabled:
        if not await db.get(Opt, uid):
            db.add(Opt(user_id=uid))
    else:
        await db.execute(delete(Opt).where(Opt.user_id == uid))
    await db.commit()


async def summaries(db, ids):
    if not ids:
        return {}
    g = roster(ids)
    counts = {
        uid: (n, led)
        for uid, n, led in await db.execute(
            select(g.c.uid, func.count(), func.count().filter(g.c.uid == g.c.owner))
            .where(g.c.uid.in_(ids))
            .group_by(g.c.uid)
        )
    }
    votes = (
        approved(g)
        .where(R.recipient.in_(ids))
        .with_only_columns(R.recipient, R.author, func.avg(R.score).label("stars"))
        .group_by(R.recipient, R.author)
        .subquery()
    )
    ratings = {
        uid: (n, round(float(avg), 1))
        for uid, n, avg in await db.execute(
            select(votes.c.recipient, func.count(), func.avg(votes.c.stars)).group_by(
                votes.c.recipient
            )
        )
    }
    result = {}
    for uid in ids:
        n, led = counts.get(uid, (0, 0))
        peers, rating = ratings.get(uid, (0, None))
        badges = [
            label
            for condition, label in [
                (n > led, "Командный игрок"),
                (led, "Основатель"),
                (n >= 3, "Три проекта"),
                (n >= 5, "Опытный участник"),
                (peers >= 3 and rating >= 4.5, "Выбор команды"),
            ]
            if condition
        ]
        text = f"Завершено: {n} · Как основатель: {led}"
        if peers:
            text += f" · {rating}/5 от {peers} коллег"
        if badges:
            text += " · " + " · ".join(badges)
        result[uid] = dict(
            completed=n, led=led, peers=peers, rating=rating, badges=badges, text=text
        )
    return result


async def public(db, ids):
    if not ids:
        return {}
    opted = set(await db.scalars(select(Opt.user_id).where(Opt.user_id.in_(ids))))
    return {k: v for k, v in (await summaries(db, opted)).items() if v["completed"]}


async def mine(db, uid):
    data = (await summaries(db, [uid]))[uid]
    data["visible"] = bool(await db.get(Opt, uid))
    data["feedback"] = [
        dict(score=r.score, note=r.note)
        for r in await db.scalars(
            approved(roster([uid]))
            .where(R.recipient == uid)
            .order_by(R.created.desc())
            .limit(10)
        )
    ]
    data["pending"] = await db.scalar(
        select(func.count())
        .select_from(R)
        .where(R.author == uid, R.status == "pending")
    )
    return data


async def enrich(db, uid, rows):
    if not rows:
        return
    from uuid import UUID

    ids = {m["id"] for row in rows for m in row["members"]}
    summaries_by_id = await public(db, ids)
    completed = [
        UUID(row["project_id"]) for row in rows if row["lifecycle"] == "completed"
    ]
    sent = (
        {
            (str(pid), who): status
            for pid, who, status in await db.execute(
                select(R.project_id, R.recipient, R.status).where(
                    R.author == uid, R.project_id.in_(completed)
                )
            )
        }
        if completed
        else {}
    )
    for row in rows:
        for member in row["members"]:
            if member["id"] in summaries_by_id:
                member["reputation"] = summaries_by_id[member["id"]]
            if row["lifecycle"] == "completed" and member["id"] != uid:
                member["review_status"] = sent.get((row["project_id"], member["id"]))

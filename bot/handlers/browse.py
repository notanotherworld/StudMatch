"""
Свайп-интерфейс: поочерёдный показ анкет по одной (Tinder-style).
Действия: ❤️ Лайк, 👎 Дизлайк, ⭐ Суперлайк, 💌 Письмо.
"""
import html
import uuid
from typing import Optional
import asyncio
from bot.services.interactive import spawn
from collections import OrderedDict
from time import monotonic
from aiogram import Router, F
from bot.middlewares.retry import STOP_FALLBACK
from aiogram.filters import StateFilter
from aiogram.types import Message, CallbackQuery, WebAppInfo
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_
from sqlalchemy.orm import selectinload

from bot.config import settings
from bot.services.signup import campus_name, education_suffix
from bot.keyboards.swipe import (
    swipe_card_keyboard, career_swipe_card_keyboard, main_menu_keyboard,
    letter_received_keyboard, match_keyboard, incoming_like_keyboard,
    project_swipe_card_keyboard, founder_candidate_keyboard,
    _is_valid_http_url,
)
from bot.states.fsm import LetterState
from database.crud import (
    get_next_profile, create_swipe, get_user, deduct_superlike,
    get_match_between_users, transfer_superlike_rating,
    get_projects_feed, get_project, founder_swipe_candidate,
)
from database.models import User, Profile, InterestTag, SwipeAction, ModeEnum, Swipe, Project

import logging

logger = logging.getLogger(__name__)
router = Router()

DEFAULT_FALLBACK_AVATAR_PATH = "web/static/webapp/assets/default_avatar.jpg"


STAGE_LABELS = {
    "idea": "💡 Идея",
    "mvp": "🛠 MVP / Прототип",
    "launched": "🚀 Запущен / Работает",
    "hackathon": "🏆 Хакатон",
}
CONDITIONS_LABELS = {
    "exp": "🌱 За опыт / pet-проект",
    "equity": "📈 За долю (Equity)",
    "grant": "🏆 Грант / Хакатон",
    "paid": "💰 Оплачиваемый проект",
}


def _build_project_caption(project: Project) -> str:
    """Формирует привлекательный и информативный текст карточки проекта."""
    founder = getattr(project, "user", None)
    founder_name = html.escape(founder.profile.name if (founder and founder.profile and founder.profile.name) else "Фаундер")
    founder_info = founder_name + education_suffix(founder)

    stage_str = html.escape(STAGE_LABELS.get(project.stage, project.stage or "💡 Идея"))
    cond_str = html.escape(CONDITIONS_LABELS.get(project.conditions, project.conditions or "Не указаны"))

    parts = [
        f"💡 <b>{html.escape(project.title)}</b>",
        f"📊 Стадия: <b>{stage_str}</b>",
        f"🤝 Условия: <b>{cond_str}</b>",
        f"👤 Фаундер: <b>{founder_info}</b>",
        f"\n🎯 <b>Питч:</b>\n{html.escape(project.pitch)}",
        f"\n📝 <b>О проекте:</b>\n{html.escape(project.description)}",
    ]

    details = getattr(project, 'details', None) or {}
    fit = getattr(project, 'compatibility', None)
    if fit:
        why = fit['reasons'][:3] + fit['warnings']
        parts.insert(1, f"<b>Совместимость {fit['score']}/100</b>\n" + html.escape(' · '.join(why)[:220]))
    labels = [details.get(k) for k in ('category', 'format', 'city', 'experience')]
    if details.get('hours'):
        labels.append(f"{details['hours']} ч/нед.")
    if any(labels):
        parts.append(' · '.join(html.escape(v) for v in labels if v))
    if details.get('skills'):
        parts.append('Навыки: ' + html.escape(', '.join(details['skills'])[:180]))
    if details.get('deadline'):
        parts.append('Набор до ' + html.escape(details['deadline']))

    from database.project_lifecycle import roles as available_roles
    roles = available_roles(project)
    if isinstance(roles, str):
        try:
            import json
            roles = json.loads(roles)
        except Exception:
            roles = [r.strip() for r in roles.split(",") if r.strip()]

    if roles and isinstance(roles, list):
        roles_text = ", ".join(f"#{html.escape(str(r).strip())}" for r in roles if str(r).strip())
        if roles_text:
            parts.append(f"\n👥 <b>Ищем в команду:</b>\n{roles_text}")

    if project.demo_url:
        parts.append(f"\n🔗 <b>Демо / Прототип:</b>\n{html.escape(project.demo_url)}")

    if project.pitchdeck_url:
        parts.append(f"📄 <b>Презентация (Pitch Deck):</b>\n{html.escape(project.pitchdeck_url)}")

    return "\n".join(parts)



async def _build_profile_caption(
    profile: Profile,
    tags_map: dict[int, InterestTag],
    user: Optional[User] = None,
    mode: Optional[ModeEnum] = None,
    db: Optional[AsyncSession] = None,
) -> str:
    """Формируем лаконичный и гармоничный текст карточки студента."""
    user_obj = user or (profile.__dict__.get("user") if hasattr(profile, "__dict__") else None)
    card_mode = mode or getattr(user_obj, "mode", ModeEnum.dating)

    name = html.escape(profile.name or "Студент")
    major = html.escape(profile.major or "")
    year_str = f"{profile.year} курс" if profile.year else "Студент"
    raw_rating = getattr(profile, "rating_score", 0.0) or 0.0
    rating_str = f"Рейтинг: <b>{raw_rating:.0f} б.</b>"

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)

    is_prem = False
    if user_obj and getattr(user_obj, "premium_until", None):
        p_until = user_obj.premium_until
        if p_until.tzinfo is None:
            p_until = p_until.replace(tzinfo=timezone.utc)
        if p_until > now:
            is_prem = True

    is_boost = False
    if user_obj and getattr(user_obj, "boost_until", None):
        b_until = user_obj.boost_until
        if b_until.tzinfo is None:
            b_until = b_until.replace(tzinfo=timezone.utc)
        if b_until > now:
            is_boost = True

    univ_str = html.escape(campus_name(user_obj))

    age_val = getattr(profile, "age", None)
    if not age_val:
        year_num = getattr(profile, "year", None)
        if year_num and isinstance(year_num, int) and 1 <= year_num <= 6:
            age_val = 17 + year_num
        else:
            age_val = 19

    if 11 <= (age_val % 100) <= 19:
        suf = "лет"
    elif age_val % 10 == 1:
        suf = "год"
    elif age_val % 10 in (2, 3, 4):
        suf = "года"
    else:
        suf = "лет"
    age_formatted = f"{age_val} {suf}"

    # Позитивный бейдж верификации студента
    is_verified = bool(user_obj and getattr(user_obj, "email_verified", False))
    ver_badge = " 🎓" if is_verified else ""

    target_privacy = user_obj.__dict__.get("privacy") if (user_obj and hasattr(user_obj, "__dict__")) else None
    if not target_privacy and user_obj and db:
        from database.crud import get_or_create_user_privacy
        try:
            target_privacy = await get_or_create_user_privacy(db, user_obj.id)
        except Exception:
            target_privacy = None

    hide_age = getattr(target_privacy, "hide_age", False) if target_privacy else False
    hide_course = getattr(target_privacy, "hide_course", False) if target_privacy else False

    identity_parts = [f"<b>{name}</b>{ver_badge}"]
    if age_formatted and not hide_age:
        identity_parts.append(age_formatted)
    if univ_str:
        identity_parts.append(univ_str)
    if year_str and not hide_course:
        identity_parts.append(year_str)
    identity_line = ", ".join(identity_parts)

    # Верхняя плашка статуса (премиум, буст, статусная рамка)
    top_badges = []
    if is_prem:
        top_badges.append("Premium 💎")
    if is_boost:
        top_badges.append("В топе 🌪")
    if user_obj and getattr(user_obj, "equipped_frame", None):
        from bot.services.economy_service import get_frame_title
        f_title = get_frame_title(user_obj.equipped_frame)
        if f_title:
            top_badges.append(f_title)
    top_line = (" · ".join(top_badges) + "\n") if top_badges else ""

    if card_mode == ModeEnum.career:
        work_fmt = html.escape(profile.career_work_format or "Не указан")
        skills_text = html.escape(profile.career_custom_skills or "Не указаны")
        goal_text = html.escape(profile.career_goal or "Ищет интересные проекты и стажировки")

        parts = []
        if top_line:
            parts.append(top_line.strip())
        parts.append(identity_line)
        parts.append("🎯 <b>Карьера</b>")
        if major:
            parts.append(f"🏛 {major}")
        parts.append(f"💼 Формат: {work_fmt}")
        parts.append(f"⭐ {rating_str}")
        parts.append(f"\n💻 <b>Навыки и стек:</b>\n{skills_text}")
        parts.append(f"\n🎯 <b>Цель и опыт:</b>\n{goal_text}")
        if profile.career_portfolio_url:
            parts.append(f"\n🔗 <b>Портфолио / Резюме:</b>\n{html.escape(profile.career_portfolio_url)}")

        return "\n".join(parts)
    elif card_mode == ModeEnum.projects:
        role_text = html.escape(profile.project_role or "Участник команды")
        skills_text = html.escape(profile.project_skills or "Не указаны")
        bio_text = html.escape(profile.project_bio or "Ищет интересные проекты")

        parts = []
        if top_line:
            parts.append(top_line.strip())
        parts.append(identity_line)
        parts.append("💡 <b>Проекты и стартапы</b>")
        if major:
            parts.append(f"🏛 {major}")
        parts.append(f"⭐ {rating_str}")
        parts.append(f"\n🎯 <b>Роль:</b>\n{role_text}")
        parts.append(f"\n💻 <b>Стек и навыки:</b>\n{skills_text}")
        parts.append(f"\n💬 <b>О себе / Опыт:</b>\n{bio_text}")

        return "\n".join(parts)
    else:
        g_str = "Парень" if profile.gender == "male" else ("Девушка" if profile.gender == "female" else None)
        tg_str = "Девушек" if profile.target_gender == "female" else ("Парней" if profile.target_gender == "male" else ("Всех" if profile.target_gender == "all" else None))
        gender_line = f"Пол: {g_str} · Ищу: {tg_str}" if (g_str and tg_str) else (f"Пол: {g_str}" if g_str else "")

        goal_text = html.escape(getattr(profile, "goal", "") or "Не заполнено")

        tags_text = ""
        if profile.interest_ids:
            tags = [tags_map[tid] for tid in profile.interest_ids if tid in tags_map]
            tags_text = " ".join(f"#{html.escape(t.name)}" for t in tags)

        interests_parts = []
        if tags_text:
            interests_parts.append(tags_text)
        if profile.custom_interests:
            interests_parts.append(f"Свои: {html.escape(profile.custom_interests)}")
        interests_block = "\n".join(interests_parts) if interests_parts else ""

        parts = []
        if top_line:
            parts.append(top_line.strip())
        parts.append(identity_line)
        if major:
            parts.append(f"🏛 {major}")
        if gender_line:
            parts.append(f"👫 {gender_line}")
        parts.append(f"⭐ {rating_str}")
        parts.append(f"\n💬 <b>О себе:</b>\n{goal_text}")
        if interests_block:
            parts.append(f"\n🏷 <b>Интересы:</b>\n{interests_block}")

        return "\n".join(parts)


import os
from aiogram.types import FSInputFile, URLInputFile

def _get_photo_input(photo_id: Optional[str]):
    """Возвращает InputFile (FSInputFile, URLInputFile или file_id) для Telegram."""
    if not photo_id or not str(photo_id).strip() or str(photo_id).strip().lower() in ("none", "null"):
        return None
    photo_str = str(photo_id).strip()
    if photo_str.startswith("http://") or photo_str.startswith("https://"):
        return URLInputFile(photo_str)
    if (
        photo_str.startswith("/static/")
        or photo_str.startswith("static/")
        or photo_str.startswith("web/")
        or photo_str.startswith("/uploads/")
        or photo_str.startswith("uploads/")
    ):
        clean_path = photo_str.lstrip("/")
        if not clean_path.startswith("web/"):
            clean_path = os.path.join("web", clean_path)
        if os.path.exists(clean_path):
            return FSInputFile(clean_path)
        return None
    return photo_str


def _safe_media_caption(caption: str, max_len: int = 1024) -> str:
    import re
    """
    Безопасная обрезка подписи медиа для соблюдения лимита Telegram API (1024 символа).
    Гарантирует, что итоговая длина со всеми тегами и суффиксом не превысит max_len,
    а все незакрытые HTML-теги корректно закрываются.
    """
    if not caption or len(caption) <= max_len:
        return caption

    suffix = "\n<i>(анкета сокращена)</i>"
    target_len = max_len - len(suffix) - 5
    if target_len <= 10:
        return caption[:max_len]

    candidate = caption[:target_len]
    last_lt = candidate.rfind("<")
    last_gt = candidate.rfind(">")
    if last_lt > last_gt:
        candidate = candidate[:last_lt]

    tag_pattern = re.compile(r"</?([a-zA-Z0-9]+)(?:\s+[^>]*)?>")

    def get_closing_tags(text: str) -> str:
        open_tags = []
        for match in tag_pattern.finditer(text):
            full_tag = match.group(0)
            tag_name = match.group(1).lower()
            if full_tag.startswith("</"):
                if open_tags and open_tags[-1] == tag_name:
                    open_tags.pop()
                elif tag_name in open_tags:
                    open_tags.remove(tag_name)
            elif not full_tag.endswith("/>"):
                open_tags.append(tag_name)
        return "".join(f"</{t}>" for t in reversed(open_tags))

    closing = get_closing_tags(candidate)
    while len(candidate) + len(closing) + len(suffix) > max_len and len(candidate) > 10:
        candidate = candidate[:-10]
        last_lt = candidate.rfind("<")
        last_gt = candidate.rfind(">")
        if last_lt > last_gt:
            candidate = candidate[:last_lt]
        closing = get_closing_tags(candidate)

    return candidate + closing + suffix


_prepared = OrderedDict()


_reviews = OrderedDict()


@router.callback_query(F.data == "deck:review")
async def review_skipped(callback: CallbackQuery, user: User, db: AsyncSession):
    p = user.profile
    if user.mode == ModeEnum.projects or not p or not (
        p.career_is_complete if user.mode == ModeEnum.career else p.is_complete
    ):
        await callback.answer("Открой актуальную ленту из меню.", show_alert=True)
        return
    await callback.answer()
    key = (user.id, user.mode)
    if key in _reviews and monotonic() < _reviews[key][0]:
        return
    _reviews[key] = (monotonic() + 1800, set())
    _reviews.move_to_end(key)
    if len(_reviews) > 1024:
        _reviews.popitem(last=False)
    try:
        await callback.message.delete()
    except Exception:
        pass
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


async def _deck_candidate(db, user, hints):
    key = (user.id, user.mode)
    review = _reviews.get(key)
    if not review or monotonic() >= review[0]:
        _reviews.pop(key, None)
        return await get_next_profile(db, viewer_id=user.id, mode=user.mode, prepared=hints), False
    seen = review[1]
    profile = await get_next_profile(db, viewer_id=user.id, mode=user.mode,
                                     skipped_only=True, exclude_ids=seen.copy())
    if profile:
        seen.add(profile.user_id)
    else:
        _reviews.pop(key, None)
    return profile, True


async def send_next_card(
    bot,
    chat_id: int,
    user: User,
    db: AsyncSession,
) -> None:
    """Получить и отправить следующую единичную анкету пользователя."""
    if user.mode == ModeEnum.projects:
        projects = await get_projects_feed(db, viewer_user_id=user.id, limit=1)
        if not projects:
            from aiogram.utils.keyboard import InlineKeyboardBuilder
            b = InlineKeyboardBuilder()
            b.button(text="➕ Создать свой проект", callback_data="projects:create")
            b.button(text="📂 Мои проекты", callback_data="projects:my")
            b.button(text="🏠 Главное меню", callback_data="settings:main_menu")
            b.adjust(1)
            await bot.send_message(
                chat_id,
                "🔍 <b>В ленте проектов сейчас нет новых предложений</b>\n\n"
                "Ты просмотрел все доступные проекты или пока нет новых публикаций.\n"
                "Опубликуй свой стартап или проект, чтобы собрать команду единомышленников! 🚀",
                parse_mode="HTML",
                reply_markup=b.as_markup(),
            )
            return

        project = projects[0]
        caption = _build_project_caption(project)
        kb = project_swipe_card_keyboard(project.id)
        media_caption = _safe_media_caption(caption)

        photo_input = _get_photo_input(project.cover_url)
        if photo_input:
            try:
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=photo_input,
                    caption=media_caption,
                    parse_mode="HTML",
                    reply_markup=kb,
                )
                return
            except STOP_FALLBACK:
                raise
            except Exception as pe:
                logger.warning(f"send_photo failed for project {project.id}: {pe}")

        await bot.send_message(
            chat_id=chat_id,
            text=caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    key = (user.id, user.mode)
    hints = _prepared.pop(key, [])
    profile, reviewing = await _deck_candidate(db, user, hints)
    if hints:
        _prepared[key] = hints
        if len(_prepared) > 1024:
            _prepared.popitem(last=False)

    if not profile:
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        b = InlineKeyboardBuilder()
        b.button(text="⚙️ Изменить фильтры поиска", callback_data="settings:filters")
        if reviewing:
            b.button(text="🔍 Вернуться в ленту", callback_data="top:swipe_next")
        else:
            b.button(text="↩️ Посмотреть пропущенные", callback_data="deck:review")
        b.button(text="🤝 Пригласить друга", callback_data="settings:ref_link")
        b.button(text="💡 Смотреть проекты", callback_data="preview:projects:0")
        b.button(text="🏠 Главное меню", callback_data="settings:main_menu")
        b.adjust(1)
        await bot.send_message(
            chat_id,
            "Все пропущенные анкеты по этим фильтрам просмотрены." if reviewing else
            "🔍 <b>Новых анкет по твоим фильтрам пока нет</b>\n\n"
            "Загляни позже, расширь поиск или посмотри пропущенные анкеты. "
            "В обычной ленте они не пойдут по кругу.",
            parse_mode="HTML",
            reply_markup=b.as_markup(),
        )
        return

    async def delivered():
        if reviewing:
            return
        from database.feed_rank import record_delivery
        try:
            await record_delivery(db, user.id, user.mode or ModeEnum.dating, [profile.user_id])
        except Exception:
            # A stats write must never trigger Telegram's photo/text fallback.
            logger.warning("Could not record deck delivery")
            try:
                await db.rollback()
            except Exception:
                logger.warning("Deck delivery rollback failed")

    # Загружаем теги интересов
    tags_map: dict[int, InterestTag] = {}
    if profile.interest_ids:
        result = await db.execute(
            select(InterestTag).where(InterestTag.id.in_(profile.interest_ids))
        )
        for tag in result.scalars().all():
            tags_map[tag.id] = tag

    # Проверяем, есть ли активный входящий лайк или суперлайк от этого студента к пользователю
    # Показываем бейдж только если входящий лайк еще НЕ был пропущен смотрящим
    viewer_swipe_time = await db.scalar(
        select(Swipe.created_at).where(
            Swipe.from_user_id == user.id,
            Swipe.to_user_id == profile.user_id,
            or_(Swipe.mode == user.mode, Swipe.mode.is_(None)),
        ).order_by(Swipe.created_at.desc()).limit(1)
    )
    incoming_row = (await db.execute(
        select(Swipe.action, Swipe.created_at).where(
            Swipe.from_user_id == profile.user_id,
            Swipe.to_user_id == user.id,
            or_(Swipe.mode == user.mode, Swipe.mode.is_(None)),
            Swipe.action.in_([SwipeAction.superlike, SwipeAction.like]),
        ).order_by(Swipe.created_at.desc()).limit(1)
    )).first()

    badge = ""
    if incoming_row:
        inc_action, inc_time = incoming_row
        if viewer_swipe_time is None or inc_time > viewer_swipe_time:
            if inc_action == SwipeAction.superlike:
                badge = "⭐️ <b>Пользователь поставил(а) тебе суперлайк!</b>\n\n"
            elif inc_action == SwipeAction.like:
                badge = "❤️ <b>Пользователь поставил(а) тебе лайк!</b>\n\n"

    cand_user = profile.__dict__.get("user") if hasattr(profile, "__dict__") else None
    base_caption = await _build_profile_caption(
        profile, tags_map, user=cand_user, mode=user.mode, db=db
    )
    caption = f"{badge}{base_caption}"

    if user.mode == ModeEnum.career:
        photo_id = profile.career_avatar_file_id or profile.avatar_file_id
        kb = career_swipe_card_keyboard(
            profile.user_id,
            portfolio_url=profile.career_portfolio_url,
            superlikes_count=user.superlike_balance,
        )
    else:
        photo_id = profile.avatar_file_id
        kb = swipe_card_keyboard(profile.user_id, superlikes_count=user.superlike_balance)

    from aiogram.types import InputMediaPhoto, InputMediaVideo

    # Формируем список медиа (до 3 фото и 1 видео)
    if user.mode == ModeEnum.career:
        if profile.career_avatar_file_id:
            photos = [profile.career_avatar_file_id]
        else:
            photos = list(profile.photos) if profile.photos else ([profile.avatar_file_id] if profile.avatar_file_id else [])
        video_id = None
    else:
        photos = list(profile.photos) if profile.photos else ([profile.avatar_file_id] if profile.avatar_file_id else [])
        video_id = profile.video_file_id

    # Ограничиваем до 3 фото
    photos = photos[:3]

    # Если фото нет и нет видео — используем брендовую 3D-заглушку
    if not photos and not video_id:
        photos = [DEFAULT_FALLBACK_AVATAR_PATH]

    # Скрытие приватных фото до взаимного мэтча
    from database.crud import get_or_create_user_privacy
    cand_privacy = getattr(cand_user, "__dict__", {}).get("privacy")
    if cand_privacy is None:
        cand_privacy = await get_or_create_user_privacy(db, profile.user_id)
    priv_photos = set(cand_privacy.private_photos or [])
    if priv_photos and len(photos) > 1:
        has_match = bool(await get_match_between_users(db, user.id, profile.user_id, mode=user.mode))
        if not has_match:
            main_photo = photos[0]
            other_photos = [p for p in photos[1:] if p not in priv_photos]
            photos = [main_photo] + other_photos

    # Если медиа больше одного — отправляем медиагруппу (альбом)
    total_media_count = len(photos) + (1 if video_id else 0)

    media_caption = _safe_media_caption(caption)

    if total_media_count > 1:
        media_group = []
        is_first = True
        for p_id in photos:
            p_input = _get_photo_input(p_id)
            if p_input:
                if is_first:
                    media_group.append(InputMediaPhoto(media=p_input, caption=media_caption, parse_mode="HTML"))
                    is_first = False
                else:
                    media_group.append(InputMediaPhoto(media=p_input))

        if video_id:
            v_input = _get_photo_input(video_id)
            if v_input:
                if is_first:
                    media_group.append(InputMediaVideo(media=v_input, caption=media_caption, parse_mode="HTML"))
                    is_first = False
                else:
                    media_group.append(InputMediaVideo(media=v_input))

        if media_group:
            try:
                await bot.send_media_group(chat_id=chat_id, media=media_group)
                await bot.send_message(
                    chat_id=chat_id,
                    text="👇 <b>Твой выбор:</b>",
                    parse_mode="HTML",
                    reply_markup=kb,
                )
                await delivered()
                return
            except STOP_FALLBACK:
                raise
            except Exception as me:
                logger.warning(f"send_media_group failed: {me}, fallback to single photo")

    # Если одно фото или fallback
    if photos:
        p_input = _get_photo_input(photos[0])
        if p_input:
            try:
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=p_input,
                    caption=media_caption,
                    parse_mode="HTML",
                    reply_markup=kb,
                )
                await delivered()
                return
            except STOP_FALLBACK:
                raise
            except Exception as pe:
                logger.warning(f"send_photo failed with input {p_input}: {pe}")

    if video_id:
        v_input = _get_photo_input(video_id)
        if v_input:
            try:
                await bot.send_video(
                    chat_id=chat_id,
                    video=v_input,
                    caption=media_caption,
                    parse_mode="HTML",
                    reply_markup=kb,
                )
                await delivered()
                return
            except STOP_FALLBACK:
                raise
            except Exception as ve:
                logger.warning(f"send_video failed: {ve}")

    await bot.send_message(
        chat_id=chat_id,
        text=caption,
        parse_mode="HTML",
        reply_markup=kb,
    )
    await delivered()


async def show_mode_preview(message: Message, user: User, db: AsyncSession, mode: ModeEnum, offset: int = 0):
    """До заполнения отдельного профиля показываем предложения, но не отправляем отклики."""
    if not user.consent_given or not user.profile or not user.profile.is_complete:
        await message.answer("Сначала заполни основную анкету. Продолжить — /start.")
        return
    kb = InlineKeyboardBuilder()
    if mode == ModeEnum.projects:
        projects = await get_projects_feed(db, viewer_user_id=user.id, offset=offset, limit=4)
        parts = ["💡 <b>Проекты студентов</b>"]
        for project in projects[:3]:
            title = html.escape(project.title[:80])
            pitch = html.escape((project.pitch or "")[:180])
            parts.append(f"<b>{title}</b>\n{pitch}")
        if not projects:
            parts.append("Новых проектов пока нет. Можно создать свой.")
        if len(projects) > 3:
            kb.button(text="Ещё проекты →", callback_data=f"preview:projects:{offset + 3}")
        parts.append("Чтобы присоединиться к команде, добавь роль и навыки.")
        kb.button(text="💡 Заполнить проектный профиль", callback_data="settings:edit_project_profile")
        kb.button(text="➕ Создать свой проект", callback_data="projects:create")
    else:
        parts = ["🎯 <b>Карьера</b>", "Вакансии и стажировки можно смотреть уже сейчас. "
                 "Чтобы искать людей по навыкам, заполни карьерный профиль."]
        kb.button(text="💼 Смотреть вакансии", callback_data="vswipe:next")
        kb.button(text="🎯 Заполнить карьерный профиль", callback_data="settings:edit_career_profile")
    kb.adjust(1)
    await message.answer("\n\n".join(parts), parse_mode="HTML", reply_markup=kb.as_markup(),
                         disable_web_page_preview=True)


@router.callback_query(F.data.regexp(r"^preview:projects:[0-9]{1,7}$"))
async def preview_projects(callback: CallbackQuery, user: User, db: AsyncSession):
    await callback.answer()
    offset = int(callback.data.rsplit(":", 1)[1])
    await show_mode_preview(callback.message, user, db, ModeEnum.projects, offset)


@router.message(StateFilter("*"), F.text.in_({"🔍 Смотреть анкеты", "Смотреть анкеты", "🏆 Свайп анкет", "🔥 Смотреть анкеты", "🔥 Свайп анкет"}))
async def start_swiping(message: Message, user: User, db: AsyncSession, state: FSMContext = None):
    if state:
        await state.clear()

    if user.mode == ModeEnum.projects and (not user.profile or not user.profile.project_is_complete):
        await show_mode_preview(message, user, db, ModeEnum.projects)
        return
    if user.mode == ModeEnum.career and (not user.profile or not user.profile.career_is_complete):
        await show_mode_preview(message, user, db, ModeEnum.career)
        return
    if user.mode not in (ModeEnum.projects, ModeEnum.career) and (not user.profile or not user.profile.is_complete):
        await message.answer("Сначала заполни анкету. Продолжить — /start.")
        return

    _reviews.pop((user.id, user.mode), None)
    await send_next_card(message.bot, message.chat.id, user, db)



@router.callback_query(F.data == "top:swipe_next")
async def callback_swipe_next(callback: CallbackQuery, user: User, db: AsyncSession):
    await callback.answer()
    try:
        await callback.message.delete()
    except Exception:
        pass
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


@router.callback_query(F.data == "settings:main_menu")
async def show_main_menu_callback(callback: CallbackQuery, state: FSMContext = None):
    """Возврат в главное меню бота из инлайн-кнопок."""
    if state:
        await state.clear()
    await callback.answer()
    try:
        await callback.message.delete()
    except Exception:
        pass
    await callback.message.answer(
        "📋 <b>Главное меню:</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.callback_query(F.data.startswith("profile:open:"))
async def open_user_profile(callback: CallbackQuery, user: User, db: AsyncSession, state: FSMContext = None):
    """Открыть анкету выбранного студента из Зала славы или мэтча."""
    if state:
        await state.clear()
    answered = False
    try:
        target_id = int(callback.data.split(":")[2])
        target = await get_user(db, target_id)
        if not target or not target.is_active or not target.profile or not target.profile.is_visible:
            await callback.answer("Анкета пользователя не найдена или скрыта.", show_alert=True)
            answered = True
            return

        await callback.answer()
        answered = True

        tags_map = {}
        if target.profile.interest_ids:
            result = await db.execute(
                select(InterestTag).where(InterestTag.id.in_(target.profile.interest_ids))
            )
            for tag in result.scalars().all():
                tags_map[tag.id] = tag

        caption = await _build_profile_caption(target.profile, tags_map, user=target, db=db)
        reply_kb = swipe_card_keyboard(target.id, superlikes_count=user.superlike_balance)
        media_caption = _safe_media_caption(caption)

        photo_input = _get_photo_input(target.profile.avatar_file_id)
        if photo_input:
            try:
                await callback.bot.send_photo(
                    chat_id=callback.message.chat.id,
                    photo=photo_input,
                    caption=media_caption,
                    parse_mode="HTML",
                    reply_markup=reply_kb,
                )
                return
            except STOP_FALLBACK:
                raise
            except Exception as pe:
                logger.warning(f"send_photo failed: {pe}, trying fallback send_message")

        try:
            await callback.bot.send_message(
                chat_id=callback.message.chat.id,
                text=caption,
                parse_mode="HTML",
                reply_markup=reply_kb,
            )
        except Exception:
            clean_text = caption.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
            await callback.bot.send_message(
                chat_id=callback.message.chat.id,
                text=clean_text,
                reply_markup=reply_kb,
            )
    except Exception as e:
        logger.error(f"Error opening profile: {e}", exc_info=True)
        if not answered:
            try:
                await callback.answer("Не удалось открыть анкету.", show_alert=True)
            except Exception:
                pass


@router.callback_query(F.data == "none")
async def dummy_callback(callback: CallbackQuery):
    await callback.answer("У этого пользователя не указан публичный @username в Telegram.", show_alert=True)


@router.callback_query(F.data == "match:list")
@router.callback_query(F.data.startswith("match:list:page:"))
@router.message(StateFilter("*"), F.text.in_({"🫂 Мои мэтчи", "💘 Мои мэтчи", "Мои мэтчи", "/matches"}))
async def show_my_matches(event: Message | CallbackQuery, user: User, db: AsyncSession, state: FSMContext = None):
    if state:
        await state.clear()

    target_chat_id = event.message.chat.id if isinstance(event, CallbackQuery) else event.chat.id
    bot = event.bot

    page = 1
    if isinstance(event, CallbackQuery):
        if event.data and event.data.startswith("match:list:page:"):
            try:
                page = max(1, int(event.data.split(":")[3]))
            except (IndexError, ValueError):
                page = 1
        await event.answer()
        try:
            await event.message.delete()
        except Exception:
            pass

    try:
        from database.crud import get_user_matches
        cur_mode = user.mode if hasattr(user, "mode") and user.mode else ModeEnum.dating
        matches = await get_user_matches(db, user.id, mode=cur_mode)

        if not matches:
            if cur_mode == ModeEnum.career:
                empty_text = (
                    "💼 <b>У тебя пока нет деловых контактов</b>\n\n"
                    "Смотри резюме и карьерные анкеты в разделе <b>«🔍 Смотреть анкеты»</b> — контакты появятся совсем скоро! 🔥"
                )
            elif cur_mode == ModeEnum.projects:
                empty_text = (
                    "💡 <b>У тебя пока нет проектных контактов</b>\n\n"
                    "Смотри проекты и команды в разделе <b>«🔍 Смотреть анкеты»</b> — контакты появятся совсем скоро! 🚀"
                )
            else:
                empty_text = (
                    "🫂 <b>У тебя пока нет мэтчей</b>\n\n"
                    "Продолжай смотреть анкеты в разделе <b>«🔍 Смотреть анкеты»</b> — взаимная симпатия появится совсем скоро! 🔥"
                )
            await bot.send_message(
                chat_id=target_chat_id,
                text=empty_text,
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
            return

        per_page = 10
        total_matches = len(matches)
        total_pages = max(1, (total_matches + per_page - 1) // per_page)
        page = min(max(1, page), total_pages)
        start_idx = (page - 1) * per_page
        page_matches = matches[start_idx : start_idx + per_page]

        lines = []
        builder = InlineKeyboardBuilder()

        for idx, (m, partner) in enumerate(page_matches, start=start_idx + 1):
            raw_name = partner.profile.name if (partner.profile and partner.profile.name) else "Студент"
            p_name = html.escape(raw_name)
            p_year = f"{partner.profile.year} курс" if (partner.profile and partner.profile.year) else ""
            date_str = m.created_at.strftime("%d.%m") if m.created_at else ""

            ver_badge = " 🎓" if getattr(partner, "email_verified", False) else ""
            prem_badge = " 💎" if getattr(partner, "is_premium", False) else ""

            proj_badge = ""
            if getattr(m, "project", None) and m.project.title:
                p_title = html.escape(m.project.title)
                proj_badge = f"\n   └ 💡 Проект: <i>«{p_title}»</i>"

            if m.is_tg_unlocked:
                if partner.tg_username:
                    clean_username = partner.tg_username.lstrip("@").strip()
                    p_contact = f"@{html.escape(clean_username)}"
                else:
                    clean_username = ""
                    p_contact = "(нет username)"
            else:
                p_contact = "🔒 Telegram скрыт"
                clean_username = ""

            lines.append(f"{idx}. <b>{p_name}</b>{ver_badge}{prem_badge} ({p_year}) — <b>{p_contact}</b> <i>({date_str})</i>{proj_badge}")

            # Кнопка просмотра анкеты
            button_label = raw_name if len(raw_name) <= 12 else raw_name[:11] + "…"
            builder.button(text=f"👤 {button_label}", callback_data=f"match:view:{partner.id}")

            # Кнопка перехода в диалог
            if m.is_tg_unlocked and clean_username and not any(ch.isspace() for ch in clean_username):
                builder.button(text="💬 В Telegram", url=f"https://t.me/{clean_username}")
            else:
                chat_url = f"{settings.webapp_url}?startapp=chat_{m.id}"
                builder.button(text="💬 Чат", web_app=WebAppInfo(url=chat_url))

        row_widths = [2] * len(page_matches)

        if total_pages > 1:
            nav_count = 0
            if page > 1:
                builder.button(text="◀️ Назад", callback_data=f"match:list:page:{page - 1}")
                nav_count += 1
            builder.button(text=f"Стр. {page}/{total_pages}", callback_data="match:noop")
            nav_count += 1
            if page < total_pages:
                builder.button(text="Вперёд ▶️", callback_data=f"match:list:page:{page + 1}")
                nav_count += 1
            row_widths.append(nav_count)

        builder.button(text="🔍 Искать новые анкеты", callback_data="top:swipe_next")
        row_widths.append(1)
        builder.adjust(*row_widths)

        page_suffix = f" · стр. {page}/{total_pages}" if total_pages > 1 else ""
        if cur_mode == ModeEnum.career:
            header_text = f"💼 <b>Твои деловые контакты ({total_matches}{page_suffix}):</b>\n\n"
        elif cur_mode == ModeEnum.projects:
            header_text = f"💡 <b>Команды проектов ({total_matches}{page_suffix}):</b>\n\n"
        else:
            header_text = f"🫂 <b>Твои взаимные мэтчи ({total_matches}{page_suffix}):</b>\n\n"

        text = (
            header_text +
            "\n".join(lines) +
            "\n\nНажми <b>👤 {Имя}</b>, чтобы открыть анкету, или <b>💬 Чат</b>, чтобы перейти к общению!"
        )

        await bot.send_message(chat_id=target_chat_id, text=text, parse_mode="HTML", reply_markup=builder.as_markup())
    except Exception as e:
        logger.error(f"Error in show_my_matches for user {user.id}: {e}", exc_info=True)
        await bot.send_message(
            chat_id=target_chat_id,
            text="⚠️ Не удалось загрузить список мэтчей. Пожалуйста, попробуйте ещё раз через несколько секунд.",
            reply_markup=main_menu_keyboard(),
        )


@router.callback_query(F.data == "match:noop")
async def match_noop_callback(callback: CallbackQuery):
    await callback.answer()


@router.callback_query(F.data.startswith("match:view:"))
async def view_match_profile(callback: CallbackQuery, user: User, db: AsyncSession):
    """Открытие полной анкеты пользователя из списка мэтчей."""
    try:
        partner_id = int(callback.data.split(":")[2])
    except (IndexError, ValueError):
        await callback.answer("Ошибка открытия анкеты.", show_alert=True)
        return

    answered = False
    try:
        m = await get_match_between_users(db, user.id, partner_id)
        if not m:
            await callback.answer("Мэтч не найден.", show_alert=True)
            answered = True
            return

        partner = await get_user(db, partner_id)
        if not partner or not partner.is_active or not partner.profile:
            await callback.answer("Анкета больше не найдена или была удалена.", show_alert=True)
            answered = True
            return

        await callback.answer()
        answered = True

        # Загружаем интересы
        tags_map = {}
        if partner.profile.interest_ids:
            try:
                result = await db.execute(
                    select(InterestTag).where(InterestTag.id.in_(partner.profile.interest_ids))
                )
                for tag in result.scalars().all():
                    tags_map[tag.id] = tag
            except Exception:
                pass

        caption = await _build_profile_caption(partner.profile, tags_map, user=partner, mode=partner.mode, db=db)
        full_caption = f"🫂 <b>Анкета твоего мэтча:</b>\n\n" + caption
        media_caption = _safe_media_caption(full_caption)

        # Клавиатура просмотра анкеты мэтча
        builder = InlineKeyboardBuilder()
        if m and m.is_tg_unlocked and partner.tg_username:
            clean_username = partner.tg_username.lstrip("@").strip()
            if clean_username and not any(ch.isspace() for ch in clean_username):
                builder.button(text=f"✈️ Написать в Telegram (@{clean_username})", url=f"https://t.me/{clean_username}")
            else:
                chat_url = f"{settings.webapp_url}?startapp=chat_{m.id}"
                builder.button(text="💬 Открыть чат в приложении", web_app=WebAppInfo(url=chat_url))
        else:
            chat_url = f"{settings.webapp_url}?startapp=chat_{m.id}" if m else settings.webapp_url
            builder.button(text="💬 Открыть чат в приложении", web_app=WebAppInfo(url=chat_url))

        if partner.mode == ModeEnum.career and partner.profile.career_portfolio_url:
            p_url = partner.profile.career_portfolio_url.strip()
            if _is_valid_http_url(p_url):
                builder.button(text="💼 Портфолио / Резюме", url=p_url)

        builder.button(
            text=f"⭐ Подарить +1 к рейтингу ({user.superlike_balance} ⭐️)",
            callback_data=f"gift:rating:{partner.id}",
        )
        builder.button(text="🔙 Назад к списку мэтчей", callback_data="match:list")
        builder.adjust(1)
        reply_kb = builder.as_markup()

        try:
            await callback.message.delete()
        except Exception:
            pass

        # Отправляем фото, если есть
        if partner.mode == ModeEnum.career:
            if partner.profile.career_avatar_file_id:
                photos = [partner.profile.career_avatar_file_id]
            else:
                photos = list(partner.profile.photos) if partner.profile.photos else ([partner.profile.avatar_file_id] if partner.profile.avatar_file_id else [])
        else:
            photos = list(partner.profile.photos) if partner.profile.photos else ([partner.profile.avatar_file_id] if partner.profile.avatar_file_id else [])
        photos = photos[:3]
        if not photos:
            photos = [DEFAULT_FALLBACK_AVATAR_PATH]

        photo_input = _get_photo_input(photos[0]) if photos else None
        if photo_input:
            try:
                await callback.bot.send_photo(
                    chat_id=callback.message.chat.id,
                    photo=photo_input,
                    caption=media_caption,
                    parse_mode="HTML",
                    reply_markup=reply_kb,
                )
                return
            except Exception as pe:
                logger.warning(f"Failed to send match profile photo: {pe}")

        await callback.bot.send_message(
            chat_id=callback.message.chat.id,
            text=full_caption,
            parse_mode="HTML",
            reply_markup=reply_kb,
        )
    except Exception as e:
        logger.error(f"Error viewing match profile {partner_id}: {e}", exc_info=True)
        if not answered:
            try:
                await callback.answer("Ошибка при загрузке анкеты.", show_alert=True)
            except Exception:
                pass


@router.callback_query(F.data.startswith("gift:rating:"))
async def handle_gift_rating(callback: CallbackQuery, user: User, db: AsyncSession):
    """Отправка 1 балла рейтинга из суперлайков пользователю."""
    try:
        target_id = int(callback.data.split(":")[2])
    except (IndexError, ValueError):
        await callback.answer("Ошибка отправки рейтинга.", show_alert=True)
        return

    if target_id == user.id:
        await callback.answer("Нельзя отправить рейтинг самому себе.", show_alert=True)
        return

    from bot.keyboards.swipe import buy_superlike_keyboard
    from bot.utils.dynamic_settings import get_payment_products_catalog, get_dynamic_pricing

    # Проверяем баланс суперлайков
    if (user.superlike_balance or 0) <= 0:
        await callback.answer("У тебя закончились суперлайки ⭐️", show_alert=True)
        catalog = await get_payment_products_catalog()
        pricing = await get_dynamic_pricing()
        await callback.message.answer(
            "💡 <b>Закончились суперлайки?</b>\n\n"
            "Суперлайки пополняются ежедневно, либо ты можешь приобрести дополнительный пакет:",
            parse_mode="HTML",
            reply_markup=buy_superlike_keyboard(catalog=catalog, pricing=pricing),
        )
        return

    result = await transfer_superlike_rating(db, user.id, target_id)
    if not result.get("success"):
        error = result.get("error")
        if error == "insufficient_balance":
            await callback.answer("У тебя закончились суперлайки ⭐️", show_alert=True)
            catalog = await get_payment_products_catalog()
            pricing = await get_dynamic_pricing()
            await callback.message.answer(
                "💡 <b>Закончились суперлайки?</b>\n\n"
                "Суперлайки пополняются ежедневно, либо ты можешь приобрести дополнительный пакет:",
                parse_mode="HTML",
                reply_markup=buy_superlike_keyboard(catalog=catalog, pricing=pricing),
            )
        else:
            await callback.answer("Не удалось отправить рейтинг.", show_alert=True)
        return

    target_name = result.get("target_name") or "пользователю"
    rem_balance = result.get("remaining_superlikes", 0)
    new_rating = result.get("new_target_rating", 0.0)

    # Всплывающий алерт для отправителя
    await callback.answer(
        f"⭐ Ты подарил 1 балл рейтинга {target_name}!\n"
        f"Рейтинг стал: {new_rating:.0f} б.\n"
        f"Твой баланс: {rem_balance} ⭐️",
        show_alert=True,
    )

    # Отправляем уведомление получателю в боте
    sender_name = user.profile.name if (user.profile and user.profile.name) else "Студент"
    try:
        await callback.bot.send_message(
            chat_id=target_id,
            text=f"⭐ <b>{html.escape(sender_name)}</b> отправил(а) тебе суперлайк (+1 к рейтингу)!",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning(f"Failed to notify target user {target_id} of rating gift: {e}")

    # Обновляем кнопку с новым балансом суперлайков на текущем сообщении
    try:
        partner = await get_user(db, target_id)
        if partner:
            m = await get_match_between_users(db, user.id, partner.id)
            builder = InlineKeyboardBuilder()
            if m and m.is_tg_unlocked and partner.tg_username:
                clean_username = partner.tg_username.lstrip("@")
                builder.button(text=f"✈️ Написать в Telegram (@{clean_username})", url=f"https://t.me/{clean_username}")
            else:
                chat_url = f"{settings.webapp_url}?startapp=chat_{m.id}" if m else settings.webapp_url
                builder.button(text="💬 Открыть чат в приложении", web_app=WebAppInfo(url=chat_url))
            if partner.mode == ModeEnum.career and partner.profile and partner.profile.career_portfolio_url:
                p_url = partner.profile.career_portfolio_url.strip()
                if _is_valid_http_url(p_url):
                    builder.button(text="💼 Портфолио / Резюме", url=p_url)
            builder.button(
                text=f"⭐ Подарить +1 к рейтингу ({rem_balance} ⭐️)",
                callback_data=f"gift:rating:{partner.id}",
            )
            builder.button(text="🔙 Назад к списку мэтчей", callback_data="match:list")
            builder.adjust(1)
            await callback.message.edit_reply_markup(reply_markup=builder.as_markup())
    except Exception as e:
        logger.debug(f"Failed to edit markup after gifting rating: {e}")


@router.callback_query(F.data == "profile:incoming_likes")
@router.message(StateFilter("*"), F.text.in_({"💌 Кто меня лайкнул", "Кто меня лайкнул", "/likes"}))
async def show_incoming_likes_entry(event: Message | CallbackQuery, user: User, db: AsyncSession, state: FSMContext = None):
    """Просмотр входящих симпатий для Премиум-пользователей / Пейволл для обычных."""
    if state:
        await state.clear()

    from database.crud import get_incoming_likes, get_incoming_likes_count

    pending_count = await get_incoming_likes_count(db, user.id, mode=user.mode)
    is_prem = user.is_premium

    if not is_prem:
        # Paywall для пользователей без подписки
        text = (
            f"💌 <b>Кто меня лайкнул?</b>\n\n"
            f"У тебя <b>{pending_count}</b> непросмотренных симпатий! 🔥\n\n"
            f"👑 <b>Преимущества Премиум-профиля:</b>\n"
            f"• 💌 <b>Просмотр всех, кто тебя лайкнул</b> — сразу отвечай взаимностью без ожидания!\n"
            f"• 🚀 <b>Приоритет №1 в ленте свайпов</b> — твоя анкета показывается первой\n"
            f"• 💎 <b>Статусный бейдж [Премиум]</b> в профиле и Зале славы\n"
            f"• ⭐️ <b>+10 Суперлайков</b> на баланс\n"
            f"• 🌪 <b>Постоянный буст анкеты</b>\n\n"
            f"Оформи Премиум прямо сейчас:"
        )
        builder = InlineKeyboardBuilder()
        builder.button(text="💎 Оформить Премиум", callback_data="buy:premium_1m")
        builder.button(text="🔙 Назад к анкетам", callback_data="top:swipe_next")
        builder.adjust(1)

        if isinstance(event, CallbackQuery):
            await event.answer()
            await event.message.answer(text, parse_mode="HTML", reply_markup=builder.as_markup())
        else:
            await event.answer(text, parse_mode="HTML", reply_markup=builder.as_markup())
        return

    likes = await get_incoming_likes(db, user.id, limit=1, mode=user.mode)
    if not likes:
        empty_text = (
            "💌 <b>Входящие симпатии</b>\n\n"
            "У тебя пока нет новых непросмотренных лайков.\n"
            "Твоя анкета показывается в топе с приоритетом 💎 — скоро здесь появятся новые взаимные симпатии!"
        )
        builder = InlineKeyboardBuilder()
        builder.button(text="🔍 Смотреть анкеты", callback_data="top:swipe_next")
        if isinstance(event, CallbackQuery):
            await event.answer()
            await event.message.answer(empty_text, parse_mode="HTML", reply_markup=builder.as_markup())
        else:
            await event.answer(empty_text, parse_mode="HTML", reply_markup=builder.as_markup())
        return

    like = likes[0]
    candidate = like.from_user
    cand_profile = candidate.profile
    if not cand_profile:
        if isinstance(event, CallbackQuery):
            await event.answer("Анкета больше не найдена.", show_alert=True)
        return

    tags_map = {}
    if cand_profile.interest_ids:
        try:
            res = await db.execute(select(InterestTag).where(InterestTag.id.in_(cand_profile.interest_ids)))
            for t in res.scalars().all():
                tags_map[t.id] = t
        except Exception:
            pass

    like_mode_val = (like.mode.value if like.mode else user.mode.value)
    card_mode_enum = like.mode or user.mode
    card_text = await _build_profile_caption(cand_profile, tags_map, user=candidate, mode=card_mode_enum, db=db)
    action_label = "⭐️ <b>Поставил(а) суперлайк</b>" if like.action == SwipeAction.superlike else "❤️ <b>Поставил(а) лайк</b>"
    comment_block = f"\n\n💌 <i>«{html.escape(like.comment)}»</i>" if like.comment else ""

    header = f"<b>Входящая симпатия (всего {pending_count}):</b>\n{action_label}{comment_block}\n\n"
    full_text = header + card_text
    media_full_text = _safe_media_caption(full_text)

    portfolio_url = cand_profile.career_portfolio_url if card_mode_enum == ModeEnum.career else None
    kb = incoming_like_keyboard(from_user_id=candidate.id, portfolio_url=portfolio_url, mode=like_mode_val)

    target_chat_id = event.message.chat.id if isinstance(event, CallbackQuery) else event.chat.id
    if isinstance(event, CallbackQuery):
        await event.answer()

    if candidate.mode == ModeEnum.career:
        if cand_profile.career_avatar_file_id:
            photos = [cand_profile.career_avatar_file_id]
        else:
            photos = list(cand_profile.photos) if cand_profile.photos else ([cand_profile.avatar_file_id] if cand_profile.avatar_file_id else [])
    else:
        photos = list(cand_profile.photos) if cand_profile.photos else ([cand_profile.avatar_file_id] if cand_profile.avatar_file_id else [])
    photos = photos[:3]
    if not photos:
        photos = [DEFAULT_FALLBACK_AVATAR_PATH]

    photo_input = _get_photo_input(photos[0]) if photos else None
    if photo_input:
        try:
            await event.bot.send_photo(chat_id=target_chat_id, photo=photo_input, caption=media_full_text, parse_mode="HTML", reply_markup=kb)
            return
        except Exception as e:
            logger.warning(f"Failed to send incoming like photo: {e}")

    await event.bot.send_message(chat_id=target_chat_id, text=full_text, parse_mode="HTML", reply_markup=kb)


HOW_TO_TOP_TEXT = """🏆 <b>Как попасть в топ Зала славы</b>

1) 💼 Участие в кейс-чемпионате / хакатоне — <b>+25 баллов</b>
2) 🥉 Призовое место (3-е место) — <b>+50 баллов</b>
3) 🥈 Призовое место (2-е место) — <b>+75 баллов</b>
4) 🥇 Победа (1-е место) — <b>+100 баллов</b>
5) 🤝 Участие в волонтёрском проекте — <b>+20 баллов</b>
6) 👔 Прохождение стажировки — <b>+60 баллов</b>
7) 🏛 Посещение проф. форума / конференции — <b>+15 баллов</b>
8) 🎤 Выступление на форуме / конференции — <b>+40 баллов</b>

📌 <i>Подтвердить достижения можно в профиле: ⚙️ Настройки → 🏆 Мои достижения</i>"""


@router.callback_query(F.data == "top:how_to")
async def show_how_to_top(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer(HOW_TO_TOP_TEXT, parse_mode="HTML")


async def _deliver_like(bot, sender_id, target_id, mode, action, letter=None):
    from database.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        sender = await get_user(db, sender_id)
        if not sender or not sender.is_active or sender.mode != mode:
            return
        if await get_match_between_users(db, sender_id, target_id, mode=mode):
            return
        await send_like_notification(bot=bot, from_user=sender, target_user_id=target_id,
                                     action=action, db=db, letter_text=letter)


async def _clear_card(message):
    try:
        await message.delete()
    except Exception:
        await message.edit_reply_markup(reply_markup=None)


async def _ack(callback):
    # Start the acknowledgement now without blocking on Telegram's response.
    spawn(callback.answer, limited=False)
    await asyncio.sleep(0)


async def send_like_notification(
    bot,
    target_user_id: int,
    from_user: User,
    action: SwipeAction,
    letter_text: Optional[str] = None,
    db: Optional[AsyncSession] = None,
) -> None:
    """
    Отправляет пользователю target_user_id интерактивную карточку
    пользователя from_user с кнопками «❤️ Ответить взаимностью» и «⏭ Пропустить».
    """
    if not from_user or not from_user.profile:
        return

    profile = from_user.profile
    mode = from_user.mode or ModeEnum.dating

    # Загружаем теги интересов
    tags_map: dict[int, InterestTag] = {}
    if profile.interest_ids and db:
        try:
            result = await db.execute(
                select(InterestTag).where(InterestTag.id.in_(profile.interest_ids))
            )
            for tag in result.scalars().all():
                tags_map[tag.id] = tag
        except Exception:
            pass

    body_caption = await _build_profile_caption(profile, tags_map, user=from_user, mode=mode, db=db)

    if action == SwipeAction.superlike:
        header = (
            "⭐ <b>Тебе отправили суперлайк (+1 к рейтингу)!</b>\n"
            "<i>Пользователь очень хочет познакомиться с тобой:</i>\n\n"
        )
    else:
        header = (
            "✨ <b>У тебя новая симпатия!</b>\n"
            "<i>Пользователь оценил твою анкету:</i>\n\n"
        )

    letter_block = ""
    if letter_text:
        letter_block = f"\n\n💌 <b>Личное письмо:</b>\n<i>«{html.escape(letter_text)}»</i>"

    footer = "\n\n👇 <i>Нажми «❤️ Ответить взаимностью», чтобы получить контакты и начать общение!</i>"
    full_caption = f"{header}{body_caption}{letter_block}{footer}"
    media_full_caption = _safe_media_caption(full_caption)

    portfolio_url = profile.career_portfolio_url if mode == ModeEnum.career else None
    kb = incoming_like_keyboard(from_user_id=from_user.id, portfolio_url=portfolio_url, mode=mode.value)

    from aiogram.types import InputMediaPhoto, InputMediaVideo

    if mode == ModeEnum.career:
        if profile.career_avatar_file_id:
            photos = [profile.career_avatar_file_id]
        else:
            photos = list(profile.photos) if profile.photos else ([profile.avatar_file_id] if profile.avatar_file_id else [])
        video_id = None
    else:
        photos = list(profile.photos) if profile.photos else ([profile.avatar_file_id] if profile.avatar_file_id else [])
        video_id = profile.video_file_id

    photos = photos[:3]
    # Скрываем приватные дополнительные фото до взаимного мэтча (BOT-H11)
    if db and len(photos) > 1:
        try:
            from database.crud import get_or_create_user_privacy
            sender_privacy = await get_or_create_user_privacy(db, from_user.id)
            priv_photos = set(sender_privacy.private_photos or [])
            if priv_photos:
                has_match = bool(await get_match_between_users(db, target_user_id, from_user.id, mode=mode))
                if not has_match:
                    photos = [photos[0]] + [p for p in photos[1:] if p not in priv_photos]
        except Exception:
            pass

    if not photos and not video_id:
        photos = [DEFAULT_FALLBACK_AVATAR_PATH]

    total_media_count = len(photos) + (1 if video_id else 0)

    if total_media_count > 1:
        media_group = []
        is_first = True
        for p_id in photos:
            p_input = _get_photo_input(p_id)
            if p_input:
                if is_first:
                    media_group.append(InputMediaPhoto(media=p_input, caption=media_full_caption, parse_mode="HTML"))
                    is_first = False
                else:
                    media_group.append(InputMediaPhoto(media=p_input))
        if video_id:
            v_input = _get_photo_input(video_id)
            if v_input:
                if is_first:
                    media_group.append(InputMediaVideo(media=v_input, caption=media_full_caption, parse_mode="HTML"))
                    is_first = False
                else:
                    media_group.append(InputMediaVideo(media=v_input))

        if media_group:
            from bot.utils.multi_bot import get_ordered_running_bots, resolve_user_source_bot_id
            target_src_bot_id = await resolve_user_source_bot_id(target_user_id, db=db)
            mg_bots = get_ordered_running_bots(source_bot_id=target_src_bot_id, default_bot=bot)
            for candidate_bot in mg_bots:
                if candidate_bot is None:
                    continue
                try:
                    await candidate_bot.send_media_group(chat_id=target_user_id, media=media_group)
                    await candidate_bot.send_message(
                        chat_id=target_user_id,
                        text="👇 <b>Твой ответ:</b>",
                        parse_mode="HTML",
                        reply_markup=kb,
                    )
                    return
                except STOP_FALLBACK:
                    return
                except Exception as e:
                    logger.warning(f"send_like_notification media group failed: {e}")

    from bot.utils.multi_bot import send_message_to_user, send_photo_to_user

    if photos:
        p_input = _get_photo_input(photos[0])
        if p_input:
            try:
                sent_photo = await send_photo_to_user(
                    target_user_id,
                    p_input,
                    caption=media_full_caption,
                    db=db,
                    default_bot=bot,
                    reply_markup=kb,
                )
                if sent_photo is not None:
                    return
            except STOP_FALLBACK:
                return
            except Exception as e:
                logger.warning(f"send_like_notification photo failed: {e}")

    try:
        await send_message_to_user(
            target_user_id,
            full_caption,
            db=db,
            default_bot=bot,
            reply_markup=kb,
        )
    except Exception as e:
        logger.warning(f"send_like_notification text fallback failed: {e}")


@router.callback_query(F.data.startswith("incoming:like:"))
async def process_incoming_like(callback: CallbackQuery, user: User, db: AsyncSession):
    """Обработка взаимного лайка по карточке входящего уведомления."""
    parts = callback.data.split(":")
    try:
        target_id = int(parts[2])
    except (IndexError, ValueError):
        await callback.answer("Ошибка запроса.", show_alert=True)
        return

    like_mode = user.mode
    if len(parts) >= 4:
        try:
            like_mode = ModeEnum(parts[3])
        except ValueError:
            like_mode = user.mode

    await _ack(callback)
    target = await get_user(db, target_id)
    if not target or not target.is_active or not target.profile:
        await callback.message.answer("Анкета больше не найдена.")
        return

    is_match = await create_swipe(db, from_id=user.id, to_id=target_id, action=SwipeAction.like, mode=like_mode)

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    if is_match:
        target_name = target.profile.name if target and target.profile else "Студент"
        my_name = user.profile.name if user.profile else "Студент"
        m = await get_match_between_users(db, user.id, target_id, mode=like_mode)
        match_id = m.id if m else None

        # Уведомляем текущего пользователя
        spawn(callback.message.answer,
            f"🎉 <b>Это взаимно!</b>\n\n"
            f"Ты и <b>{html.escape(target_name)}</b> понравились друг другу!\n\n"
            f"💬 Начните общение во встроенном чате приложения. Прямой контакт в Telegram откроется только по обоюдному согласию.",
            parse_mode="HTML",
            reply_markup=match_keyboard(match_id=match_id),
        )

        # Уведомляем инициатора первого лайка
        from bot.utils.multi_bot import send_message_to_user
        spawn(send_message_to_user,
                target_id,
                f"🎉 <b>Это взаимно!</b>\n\n"
                f"<b>{html.escape(my_name)}</b> ответил(а) взаимностью на твой лайк!\n\n"
                f"💬 Начните общение во встроенном чате приложения. Прямой контакт в Telegram откроется только по обоюдному согласию.",
                default_bot=callback.bot,
                reply_markup=match_keyboard(match_id=match_id),
            )
    else:

        await callback.message.answer(
            "❤️ <i>Симпатия сохранена! Если пользователь ответит взаимностью, ты сразу получишь уведомление.</i>",
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("incoming:skip:"))
async def process_incoming_skip(callback: CallbackQuery, user: User, db: AsyncSession):
    """Пропуск входящего лайка."""
    parts = callback.data.split(":")
    try:
        target_id = int(parts[2])
    except (IndexError, ValueError):
        await callback.answer("Ошибка запроса.", show_alert=True)
        return

    like_mode = user.mode
    if len(parts) >= 4:
        try:
            like_mode = ModeEnum(parts[3])
        except ValueError:
            like_mode = user.mode

    await _ack(callback)
    await create_swipe(db, from_id=user.id, to_id=target_id, action=SwipeAction.skip, mode=like_mode)

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "⏭ <i>Анкета пропущена. Ты всегда можешь продолжить поиск в меню «🔍 Смотреть анкеты».</i>",
        parse_mode="HTML",
    )


# ─── Обработка отката свайпа («Шпора») ─────────────────────────
@router.callback_query(F.data == "swipe:rewind")
async def handle_swipe_rewind(callback: CallbackQuery, user: User, db: AsyncSession):
    """Откат последнего свайпа (Шпора 🔄)."""
    from database.crud import rewind_last_swipe
    success, msg, reverted_id = await rewind_last_swipe(db, user.id)
    if not success:
        builder = InlineKeyboardBuilder()
        builder.button(text="🎓 Купить «Шпору» (10 🎓)", callback_data="shop:buy:rewind")
        builder.button(text="🏪 В магазин", callback_data="shop:main")
        builder.adjust(1)
        await callback.answer("У тебя нет «Шпоры» для отката свайпа.", show_alert=True)
        await callback.message.answer(
            "🔄 <b>Откат свайпа («Шпора»)</b>\n\n"
            "«Шпора» позволяет вернуть случайно пропущенную или дизлайкнутую анкету назад в просмотр.\n\n"
            "У тебя нет «Шпор» в инвентаре. Ты можешь приобрести её прямо сейчас за <b>10 🎓</b>:",
            parse_mode="HTML",
            reply_markup=builder.as_markup(),
        )
        return

    await callback.answer("🔄 Свайп отменён!")
    await callback.message.answer(msg, parse_mode="HTML")
    try:
        await callback.message.delete()
    except Exception:
        pass
    # Показываем анкету снова
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


# ─── Отправка письма с анкеты (ДОЛЖНО БЫТЬ ДО swipe:*) ────────────
@router.callback_query(F.data.startswith("swipe:message:"))
async def prompt_letter(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    try:
        target_id = int(callback.data.split(":")[-1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка запроса.", show_alert=True)
        return

    if target_id == user.id:
        await callback.answer("Нельзя отправить письмо самому себе.", show_alert=True)
        return

    target = await get_user(db, target_id)
    if not target or not target.is_active or not target.profile or not target.profile.is_visible:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return

    from database.crud import get_or_create_user_privacy
    target_privacy = await get_or_create_user_privacy(db, target_id)
    msg_perm = target_privacy.message_permission or "matches"
    if msg_perm == "nobody":
        await callback.answer("🔒 Пользователь ограничил входящие сообщения.", show_alert=True)
        return
    if msg_perm == "verified_only" and not user.email_verified:
        await callback.answer("🎓 Пользователь разрешил сообщения только верифицированным студентам.", show_alert=True)
        return

    await state.update_data(letter_target_id=target_id)
    await state.set_state(LetterState.waiting_text)
    await callback.answer()

    builder = InlineKeyboardBuilder()
    builder.button(text="✕ Отмена", callback_data="letter:cancel")

    target_name = html.escape(target.profile.name or "пользователю")
    await callback.message.answer(
        f"💌 <b>Написать письмо для {target_name}</b>\n\n"
        f"Введи текст сообщения\n"
        f"<i>(до 500 символов)</i>\n\n"
        f"<i>Пример: Привет! Тоже участвую в хакатонах, давай объединимся 🚀</i>",
        parse_mode="HTML",
        reply_markup=builder.as_markup(),
    )


# ─── Обработка свайпов (Callback) ─────────────────────────────
_pending_swipes = set()


@router.callback_query(F.data.startswith("swipe:"))
async def swipe_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    """
    Обработка нажатия на кнопки действий под анкетой:
    swipe:like:{target_id}
    swipe:dislike:{target_id}
    swipe:skip:{target_id}
    swipe:superlike:{target_id}
    """
    try:
        parts = callback.data.split(":")
        if len(parts) < 3:
            await callback.answer()
            return
        action_str = parts[1]
        target_id = int(parts[2])
    except (ValueError, IndexError):
        await callback.answer("Ошибка запроса.", show_alert=True)
        return

    if action_str not in ("like", "dislike", "skip", "superlike"):
        await callback.answer("Неизвестное действие.", show_alert=True)
        return

    # Защита от свайпа самого себя
    if user.id == target_id:
        await callback.answer("Нельзя свайпать свой профиль!", show_alert=True)
        return

    # Per-process guard also covers a missing Redis or a slow commit past TTL.
    key = (user.id, user.mode, target_id)
    if key in _pending_swipes:
        await _ack(callback)
        return
    _pending_swipes.add(key)
    try:
        await _ack(callback)
        await _save_and_advance(callback, user, db, action_str, target_id)
    finally:
        _pending_swipes.discard(key)


async def _save_and_advance(callback, user, db, action_str, target_id):
    # Проверяем существующий свайп ДО списания суперлайка и трекинга дейликов (BOT-H13)
    existing_swipe = await db.scalar(
        select(Swipe)
        .where(
            and_(
                Swipe.from_user_id == user.id,
                Swipe.to_user_id == target_id,
                Swipe.mode == user.mode,
                Swipe.to_project_id.is_(None),
            )
        )
        .limit(1)
    )
    if existing_swipe and existing_swipe.action in (SwipeAction.like, SwipeAction.superlike):
        await callback.message.answer("Ты уже оценил(а) эту анкету.")
        try:
            await callback.message.delete()
        except Exception:
            try:
                await callback.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
        await send_next_card(callback.bot, callback.message.chat.id, user, db)
        return

    if action_str == "superlike":
        sl_balance = getattr(user, "superlike_balance", 0) or 0
        if sl_balance <= 0:
            builder = InlineKeyboardBuilder()
            builder.button(text="⭐️ 1 суперлайк — 15 🎓", callback_data="shop:buy:superlike_1")
            builder.button(text="⭐️ 5 суперлайков — 65 🎓", callback_data="shop:buy:superlike_5")
            builder.button(text="🏪 В магазин", callback_data="shop:main")
            builder.adjust(1)
            await callback.message.answer(
                "⭐ <b>Закончились суперлайки?</b>\n\n"
                "Ты можешь мгновенно приобрести суперлайк за накопленные 🎓 «Зачёты» или оформить Премиум в Магазине:",
                parse_mode="HTML",
                reply_markup=builder.as_markup(),
            )
            return
        ok = await deduct_superlike(db, user.id)
        if not ok:
            await callback.message.answer("Нет суперлайков!")
            return
        action = SwipeAction.superlike
    elif action_str == "like":
        action = SwipeAction.like
    else:
        action = SwipeAction.skip

    # Трекинг дейликов только для нового свайпа (защита от фарма)
    if existing_swipe is None:
        from database.crud import track_daily_quest_event
        await track_daily_quest_event(db, user.id, "swipes_15")
        if action in (SwipeAction.like, SwipeAction.superlike):
            await track_daily_quest_event(db, user.id, "likes_5")

    is_match = await create_swipe(db, from_id=user.id, to_id=target_id, action=action, mode=user.mode)

    if is_match:
        target = await get_user(db, target_id)
        target_name = target.profile.name if target and target.profile else "Студент"
        my_name = user.profile.name if user.profile else "Студент"
        m = await get_match_between_users(db, user.id, target_id, mode=user.mode)
        match_id = m.id if m else None

        # Уведомляем инициатора
        spawn(callback.message.answer,
            f"🎉 <b>Это взаимно!</b>\n\n"
            f"Ты и <b>{html.escape(target_name)}</b> понравились друг другу!\n\n"
            f"💬 Начните общение во встроенном чате приложения. Прямой контакт в Telegram откроется только по обоюдному согласию.",
            parse_mode="HTML",
            reply_markup=match_keyboard(match_id=match_id),
        )

        # Уведомляем вторую сторону
        from bot.utils.multi_bot import send_message_to_user
        spawn(send_message_to_user,
                target_id,
                f"🎉 <b>Это взаимно!</b>\n\n"
                f"<b>{html.escape(my_name)}</b> и ты понравились друг другу!\n\n"
                f"💬 Начните общение во встроенном чате приложения. Прямой контакт в Telegram откроется только по обоюдному согласию.",
                default_bot=callback.bot,
                reply_markup=match_keyboard(match_id=match_id),
            )
    elif action in (SwipeAction.like, SwipeAction.superlike):
        spawn(_deliver_like, callback.bot, user.id, target_id, user.mode, action)

    # Prepare the next eligible card while Telegram removes the previous one.
    spawn(_clear_card, callback.message, limited=False)
    # Автоматически отправляем СЛЕДУЮЩУЮ анкету!
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


# ─── Свайпы проектов и отклики ──────────────────────────────────
@router.callback_query(F.data.startswith("pswipe:like:"))
async def pswipe_like_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    proj_id_str = callback.data.split("pswipe:like:")[1]
    try:
        proj_id = uuid.UUID(proj_id_str)
    except ValueError:
        await callback.answer("Ошибка идентификатора проекта.", show_alert=True)
        return

    project = await get_project(db, proj_id)
    from database.project_availability import is_recruiting
    if not project or not is_recruiting(project):
        await callback.answer("Набор в проект закрыт или приостановлен.", show_alert=True)
        return

    if project.user_id == user.id:
        await callback.answer("Нельзя откликаться на собственный проект!", show_alert=True)
        return

    existing_proj_swipe = await db.scalar(
        select(Swipe)
        .where(
            and_(
                Swipe.from_user_id == user.id,
                Swipe.to_project_id == project.id,
                Swipe.mode == ModeEnum.projects,
            )
        )
        .limit(1)
    )
    if existing_proj_swipe and existing_proj_swipe.action in (SwipeAction.like, SwipeAction.superlike):
        await callback.answer("Ты уже откликнулся(ась) на этот проект.")
        try:
            await callback.message.delete()
        except Exception:
            pass
        await send_next_card(callback.bot, callback.message.chat.id, user, db)
        return

    if existing_proj_swipe is None:
        from database.crud import track_daily_quest_event
        await track_daily_quest_event(db, user.id, "swipes_15")
        await track_daily_quest_event(db, user.id, "likes_5")

    await create_swipe(
        db,
        from_id=user.id,
        to_id=project.user_id,
        action=SwipeAction.like,
        mode=ModeEnum.projects,
        to_project_id=project.id,
    )

    await callback.answer("🚀 Отклик отправлен фаундеру!", show_alert=True)

    # Уведомление создателю проекта
    founder_id = project.user_id
    cand_name = user.profile.name if (user.profile and user.profile.name) else "Студент"
    cand_role = user.profile.project_role if (user.profile and user.profile.project_role) else "Участник"
    cand_skills = user.profile.project_skills if (user.profile and user.profile.project_skills) else "Не указаны"
    cand_bio = user.profile.project_bio if (user.profile and user.profile.project_bio) else ""

    notify_text = (
        f"💡 <b>Новый отклик на твой проект «{html.escape(project.title)}»!</b>\n\n"
        f"👤 <b>{html.escape(cand_name)}</b>{education_suffix(user)}\n"
        f"🎯 <b>Роль:</b> {html.escape(cand_role)}\n"
        f"💻 <b>Стек:</b> {html.escape(cand_skills)}\n"
    )
    if cand_bio:
        notify_text += f"💬 <b>О себе:</b> {html.escape(cand_bio)}\n"
    notify_text += "\n<i>Принять кандидата в команду?</i>"

    kb = founder_candidate_keyboard(project.id, user.id)

    try:
        from bot.utils.multi_bot import send_message_to_user, send_photo_to_user
        photo_input = _get_photo_input(user.profile.avatar_file_id) if user.profile else None
        sent_res = None
        if photo_input:
            sent_res = await send_photo_to_user(
                founder_id,
                photo_input,
                caption=_safe_media_caption(notify_text),
                db=db,
                default_bot=callback.bot,
                reply_markup=kb,
            )
        if sent_res is None:
            await send_message_to_user(
                founder_id,
                notify_text,
                db=db,
                default_bot=callback.bot,
                reply_markup=kb,
            )
    except Exception as e:
        logger.warning(f"Failed to notify founder {founder_id} of applicant: {e}")

    try:
        await callback.message.delete()
    except Exception:
        pass
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


@router.callback_query(F.data.startswith("pswipe:skip:"))
async def pswipe_skip_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    proj_id_str = callback.data.split("pswipe:skip:")[1]
    try:
        proj_id = uuid.UUID(proj_id_str)
    except ValueError:
        await callback.answer("Ошибка идентификатора проекта.", show_alert=True)
        return

    project = await get_project(db, proj_id)
    if project:
        existing_proj_swipe = await db.scalar(
            select(Swipe)
            .where(
                and_(
                    Swipe.from_user_id == user.id,
                    Swipe.to_project_id == project.id,
                    Swipe.mode == ModeEnum.projects,
                )
            )
            .limit(1)
        )
        if existing_proj_swipe and existing_proj_swipe.action in (SwipeAction.like, SwipeAction.superlike):
            return await callback.answer('Для отзыва заявки откройте /applications', show_alert=True)
        if existing_proj_swipe is None:
            from database.crud import track_daily_quest_event
            await track_daily_quest_event(db, user.id, "swipes_15")
        await create_swipe(
            db,
            from_id=user.id,
            to_id=project.user_id,
            action=SwipeAction.skip,
            mode=ModeEnum.projects,
            to_project_id=project.id,
        )

    await callback.answer("⏭ Пропущено")
    try:
        await callback.message.delete()
    except Exception:
        pass
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


@router.callback_query(F.data.startswith("pswipe:superlike:"))
async def pswipe_superlike_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    proj_id_str = callback.data.split("pswipe:superlike:")[1]
    try:
        proj_id = uuid.UUID(proj_id_str)
    except ValueError:
        await callback.answer("Ошибка идентификатора проекта.", show_alert=True)
        return

    project = await get_project(db, proj_id)
    from database.project_availability import is_recruiting
    if not project or not is_recruiting(project):
        await callback.answer("Набор в проект закрыт или приостановлен.", show_alert=True)
        return

    if project.user_id == user.id:
        await callback.answer("Нельзя откликаться на собственный проект!", show_alert=True)
        return

    existing_proj_swipe = await db.scalar(
        select(Swipe)
        .where(
            and_(
                Swipe.from_user_id == user.id,
                Swipe.to_project_id == project.id,
                Swipe.mode == ModeEnum.projects,
            )
        )
        .limit(1)
    )
    if existing_proj_swipe and existing_proj_swipe.action in (SwipeAction.like, SwipeAction.superlike):
        await callback.answer("Ты уже откликнулся(ась) на этот проект.")
        try:
            await callback.message.delete()
        except Exception:
            pass
        await send_next_card(callback.bot, callback.message.chat.id, user, db)
        return

    if (user.superlike_balance or 0) <= 0:
        await callback.answer("У тебя закончились суперлайки ⭐️", show_alert=True)
        return

    ok = await deduct_superlike(db, user.id)
    if not ok:
        await callback.message.answer("Нет суперлайков!")
        return

    if existing_proj_swipe is None:
        from database.crud import track_daily_quest_event
        await track_daily_quest_event(db, user.id, "swipes_15")
        await track_daily_quest_event(db, user.id, "likes_5")

    await create_swipe(
        db,
        from_id=user.id,
        to_id=project.user_id,
        action=SwipeAction.superlike,
        mode=ModeEnum.projects,
        to_project_id=project.id,
    )

    await callback.answer("⭐️ Супер-отклик отправлен фаундеру!", show_alert=True)

    founder_id = project.user_id
    cand_name = user.profile.name if (user.profile and user.profile.name) else "Студент"
    cand_role = user.profile.project_role if (user.profile and user.profile.project_role) else "Участник"
    cand_skills = user.profile.project_skills if (user.profile and user.profile.project_skills) else "Не указаны"
    cand_bio = user.profile.project_bio if (user.profile and user.profile.project_bio) else ""

    notify_text = (
        f"⭐️ <b>СУПЕР-ОТКЛИК на твой проект «{html.escape(project.title)}»!</b>\n"
        f"<i>Кандидат выделил твой стартап Суперлайком и горит идеей!</i> 🔥\n\n"
        f"👤 <b>{html.escape(cand_name)}</b>{education_suffix(user)}\n"
        f"🎯 <b>Роль:</b> {html.escape(cand_role)}\n"
        f"💻 <b>Стек:</b> {html.escape(cand_skills)}\n"
    )
    if cand_bio:
        notify_text += f"💬 <b>О себе:</b> {html.escape(cand_bio)}\n"
    notify_text += "\n<i>Принять кандидата в команду?</i>"

    kb = founder_candidate_keyboard(project.id, user.id)

    try:
        from bot.utils.multi_bot import send_message_to_user, send_photo_to_user
        photo_input = _get_photo_input(user.profile.avatar_file_id) if user.profile else None
        sent_res = None
        if photo_input:
            sent_res = await send_photo_to_user(
                founder_id,
                photo_input,
                caption=_safe_media_caption(notify_text),
                db=db,
                default_bot=callback.bot,
                reply_markup=kb,
            )
        if sent_res is None:
            await send_message_to_user(
                founder_id,
                notify_text,
                db=db,
                default_bot=callback.bot,
                reply_markup=kb,
            )
    except Exception as e:
        logger.warning(f"Failed to notify founder of superlike applicant: {e}")

    try:
        await callback.message.delete()
    except Exception:
        pass
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


@router.callback_query(F.data.startswith("pswipe:details:"))
async def pswipe_details_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    proj_id_str = callback.data.split("pswipe:details:")[1]
    try:
        proj_id = uuid.UUID(proj_id_str)
    except ValueError:
        await callback.answer("Ошибка идентификатора проекта.", show_alert=True)
        return

    project = await get_project(db, proj_id)
    from database.project_lifecycle import available
    if not project or not await available(db,project) or (project.details or {}).get('_full'):
        await callback.answer("Проект больше не найден.", show_alert=True)
        return

    await callback.answer()
    caption = _build_project_caption(project)

    b = InlineKeyboardBuilder()
    b.button(text="🚀 Хочу в команду!", callback_data=f"pswipe:like:{project.id.hex}")
    b.button(text="⏭ Скип", callback_data=f"pswipe:skip:{project.id.hex}")
    b.button(text="⭐ Супер-отклик", callback_data=f"pswipe:superlike:{project.id.hex}")
    deck_url = project.pitchdeck_url
    if deck_url and deck_url.startswith('/api/webapp/project-materials/'):
        deck_url = settings.webapp_url.rsplit('/',1)[0] + deck_url
    if _is_valid_http_url(deck_url):
        b.button(text="📄 Pitch Deck (PDF)", url=deck_url.strip())
    if _is_valid_http_url(project.demo_url):
        b.button(text="🔗 Демо / Сайт", url=project.demo_url.strip())
    b.adjust(2, 1, 2)

    await callback.message.answer(
        f"📄 <b>Подробности проекта:</b>\n\n{caption}",
        parse_mode="HTML",
        reply_markup=b.as_markup(),
    )


@router.callback_query(F.data.startswith("fcand:accept:"))
async def fcand_accept_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    parts = callback.data.split(":")
    try:
        proj_id_str = parts[2]
        cand_id = int(parts[3])
        proj_id = uuid.UUID(proj_id_str)
    except (IndexError, ValueError):
        await callback.answer("Ошибка проекта.", show_alert=True)
        return

    project = await get_project(db, proj_id)
    candidate = await get_user(db, cand_id)
    if not project or not candidate:
        await callback.answer("Данные не найдены.", show_alert=True)
        return

    if project.user_id != user.id:
        await callback.answer("Это не твой проект.", show_alert=True)
        return

    await founder_swipe_candidate(
        db,
        founder_id=user.id,
        candidate_id=cand_id,
        project_id=proj_id,
        action=SwipeAction.like,
    )

    m = await get_match_between_users(db, user.id, cand_id, mode=ModeEnum.projects, project_id=proj_id)
    chat_url = f"{settings.webapp_url}?startapp=chat_{m.id}" if m else settings.webapp_url

    cand_name = candidate.profile.name if candidate.profile else "Студент"
    founder_name = user.profile.name if user.profile else "Фаундер"

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.answer("🤝 Кандидат принят в команду!")

    b_founder = InlineKeyboardBuilder()
    if m and m.is_tg_unlocked and candidate.tg_username:
        clean_u = candidate.tg_username.lstrip("@").strip()
        if clean_u and not any(ch.isspace() for ch in clean_u):
            b_founder.button(text=f"✈️ Telegram кандидата (@{clean_u})", url=f"https://t.me/{clean_u}")
    b_founder.button(text="💬 Открыть чат в приложении", web_app=WebAppInfo(url=chat_url))
    b_founder.adjust(1)

    await callback.message.answer(
        f"🎉 <b>Отлично! Ты принял(а) {html.escape(cand_name)} в команду проекта «{html.escape(project.title)}»!</b>\n\n"
        f"Чат команды открыт во встроенном приложении. Прямой контакт в Telegram откроется после обоюдного согласия! 🚀",
        parse_mode="HTML",
        reply_markup=b_founder.as_markup(),
    )

    b_cand = InlineKeyboardBuilder()
    if m and m.is_tg_unlocked and user.tg_username:
        clean_fu = user.tg_username.lstrip("@").strip()
        if clean_fu and not any(ch.isspace() for ch in clean_fu):
            b_cand.button(text=f"✈️ Telegram фаундера (@{clean_fu})", url=f"https://t.me/{clean_fu}")
    b_cand.button(text="💬 Открыть чат в приложении", web_app=WebAppInfo(url=chat_url))
    b_cand.adjust(1)

    try:
        from bot.utils.multi_bot import send_message_to_user
        await send_message_to_user(
            cand_id,
            f"🎉 <b>Твой отклик на проект «{html.escape(project.title)}» принят!</b>\n\n"
            f"Фаундер <b>{html.escape(founder_name)}</b> одобрил(а) твою кандидатуру и ждёт тебя в команде!\n\n"
            f"Открой встроенный чат для обсуждения задач и старта: 👇",
            db=db,
            default_bot=callback.bot,
            reply_markup=b_cand.as_markup(),
        )
    except Exception as e:
        logger.warning(f"Failed to notify candidate {cand_id}: {e}")


@router.callback_query(F.data.startswith("fcand:skip:"))
async def fcand_skip_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    parts = callback.data.split(":")
    try:
        proj_id_str = parts[2]
        cand_id = int(parts[3])
        proj_id = uuid.UUID(proj_id_str)
    except (IndexError, ValueError):
        await callback.answer("Ошибка проекта.", show_alert=True)
        return

    project = await get_project(db, proj_id)
    if not project or project.user_id != user.id:
        await callback.answer("Это не твой проект.", show_alert=True)
        return

    await founder_swipe_candidate(
        db,
        founder_id=user.id,
        candidate_id=cand_id,
        project_id=proj_id,
        action=SwipeAction.skip,
    )
    await callback.answer("Кандидат отклонён")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer(
        "⏭ <i>Кандидат пропущен. Ты всегда можешь найти новых участников в разделе «📂 Мои проекты».</i>",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "letter:cancel", LetterState.waiting_text)
async def cancel_letter(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    await state.clear()
    await callback.answer("Отменено")
    try:
        await callback.message.delete()
    except Exception:
        pass

    # При отмене также отправляем следующую анкету
    await send_next_card(callback.bot, callback.message.chat.id, user, db)


@router.message(LetterState.waiting_text)
async def send_letter(message: Message, state: FSMContext, user: User, db: AsyncSession):
    data = await state.get_data()
    target_id = data.get("letter_target_id")
    await state.clear()

    if not target_id or target_id == user.id:
        await message.answer("Ошибка отправки письма.")
        return

    raw_msg = message.text or message.caption or ""
    text = raw_msg.strip()[:500]
    if not text:
        text = "👋 Привет!"
    target = await get_user(db, target_id)
    if not target or not target.is_active:
        await message.answer("Пользователь не найден.")
        return

    from database.crud import get_or_create_user_privacy
    target_privacy = await get_or_create_user_privacy(db, target_id)
    msg_perm = target_privacy.message_permission or "matches"
    if msg_perm == "nobody":
        await message.answer("🔒 Пользователь ограничил входящие сообщения.")
        return
    if msg_perm == "verified_only" and not user.email_verified:
        await message.answer("🎓 Пользователь разрешил сообщения только верифицированным студентам.")
        return

    target_name = target.profile.name if target.profile else "Студент"
    my_name = user.profile.name if user.profile else "Студент"

    # Проверяем, есть ли уже свайп в этом режиме (исключая проектные свайпы)
    existing_swipe = await db.execute(
        select(Swipe)
        .where(
            and_(
                Swipe.from_user_id == user.id,
                Swipe.to_user_id == target_id,
                Swipe.mode == user.mode,
                Swipe.to_project_id.is_(None),
            )
        )
        .limit(1)
    )
    has_existing_swipe = existing_swipe.scalar_one_or_none() is not None

    if has_existing_swipe:
        await message.answer(
            "ℹ️ <b>Ты уже взаимодействовал(а) с этой анкетой.</b> Повторное письмо не отправлено.",
            parse_mode="HTML",
        )
        await send_next_card(message.bot, message.chat.id, user, db)
        return

    is_match = await create_swipe(
        db, from_id=user.id, to_id=target_id, action=SwipeAction.like, mode=user.mode, comment=text
    )

    if is_match:
        m = await get_match_between_users(db, user.id, target_id, mode=user.mode)
        match_id = m.id if m else None

        spawn(message.answer,
            f"🎉 <b>Это взаимно!</b>\n\n"
            f"Ты и <b>{html.escape(target_name)}</b> понравились друг другу!\n\n"
            f"💬 Начните общение во встроенном чате приложения. Прямой контакт в Telegram откроется только по обоюдному согласию.",
            parse_mode="HTML",
            reply_markup=match_keyboard(match_id=match_id),
        )
        from bot.utils.multi_bot import send_message_to_user
        spawn(send_message_to_user,
                target_id,
                f"🎉 <b>Это взаимно!</b>\n\n"
                f"<b>{html.escape(my_name)}</b> и ты понравились друг другу!\n\n"
                f"💬 Начните общение во встроенном чате приложения. Прямой контакт в Telegram откроется только по обоюдному согласию.",
                default_bot=message.bot,
                reply_markup=match_keyboard(match_id=match_id),
            )
    else:
        spawn(_deliver_like, message.bot, user.id, target_id, user.mode, SwipeAction.like, text)
        await message.answer(
            f"✅ <b>Письмо сохранено для {html.escape(target_name)}!</b>",
            parse_mode="HTML",
        )

    # Автоматически отправляем следующую анкету после отправки письма!
    await send_next_card(message.bot, message.chat.id, user, db)


@router.callback_query(F.data.startswith('fresh:'))
async def confirm_project_activity(callback: CallbackQuery,user: User, db: AsyncSession):
    from database.project_lifecycle import act
    try:
        await act(db,user.id,uuid.UUID(callback.data.split(':')[1]),'confirm')
    except ValueError:
        return await callback.answer('Подтверждение недоступно',show_alert=True)
    await callback.answer('Актуальность подтверждена',show_alert=True)

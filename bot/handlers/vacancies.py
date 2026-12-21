"""Хэндлеры вакансий (соискатели) и HR-подбора (рекрутеры) в Telegram-боте."""
import asyncio
import html
import logging
import os
import uuid
from typing import Any, Dict, List, Optional

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from bot.config import settings
from bot.utils.minio_client import get_object_data
from bot.handlers import browse
from bot.handlers.browse import (
    DEFAULT_FALLBACK_AVATAR_PATH,
    _get_photo_input,
    _safe_media_caption,
)
from bot.keyboards.swipe import (
    hr_candidate_filters_keyboard,
    hr_candidate_swipe_keyboard,
    hr_invite_linked_keyboard,
    hr_vacancies_list_keyboard,
    vacancy_filters_keyboard,
    vacancy_match_keyboard,
    vacancy_report_keyboard,
    vacancy_swipe_keyboard,
)
from bot.states.fsm import HRSwipeState, VacancyFilterState, VacancySwipeState
from database import visibility
from database.models import Profile, User, UserPrivacy
from database.vacancy_crud import (
    get_active_recruiters_for_user,
    get_vacancy_by_id,
    get_vacancy_stats_map,
    list_employer_vacancies,
)
from services.vacancy_matching import (
    AlreadySwipedError,
    HRContext,
    QuotaExceededError,
    VacancyDomainError,
    get_candidates_feed_for_vacancy,
    get_vacancies_feed_for_student,
    notify_admins_quota_request,
    perform_vacancy_swipe,
    report_vacancy,
    resolve_hr_context,
    serialize_hr_vacancy,
)

from sqlalchemy.exc import SQLAlchemyError
from bot.keyboards.recovery import recovery_keyboard

logger = logging.getLogger(__name__)
router = Router()

_DIRECTION_LABELS = {
    "it": "IT / Разработка",
    "design": "Дизайн",
    "marketing": "Маркетинг",
    "management": "Менеджмент",
    "data": "Data / Аналитика",
    "analytics": "Data / Аналитика",
    "finance": "Финансы",
    "law": "Право",
    "other": "Другое",
}

_WORK_FORMAT_LABELS = {
    "remote": "Удалённо",
    "office": "Офис",
    "hybrid": "Гибрид",
    "part_time": "Гибкий график",
}

_EMPLOYMENT_LABELS = {
    "internship": "Стажировка",
    "part_time": "Частичная занятость",
    "full_time": "Полный день",
    "project": "Проект",
}

_REPORT_REASON_LABELS = {
    "scam": "Мошенничество / фишинг",
    "spam": "Спам / реклама",
    "offensive": "Оскорбительный или запрещённый контент",
    "irrelevant": "Недостоверные условия вакансии",
}

_BROWSE_ESCAPE_TEXTS = {
    "🔍 Смотреть анкеты",
    "Смотреть анкеты",
    "🏆 Свайп анкет",
    "🔥 Смотреть анкеты",
    "🔥 Свайп анкет",
}

_MENU_ESCAPE_TEXTS = {
    "❌ Отмена",
    "Отмена",
    *_BROWSE_ESCAPE_TEXTS,
    "💼 Вакансии",
    "Вакансии",
    "👔 HR-подбор",
    "HR-подбор",
    "🏪 Магазин и Зачётка",
    "🏅 Зал славы",
    "Зал славы",
    "🫂 Мои мэтчи",
    "Мои мэтчи",
    "🐾 Мой профиль",
    "👤 Мой профиль",
    "Мой профиль",
    "⚙️ Настройки",
    "Настройки",
    "🪢 Пригласить друга (+50 🎓)",
    "🪢 Пригласить друзей (+3 ⭐️)",
    "Пригласить друга",
    "🚀 Открыть StudMatch App",
}

_TEXT_INPUT_STATE_PREFIXES = (
    "VacancySwipeState:",
    "VacancyFilterState:",
    "HRSwipeState:",
)
_DRAFT_DATA_KEYS = ("letter_vacancy_id", "hr_letter_vac_id", "hr_letter_cand_id")
_PRESERVED_DATA_KEYS = ("v_filters", "hr_filters", "hr_active_vacancy_id")


def _default_student_filters() -> Dict[str, Any]:
    return {
        "direction": None,
        "work_format": None,
        "employment_type": None,
        "only_paid": False,
        "q": None,
    }


def _default_hr_filters() -> Dict[str, Any]:
    return {
        "only_verified": False,
        "work_format": None,
        "skills_q": None,
    }


def _parse_uuid(raw: Optional[str]) -> Optional[uuid.UUID]:
    if not raw:
        return None
    try:
        return uuid.UUID(str(raw).strip())
    except Exception:
        return None


async def _strip_markup_safe(msg: Optional[Message]) -> None:
    if msg is None:
        return
    try:
        await msg.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


async def _edit_or_send(
    callback: CallbackQuery,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    if callback.message is not None:
        try:
            if callback.message.photo:
                await callback.message.answer(
                    text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
            else:
                await callback.message.edit_text(
                    text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
            return
        except Exception:
            pass
        try:
            await callback.message.answer(
                text,
                parse_mode="HTML",
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
            return
        except Exception:
            pass
    await callback.bot.send_message(
        chat_id=callback.from_user.id,
        text=text,
        parse_mode="HTML",
        reply_markup=reply_markup,
        disable_web_page_preview=True,
    )


async def _send_card_with_optional_photo(
    bot,
    chat_id: int,
    photo_ref: Optional[str],
    caption: str,
    reply_markup: InlineKeyboardMarkup,
) -> None:
    resolved_ref = photo_ref
    if resolved_ref == "fallback":
        resolved_ref = DEFAULT_FALLBACK_AVATAR_PATH if os.path.exists(DEFAULT_FALLBACK_AVATAR_PATH) else None

    photo_input = _get_photo_input(resolved_ref) if resolved_ref else None
    if photo_input is not None:
        try:
            await bot.send_photo(
                chat_id=chat_id,
                photo=photo_input,
                caption=_safe_media_caption(caption, 1024),
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            return
        except Exception:
            pass

    await bot.send_message(
        chat_id=chat_id,
        text=caption,
        parse_mode="HTML",
        reply_markup=reply_markup,
        disable_web_page_preview=True,
    )


def _format_salary(card: Dict[str, Any]) -> str:
    s_min = card.get("salary_min")
    s_max = card.get("salary_max")
    s_comment = (card.get("salary_comment") or "").strip()
    is_paid = bool(card.get("is_paid"))
    if s_min and s_max:
        base = f"{s_min:,} – {s_max:,} ₽".replace(",", " ")
    elif s_min:
        base = f"от {s_min:,} ₽".replace(",", " ")
    elif s_max:
        base = f"до {s_max:,} ₽".replace(",", " ")
    elif is_paid:
        base = "Оплачивается"
    else:
        base = "Без оплаты / по договорённости"
    if s_comment:
        base = f"{base} ({html.escape(s_comment)})"
    return base


def _format_quota_line(quota: Dict[str, Any], label: str = "Отклики сегодня") -> str:
    if quota.get("unlimited"):
        return f"💎 {label}: <b>Безлимит</b>"
    rem = quota.get("remaining")
    lim = quota.get("limit")
    if rem is not None and lim is not None:
        return f"📊 {label}: осталось <b>{rem}</b> из {lim}"
    return ""


def _format_vacancy_card_text(card: Dict[str, Any], quota: Dict[str, Any]) -> str:
    lines: List[str] = []
    if card.get("has_hr_invite"):
        lines.append("💌 <b>Персональное приглашение от HR!</b> <i>(ответ не тратит квоту)</i>")
        if card.get("hr_invite_comment"):
            lines.append(f"💬 <i>«{html.escape(str(card['hr_invite_comment']))}»</i>")
        lines.append("")

    title = html.escape(str(card.get("title") or "Вакансия"))
    company = html.escape(str(card.get("company_name") or "Компания"))
    lines.append(f"💼 <b>{title}</b>")
    lines.append(f"🏢 {company}")

    meta_parts: List[str] = []
    d_lbl = _DIRECTION_LABELS.get(card.get("direction") or "", card.get("direction") or "")
    if d_lbl:
        meta_parts.append(html.escape(str(d_lbl)))
    wf_lbl = _WORK_FORMAT_LABELS.get(card.get("work_format") or "", card.get("work_format") or "")
    if wf_lbl:
        meta_parts.append(html.escape(str(wf_lbl)))
    emp_lbl = _EMPLOYMENT_LABELS.get(card.get("employment_type") or "", card.get("employment_type") or "")
    if emp_lbl:
        meta_parts.append(html.escape(str(emp_lbl)))
    if card.get("city"):
        meta_parts.append(html.escape(str(card["city"])))
    if meta_parts:
        lines.append("📍 " + " · ".join(meta_parts))

    lines.append(f"💰 {_format_salary(card)}")

    if card.get("match_score") is not None:
        lines.append(f"🎯 Совпадение: <b>{int(card['match_score'])}%</b>")

    skills = card.get("required_skills") or []
    if skills:
        safe_skills = ", ".join(html.escape(str(s)) for s in skills[:8])
        lines.append(f"🛠 Навыки: {safe_skills}")

    if card.get("short_pitch"):
        lines.append("")
        lines.append(html.escape(str(card["short_pitch"])))

    q_line = _format_quota_line(quota, "Отклики сегодня")
    if q_line:
        lines.append("")
        lines.append(q_line)

    return "\n".join(lines)


def _format_vacancy_filters_text(flt: Dict[str, Any]) -> str:
    d_val = _DIRECTION_LABELS.get(flt.get("direction") or "", "Любое") if flt.get("direction") else "Любое"
    wf_val = _WORK_FORMAT_LABELS.get(flt.get("work_format") or "", "Любой") if flt.get("work_format") else "Любой"
    emp_val = _EMPLOYMENT_LABELS.get(flt.get("employment_type") or "", "Любая") if flt.get("employment_type") else "Любая"
    paid_val = "Только оплачиваемые" if flt.get("only_paid") else "Все"
    q_val = html.escape(str(flt["q"])) if flt.get("q") else "Нет"
    return (
        "🔍 <b>Фильтры вакансий</b>\n\n"
        f"• Направление: <b>{html.escape(str(d_val))}</b>\n"
        f"• Формат: <b>{html.escape(str(wf_val))}</b>\n"
        f"• Занятость: <b>{html.escape(str(emp_val))}</b>\n"
        f"• Оплата: <b>{paid_val}</b>\n"
        f"• Поиск: <b>{q_val}</b>"
    )


def _format_candidate_card_text(
    cand: Dict[str, Any],
    vacancy_dto: Dict[str, Any],
    quota: Dict[str, Any],
) -> str:
    """Рендерит карточку кандидата строго из DTO serialize_candidate_card (без tg_username и email)."""
    lines: List[str] = []
    vac_title = html.escape(str(vacancy_dto.get("title") or "Вакансия"))
    lines.append(f"📋 Вакансия: <b>{vac_title}</b>")

    if cand.get("has_candidate_response"):
        lines.append("🔥 <b>Кандидат откликнулся на вакансию!</b>")
        if cand.get("candidate_comment"):
            lines.append(f"💬 <i>«{html.escape(str(cand['candidate_comment']))}»</i>")
    lines.append("")

    name = html.escape(str(cand.get("name") or "Студент"))
    header_parts = [f"👤 <b>{name}</b>"]
    if cand.get("age") is not None:
        header_parts.append(f"{int(cand['age'])} лет")
    if cand.get("is_verified"):
        header_parts.append("🎓")
    lines.append(" · ".join(header_parts))

    edu_parts: List[str] = []
    if cand.get("university"):
        edu_parts.append(html.escape(str(cand["university"])))
    if cand.get("major"):
        edu_parts.append(html.escape(str(cand["major"])))
    if cand.get("year") is not None:
        edu_parts.append(f"{int(cand['year'])} курс")
    if edu_parts:
        lines.append("🏛 " + ", ".join(edu_parts))

    if cand.get("career_work_format"):
        wf_lbl = _WORK_FORMAT_LABELS.get(cand["career_work_format"], cand["career_work_format"])
        lines.append(f"💻 Формат: {html.escape(str(wf_lbl))}")

    lines.append(f"🎯 Совпадение: <b>{int(cand.get('match_score') or 0)}%</b>")

    skills = cand.get("skills") or []
    if skills:
        lines.append("🛠 Навыки: " + ", ".join(html.escape(str(s)) for s in skills[:10]))

    if cand.get("career_goal"):
        lines.append("")
        lines.append(f"🎯 {html.escape(str(cand['career_goal']))}")

    if cand.get("has_resume"):
        lines.append("📄 Резюме: прикреплено (PDF)")

    if cand.get("career_portfolio_url"):
        lines.append(f"🔗 Портфолио: {html.escape(str(cand['career_portfolio_url']))}")

    q_line = _format_quota_line(quota, "Приглашения HR сегодня")
    if q_line:
        lines.append("")
        lines.append(q_line)

    return "\n".join(lines)


def _format_hr_filters_text(vacancy_title: str, flt: Dict[str, Any]) -> str:
    ver_val = "Да" if flt.get("only_verified") else "Нет"
    wf_val = _WORK_FORMAT_LABELS.get(flt.get("work_format") or "", "Любой") if flt.get("work_format") else "Любой"
    sk_val = html.escape(str(flt["skills_q"])) if flt.get("skills_q") else "Не задан"
    return (
        f"🔍 <b>Фильтры кандидатов — {html.escape(vacancy_title)}</b>\n\n"
        f"• Только верифицированные: <b>{ver_val}</b>\n"
        f"• Формат работы: <b>{html.escape(str(wf_val))}</b>\n"
        f"• Навыки / стек: <b>{sk_val}</b>"
    )


async def _get_student_filters(state: Optional[FSMContext]) -> Dict[str, Any]:
    if state is None:
        return _default_student_filters()
    data = await state.get_data()
    saved = data.get("v_filters")
    flt = _default_student_filters()
    if isinstance(saved, dict):
        flt.update({k: saved.get(k, v) for k, v in flt.items()})
    return flt


async def _save_student_filters(state: Optional[FSMContext], flt: Dict[str, Any]) -> None:
    if state is not None:
        await state.update_data(v_filters=flt)


async def _get_hr_filters(state: Optional[FSMContext]) -> Dict[str, Any]:
    if state is None:
        return _default_hr_filters()
    data = await state.get_data()
    saved = data.get("hr_filters")
    flt = _default_hr_filters()
    if isinstance(saved, dict):
        flt.update({k: saved.get(k, v) for k, v in flt.items()})
    return flt


async def _save_hr_filters(state: Optional[FSMContext], flt: Dict[str, Any]) -> None:
    if state is not None:
        await state.update_data(hr_filters=flt)


async def _send_next_vacancy_card(
    bot,
    chat_id: int,
    user: User,
    db: AsyncSession,
    state: Optional[FSMContext] = None,
) -> None:
    try:
        flt = await _get_student_filters(state)
        feed = await get_vacancies_feed_for_student(
            db,
            user,
            direction=flt.get("direction"),
            work_format=flt.get("work_format"),
            employment_type=flt.get("employment_type"),
            only_paid=bool(flt.get("only_paid")),
            q=flt.get("q"),
            limit=1,
        )
    except (OSError, SQLAlchemyError):
        return await bot.send_message(chat_id, "Не удалось загрузить вакансии. Попробуй ещё раз через минуту.",
                                      reply_markup=recovery_keyboard("vswipe:next"))
    items = feed.get("items") or []
    if not items:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔄 Обновить", callback_data="vswipe:next")],
                [InlineKeyboardButton(text="🔍 Настроить фильтры", callback_data="vfilter:menu")],
                [InlineKeyboardButton(text="Сбросить фильтры", callback_data="vfilter:reset")],
                [
                    InlineKeyboardButton(
                        text="📱 Открыть в Mini App",
                        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp=vacancies"),
                    )
                ],
                [InlineKeyboardButton(text="🏠 Главное меню", callback_data="settings:main_menu")],
            ]
        )
        await bot.send_message(
            chat_id=chat_id,
            text=(
                "💼 <b>Новых вакансий пока нет</b>\n\n"
                "Попробуй убрать ключевое слово или выбрать любой формат работы. "
                "Если фильтров нет, обнови ленту позже."
            ),
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    card = items[0]
    vac_uuid = _parse_uuid(card["id"]) or card["id"]
    caption = _format_vacancy_card_text(card, feed.get("quota") or {})
    if not feed.get("career_is_complete"):
        caption += "\n\n💡 <i>Заполни карьерный профиль в настройках для более точного подбора!</i>"

    await _send_card_with_optional_photo(
        bot,
        chat_id,
        card.get("company_logo_url"),
        caption,
        vacancy_swipe_keyboard(vac_uuid),
    )


async def _send_next_hr_candidate_card(
    bot,
    chat_id: int,
    db: AsyncSession,
    ctx: HRContext,
    vacancy_id: uuid.UUID,
    state: Optional[FSMContext] = None,
) -> None:
    flt = await _get_hr_filters(state)
    try:
        feed = await get_candidates_feed_for_vacancy(
            db,
            ctx,
            vacancy_id,
            work_format=flt.get("work_format"),
            only_verified=bool(flt.get("only_verified")),
            skills_q=flt.get("skills_q"),
            limit=1,
        )
    except VacancyDomainError as exc:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔄 Выбрать другую вакансию", callback_data="hrvac:list")]
            ]
        )
        await bot.send_message(
            chat_id=chat_id,
            text=f"⚠️ {html.escape(exc.message)}",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return
    items = feed.get("items") or []
    vac_dto = feed.get("vacancy") or {"id": str(vacancy_id), "title": "Вакансия"}
    v_hex = vacancy_id.hex

    if not items:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔍 Фильтры кандидатов", callback_data=f"hrvac:flt:{v_hex}")],
                [InlineKeyboardButton(text="🔄 Выбрать другую вакансию", callback_data="hrvac:list")],
                [
                    InlineKeyboardButton(
                        text="📱 Открыть в Mini App",
                        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp=hr_vac_{vacancy_id}"),
                    )
                ],
            ]
        )
        await bot.send_message(
            chat_id=chat_id,
            text=(
                f"👔 <b>Кандидаты по вакансии «{html.escape(str(vac_dto.get('title') or ''))}» закончились</b>\n\n"
                "Вы просмотрели всех подходящих кандидатов. Измените фильтры или выберите другую вакансию."
            ),
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    cand = items[0]
    caption = _format_candidate_card_text(cand, vac_dto, feed.get("quota") or {})

    photo_ref: Optional[str] = None
    for pm in cand.get("photos_meta") or []:
        if not pm.get("is_private"):
            photo_ref = pm.get("id")
            break

    await _send_card_with_optional_photo(
        bot,
        chat_id,
        photo_ref,
        caption,
        hr_candidate_swipe_keyboard(
            vacancy_id,
            int(cand["user_id"]),
            has_resume=bool(cand.get("has_resume")),
        ),
    )


async def _show_hr_vacancies_menu(
    bot,
    chat_id: int,
    user: User,
    db: AsyncSession,
    edit_callback: Optional[CallbackQuery] = None,
) -> None:
    links = await get_active_recruiters_for_user(db, user.id)
    if not links:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="🚀 Войти в HR-кабинет (Mini App)",
                        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp=hr_vac_"),
                    )
                ]
            ]
        )
        text = (
            "👔 <b>HR-подбор недоступен</b>\n\n"
            "Ваш Telegram не привязан ни к одной компании. "
            "Перейдите по инвайт-ссылке от администратора или войдите в HR-режим в Mini App."
        )
        if edit_callback is not None:
            await _edit_or_send(edit_callback, text, kb)
        else:
            await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=kb)
        return

    vac_dtos: List[Dict[str, Any]] = []
    for link in links:
        vacs = await list_employer_vacancies(db, link.employer_id, status="active")
        stats_map = await get_vacancy_stats_map(db, [v.id for v in vacs])
        comp_name = link.employer.company_name if link.employer else ""
        for v in vacs:
            dto = serialize_hr_vacancy(v, stats_map.get(v.id))
            dto["company_name"] = comp_name
            vac_dtos.append(dto)

    if not vac_dtos:
        kb = hr_invite_linked_keyboard()
        text = (
            "📋 <b>У вас пока нет активных вакансий</b>\n\n"
            "Создайте и опубликуйте вакансию в Mini App или веб-кабинете HR, после чего сможете свайпать кандидатов в боте."
        )
        if edit_callback is not None:
            await _edit_or_send(edit_callback, text, kb)
        else:
            await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=kb)
        return

    text = (
        "👔 <b>HR-подбор: выберите вакансию</b>\n\n"
        "Входящие отклики студентов автоматически поднимаются в начало колоды:"
    )
    kb = hr_vacancies_list_keyboard(vac_dtos)
    if edit_callback is not None:
        await _edit_or_send(edit_callback, text, kb)
    else:
        await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=kb)


async def _clear_input_state(state: Optional[FSMContext]) -> None:
    """Сбрасывает FSM-состояние ввода текста, сохраняя фильтры и активную вакансию HR."""
    if state is None:
        return
    data = await state.get_data()
    preserved = {k: data[k] for k in _PRESERVED_DATA_KEYS if k in data}
    await state.clear()
    if preserved:
        await state.update_data(**preserved)


async def _clear_dangling_text_state(state: Optional[FSMContext]) -> None:
    """Снимает зависшее текстовое FSM-состояние при нажатии inline-кнопки."""
    if state is None:
        return
    cur_state = await state.get_state()
    if cur_state and any(cur_state.startswith(p) for p in _TEXT_INPUT_STATE_PREFIXES):
        await state.set_state(None)
    data = await state.get_data()
    if any(k in data for k in _DRAFT_DATA_KEYS):
        cleaned = {k: v for k, v in data.items() if k not in _DRAFT_DATA_KEYS}
        await state.set_data(cleaned)


async def _handle_text_fsm_escape(
    message: Message,
    state: FSMContext,
    user: User,
    db: AsyncSession,
    raw_text: str,
    cancel_msg: str,
    on_explicit_cancel=None,
) -> bool:
    """Единая обработка команд/кнопок выхода из текстовых FSM-состояний."""
    norm = " ".join(raw_text.split())
    if not norm:
        return False
    if norm in _BROWSE_ESCAPE_TEXTS:
        await _clear_input_state(state)
        await browse.start_swiping(message, user=user, db=db, state=state)
        return True
    if norm in {"💼 Вакансии", "Вакансии"}:
        await cmd_vacancies(message, state, user, db)
        return True
    if norm in {"👔 HR-подбор", "HR-подбор"}:
        await cmd_hr_recruiting(message, state, user, db)
        return True
    if norm.startswith("/") or norm in _MENU_ESCAPE_TEXTS:
        await _clear_input_state(state)
        await message.answer(cancel_msg)
        if norm in ("/cancel", "❌ Отмена", "Отмена") and on_explicit_cancel is not None:
            await on_explicit_cancel()
        return True
    return False


# ─────────────────────────────────────────────────────────────
# Входные точки верхнего уровня (регистрируются ДО FSM-хэндлеров текста)
# ─────────────────────────────────────────────────────────────
@router.message(StateFilter("*"), Command("vacancies"))
@router.message(StateFilter("*"), F.text.in_({"💼 Вакансии", "Вакансии"}))
async def cmd_vacancies(message: Message, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_input_state(state)
    await _send_next_vacancy_card(message.bot, message.chat.id, user, db, state)


@router.message(StateFilter("*"), Command("hr"))
@router.message(StateFilter("*"), F.text.in_({"👔 HR-подбор", "HR-подбор"}))
async def cmd_hr_recruiting(message: Message, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_input_state(state)
    await _show_hr_vacancies_menu(message.bot, message.chat.id, user, db)


@router.callback_query(F.data == "vswipe:next")
async def cb_vacancy_next(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_dangling_text_state(state)
    await callback.answer()
    await _strip_markup_safe(callback.message)
    await _send_next_vacancy_card(callback.bot, callback.from_user.id, user, db, state)


# ─────────────────────────────────────────────────────────────
# Свайпы вакансий (Соискатель)
# ─────────────────────────────────────────────────────────────
@router.callback_query(F.data == "vswipe:letter_cancel")
async def cb_vacancy_letter_cancel(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_input_state(state)
    await callback.answer("Отменено")
    await _strip_markup_safe(callback.message)
    await _send_next_vacancy_card(callback.bot, callback.from_user.id, user, db, state)


@router.callback_query(F.data.startswith("vswipe:letter:"))
async def cb_vacancy_letter_start(callback: CallbackQuery, state: FSMContext) -> None:
    vac_hex = callback.data.split(":", 2)[2]
    if not _parse_uuid(vac_hex):
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    flt = await _get_student_filters(state)
    await state.set_state(VacancySwipeState.waiting_cover_letter)
    await state.update_data(letter_vacancy_id=vac_hex, v_filters=flt)
    await callback.answer()
    await _strip_markup_safe(callback.message)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✕ Отмена", callback_data="vswipe:letter_cancel")]]
    )
    await callback.bot.send_message(
        chat_id=callback.from_user.id,
        text=(
            "💌 <b>Сопроводительное сообщение к отклику</b>\n\n"
            "Напиши короткое сообщение рекрутеру (до 300 символов), и мы сразу отправим отклик:"
        ),
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.message(VacancySwipeState.waiting_cover_letter)
async def msg_vacancy_cover_letter(
    message: Message, state: FSMContext, user: User, db: AsyncSession
) -> None:
    raw_text = (message.text or "").strip()
    data = await state.get_data()
    vac_hex = data.get("letter_vacancy_id")

    if await _handle_text_fsm_escape(
        message,
        state,
        user,
        db,
        raw_text,
        "Отправка сопроводительного сообщения отменена.",
        on_explicit_cancel=lambda: _send_next_vacancy_card(message.bot, message.chat.id, user, db, state),
    ):
        return

    if not raw_text:
        await message.answer("✏️ Напиши текст сообщения (или нажми /cancel для отмены):")
        return

    vac_uuid = _parse_uuid(vac_hex)
    await _clear_input_state(state)

    if not vac_uuid:
        await message.answer("⚠️ Не удалось определить вакансию. Попробуй снова.")
        await _send_next_vacancy_card(message.bot, message.chat.id, user, db, state)
        return

    try:
        res = await perform_vacancy_swipe(
            db,
            vacancy_id=vac_uuid,
            candidate_user_id=user.id,
            actor_side="candidate",
            action="like",
            comment=raw_text[:300],
        )
    except QuotaExceededError as exc:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="💎 Оформить Премиум", callback_data="buy:premium_1m")],
                [InlineKeyboardButton(text="📱 Открыть Mini App", web_app=WebAppInfo(url=settings.webapp_url))],
            ]
        )
        await message.answer(f"⏳ <b>{html.escape(exc.message)}</b>", parse_mode="HTML", reply_markup=kb)
        return
    except AlreadySwipedError:
        await message.answer("ℹ️ Вы уже оценивали эту вакансию.")
        await _send_next_vacancy_card(message.bot, message.chat.id, user, db, state)
        return
    except VacancyDomainError as exc:
        await message.answer(f"⚠️ {html.escape(exc.message)}", parse_mode="HTML")
        return

    if res.get("is_match") and res.get("match_id"):
        await message.answer(
            "🎉 <b>Взаимный мэтч по вакансии!</b>\n\n"
            "Ваше сообщение доставлено рекрутеру. Откройте чат, чтобы обсудить детали:",
            parse_mode="HTML",
            reply_markup=vacancy_match_keyboard(res["match_id"], is_hr=False),
        )
        return

    await message.answer("💌 <b>Отклик с сообщением отправлен!</b>", parse_mode="HTML")
    await _send_next_vacancy_card(message.bot, message.chat.id, user, db, state)


@router.callback_query(F.data.startswith("vswipe:"))
async def cb_vacancy_swipe(
    callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession
) -> None:
    await _clear_dangling_text_state(state)
    parts = callback.data.split(":", 2)
    if len(parts) < 3:
        await callback.answer("Некорректное действие", show_alert=True)
        return
    action = parts[1]
    vac_uuid = _parse_uuid(parts[2])
    if action not in ("like", "skip") or not vac_uuid:
        await callback.answer("Некорректное действие", show_alert=True)
        return

    try:
        res = await perform_vacancy_swipe(
            db,
            vacancy_id=vac_uuid,
            candidate_user_id=user.id,
            actor_side="candidate",
            action=action,
        )
    except QuotaExceededError as exc:
        await callback.answer(exc.message, show_alert=True)
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Открыть диалоги", callback_data="match:list")],
                [InlineKeyboardButton(text="💎 Оформить Премиум", callback_data="buy:premium_1m")],
                [InlineKeyboardButton(text="📱 Открыть Mini App", web_app=WebAppInfo(url=settings.webapp_url))],
            ]
        )
        await callback.bot.send_message(
            chat_id=callback.from_user.id,
            text=f"⏳ <b>{html.escape(exc.message)}</b>\n\nС Премиумом отклики безлимитные, а ответы на приглашения HR всегда бесплатны.",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return
    except AlreadySwipedError:
        await callback.answer("Вакансия уже оценена")
        await _strip_markup_safe(callback.message)
        await _send_next_vacancy_card(callback.bot, callback.from_user.id, user, db, state)
        return
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    await _strip_markup_safe(callback.message)
    if res.get("is_match") and res.get("match_id"):
        await callback.answer("🎉 Мэтч!")
        await callback.bot.send_message(
            chat_id=callback.from_user.id,
            text=(
                "🎉 <b>Взаимный мэтч по вакансии!</b>\n\n"
                "Рекрутер также заинтересован в вашем профиле. Перейдите в чат в Mini App:"
            ),
            parse_mode="HTML",
            reply_markup=vacancy_match_keyboard(res["match_id"], is_hr=False),
        )
        return

    await callback.answer("❤️ Отклик отправлен!" if action == "like" else "👎 Пропущено")
    await _send_next_vacancy_card(callback.bot, callback.from_user.id, user, db, state)


# ─────────────────────────────────────────────────────────────
# Фильтры и жалобы на вакансии (Соискатель)
# ─────────────────────────────────────────────────────────────
@router.callback_query(F.data.startswith("vfilter:"))
async def cb_vacancy_filters(
    callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession
) -> None:
    await _clear_dangling_text_state(state)
    flt = await _get_student_filters(state)
    parts = callback.data.split(":")
    sub = parts[1] if len(parts) > 1 else "menu"

    if sub == "menu":
        await callback.answer()
        await _edit_or_send(
            callback,
            _format_vacancy_filters_text(flt),
            vacancy_filters_keyboard(flt),
        )
        return

    if sub == "dir" and len(parts) > 2:
        val = parts[2]
        flt["direction"] = None if flt.get("direction") == val else val
        await _save_student_filters(state, flt)
        await callback.answer()
        await _edit_or_send(callback, _format_vacancy_filters_text(flt), vacancy_filters_keyboard(flt))
        return

    if sub == "wf" and len(parts) > 2:
        val = parts[2]
        flt["work_format"] = None if flt.get("work_format") == val else val
        await _save_student_filters(state, flt)
        await callback.answer()
        await _edit_or_send(callback, _format_vacancy_filters_text(flt), vacancy_filters_keyboard(flt))
        return

    if sub == "emp" and len(parts) > 2:
        val = parts[2]
        flt["employment_type"] = None if flt.get("employment_type") == val else val
        await _save_student_filters(state, flt)
        await callback.answer()
        await _edit_or_send(callback, _format_vacancy_filters_text(flt), vacancy_filters_keyboard(flt))
        return

    if sub == "paid":
        flt["only_paid"] = not bool(flt.get("only_paid"))
        await _save_student_filters(state, flt)
        await callback.answer()
        await _edit_or_send(callback, _format_vacancy_filters_text(flt), vacancy_filters_keyboard(flt))
        return

    if sub == "query":
        await state.set_state(VacancyFilterState.waiting_query)
        await _save_student_filters(state, flt)
        await callback.answer()
        await _edit_or_send(
            callback,
            "🔎 <b>Введите ключевое слово для поиска по вакансиям</b>\n(например, <code>Python</code>, <code>Аналитик</code> или <code>-</code> для очистки):",
            None,
        )
        return

    if sub == "reset":
        flt = _default_student_filters()
        await _save_student_filters(state, flt)
        await callback.answer("Фильтры сброшены")
        await _edit_or_send(callback, _format_vacancy_filters_text(flt), vacancy_filters_keyboard(flt))
        return

    if sub == "apply":
        await callback.answer("Фильтры применены")
        await _strip_markup_safe(callback.message)
        await _send_next_vacancy_card(callback.bot, callback.from_user.id, user, db, state)
        return

    await callback.answer()


@router.message(VacancyFilterState.waiting_query)
async def msg_vacancy_filter_query(
    message: Message, state: FSMContext, user: User, db: AsyncSession
) -> None:
    flt = await _get_student_filters(state)
    txt = (message.text or "").strip()
    if txt in ("-", "сброс", "/clear"):
        flt["q"] = None
    elif await _handle_text_fsm_escape(
        message,
        state,
        user,
        db,
        txt,
        "Ввод поискового запроса отменён.",
        on_explicit_cancel=lambda: _send_next_vacancy_card(message.bot, message.chat.id, user, db, state),
    ):
        return
    elif txt:
        flt["q"] = txt[:80]
    await _clear_input_state(state)
    await _save_student_filters(state, flt)
    await _send_next_vacancy_card(message.bot, message.chat.id, user, db, state)


@router.callback_query(F.data.startswith("vreport:reason:"))
async def cb_vacancy_report_submit(
    callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession
) -> None:
    await _clear_dangling_text_state(state)
    parts = callback.data.split(":", 3)
    if len(parts) < 4:
        await callback.answer("Ошибка", show_alert=True)
        return
    reason_code = parts[2]
    vac_uuid = _parse_uuid(parts[3])
    if not vac_uuid:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return

    reason_text = _REPORT_REASON_LABELS.get(reason_code, reason_code)
    try:
        await report_vacancy(db, vac_uuid, user.id, reason_text)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    try:
        await perform_vacancy_swipe(
            db,
            vacancy_id=vac_uuid,
            candidate_user_id=user.id,
            actor_side="candidate",
            action="skip",
        )
    except VacancyDomainError:
        pass

    await callback.answer("Жалоба отправлена")
    await _edit_or_send(callback, "🚨 <b>Жалоба отправлена модераторам.</b> Спасибо за бдительность!")
    await _send_next_vacancy_card(callback.bot, callback.from_user.id, user, db, state)


@router.callback_query(F.data.startswith("vreport:"))
async def cb_vacancy_report_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await _clear_dangling_text_state(state)
    vac_hex = callback.data.split(":", 1)[1]
    vac_uuid = _parse_uuid(vac_hex)
    if not vac_uuid:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    await callback.answer()
    await _edit_or_send(
        callback,
        "🚨 <b>Выберите причину жалобы на вакансию:</b>",
        vacancy_report_keyboard(vac_uuid),
    )


# ─────────────────────────────────────────────────────────────
# Фильтры и свайпы HR-подбора
# ─────────────────────────────────────────────────────────────
@router.callback_query(F.data.in_({"hrvac:list", "hrvac:select"}))
async def cb_hr_vacancies_list(
    callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession
) -> None:
    await _clear_dangling_text_state(state)
    await callback.answer()
    await _show_hr_vacancies_menu(callback.bot, callback.from_user.id, user, db, edit_callback=callback)


@router.callback_query(F.data.startswith("hrvac:quota_req:"))
async def cb_hr_quota_request(
    callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession
) -> None:
    await _clear_dangling_text_state(state)
    raw_emp = callback.data.split(":", 2)[2]
    try:
        emp_id = int(raw_emp)
    except ValueError:
        await callback.answer("Компания не найдена", show_alert=True)
        return

    try:
        ctx = await resolve_hr_context(db, user_id=user.id, requested_employer_id=emp_id)
        await notify_admins_quota_request(db, ctx.employer)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    await callback.answer("Запрос отправлен администраторам")
    await _edit_or_send(
        callback,
        f"📈 <b>Запрос на расширение квоты для «{html.escape(ctx.employer.company_name)}» отправлен администраторам!</b>",
    )


@router.callback_query(F.data.startswith("hrvac:flt:"))
async def cb_hr_filters_menu(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_dangling_text_state(state)
    vac_uuid = _parse_uuid(callback.data.split(":", 2)[2])
    if not vac_uuid:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    vacancy = await get_vacancy_by_id(db, vac_uuid)
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    try:
        await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    if vacancy.status != "active":
        await callback.answer("Вакансия сейчас неактивна и недоступна для свайпов.", show_alert=True)
        return

    flt = await _get_hr_filters(state)
    await callback.answer()
    await _edit_or_send(
        callback,
        _format_hr_filters_text(vacancy.title, flt),
        hr_candidate_filters_keyboard(vac_uuid, flt),
    )


@router.callback_query(F.data.startswith("hrvac:fver:"))
async def cb_hr_filter_verified(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_dangling_text_state(state)
    vac_uuid = _parse_uuid(callback.data.split(":", 2)[2])
    vacancy = await get_vacancy_by_id(db, vac_uuid) if vac_uuid else None
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    try:
        await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    if vacancy.status != "active":
        await callback.answer("Вакансия сейчас неактивна и недоступна для свайпов.", show_alert=True)
        return

    flt = await _get_hr_filters(state)
    flt["only_verified"] = not bool(flt.get("only_verified"))
    await _save_hr_filters(state, flt)
    await callback.answer()
    await _edit_or_send(
        callback,
        _format_hr_filters_text(vacancy.title, flt),
        hr_candidate_filters_keyboard(vac_uuid, flt),
    )


@router.callback_query(F.data.startswith("hrvac:fwf:"))
async def cb_hr_filter_wf(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_dangling_text_state(state)
    parts = callback.data.split(":", 3)
    if len(parts) < 4:
        await callback.answer("Ошибка", show_alert=True)
        return
    wf_val = parts[2]
    vac_uuid = _parse_uuid(parts[3])
    vacancy = await get_vacancy_by_id(db, vac_uuid) if vac_uuid else None
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    try:
        await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    if vacancy.status != "active":
        await callback.answer("Вакансия сейчас неактивна и недоступна для свайпов.", show_alert=True)
        return

    flt = await _get_hr_filters(state)
    flt["work_format"] = None if flt.get("work_format") == wf_val else wf_val
    await _save_hr_filters(state, flt)
    await callback.answer()
    await _edit_or_send(
        callback,
        _format_hr_filters_text(vacancy.title, flt),
        hr_candidate_filters_keyboard(vac_uuid, flt),
    )


async def _return_to_hr_deck_or_menu(
    bot,
    chat_id: int,
    user: User,
    db: AsyncSession,
    state: FSMContext,
    vac_uuid: Optional[uuid.UUID],
) -> None:
    if vac_uuid:
        vacancy = await get_vacancy_by_id(db, vac_uuid)
        if vacancy:
            try:
                ctx = await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
                await state.update_data(hr_active_vacancy_id=vac_uuid.hex)
                await _send_next_hr_candidate_card(bot, chat_id, db, ctx, vac_uuid, state)
                return
            except VacancyDomainError:
                pass
    await _show_hr_vacancies_menu(bot, chat_id, user, db)


@router.callback_query(F.data.startswith("hrvac:fskills:"))
async def cb_hr_filter_skills(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_dangling_text_state(state)
    vac_uuid = _parse_uuid(callback.data.split(":", 2)[2])
    vacancy = await get_vacancy_by_id(db, vac_uuid) if vac_uuid else None
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    try:
        await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    if vacancy.status != "active":
        await callback.answer("Вакансия сейчас неактивна и недоступна для свайпов.", show_alert=True)
        return

    flt = await _get_hr_filters(state)
    await state.set_state(HRSwipeState.waiting_skills_filter)
    await state.update_data(hr_active_vacancy_id=vac_uuid.hex, hr_filters=flt)
    await callback.answer()
    await _edit_or_send(
        callback,
        "🛠 <b>Введите ключевые навыки через запятую</b>\n(например, <code>Python, SQL</code> или <code>-</code> для сброса):",
        None,
    )


@router.message(HRSwipeState.waiting_skills_filter)
async def msg_hr_filter_skills(
    message: Message, state: FSMContext, user: User, db: AsyncSession
) -> None:
    data = await state.get_data()
    vac_uuid = _parse_uuid(data.get("hr_active_vacancy_id"))
    flt = await _get_hr_filters(state)
    txt = (message.text or "").strip()
    if txt in ("-", "сброс", "/clear"):
        flt["skills_q"] = None
    elif await _handle_text_fsm_escape(
        message,
        state,
        user,
        db,
        txt,
        "Ввод фильтра навыков отменён.",
        on_explicit_cancel=lambda: _return_to_hr_deck_or_menu(message.bot, message.chat.id, user, db, state, vac_uuid),
    ):
        return
    elif txt:
        flt["skills_q"] = txt[:100]
    await _clear_input_state(state)
    await _save_hr_filters(state, flt)
    await _return_to_hr_deck_or_menu(message.bot, message.chat.id, user, db, state, vac_uuid)


@router.callback_query(F.data.startswith("hrvac:freset:"))
async def cb_hr_filter_reset(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    await _clear_dangling_text_state(state)
    vac_uuid = _parse_uuid(callback.data.split(":", 2)[2])
    vacancy = await get_vacancy_by_id(db, vac_uuid) if vac_uuid else None
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    try:
        await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    flt = _default_hr_filters()
    await _save_hr_filters(state, flt)
    await callback.answer("Фильтры сброшены")
    await _edit_or_send(
        callback,
        _format_hr_filters_text(vacancy.title, flt),
        hr_candidate_filters_keyboard(vac_uuid, flt),
    )


@router.callback_query(F.data.startswith("hrvac:"))
async def cb_hr_select_vacancy(
    callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession
) -> None:
    await _clear_dangling_text_state(state)
    vac_hex = callback.data.split(":", 1)[1]
    vac_uuid = _parse_uuid(vac_hex)
    if not vac_uuid:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    vacancy = await get_vacancy_by_id(db, vac_uuid)
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    try:
        ctx = await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        await _edit_or_send(callback, f"⚠️ {html.escape(exc.message)}")
        return

    if vacancy.status != "active":
        await callback.answer("Вакансия сейчас неактивна и недоступна для свайпов.", show_alert=True)
        return

    await state.update_data(hr_active_vacancy_id=vac_uuid.hex)
    await callback.answer()
    await _strip_markup_safe(callback.message)
    await _send_next_hr_candidate_card(callback.bot, callback.from_user.id, db, ctx, vac_uuid, state)


# ─────────────────────────────────────────────────────────────
# Свайпы кандидатов (HR)
# ─────────────────────────────────────────────────────────────
@router.callback_query(F.data.startswith("hrswipe:letter:"))
async def cb_hr_letter_start(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession) -> None:
    parts = callback.data.split(":", 3)
    if len(parts) < 4:
        await callback.answer("Некорректные данные", show_alert=True)
        return
    vac_uuid = _parse_uuid(parts[2])
    try:
        cand_id = int(parts[3])
    except ValueError:
        cand_id = 0
    if not vac_uuid or not cand_id:
        await callback.answer("Некорректные данные", show_alert=True)
        return

    vacancy = await get_vacancy_by_id(db, vac_uuid)
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return
    try:
        await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    if vacancy.status != "active":
        await callback.answer("Вакансия сейчас неактивна и недоступна для свайпов.", show_alert=True)
        return

    flt = await _get_hr_filters(state)
    await state.set_state(HRSwipeState.waiting_invite_note)
    await state.update_data(
        hr_letter_vac_id=vac_uuid.hex,
        hr_letter_cand_id=cand_id,
        hr_active_vacancy_id=vac_uuid.hex,
        hr_filters=flt,
    )
    await callback.answer()
    await _strip_markup_safe(callback.message)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✕ Отмена", callback_data=f"hrvac:{vac_uuid.hex}")]]
    )
    await callback.bot.send_message(
        chat_id=callback.from_user.id,
        text=(
            "💌 <b>Персональное приглашение кандидату</b>\n\n"
            "Напишите сообщение кандидату (до 300 символов) — оно будет отправлено вместе с приглашением:"
        ),
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.message(HRSwipeState.waiting_invite_note)
async def msg_hr_invite_note(
    message: Message, state: FSMContext, user: User, db: AsyncSession
) -> None:
    raw_text = (message.text or "").strip()
    data = await state.get_data()
    vac_uuid = _parse_uuid(data.get("hr_letter_vac_id"))
    cand_id = data.get("hr_letter_cand_id")

    if await _handle_text_fsm_escape(
        message,
        state,
        user,
        db,
        raw_text,
        "Отправка приглашения отменена.",
        on_explicit_cancel=lambda: _return_to_hr_deck_or_menu(message.bot, message.chat.id, user, db, state, vac_uuid),
    ):
        return

    if not raw_text:
        await message.answer("✏️ Напишите текст приглашения (или отправьте /cancel для отмены):")
        return

    await _clear_input_state(state)

    if not vac_uuid or not cand_id:
        await message.answer("⚠️ Не удалось определить вакансию или кандидата.")
        await _show_hr_vacancies_menu(message.bot, message.chat.id, user, db)
        return

    vacancy = await get_vacancy_by_id(db, vac_uuid)
    if not vacancy:
        await message.answer("⚠️ Вакансия не найдена.")
        return

    try:
        ctx = await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
        res = await perform_vacancy_swipe(
            db,
            vacancy_id=vac_uuid,
            candidate_user_id=int(cand_id),
            actor_side="hr",
            action="like",
            comment=raw_text[:300],
            actor_employer_id=ctx.employer.id,
            actor_recruiter_id=ctx.recruiter.id if ctx.recruiter else None,
        )
    except QuotaExceededError as exc:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📈 Запросить расширение тарифа", callback_data=f"hrvac:quota_req:{vacancy.employer_id}")],
                [InlineKeyboardButton(text="🔄 Другие вакансии", callback_data="hrvac:list")],
            ]
        )
        await message.answer(f"⏳ <b>{html.escape(exc.message)}</b>", parse_mode="HTML", reply_markup=kb)
        return
    except AlreadySwipedError:
        await message.answer("ℹ️ Кандидат уже оценён по этой вакансии.")
        await _send_next_hr_candidate_card(message.bot, message.chat.id, db, ctx, vac_uuid, state)
        return
    except VacancyDomainError as exc:
        await message.answer(f"⚠️ {html.escape(exc.message)}", parse_mode="HTML")
        return

    await state.update_data(hr_active_vacancy_id=vac_uuid.hex)
    if res.get("is_match") and res.get("match_id"):
        await message.answer(
            "🎉 <b>Взаимный мэтч с кандидатом!</b>\n\n"
            "Приглашение доставлено. Откройте чат в Mini App, чтобы продолжить общение:",
            parse_mode="HTML",
            reply_markup=vacancy_match_keyboard(res["match_id"], is_hr=True, next_vac_hex=vac_uuid.hex),
        )
        return

    await message.answer("💌 <b>Приглашение с сообщением отправлено кандидату!</b>", parse_mode="HTML")
    await _send_next_hr_candidate_card(message.bot, message.chat.id, db, ctx, vac_uuid, state)


@router.callback_query(F.data.startswith("hrswipe:resume:"))
async def cb_hr_candidate_resume(
    callback: CallbackQuery, user: User, db: AsyncSession
) -> None:
    """Отправляет PDF-резюме кандидата HR-рекрутеру по нажатию кнопки в карточке."""
    parts = callback.data.split(":", 3)
    if len(parts) < 4:
        await callback.answer("Некорректный запрос", show_alert=True)
        return
    vac_uuid = _parse_uuid(parts[2])
    try:
        cand_id = int(parts[3])
    except ValueError:
        cand_id = 0
    if not vac_uuid or not cand_id:
        await callback.answer("Некорректные данные", show_alert=True)
        return

    vacancy = await get_vacancy_by_id(db, vac_uuid)
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return

    try:
        await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    res = await db.execute(
        select(Profile, User, UserPrivacy)
        .join(User, Profile.user_id == User.id)
        .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
        .where(Profile.user_id == cand_id)
    )
    row = res.first()
    if not row:
        await callback.answer("Кандидат не найден", show_alert=True)
        return
    prof, target_user, priv = row
    if not await visibility.allowed(db, cand_id, 'employers') or not target_user.is_active or not prof.is_visible or (priv and priv.allow_employer_access is False):
        await callback.answer("Анкета скрыта настройками приватности", show_alert=True)
        return
    resume_ref = prof.career_resume_url
    if not resume_ref:
        await callback.answer("PDF-резюме не прикреплено", show_alert=True)
        return

    pdf_bytes: Optional[bytes] = None
    if resume_ref.startswith("local_resume:"):
        safe_name = os.path.basename(resume_ref.split(":", 1)[1])
        local_path = os.path.join(os.path.abspath("uploads/resumes"), safe_name)
        if os.path.exists(local_path):
            with open(local_path, "rb") as fh:
                pdf_bytes = fh.read()
    else:
        try:
            pdf_bytes, _ctype = await asyncio.to_thread(get_object_data, resume_ref)
        except Exception as exc:
            logger.warning(f"Bot resume MinIO fetch failed for user {cand_id}: {exc}")

    if not pdf_bytes:
        await callback.answer("Файл резюме временно недоступен", show_alert=True)
        return

    out_name = os.path.basename(prof.career_resume_filename or "resume.pdf")
    if not out_name.lower().endswith(".pdf"):
        out_name += ".pdf"

    await callback.answer("📄 Отправляю PDF...")
    await callback.message.answer_document(
        document=BufferedInputFile(pdf_bytes, filename=out_name),
        caption=f"📄 Резюме кандидата <b>{html.escape(prof.name or 'Студент')}</b>",
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("hrswipe:"))
async def cb_hr_candidate_swipe(
    callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession
) -> None:
    await _clear_dangling_text_state(state)
    parts = callback.data.split(":", 3)
    if len(parts) < 4:
        await callback.answer("Некорректное действие", show_alert=True)
        return
    action = parts[1]
    vac_uuid = _parse_uuid(parts[2])
    try:
        cand_id = int(parts[3])
    except ValueError:
        cand_id = 0

    if action not in ("like", "skip") or not vac_uuid or not cand_id:
        await callback.answer("Некорректное действие", show_alert=True)
        return

    vacancy = await get_vacancy_by_id(db, vac_uuid)
    if not vacancy:
        await callback.answer("Вакансия не найдена", show_alert=True)
        return

    try:
        ctx = await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
        res = await perform_vacancy_swipe(
            db,
            vacancy_id=vac_uuid,
            candidate_user_id=cand_id,
            actor_side="hr",
            action=action,
            actor_employer_id=ctx.employer.id,
            actor_recruiter_id=ctx.recruiter.id if ctx.recruiter else None,
        )
    except QuotaExceededError as exc:
        await callback.answer(exc.message, show_alert=True)
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📈 Запросить расширение тарифа", callback_data=f"hrvac:quota_req:{vacancy.employer_id}")],
                [InlineKeyboardButton(text="🔄 Другие вакансии", callback_data="hrvac:list")],
            ]
        )
        await callback.bot.send_message(
            chat_id=callback.from_user.id,
            text=f"⏳ <b>{html.escape(exc.message)}</b>",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return
    except AlreadySwipedError:
        await callback.answer("Кандидат уже оценён")
        await _strip_markup_safe(callback.message)
        try:
            ctx = await resolve_hr_context(db, user_id=user.id, requested_employer_id=vacancy.employer_id)
            await _send_next_hr_candidate_card(callback.bot, callback.from_user.id, db, ctx, vac_uuid, state)
        except VacancyDomainError:
            pass
        return
    except VacancyDomainError as exc:
        await callback.answer(exc.message, show_alert=True)
        return

    await _strip_markup_safe(callback.message)
    await state.update_data(hr_active_vacancy_id=vac_uuid.hex)
    if res.get("is_match") and res.get("match_id"):
        await callback.answer("🎉 Мэтч!")
        await callback.bot.send_message(
            chat_id=callback.from_user.id,
            text=(
                "🎉 <b>Взаимный мэтч с кандидатом!</b>\n\n"
                "Кандидат уже откликался на эту вакансию. Откройте чат в Mini App:"
            ),
            parse_mode="HTML",
            reply_markup=vacancy_match_keyboard(res["match_id"], is_hr=True, next_vac_hex=vac_uuid.hex),
        )
        return

    await callback.answer("❤️ Приглашение отправлено!" if action == "like" else "👎 Кандидат пропущен")
    await _send_next_hr_candidate_card(callback.bot, callback.from_user.id, db, ctx, vac_uuid, state)
"""
WebSocket-менеджер и обработчик real-time чатов по вакансиям
(/api/ws/vacancy-chat/{match_id}) для Telegram Mini App и веб-кабинета HR.
"""
import logging
import os
import uuid
from typing import Dict, Optional, Set
from urllib.parse import urlparse

from fastapi import WebSocket, WebSocketDisconnect

import database.session as _db_session
from fastapi import HTTPException
from web.services import mini_sessions
from bot.config import settings
from bot.utils import dynamic_settings
from database.crud import get_user
from database.vacancy_crud import (
    get_employer_by_id,
    get_recruiter_link,
    get_vacancy_match_by_id,
    mark_vacancy_messages_read,
)
from web.dependencies import decode_token, is_token_revoked

logger = logging.getLogger(__name__)

_DEFAULT_SESSION_LOCAL = _db_session.AsyncSessionLocal
AsyncSessionLocal = _DEFAULT_SESSION_LOCAL


def _get_session_factory():
    """Возвращает фабрику сессий, поддерживая monkey-patching в тестах."""
    if AsyncSessionLocal is not _DEFAULT_SESSION_LOCAL:
        return AsyncSessionLocal
    if _db_session.AsyncSessionLocal is not _DEFAULT_SESSION_LOCAL:
        return _db_session.AsyncSessionLocal
    if dynamic_settings.AsyncSessionLocal is not _DEFAULT_SESSION_LOCAL:
        return dynamic_settings.AsyncSessionLocal
    return AsyncSessionLocal


def validate_ws_origin(websocket: WebSocket) -> bool:
    """Проверка Origin для защиты от Cross-Site WebSocket Hijacking (CSWSH)."""
    origin = websocket.headers.get("origin")
    if not origin:
        return True

    parsed = urlparse(origin)
    origin_host = (parsed.hostname or "").lower()
    if not origin_host:
        return False

    is_dev = (
        getattr(settings, "DEBUG", False)
        or os.getenv("DEBUG", "false").lower() == "true"
        or os.getenv("TESTING") == "true"
        or str(settings.DATABASE_URL).startswith("sqlite")
    )
    domain_host = urlparse(settings.DOMAIN).hostname if settings.DOMAIN else "stud-match.ru"
    allowed_hosts = {
        "stud-match.ru",
        "www.stud-match.ru",
        "landing.stud-match.ru",
        "hr.stud-match.ru",
        "web.telegram.org",
        "t.me",
    }
    if domain_host:
        allowed_hosts.add(domain_host.lower())
    if is_dev:
        allowed_hosts.update({"localhost", "127.0.0.1", "0.0.0.0"})

    return (
        origin_host in allowed_hosts
        or origin_host.endswith(".stud-match.ru")
        or origin_host.endswith(".telegram.org")
    )


class VacancyChatConnectionManager:
    """Менеджер WebSocket-комнат для чатов «Вакансия ↔ Кандидат»."""

    def __init__(self) -> None:
        self.active_rooms: Dict[str, Dict[str, Set[WebSocket]]] = {}

    @staticmethod
    def _participant_key(actor_side: str, participant_id: int) -> str:
        return f"{actor_side}:{participant_id}"

    async def connect(
        self,
        websocket: WebSocket,
        match_id: str,
        actor_side: str,
        participant_id: int,
    ) -> None:
        await websocket.accept()
        room = self.active_rooms.setdefault(str(match_id), {})
        key = self._participant_key(actor_side, participant_id)
        room.setdefault(key, set()).add(websocket)

    def disconnect(
        self,
        websocket: WebSocket,
        match_id: str,
        actor_side: str,
        participant_id: int,
    ) -> None:
        room_id = str(match_id)
        room = self.active_rooms.get(room_id)
        if not room:
            return
        key = self._participant_key(actor_side, participant_id)
        sockets = room.get(key)
        if sockets:
            sockets.discard(websocket)
            if not sockets:
                room.pop(key, None)
        if not room:
            self.active_rooms.pop(room_id, None)

    def is_side_online(self, match_id: str, actor_side: str) -> bool:
        room = self.active_rooms.get(str(match_id), {})
        prefix = f"{actor_side}:"
        return any(k.startswith(prefix) and len(socks) > 0 for k, socks in room.items())

    async def broadcast_to_match(self, match_id: str, payload: dict) -> None:
        room_id = str(match_id)
        room = self.active_rooms.get(room_id)
        if not room:
            return
        dead: list = []
        for pkey, sockets in list(room.items()):
            for ws in list(sockets):
                try:
                    if not await mini_sessions.socket_active(ws, _get_session_factory()):
                        dead.append((pkey, ws))
                        continue
                    await ws.send_json(payload)
                except Exception:
                    dead.append((pkey, ws))
        for pkey, ws in dead:
            sockets = room.get(pkey)
            if sockets:
                sockets.discard(ws)
                if not sockets:
                    room.pop(pkey, None)
        if not room:
            self.active_rooms.pop(room_id, None)


vacancy_chat_manager = VacancyChatConnectionManager()


async def vacancy_chat_websocket_endpoint(websocket: WebSocket, match_id: str) -> None:
    """WebSocket-хендлер для /api/ws/vacancy-chat/{match_id} с dual-auth и CSWSH-защитой."""
    if not validate_ws_origin(websocket):
        origin = websocket.headers.get("origin")
        logger.warning(f"[SECURITY] CSWSH rejected on vacancy WS from origin: {origin!r}")
        await websocket.close(code=1008)
        return

    try:
        match_uuid = uuid.UUID(match_id)
    except Exception:
        await websocket.close(code=1003)
        return

    eff_role = (
        websocket.query_params.get("role")
        or websocket.query_params.get("as_role")
        or ""
    ).strip().lower() or None
    req_emp_raw = websocket.query_params.get("employer_id")
    has_req_emp = bool(req_emp_raw is not None and str(req_emp_raw).strip())
    prefer_employer_cookie = (eff_role == "hr") or (
        has_req_emp and eff_role != "candidate"
    )

    if prefer_employer_cookie:
        cookie_token = (
            websocket.cookies.get("employer_token")
            or websocket.cookies.get("student_token")
        )
    else:
        cookie_token = (
            websocket.cookies.get("student_token")
            or websocket.cookies.get("employer_token")
        )

    token = websocket.query_params.get("token") or cookie_token
    if not token:
        await websocket.close(code=1008)
        return

    payload = decode_token(token)
    if not payload:
        await websocket.close(code=1008)
        return

    actor_side: Optional[str] = None
    participant_id: Optional[int] = None

    session_factory = _get_session_factory()
    async with session_factory() as db:
        match = await get_vacancy_match_by_id(db, match_uuid)
        if not match or match.status != "active":
            await websocket.close(code=1008)
            return

        if "employer_id" in payload:
            if eff_role == "candidate":
                await websocket.close(code=1008)
                return
            try:
                emp_id = int(payload["employer_id"])
            except Exception:
                await websocket.close(code=1008)
                return
            if await is_token_revoked(payload, "employer", emp_id):
                await websocket.close(code=1008)
                return
            employer = await get_employer_by_id(db, emp_id)
            if not employer or not employer.is_active or match.employer_id != employer.id:
                await websocket.close(code=1008)
                return
            actor_side = "hr"
            participant_id = employer.id
        elif "user_id" in payload:
            try:
                user_id = int(payload["user_id"])
            except Exception:
                await websocket.close(code=1008)
                return
            ws_user = await get_user(db, user_id)
            if not ws_user or not ws_user.is_active or ws_user.deactivated:
                await websocket.close(code=1008)
                return

            try:
                websocket.mini_session_id = await mini_sessions.require_session(db, payload)
            except HTTPException:
                await websocket.close(code=1008)
                return
            as_role = eff_role or ""

            is_candidate = match.candidate_user_id == ws_user.id
            rec_link = await get_recruiter_link(db, match.employer_id, ws_user.id)
            is_hr_recruiter = bool(
                rec_link
                and rec_link.is_active
                and match.employer
                and match.employer.is_active
            )
            if req_emp_raw is not None and str(req_emp_raw).strip():
                try:
                    if int(req_emp_raw) != match.employer_id:
                        is_hr_recruiter = False
                except Exception:
                    is_hr_recruiter = False

            if as_role == "hr":
                if is_hr_recruiter:
                    actor_side = "hr"
                    participant_id = match.employer_id
            elif as_role == "candidate":
                if is_candidate:
                    actor_side = "candidate"
                    participant_id = ws_user.id
            else:
                if is_candidate and not req_emp_raw:
                    actor_side = "candidate"
                    participant_id = ws_user.id
                elif is_hr_recruiter:
                    actor_side = "hr"
                    participant_id = match.employer_id

            if not actor_side or participant_id is None:
                await websocket.close(code=1008)
                return
        else:
            await websocket.close(code=1008)
            return

    await vacancy_chat_manager.connect(websocket, match_id, actor_side, participant_id)
    await vacancy_chat_manager.broadcast_to_match(
        match_id, {"type": "user_online", "actor_side": actor_side}
    )

    try:
        while True:
            data = await websocket.receive_json()
            if not await mini_sessions.socket_active(websocket, session_factory):
                return
            event_type = data.get("type") if isinstance(data, dict) else None
            if event_type == "ping":
                await websocket.send_json({"type": "pong"})
            elif event_type == "typing":
                await vacancy_chat_manager.broadcast_to_match(
                    match_id, {"type": "typing", "actor_side": actor_side}
                )
            elif event_type == "read":
                sf = _get_session_factory()
                async with sf() as db:
                    await mark_vacancy_messages_read(db, match_uuid, actor_side)
                await vacancy_chat_manager.broadcast_to_match(
                    match_id, {"type": "read", "reader_side": actor_side}
                )
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        vacancy_chat_manager.disconnect(websocket, match_id, actor_side, participant_id)
        if not vacancy_chat_manager.is_side_online(match_id, actor_side):
            await vacancy_chat_manager.broadcast_to_match(
                match_id, {"type": "user_offline", "actor_side": actor_side}
            )

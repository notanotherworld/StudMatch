"""Personal attachments live in the private MinIO documents bucket, never static."""
import asyncio
import base64
import hashlib
import io
import re
from uuid import UUID, uuid4

from fastapi import Depends, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from bot.config import settings
from bot.utils import minio_client
from database.models import ChatMessage

LIMIT = 8 * 1024 * 1024
PATH = '/api/webapp/matches/{match_id}/messages/media'


def prepare(raw, mime):
    if mime in ('image/jpeg', 'image/png', 'image/webp'):
        try:
            with Image.open(io.BytesIO(raw), formats=('JPEG', 'PNG', 'WEBP')) as image:
                if image.width * image.height > 20000000 or Image.MIME[image.format] != mime:
                    raise ValueError
                image.thumbnail((2048, 2048))
                clean = ImageOps.exif_transpose(image).convert('RGB')
                clean.info.clear()
                buf = io.BytesIO()
                clean.save(buf, 'JPEG', quality=88)
                return 'photo', 'image/jpeg', buf.getvalue()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise HTTPException(415, 'Не удалось прочитать фото') from None
    header = raw[:65536]
    if len(raw) > 80 and (
        (mime == 'audio/webm' and header.startswith(bytes.fromhex('1a45dfa3'))
         and b'webm' in header and b'OpusHead' in header and b'V_' not in header)
        or (mime == 'audio/ogg' and header.startswith(b'OggS') and b'OpusHead' in header)
        or (mime == 'audio/mp4' and raw[4:8] == b'ftyp' and b'mp4a' in raw
            and b'mdat' in raw and b'soun' in raw and b'vide' not in raw)
    ):
        return 'voice', mime, raw
    raise HTTPException(415, 'Выберите фото JPEG, PNG, WebP или запишите голосовое сообщение')


async def store(key, data, mime):
    bucket = settings.MINIO_BUCKET_DOCUMENTS
    await minio_client.ensure_bucket(bucket)
    await asyncio.to_thread(minio_client.get_minio_client().put_object, bucket, key,
                            io.BytesIO(data), len(data), content_type=mime)


async def retrieve(key):
    data, _ = await asyncio.to_thread(minio_client.get_object_data,
                                      settings.MINIO_BUCKET_DOCUMENTS + '/' + key)
    return data


def install(router):
    from web.routers import webapp as api

    async def authorize(match_id, student, db):
        match = await api.get_match_by_id(db, match_id)
        if not match:
            raise HTTPException(404, 'Мэтч не найден')
        if student.id not in (match.user1_id, match.user2_id):
            raise HTTPException(403, 'Доступ запрещён')
        partner = match.user2_id if student.id == match.user1_id else match.user1_id
        if not await api.contact_allowed(db, student.id, partner):
            raise HTTPException(403, 'Чат недоступен')
        return partner

    @router.post(PATH)
    async def upload(match_id: UUID, file: UploadFile, client_message_id: UUID = Form(...),
                     student=Depends(api.get_current_student), db=Depends(api.get_db)):
        sender = student.id
        await api.check_webapp_rate_limit(sender, 'chat_msg', limit=2, window_seconds=1.0)
        partner = await authorize(match_id, student, db)
        privacy = await api.get_or_create_user_privacy(db, partner)
        if privacy.message_permission == 'nobody' or (
            privacy.message_permission == 'verified_only' and not student.email_verified
        ):
            raise HTTPException(403, 'Пользователь ограничил входящие сообщения')
        raw = await file.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise HTTPException(413, 'Файл больше 8 МБ')
        mime = (file.content_type or '').split(';')[0].lower().strip()
        digest = hashlib.sha256(mime.encode() + b':' + raw).hexdigest()
        lookup = select(ChatMessage).where(ChatMessage.match_id == match_id,
            ChatMessage.sender_id == sender, ChatMessage.client_message_id == client_message_id)

        def duplicate(previous):
            if previous.deleted_at or not (previous.media_key or '').endswith('-' + digest):
                raise HTTPException(409, 'Идентификатор сообщения уже использован')
            return {'status': 'ok', 'message': api._sent_message(previous)}

        previous = await db.scalar(lookup)
        if previous:
            return duplicate(previous)
        kind, content_type, data = await asyncio.to_thread(prepare, raw, mime)
        key = f'chat-media/{match_id}/{uuid4().hex}-{digest}'
        msg = ChatMessage(match_id=match_id, sender_id=sender, client_message_id=client_message_id,
                          msg_type=kind, media_key=key, media_type=content_type,
                          text='Фото' if kind == 'photo' else 'Голосовое сообщение')
        # Reserve the unique id before writing any object, including concurrent retries.
        db.add(msg)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            previous = await db.scalar(lookup)
            if not previous:
                raise
            return duplicate(previous)
        try:
            await store(key, data, content_type)
        except Exception:
            await db.rollback()
            raise HTTPException(503, 'Хранилище временно недоступно') from None
        await db.commit()
        result = api._sent_message(msg)
        await api.chat_manager.broadcast_to_match(str(match_id), {'type': 'new_message', 'message': result})
        return {'status': 'ok', 'message': result}

    @router.get(PATH + '/{message_id}')
    async def download(match_id: UUID, message_id: UUID, student=Depends(api.get_current_student),
                       db=Depends(api.get_db)):
        await authorize(match_id, student, db)
        msg = await db.scalar(select(ChatMessage).where(ChatMessage.match_id == match_id,
            ChatMessage.id == message_id, ChatMessage.deleted_at.is_(None)))
        if not msg or not re.fullmatch(f'chat-media/{match_id}/' + '[a-f0-9]{32}-[a-f0-9]{64}', msg.media_key or ''):
            raise HTTPException(404, 'Вложение недоступно')
        try:
            data = await retrieve(msg.media_key)
        except Exception:
            raise HTTPException(503, 'Вложение недоступно') from None
        return JSONResponse({'media_type': msg.media_type, 'data': base64.b64encode(data).decode('ascii')},
                            headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})

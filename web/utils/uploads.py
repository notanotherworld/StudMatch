"""Утилита для сохранения загруженных аватарок и изображений."""
import asyncio
import io
import os
import uuid
from typing import Optional
import aiofiles
from fastapi import UploadFile
from PIL import Image

UPLOAD_DIR = os.path.join("web", "static", "uploads", "avatars")
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/jpg"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
CHUNK_SIZE = 64 * 1024  # 64 KB


def ensure_upload_dir_exists():
    try:
        os.makedirs(UPLOAD_DIR, exist_ok=True)
    except Exception:
        pass


try:
    ensure_upload_dir_exists()
except Exception:
    pass


def _verify_image_bytes(data: bytes) -> Optional[str]:
    """Проверяет, что байты являются реальным изображением JPEG/PNG/WEBP, и возвращает безопасное расширение."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = (img.format or "").upper()
            img.verify()
        if fmt not in ALLOWED_PIL_FORMATS:
            return None
        return {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[fmt]
    except Exception:
        return None


async def save_avatar_upload(upload_file: Optional[UploadFile]) -> Optional[str]:
    """
    Валидирует (чанками + проверка реального формата через Pillow) и асинхронно сохраняет аватарку.
    Возвращает URL-путь вида '/static/uploads/avatars/<uuid>.<ext>' или None.
    """
    if not upload_file or not upload_file.filename:
        return None

    filename = upload_file.filename.lower()
    ext = os.path.splitext(filename)[1]
    if ext not in ALLOWED_EXTENSIONS:
        return None

    if upload_file.content_type and upload_file.content_type.lower() not in ALLOWED_MIME_TYPES:
        return None

    ensure_upload_dir_exists()

    try:
        chunks = []
        total_size = 0
        while True:
            chunk = await upload_file.read(CHUNK_SIZE)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > MAX_FILE_SIZE:
                return None
            chunks.append(chunk)

        if total_size == 0:
            return None

        content = b"".join(chunks)
        verified_ext = await asyncio.to_thread(_verify_image_bytes, content)
        if not verified_ext:
            return None

        unique_filename = f"{uuid.uuid4().hex}{verified_ext}"
        target_path = os.path.join(UPLOAD_DIR, unique_filename)

        async with aiofiles.open(target_path, "wb") as f:
            await f.write(content)

        return f"/static/uploads/avatars/{unique_filename}"
    except Exception:
        return None

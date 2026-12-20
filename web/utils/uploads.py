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


def _normalize_image(data: bytes, sanitize: bool) -> Optional[tuple[str, bytes]]:
    """Decode one bounded frame; never serve original metadata or trailing bytes."""
    from PIL import ImageOps
    try:
        with Image.open(io.BytesIO(data), formats=list(ALLOWED_PIL_FORMATS)) as img:
            fmt = img.format
            if img.width * img.height > 25_000_000 or getattr(img, "is_animated", False):
                return None
            img.verify()
        with Image.open(io.BytesIO(data), formats=[fmt]) as img:
            img.load()
            extension = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[fmt]
            if not sanitize:
                return extension, data
            ImageOps.exif_transpose(img, in_place=True)
            clean = img.convert("RGB" if fmt == "JPEG" else "RGBA")
            clean.info.clear()
            output = io.BytesIO()
            clean.save(output, format=fmt, quality=92)
            if output.tell() > MAX_FILE_SIZE:
                return None
            return extension, output.getvalue()
    except Exception:
        return None


async def save_avatar_upload(upload_file: Optional[UploadFile], *, sanitize: bool = False) -> Optional[str]:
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
        normalized = await asyncio.to_thread(_normalize_image, content, sanitize)
        if not normalized:
            return None
        verified_ext, content = normalized

        unique_filename = f"{uuid.uuid4().hex}{verified_ext}"
        target_path = os.path.join(UPLOAD_DIR, unique_filename)

        async with aiofiles.open(target_path, "wb") as f:
            await f.write(content)

        return f"/static/uploads/avatars/{unique_filename}"
    except Exception:
        return None

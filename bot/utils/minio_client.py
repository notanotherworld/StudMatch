"""MinIO клиент для загрузки документов (дипломы, справки)."""
from __future__ import annotations
import asyncio
import io
import uuid
from typing import Any
try:
    from minio import Minio
    from minio.error import S3Error
    import urllib3
except ImportError:
    Minio = None
    S3Error = Exception
    urllib3 = None

from bot.config import settings

_client: Any = None


def get_minio_client() -> Minio:
    global _client
    if Minio is None:
        raise RuntimeError("Пакет minio не установлен. Установите 'pip install minio'.")
    if _client is None:
        http_client = None
        if urllib3 is not None:
            http_client = urllib3.PoolManager(
                timeout=urllib3.Timeout(connect=5.0, read=15.0),
                retries=urllib3.Retry(total=2, backoff_factor=0.3),
            )
        _client = Minio(
            endpoint=settings.MINIO_ENDPOINT,
            access_key=settings.MINIO_ACCESS_KEY,
            secret_key=settings.MINIO_SECRET_KEY,
            secure=settings.MINIO_SECURE,
            http_client=http_client,
        )
    return _client


async def ensure_bucket(bucket: str) -> None:
    """Создать бакет если не существует (без блокировки event loop)."""
    client = get_minio_client()
    exists = await asyncio.to_thread(client.bucket_exists, bucket)
    if not exists:
        await asyncio.to_thread(client.make_bucket, bucket)


async def upload_document(
    file_bytes: bytes,
    original_filename: str,
    user_id: int,
    *, project_material: bool = False,
) -> str:
    """
    Загрузить документ в MinIO без блокировки event loop.
    Возвращает URL вида: {bucket}/{user_id}/{uuid}.{ext}
    """
    client = get_minio_client()
    bucket = settings.MINIO_BUCKET_DOCUMENTS

    await ensure_bucket(bucket)

    raw_ext = original_filename.rsplit(".", 1)[-1].lower() if "." in original_filename else "pdf"
    ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png"}
    ext = raw_ext if raw_ext in ALLOWED_EXTENSIONS else "pdf"
    object_name = ("project-materials/" if project_material else "") + f"{user_id}/{uuid.uuid4()}.{ext}"

    await asyncio.to_thread(
        client.put_object,
        bucket_name=bucket,
        object_name=object_name,
        data=io.BytesIO(file_bytes),
        length=len(file_bytes),
        content_type=_get_content_type(ext),
    )

    return f"{bucket}/{object_name}"


def get_presigned_url(object_path: str, expires_hours: int = 1) -> str:
    """Получить временный URL для просмотра документа."""
    from datetime import timedelta
    client = get_minio_client()
    parts = object_path.split("/", 1)
    bucket = parts[0]
    obj = parts[1] if len(parts) > 1 else parts[0]

    return client.presigned_get_object(
        bucket_name=bucket,
        object_name=obj,
        expires=timedelta(hours=expires_hours),
    )


def get_object_data(object_path: str) -> tuple[bytes, str]:
    """Получить байты и content-type объекта напрямую из MinIO."""
    client = get_minio_client()
    parts = object_path.split("/", 1)
    bucket = parts[0]
    obj = parts[1] if len(parts) > 1 else parts[0]
    response = client.get_object(bucket, obj)
    try:
        data = response.read()
        ext = obj.rsplit(".", 1)[-1].lower() if "." in obj else "bin"
        content_type = _get_content_type(ext)
        return data, content_type
    finally:
        response.close()
        response.release_conn()


def _get_content_type(ext: str) -> str:
    types = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
    }
    return types.get(ext, "application/octet-stream")

"""
Автоматический сервис резервного копирования и восстановления (3-2-1) для СтудМэч.

Покрывает:
- Дамп PostgreSQL (pg_dump -> gzip) с проверкой целостности архива.
- Архивацию загрузок (web/static/uploads/, исключая cache/), приватных PDF (uploads/resumes/) и бакетов MinIO S3 (tar.gz).
- Опциональное симметричное шифрование (AES-256-CBC + PBKDF2 через OpenSSL).
- Выгрузку во внешнее S3-хранилище (Yandex Object Storage, Selectel, B2, R2 и др.) и/или
  в закрытый Telegram-канал (с автоматическим разбиением файлов > 48 МБ).
- Проверку и ротацию локальных и S3-копий только после успешного нового бэкапа.
- Запись манифеста состояния (backups/last_backup_status.json) для health_checker.py
  и мгновенные алерты администраторам в Telegram при сбоях.
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import html
import json
import logging
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlsplit

import aiohttp

from bot.config import settings

logger = logging.getLogger(__name__)

MSK_TZ = timezone(timedelta(hours=3))
MANIFEST_FILENAME = "last_backup_status.json"
TELEGRAM_SAFE_FILE_BYTES = 48 * 1024 * 1024
TELEGRAM_CHUNK_BYTES = 45 * 1024 * 1024
TELEGRAM_MAX_MEDIA_TOTAL_BYTES = 180 * 1024 * 1024


def _format_bytes(num_bytes: Optional[int]) -> str:
    if num_bytes is None:
        return "0 B"
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} GB"


def _resolve_backup_dir(backup_dir: Optional[str] = None) -> Path:
    raw = backup_dir if backup_dir is not None else getattr(settings, "BACKUP_DIR", "backups")
    return Path(raw or "backups")


def get_manifest_path(backup_dir: Optional[str] = None) -> Path:
    return _resolve_backup_dir(backup_dir) / MANIFEST_FILENAME


def read_backup_manifest(backup_dir: Optional[str] = None) -> Optional[dict]:
    path = get_manifest_path(backup_dir)
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.warning("Не удалось прочитать манифест бэкапа %s: %s", path, exc)
        return None


def write_backup_manifest(data: dict, backup_dir: Optional[str] = None) -> Path:
    dest = get_manifest_path(backup_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, dest)
    return dest


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def parse_pg_connection(database_url: str) -> dict:
    """Извлекает параметры подключения к PostgreSQL из DATABASE_URL или env."""
    if not database_url:
        raise ValueError("DATABASE_URL пуст")

    parsed = urlsplit(database_url)
    scheme = (parsed.scheme or "").lower()
    if not scheme.startswith("postgres"):
        raise ValueError(f"Поддерживается только PostgreSQL (получена схема: {scheme or 'unknown'})")

    host = parsed.hostname or os.environ.get("POSTGRES_HOST", "postgres")
    port = parsed.port or int(os.environ.get("POSTGRES_PORT", "5432") or 5432)
    user = unquote(parsed.username) if parsed.username is not None else os.environ.get("POSTGRES_USER", "studmatch")
    password = unquote(parsed.password) if parsed.password is not None else os.environ.get("POSTGRES_PASSWORD", "")
    dbname = parsed.path.lstrip("/") if parsed.path else os.environ.get("POSTGRES_DB", "studmatch")
    if not dbname:
        dbname = os.environ.get("POSTGRES_DB", "studmatch")

    return {
        "host": host,
        "port": int(port),
        "user": user,
        "password": password,
        "database": dbname,
    }


def dump_postgres(dest_path: Path, pg_cfg: dict) -> Path:
    """Выполняет pg_dump в сжатый gzip-архив с проверкой целостности."""
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(dest_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    env = os.environ.copy()
    if pg_cfg.get("password"):
        env["PGPASSWORD"] = str(pg_cfg["password"])

    cmd = [
        "pg_dump",
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "-h", str(pg_cfg["host"]),
        "-p", str(pg_cfg["port"]),
        "-U", str(pg_cfg["user"]),
        "-d", str(pg_cfg["database"]),
    ]

    try:
        with tempfile.TemporaryFile() as stderr_file:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=stderr_file,
                env=env,
            )
            try:
                with gzip.open(tmp_path, "wb", compresslevel=6) as gz:
                    assert proc.stdout is not None
                    while True:
                        chunk = proc.stdout.read(65536)
                        if not chunk:
                            break
                        gz.write(chunk)
            finally:
                if proc.stdout is not None:
                    proc.stdout.close()

            returncode = proc.wait()
            stderr_file.seek(0)
            stderr_text = stderr_file.read().decode("utf-8", errors="replace").strip()

        if returncode != 0:
            raise RuntimeError(f"pg_dump завершился с кодом {returncode}: {stderr_text or 'без деталей'}")

        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            raise RuntimeError("pg_dump создал пустой файл дампа")

        with gzip.open(tmp_path, "rb") as verify_gz:
            while verify_gz.read(65536):
                pass

        os.replace(tmp_path, dest_path)
        return dest_path
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _private_resumes_dir(uploads: Path, override: Optional[Path]) -> Optional[Path]:
    """В стандартной раскладке обе директории отсчитываются от одного корня проекта."""
    public = uploads.absolute()
    standard = public.parts[-3:] == ("web", "static", "uploads")
    if override is None:
        if not standard:
            return None  # Для нестандартных путей не подмешиваем файлы текущего проекта.
        override = public.parents[2] / "uploads" / "resumes"
    private = Path(override)
    static = public.parent if standard else public
    if private.is_symlink() or private.resolve().is_relative_to(static.resolve()):
        raise ValueError("Каталог резюме должен быть отдельным от публичной статики")
    return private


def create_media_archive(
    dest_path: Path,
    uploads_dir: Path,
    include_minio: bool = True,
    minio_client: Any = None,
    *, resumes_dir: Optional[Path] = None,
) -> dict:
    """Архивирует публичные uploads, приватные резюме и MinIO раздельно."""
    dest_path = Path(dest_path)
    uploads_dir = Path(uploads_dir)
    private = _private_resumes_dir(uploads_dir, resumes_dir)
    resumes_count = 0
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(dest_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    uploads_count = 0
    minio_objects_count = 0
    minio_error: Optional[str] = None
    writing_member = False

    try:
        with tarfile.open(tmp_path, "w:gz") as tar:
            if uploads_dir.exists() and uploads_dir.is_dir():
                for root, dirs, files in os.walk(uploads_dir, followlinks=False):
                    dirs[:] = sorted(d for d in dirs if d != "cache")
                    root_path = Path(root)
                    for fname in sorted(files):
                        fpath = root_path / fname
                        if fpath.is_symlink() or not fpath.is_file():
                            continue
                        rel = fpath.relative_to(uploads_dir).as_posix()
                        tar.add(str(fpath), arcname=f"uploads/{rel}", recursive=False)
                        uploads_count += 1

            if private is not None and private.exists():
                for pdf in sorted(private.iterdir()):
                    if pdf.suffix.lower() != ".pdf" or pdf.is_symlink() or not pdf.is_file():
                        continue
                    tar.add(str(pdf), arcname=f"resumes/{pdf.name}", recursive=False)
                    resumes_count += 1

            if include_minio:
                try:
                    client = minio_client
                    if client is None:
                        from bot.utils.minio_client import get_minio_client
                        client = get_minio_client()

                    bucket_names: List[str] = []
                    try:
                        listed = client.list_buckets()
                        for b in listed or []:
                            b_name = getattr(b, "name", b)
                            if b_name:
                                bucket_names.append(str(b_name))
                    except Exception:
                        bucket_names = []

                    if not bucket_names:
                        default_bucket = getattr(settings, "MINIO_BUCKET_DOCUMENTS", "documents")
                        if default_bucket:
                            bucket_names = [default_bucket]

                    for bucket in bucket_names:
                        try:
                            if hasattr(client, "bucket_exists") and not client.bucket_exists(bucket):
                                continue
                        except Exception:
                            pass

                        for obj in client.list_objects(bucket, recursive=True):
                            if getattr(obj, "is_dir", False):
                                continue
                            obj_name = getattr(obj, "object_name", None)
                            if not obj_name:
                                continue
                            clean_obj = str(obj_name).lstrip("/")
                            if not clean_obj or ".." in Path(clean_obj).parts:
                                continue

                            resp = client.get_object(bucket, obj_name)
                            try:
                                info = tarfile.TarInfo(name=f"minio/{bucket}/{clean_obj}")
                                info.mtime = int(time.time())
                                length = getattr(resp, 'headers', {}).get('Content-Length')
                                # Only stream directly when the GET itself provides the size.
                                # A listing can race a replacement of the object.
                                if length is not None:
                                    info.size = int(length)
                                    if info.size < 0:
                                        raise ValueError('Invalid object length')
                                    writing_member = True
                                    tar.addfile(info, resp)
                                    writing_member = False
                                else:
                                    with tempfile.TemporaryFile() as spool:
                                        while chunk := resp.read(65536):
                                            spool.write(chunk)
                                        info.size = spool.tell()
                                        spool.seek(0)
                                        writing_member = True
                                        tar.addfile(info, spool)
                                        writing_member = False
                            finally:
                                try:
                                    resp.close()
                                finally:
                                    if hasattr(resp, 'release_conn'):
                                        resp.release_conn()
                            minio_objects_count += 1
                except Exception as exc:
                    if writing_member:
                        # Never publish a partial tar member after a short read.
                        raise
                    minio_error = str(exc)
                    logger.error("Ошибка при архивации объектов MinIO: %s", exc)

        with tarfile.open(tmp_path, "r:gz") as verify_tar:
            verify_tar.getmembers()

        os.replace(tmp_path, dest_path)
        return {
            "path": dest_path,
            "uploads_count": uploads_count,
            "resumes_count": resumes_count,
            "minio_objects_count": minio_objects_count,
            "minio_error": minio_error,
        }
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _validate_tar_member(member: tarfile.TarInfo) -> Path:
    raw_name = member.name
    if not raw_name:
        raise ValueError("Обнаружена пустая запись в tar-архиве")
    if member.issym() or member.islnk() or member.isdev() or member.isfifo() or member.ischr() or member.isblk():
        raise ValueError(f"Небезопасный тип записи в tar-архиве: {raw_name}")
    if raw_name.startswith("/") or raw_name.startswith("\\") or re.match(r"^[A-Za-z]:", raw_name):
        raise ValueError(f"Абсолютный путь в tar-архиве запрещён: {raw_name}")

    normalized = raw_name.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Обнаружен path traversal в tar-архиве: {raw_name}")

    return Path(*parts)


def restore_media_archive(
    archive_path: Path,
    uploads_dir: Path,
    encryption_key: str = "",
    minio_client: Any = None,
    *, resumes_dir: Optional[Path] = None,
) -> dict:
    """Восстанавливает uploads/, приватные резюме и MinIO из .tar.gz или .tar.gz.enc."""
    archive_path = Path(archive_path)
    uploads_dir = Path(uploads_dir)
    if not archive_path.is_file():
        raise FileNotFoundError(f"Архив медиа не найден: {archive_path}")

    private = _private_resumes_dir(uploads_dir, resumes_dir)
    resumes_restored = 0
    uploads_restored = 0
    minio_restored = 0
    decrypted_tmp: Optional[Path] = None
    source_tar = archive_path

    try:
        if archive_path.name.endswith(".enc"):
            key = encryption_key or getattr(settings, "BACKUP_ENCRYPTION_KEY", "")
            if not key:
                raise ValueError("Архив зашифрован (.enc), но BACKUP_ENCRYPTION_KEY не задан")
            fd, tmp_name = tempfile.mkstemp(suffix=".tar.gz", prefix="restore_media_")
            os.close(fd)
            decrypted_tmp = Path(tmp_name)
            source_tar = decrypt_file(archive_path, decrypted_tmp, key)

        with tarfile.open(source_tar, "r:gz") as tar:
            members = tar.getmembers()
            validated: List[tuple[tarfile.TarInfo, Path]] = []
            for m in members:
                rel_path = _validate_tar_member(m)
                if m.isreg() and rel_path.parts[0] == "resumes":
                    if private is None:
                        raise ValueError("Для восстановления приватных PDF укажите resumes_dir")
                    if len(rel_path.parts) != 2 or rel_path.suffix.lower() != ".pdf":
                        raise ValueError(f"Неверная запись резюме: {m.name}")
                validated.append((m, rel_path))

            uploads_root = uploads_dir.resolve()
            uploads_dir.mkdir(parents=True, exist_ok=True)
            m_client = minio_client
            checked_buckets: set[str] = set()

            for member, rel_path in validated:
                if not member.isreg():
                    continue
                parts = rel_path.parts
                if len(parts) >= 2 and parts[0] == "uploads":
                    sub_rel = Path(*parts[1:])
                    target = (uploads_dir / sub_rel).resolve()
                    try:
                        target.relative_to(uploads_root)
                    except ValueError as exc:
                        raise ValueError(f"Выход за пределы каталога загрузок: {member.name}") from exc

                    target.parent.mkdir(parents=True, exist_ok=True)
                    extracted = tar.extractfile(member)
                    if extracted is None:
                        continue
                    with extracted, open(target, "wb") as out_f:
                        shutil.copyfileobj(extracted, out_f)
                    uploads_restored += 1

                elif parts[0] == "resumes" and private is not None:
                    private.mkdir(mode=0o700, parents=True, exist_ok=True)
                    target = private / rel_path.name
                    if target.is_symlink() or target.resolve().parent != private.resolve():
                        raise ValueError(f"Некорректный путь резюме: {member.name}")
                    extracted = tar.extractfile(member)
                    if extracted is None:
                        raise ValueError(f"Не удалось извлечь резюме: {member.name}")
                    # Записываем с приватными правами и заменяем файл лишь после полной записи.
                    with extracted, tempfile.NamedTemporaryFile(dir=private, delete=False) as out_f:
                        temp_pdf = Path(out_f.name)
                        try:
                            shutil.copyfileobj(extracted, out_f)
                            out_f.close()
                            os.replace(temp_pdf, target)
                        finally:
                            temp_pdf.unlink(missing_ok=True)
                    resumes_restored += 1

                elif len(parts) >= 3 and parts[0] == "minio":
                    bucket = parts[1]
                    object_name = "/".join(parts[2:])
                    if m_client is None:
                        from bot.utils.minio_client import get_minio_client
                        m_client = get_minio_client()

                    if bucket not in checked_buckets:
                        if hasattr(m_client, "bucket_exists") and not m_client.bucket_exists(bucket):
                            m_client.make_bucket(bucket)
                        checked_buckets.add(bucket)

                    extracted = tar.extractfile(member)
                    if extracted is None:
                        continue
                    content_type, _ = mimetypes.guess_type(object_name)
                    with extracted:
                        m_client.put_object(
                            bucket_name=bucket,
                            object_name=object_name,
                            data=extracted,
                            length=member.size,
                            content_type=content_type or "application/octet-stream",
                        )
                    minio_restored += 1

        return {
            "uploads_restored": uploads_restored,
            **({"resumes_restored": resumes_restored} if resumes_restored else {}),
            "minio_restored": minio_restored,
        }
    finally:
        if decrypted_tmp is not None and decrypted_tmp.exists():
            try:
                decrypted_tmp.unlink()
            except OSError:
                pass


def _run_openssl_cipher(
    src_path: Path,
    target: Path,
    encryption_key: str,
    decrypt: bool = False,
) -> Path:
    """Выполняет шифрование или расшифровку файла через OpenSSL с передачей ключа через env."""
    if not encryption_key:
        raise ValueError("Ключ шифрования BACKUP_ENCRYPTION_KEY пуст")

    src_path = Path(src_path)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(target.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    env = os.environ.copy()
    env["BACKUP_ENC_PASS"] = encryption_key

    cmd = ["openssl", "enc"]
    if decrypt:
        cmd.append("-d")
    cmd.extend([
        "-aes-256-cbc",
        "-pbkdf2",
        "-iter",
        "100000",
        "-salt",
        "-in",
        str(src_path),
        "-out",
        str(tmp_path),
        "-pass",
        "env:BACKUP_ENC_PASS",
    ])
    op_label = "decrypt" if decrypt else "encrypt"
    try:
        res = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"OpenSSL {op_label} ошибка ({res.returncode}): {res.stderr.strip()}")
        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            raise RuntimeError(f"OpenSSL {op_label} вернул пустой файл")
        os.replace(tmp_path, target)
        return target
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def encrypt_file(src_path: Path, dest_path: Optional[Path], encryption_key: str) -> Path:
    """Шифрует файл через OpenSSL (AES-256-CBC + PBKDF2), передавая ключ через env."""
    target = Path(dest_path) if dest_path is not None else Path(f"{src_path}.enc")
    return _run_openssl_cipher(Path(src_path), target, encryption_key, decrypt=False)


def decrypt_file(src_path: Path, dest_path: Path, encryption_key: str) -> Path:
    """Расшифровывает .enc файл через OpenSSL (AES-256-CBC + PBKDF2)."""
    return _run_openssl_cipher(Path(src_path), Path(dest_path), encryption_key, decrypt=True)


def get_s3_client(
    endpoint_url: Optional[str] = None,
    access_key: Optional[str] = None,
    secret_key: Optional[str] = None,
    region_name: Optional[str] = None,
):
    import boto3

    endpoint = (endpoint_url if endpoint_url is not None else settings.BACKUP_S3_ENDPOINT).strip()
    akey = (access_key if access_key is not None else settings.BACKUP_S3_ACCESS_KEY).strip()
    skey = (secret_key if secret_key is not None else settings.BACKUP_S3_SECRET_KEY).strip()
    region = (region_name if region_name is not None else settings.BACKUP_S3_REGION).strip() or "ru-central1"

    if endpoint and not endpoint.startswith(("http://", "https://")):
        endpoint = f"https://{endpoint}"

    parsed_host = (urlsplit(endpoint).hostname or "").lower()
    if parsed_host in {"minio", "localhost", "127.0.0.1", "studmatch-minio"}:
        logger.warning(
            "⚠️ BACKUP_S3_ENDPOINT (%s) указывает на локальный хост! "
            "Для защиты от потери VPS используйте внешний S3 другого провайдера.",
            endpoint,
        )

    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=akey,
        aws_secret_access_key=skey,
        region_name=region,
    )


def upload_to_s3(client: Any, bucket: str, key: str, local_path: Path) -> int:
    local_path = Path(local_path)
    expected_size = local_path.stat().st_size
    client.upload_file(str(local_path), bucket, key)
    head = client.head_object(Bucket=bucket, Key=key)
    remote_size = int(head.get("ContentLength", -1))
    if remote_size != expected_size:
        raise RuntimeError(
            f"S3 проверка размера не пройдена для {key}: ожидалось {expected_size}, на S3 {remote_size}"
        )
    return remote_size


def prune_s3_backups(
    client: Any,
    bucket: str,
    prefix: str,
    retention_days: int,
    now_utc: Optional[datetime] = None,
) -> List[str]:
    if retention_days <= 0:
        return []

    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=retention_days)
    clean_prefix = prefix.strip("/")
    list_prefix = f"{clean_prefix}/" if clean_prefix else ""

    expired_keys: List[str] = []
    token: Optional[str] = None

    while True:
        kwargs: Dict[str, Any] = {"Bucket": bucket, "Prefix": list_prefix}
        if token:
            kwargs["ContinuationToken"] = token
        resp = client.list_objects_v2(**kwargs)
        for obj in resp.get("Contents") or []:
            key = obj.get("Key", "")
            if not key or key.endswith(MANIFEST_FILENAME) or key.endswith("latest_status.json"):
                continue
            last_mod = obj.get("LastModified")
            if last_mod is None:
                continue
            if last_mod.tzinfo is None:
                last_mod = last_mod.replace(tzinfo=timezone.utc)
            if last_mod < cutoff:
                expired_keys.append(key)

        if resp.get("IsTruncated") and resp.get("NextContinuationToken"):
            token = resp["NextContinuationToken"]
        else:
            break

    for i in range(0, len(expired_keys), 1000):
        batch = [{"Key": k} for k in expired_keys[i : i + 1000]]
        if hasattr(client, "delete_objects"):
            client.delete_objects(Bucket=bucket, Delete={"Objects": batch})
        else:
            for item in batch:
                client.delete_object(Bucket=bucket, Key=item["Key"])

    return expired_keys


def list_s3_backups(client: Any, bucket: str, prefix: str) -> List[dict]:
    clean_prefix = prefix.strip("/")
    list_prefix = f"{clean_prefix}/" if clean_prefix else ""
    items: List[dict] = []
    token: Optional[str] = None

    while True:
        kwargs: Dict[str, Any] = {"Bucket": bucket, "Prefix": list_prefix}
        if token:
            kwargs["ContinuationToken"] = token
        resp = client.list_objects_v2(**kwargs)
        for obj in resp.get("Contents") or []:
            last_mod = obj.get("LastModified")
            if last_mod is not None and last_mod.tzinfo is None:
                last_mod = last_mod.replace(tzinfo=timezone.utc)
            items.append({
                "key": obj.get("Key", ""),
                "size": int(obj.get("Size", 0)),
                "last_modified": last_mod.isoformat() if last_mod else "",
            })
        if resp.get("IsTruncated") and resp.get("NextContinuationToken"):
            token = resp["NextContinuationToken"]
        else:
            break

    items.sort(key=lambda x: x["last_modified"], reverse=True)
    return items


def download_from_s3(client: Any, bucket: str, key: str, dest_dir: Path) -> Path:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = Path(key).name
    if not filename:
        raise ValueError(f"Некорректный S3-ключ: {key}")
    dest_path = dest_dir / filename
    tmp_path = dest_path.with_name(dest_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    try:
        client.download_file(bucket, key, str(tmp_path))
        os.replace(tmp_path, dest_path)
        return dest_path
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


async def send_telegram_message(
    bot_token: str,
    chat_id: str | int,
    text: str,
    session: Optional[aiohttp.ClientSession] = None,
) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": str(chat_id),
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    own_session = session is None
    sess = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60))
    try:
        async with sess.post(url, json=payload) as resp:
            body = await resp.text()
            if resp.status >= 400:
                raise RuntimeError(f"Telegram sendMessage HTTP {resp.status}: {body[:300]}")
    finally:
        if own_session:
            await sess.close()


async def _post_telegram_document(
    session: aiohttp.ClientSession,
    bot_token: str,
    chat_id: str | int,
    file_path: Path,
    filename: str,
    caption: str,
) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendDocument"
    form = aiohttp.FormData()
    form.add_field("chat_id", str(chat_id))
    form.add_field("caption", caption[:1024])
    form.add_field("parse_mode", "HTML")
    with open(file_path, "rb") as fh:
        form.add_field(
            "document",
            fh,
            filename=filename,
            content_type="application/octet-stream",
        )
        async with session.post(url, data=form) as resp:
            body = await resp.text()
            if resp.status >= 400:
                raise RuntimeError(f"Telegram sendDocument HTTP {resp.status}: {body[:300]}")


async def upload_to_telegram(
    bot_token: str,
    chat_id: str | int,
    file_path: Path,
    caption: str,
    session: Optional[aiohttp.ClientSession] = None,
    safe_file_bytes: int = TELEGRAM_SAFE_FILE_BYTES,
    chunk_bytes: int = TELEGRAM_CHUNK_BYTES,
) -> List[str]:
    """Отправляет файл в Telegram-канал, разбивая на части при превышении лимита."""
    file_path = Path(file_path)
    file_size = file_path.stat().st_size
    own_session = session is None
    sess = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180))

    try:
        if file_size <= safe_file_bytes:
            await _post_telegram_document(sess, bot_token, chat_id, file_path, file_path.name, caption)
            return [file_path.name]

        parts_count = (file_size + chunk_bytes - 1) // chunk_bytes
        sent_names: List[str] = []
        with tempfile.TemporaryDirectory(prefix="tg_backup_parts_") as tmp_dir:
            with open(file_path, "rb") as src_f:
                for idx in range(parts_count):
                    part_name = f"{file_path.name}.part{idx:02d}"
                    part_path = Path(tmp_dir) / part_name
                    remaining = chunk_bytes
                    with open(part_path, "wb") as out_f:
                        while remaining > 0:
                            buf = src_f.read(min(1024 * 1024, remaining))
                            if not buf:
                                break
                            out_f.write(buf)
                            remaining -= len(buf)

                    part_caption = (
                        f"{caption}\n"
                        f"📦 Часть <b>{idx + 1}/{parts_count}</b> ({_format_bytes(part_path.stat().st_size)})\n"
                        f"Склейка: <code>cat {html.escape(file_path.name)}.part* &gt; {html.escape(file_path.name)}</code>"
                    )
                    await _post_telegram_document(sess, bot_token, chat_id, part_path, part_name, part_caption)
                    sent_names.append(part_name)
        return sent_names
    finally:
        if own_session:
            await sess.close()


def prune_local_backups(
    backup_dir: Path,
    retention_days: int,
    keep_paths: Optional[List[Path]] = None,
    now_ts: Optional[float] = None,
) -> List[Path]:
    """Удаляет устаревшие локальные бэкапы (кроме файлов из текущего запуска)."""
    if retention_days <= 0 or not Path(backup_dir).is_dir():
        return []

    backup_dir = Path(backup_dir)
    now = now_ts if now_ts is not None else time.time()
    cutoff = now - (retention_days * 86400)
    protected = {p.resolve() for p in (keep_paths or []) if p is not None}
    prefixes = ("studmatch_db_", "studmatch_backup_", "studmatch_media_")

    deleted: List[Path] = []
    for entry in backup_dir.iterdir():
        if not entry.is_file():
            continue
        if not entry.name.startswith(prefixes):
            continue
        if entry.resolve() in protected:
            continue
        if entry.stat().st_mtime < cutoff:
            entry.unlink()
            deleted.append(entry)
    return deleted


async def _notify_admins(
    bot_token: str,
    chat_ids: List[str | int],
    message: str,
    session: Optional[aiohttp.ClientSession] = None,
) -> None:
    if not bot_token:
        return
    seen: set[str] = set()
    for cid in chat_ids:
        s_cid = str(cid or "").strip()
        if not s_cid or s_cid in seen:
            continue
        seen.add(s_cid)
        try:
            await send_telegram_message(bot_token, s_cid, message, session=session)
        except Exception as exc:
            logger.warning("Не удалось отправить уведомление о бэкапе в %s: %s", s_cid, exc)


async def run_backup_cycle(
    backup_dir: Optional[str] = None,
    uploads_dir: Optional[Path] = None,
    pg_cfg: Optional[dict] = None,
    minio_client: Any = None,
    s3_client: Any = None,
    tg_session: Optional[aiohttp.ClientSession] = None,
    *, resumes_dir: Optional[Path] = None,
) -> dict:
    """Выполняет полный цикл: PostgreSQL + Media/MinIO + шифрование + S3/TG + манифест + ротация."""
    start_mono = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    now_msk = now_utc.astimezone(MSK_TZ)
    ts_label = now_msk.strftime("%Y-%m-%d_%H%M%S")

    target_dir = _resolve_backup_dir(backup_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    uploads_path = Path(uploads_dir) if uploads_dir is not None else Path("web/static/uploads")

    enc_key = str(getattr(settings, "BACKUP_ENCRYPTION_KEY", "") or "").strip()
    include_media = bool(getattr(settings, "BACKUP_INCLUDE_MEDIA", True))
    retention_days = int(getattr(settings, "BACKUP_RETENTION_DAYS", 7))
    s3_retention_days = int(getattr(settings, "BACKUP_S3_RETENTION_DAYS", 30))

    s3_endpoint = str(getattr(settings, "BACKUP_S3_ENDPOINT", "") or "").strip()
    s3_bucket = str(getattr(settings, "BACKUP_S3_BUCKET", "") or "").strip()
    s3_akey = str(getattr(settings, "BACKUP_S3_ACCESS_KEY", "") or "").strip()
    s3_skey = str(getattr(settings, "BACKUP_S3_SECRET_KEY", "") or "").strip()
    s3_region = str(getattr(settings, "BACKUP_S3_REGION", "ru-central1") or "ru-central1").strip()
    s3_prefix = str(getattr(settings, "BACKUP_S3_PREFIX", "studmatch") or "studmatch").strip().strip("/")
    s3_configured = all([s3_endpoint, s3_bucket, s3_akey, s3_skey]) or (s3_client is not None and bool(s3_bucket))

    bot_token = str(getattr(settings, "BOT_TOKEN", "") or "").strip()
    tg_chat_id = str(getattr(settings, "BACKUP_TG_CHAT_ID", "") or "").strip()
    tg_configured = bool(tg_chat_id and bot_token)

    errors: List[str] = []
    db_ok = False
    db_artifact: Optional[Path] = None
    db_size = 0
    db_sha = ""
    db_error: Optional[str] = None

    media_ok = not include_media
    media_artifact: Optional[Path] = None
    media_size = 0
    media_sha = ""
    uploads_count = 0
    resumes_count = 0
    minio_objects_count = 0
    media_error: Optional[str] = None

    # 1. Дамп PostgreSQL
    try:
        resolved_pg = pg_cfg if pg_cfg is not None else parse_pg_connection(settings.DATABASE_URL)
        raw_db_path = target_dir / f"studmatch_db_{ts_label}.sql.gz"
        await asyncio.to_thread(dump_postgres, raw_db_path, resolved_pg)
        if enc_key:
            enc_db_path = await asyncio.to_thread(encrypt_file, raw_db_path, Path(f"{raw_db_path}.enc"), enc_key)
            raw_db_path.unlink(missing_ok=True)
            db_artifact = enc_db_path
        else:
            db_artifact = raw_db_path
        db_size = db_artifact.stat().st_size
        db_sha = await asyncio.to_thread(sha256_file, db_artifact)
        db_ok = True
        logger.info("✅ PostgreSQL дамп готов: %s (%s)", db_artifact.name, _format_bytes(db_size))
    except Exception as exc:
        db_error = str(exc)
        errors.append(f"PostgreSQL: {db_error}")
        logger.error("❌ Ошибка дампа PostgreSQL: %s", db_error)

    # 2. Архив uploads/ + MinIO
    if include_media:
        try:
            raw_media_path = target_dir / f"studmatch_media_{ts_label}.tar.gz"
            media_res = await asyncio.to_thread(
                create_media_archive,
                raw_media_path,
                uploads_path,
                True,
                minio_client,
                resumes_dir=resumes_dir,
            )
            resumes_count = int(media_res.get("resumes_count", 0))
            uploads_count = int(media_res.get("uploads_count", 0))
            minio_objects_count = int(media_res.get("minio_objects_count", 0))
            if media_res.get("minio_error"):
                media_error = f"MinIO: {media_res['minio_error']}"
                errors.append(media_error)
            else:
                media_ok = True

            if enc_key:
                enc_media_path = await asyncio.to_thread(
                    encrypt_file, raw_media_path, Path(f"{raw_media_path}.enc"), enc_key
                )
                raw_media_path.unlink(missing_ok=True)
                media_artifact = enc_media_path
            else:
                media_artifact = raw_media_path
            media_size = media_artifact.stat().st_size
            media_sha = await asyncio.to_thread(sha256_file, media_artifact)
            logger.info(
                "📦 Архив медиа готов: %s (%s, uploads=%d, resumes=%d, minio=%d)",
                media_artifact.name,
                _format_bytes(media_size),
                uploads_count,
                resumes_count,
                minio_objects_count,
            )
        except Exception as exc:
            media_error = str(exc)
            media_ok = False
            errors.append(f"Media: {media_error}")
            logger.error("❌ Ошибка архивации медиа: %s", media_error)

    # 3. Выгрузка во внешнее S3-хранилище
    s3_ok = True if not s3_configured else False
    s3_keys: List[str] = []
    s3_pruned = 0
    s3_error: Optional[str] = None
    active_s3_client = s3_client

    if s3_configured:
        try:
            if active_s3_client is None:
                active_s3_client = get_s3_client(s3_endpoint, s3_akey, s3_skey, s3_region)

            for artifact, sub in ((db_artifact, "db"), (media_artifact, "media")):
                if artifact is None or not artifact.is_file():
                    continue
                key = f"{s3_prefix}/{sub}/{artifact.name}" if s3_prefix else f"{sub}/{artifact.name}"
                await asyncio.to_thread(upload_to_s3, active_s3_client, s3_bucket, key, artifact)
                s3_keys.append(key)

            if not s3_keys:
                raise RuntimeError("Нет артефактов для выгрузки в S3")

            pruned = await asyncio.to_thread(
                prune_s3_backups, active_s3_client, s3_bucket, s3_prefix, s3_retention_days, now_utc
            )
            s3_pruned = len(pruned)
            s3_ok = True
            logger.info("☁️ Выгрузка в S3 завершена (%d файл(ов), удалено старых: %d)", len(s3_keys), s3_pruned)
        except Exception as exc:
            s3_ok = False
            s3_error = str(exc)
            errors.append(f"S3: {s3_error}")
            logger.error("❌ Ошибка выгрузки бэкапа в S3: %s", s3_error)

    # 4. Выгрузка в закрытый Telegram-канал
    tg_ok = True if not tg_configured else False
    tg_files: List[str] = []
    tg_error: Optional[str] = None

    if tg_configured:
        try:
            if db_artifact is not None and db_artifact.is_file():
                db_caption = (
                    f"🗄 <b>StudMatch DB Backup</b>\n"
                    f"Дата: <code>{now_msk.strftime('%d.%m.%Y %H:%M MSK')}</code>\n"
                    f"Размер: <code>{_format_bytes(db_size)}</code>\n"
                    f"Шифрование: <b>{'AES-256 (.enc)' if enc_key else 'нет'}</b>\n"
                    f"SHA256: <code>{db_sha[:16]}...</code>"
                )
                uploaded_db = await upload_to_telegram(
                    bot_token, tg_chat_id, db_artifact, db_caption, session=tg_session
                )
                tg_files.extend(uploaded_db)

            if media_artifact is not None and media_artifact.is_file():
                if media_size <= TELEGRAM_MAX_MEDIA_TOTAL_BYTES:
                    media_caption = (
                        f"🖼 <b>StudMatch Media &amp; MinIO Backup</b>\n"
                        f"Дата: <code>{now_msk.strftime('%d.%m.%Y %H:%M MSK')}</code>\n"
                        f"Файлы: uploads={uploads_count}, resumes={resumes_count}, MinIO={minio_objects_count}\n"
                        f"Размер: <code>{_format_bytes(media_size)}</code>"
                    )
                    uploaded_media = await upload_to_telegram(
                        bot_token, tg_chat_id, media_artifact, media_caption, session=tg_session
                    )
                    tg_files.extend(uploaded_media)
                else:
                    await send_telegram_message(
                        bot_token,
                        tg_chat_id,
                        (
                            f"ℹ️ <b>Архив медиа слишком велик для Telegram</b> ({_format_bytes(media_size)} &gt; "
                            f"{_format_bytes(TELEGRAM_MAX_MEDIA_TOTAL_BYTES)}). "
                            f"Медиа сохранено {'в S3 и локально' if s3_ok else 'только локально'}."
                        ),
                        session=tg_session,
                    )

            if not tg_files and db_artifact is None:
                raise RuntimeError("Нет артефактов для отправки в Telegram")

            tg_ok = True
            logger.info("📨 Выгрузка бэкапа в Telegram завершена (%d файл(ов))", len(tg_files))
        except Exception as exc:
            tg_ok = False
            tg_error = str(exc)
            errors.append(f"Telegram: {tg_error}")
            logger.error("❌ Ошибка отправки бэкапа в Telegram: %s", tg_error)

    # 5. Итоговый статус
    offsite_configured = s3_configured or tg_configured
    offsite_failed = (s3_configured and not s3_ok) or (tg_configured and not tg_ok)
    offsite_ok = bool(offsite_configured and not offsite_failed)

    if not db_ok or offsite_failed:
        status = "error"
    elif include_media and not media_ok:
        status = "partial"
    else:
        status = "ok"

    manifest: Dict[str, Any] = {
        "timestamp_utc": now_utc.isoformat(),
        "timestamp_msk": now_msk.strftime("%Y-%m-%d %H:%M:%S MSK"),
        "status": status,
        "duration_sec": round(time.monotonic() - start_mono, 2),
        "encrypted": bool(enc_key),
        "db": {
            "ok": db_ok,
            "file": db_artifact.name if db_artifact else None,
            "size_bytes": db_size,
            "sha256": db_sha,
            "error": db_error,
        },
        "media": {
            "included": include_media,
            "ok": media_ok,
            "file": media_artifact.name if media_artifact else None,
            "size_bytes": media_size,
            "sha256": media_sha,
            "uploads_count": uploads_count,
            "resumes_count": resumes_count,
            "minio_objects_count": minio_objects_count,
            "error": media_error,
        },
        "s3": {
            "configured": s3_configured,
            "ok": s3_ok if s3_configured else False,
            "endpoint": s3_endpoint if s3_configured else "",
            "bucket": s3_bucket if s3_configured else "",
            "uploaded_keys": s3_keys,
            "pruned_count": s3_pruned,
            "error": s3_error,
        },
        "telegram": {
            "configured": tg_configured,
            "ok": tg_ok if tg_configured else False,
            "chat_id": tg_chat_id if tg_configured else "",
            "uploaded_files": tg_files,
            "error": tg_error,
        },
        "offsite_ok": offsite_ok,
        "errors": errors,
    }

    manifest_path = write_backup_manifest(manifest, str(target_dir))

    # Загружаем latest_status.json в S3 для удобного аудита со стороны
    if s3_configured and s3_ok and active_s3_client is not None:
        try:
            status_key = f"{s3_prefix}/latest_status.json" if s3_prefix else "latest_status.json"
            await asyncio.to_thread(upload_to_s3, active_s3_client, s3_bucket, status_key, manifest_path)
        except Exception as exc:
            logger.warning("Не удалось обновить %s в S3: %s", MANIFEST_FILENAME, exc)

    # 6. Локальная ротация ТОЛЬКО при успешном дампе БД
    if db_ok:
        keep = [p for p in (db_artifact, media_artifact) if p is not None]
        deleted_local = prune_local_backups(target_dir, retention_days, keep_paths=keep)
        if deleted_local:
            logger.info("🧹 Удалено устаревших локальных бэкапов: %d", len(deleted_local))

    # 7. Уведомления администраторам при ошибках или отсутствии офсайта в прод-режиме
    is_prod = not getattr(settings, "DEBUG", False)
    recipients: List[str | int] = []
    if tg_chat_id:
        recipients.append(tg_chat_id)
    recipients.extend(getattr(settings, "admin_ids", []) or [])

    if status != "ok":
        err_lines = "\n".join(f"• {html.escape(e)}" for e in errors) or "• Неизвестная ошибка"
        alert_msg = (
            f"🚨 <b>СБОЙ РЕЗЕРВНОГО КОПИРОВАНИЯ СТУДМЭЧ</b>\n\n"
            f"Статус: <b>{status.upper()}</b>\n"
            f"Время: <code>{manifest['timestamp_msk']}</code>\n\n"
            f"<b>Проблемы:</b>\n{err_lines}"
        )
        await _notify_admins(bot_token, recipients, alert_msg, session=tg_session)
    elif not offsite_configured and is_prod:
        warn_msg = (
            f"⚠️ <b>Локальный бэкап выполнен, но ОФСАЙТ НЕ НАСТРОЕН!</b>\n\n"
            f"Задайте <code>BACKUP_S3_*</code> или <code>BACKUP_TG_CHAT_ID</code> в <code>.env</code>, "
            f"иначе копии хранятся только на этом VPS."
        )
        await _notify_admins(bot_token, recipients, warn_msg, session=tg_session)
    elif getattr(settings, "BACKUP_TG_NOTIFY_SUCCESS", False):
        targets = []
        if s3_configured and s3_ok:
            targets.append("S3")
        if tg_configured and tg_ok:
            targets.append("Telegram")
        ok_msg = (
            f"✅ <b>Бэкап StudMatch успешно выполнен</b>\n"
            f"Время: <code>{manifest['timestamp_msk']}</code>\n"
            f"БД: <code>{_format_bytes(db_size)}</code> · Медиа: <code>{_format_bytes(media_size)}</code>\n"
            f"Офсайт: {', '.join(targets) or 'только локально'}"
        )
        await _notify_admins(bot_token, recipients, ok_msg, session=tg_session)

    return manifest


def seconds_until_next_run(
    hour_msk: int,
    minute_msk: int,
    now_utc: Optional[datetime] = None,
) -> float:
    """Вычисляет число секунд до следующего запуска в заданное время по МСК."""
    hour = max(0, min(23, int(hour_msk)))
    minute = max(0, min(59, int(minute_msk)))
    current_utc = now_utc or datetime.now(timezone.utc)
    now_msk = current_utc.astimezone(MSK_TZ)
    target_msk = now_msk.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target_msk <= now_msk:
        target_msk += timedelta(days=1)
    return max(1.0, (target_msk - now_msk).total_seconds())


async def run_daemon() -> None:
    """Фоновый демон ежедневного резервного копирования по расписанию МСК."""
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            pass

    logger.info(
        "🛡 Запущен демон резервного копирования StudMatch (расписание: %02d:%02d MSK).",
        int(getattr(settings, "BACKUP_SCHEDULE_HOUR_MSK", 3)),
        int(getattr(settings, "BACKUP_SCHEDULE_MINUTE_MSK", 0)),
    )

    # Даём Postgres/MinIO стабилизироваться при первом старте
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=15.0)
        return
    except asyncio.TimeoutError:
        pass

    # Первичная проверка: если бэкапа не было или он устарел, делаем сразу
    if getattr(settings, "BACKUP_ENABLED", True) and str(settings.DATABASE_URL).startswith("postgres"):
        manifest = read_backup_manifest()
        max_age_h = float(getattr(settings, "BACKUP_MAX_AGE_HOURS", 30))
        needs_initial = False
        if not manifest or manifest.get("status") != "ok":
            needs_initial = True
        else:
            try:
                last_dt = datetime.fromisoformat(str(manifest["timestamp_utc"]))
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                age_h = (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600.0
                if age_h > max_age_h:
                    needs_initial = True
            except Exception:
                needs_initial = True

        if needs_initial:
            logger.info("🚀 Свежий успешный бэкап не найден — запускаем внеочередной цикл...")
            try:
                await run_backup_cycle()
            except Exception as exc:
                logger.error("Ошибка первичного цикла бэкапа: %s", exc, exc_info=True)

    while not stop_event.is_set():
        wait_sec = seconds_until_next_run(
            getattr(settings, "BACKUP_SCHEDULE_HOUR_MSK", 3),
            getattr(settings, "BACKUP_SCHEDULE_MINUTE_MSK", 0),
        )
        logger.info("⏳ Следующий автоматический бэкап через %.0f сек (%.1f ч).", wait_sec, wait_sec / 3600.0)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait_sec)
            break
        except asyncio.TimeoutError:
            pass

        if not getattr(settings, "BACKUP_ENABLED", True):
            logger.info("⏸ BACKUP_ENABLED=false — цикл пропущен.")
            continue

        try:
            await run_backup_cycle()
        except Exception as exc:
            logger.error("Критическая ошибка в цикле демона бэкапов: %s", exc, exc_info=True)


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="StudMatch Off-Site Backup & Disaster Recovery CLI")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--once", action="store_true", help="Выполнить один цикл бэкапа и выйти")
    group.add_argument("--daemon", action="store_true", help="Запустить демон ежедневных бэкапов")
    group.add_argument("--list-s3", action="store_true", help="Показать список бэкапов во внешнем S3")
    group.add_argument("--download-s3", nargs="+", metavar=("KEY", "DEST_DIR"), help="Скачать бэкап из S3")
    group.add_argument("--restore-media", metavar="ARCHIVE_PATH", help="Восстановить uploads/, резюме и MinIO из архива")

    args = parser.parse_args(argv)

    if args.once:
        res = asyncio.run(run_backup_cycle())
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("status") == "ok" else 1

    if args.daemon:
        asyncio.run(run_daemon())
        return 0

    if args.list_s3:
        if not settings.has_s3_backup_target:
            print("❌ S3-бэкапы не настроены (проверьте BACKUP_S3_* в .env)", file=sys.stderr)
            return 1
        client = get_s3_client()
        items = list_s3_backups(client, settings.BACKUP_S3_BUCKET, settings.BACKUP_S3_PREFIX)
        if not items:
            print("Во внешнем S3 пока нет сохранённых бэкапов.")
            return 0
        for item in items:
            print(f"{item['last_modified']}  {_format_bytes(item['size']):>10}  {item['key']}")
        return 0

    if args.download_s3:
        if not settings.has_s3_backup_target:
            print("❌ S3-бэкапы не настроены (проверьте BACKUP_S3_* в .env)", file=sys.stderr)
            return 1
        key = args.download_s3[0]
        dest_dir = Path(args.download_s3[1]) if len(args.download_s3) > 1 else _resolve_backup_dir()
        client = get_s3_client()
        downloaded = download_from_s3(client, settings.BACKUP_S3_BUCKET, key, dest_dir)
        print(f"✅ Файл скачан: {downloaded}")
        return 0

    if args.restore_media:
        archive = Path(args.restore_media)
        stats = restore_media_archive(archive, Path("web/static/uploads"))
        print(
            f"✅ Медиа восстановлено: uploads={stats['uploads_restored']}, "
            f"resumes={stats.get('resumes_restored', 0)}, minio={stats['minio_restored']}"
        )
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

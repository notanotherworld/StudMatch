"""
Единый сервис диагностики и проверки работоспособности всех модулей системы.
Проверяет: PostgreSQL, Redis, MinIO S3, Telegram Bot API, SMTP Mailer, YooKassa Payments, Backups (3-2-1).
"""
import time
import asyncio
import html
import logging
import socket
from urllib.parse import urlsplit, urlunsplit
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from database.session import AsyncSessionLocal
from database.models import User, Profile, Swipe, Match, Achievement, Payment

logger = logging.getLogger(__name__)


async def check_database(db: AsyncSession) -> Dict[str, Any]:
    """Проверка доступности и задержки БД PostgreSQL."""
    start_time = time.perf_counter()
    try:
        # Пинг БД
        await db.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        # Считаем количество основных сущностей
        users_count = (await db.execute(select(func.count(User.id)))).scalar() or 0
        profiles_count = (await db.execute(select(func.count(Profile.id)))).scalar() or 0
        matches_count = (await db.execute(select(func.count(Match.id)))).scalar() or 0
        swipes_count = (await db.execute(select(func.count(Swipe.id)))).scalar() or 0

        return {
            "name": "PostgreSQL Database",
            "status": "OK",
            "latency_ms": latency_ms,
            "details": f"Пользователей: {users_count}, Анкет: {profiles_count}, Мэтчей: {matches_count}, Свайпов: {swipes_count}",
            "error": None,
        }
    except Exception as e:
        logger.error(f"Health check failed for Database: {e}", exc_info=True)
        return {
            "name": "PostgreSQL Database",
            "status": "ERROR",
            "latency_ms": None,
            "details": "Ошибка подключения к PostgreSQL",
            "error": str(e),
        }


def _redact_url_credentials(raw_url: str) -> str:
    """Скрывает пароль/учётные данные в URL (например Redis) перед выводом в диагностику."""
    try:
        parts = urlsplit(raw_url)
        if parts.password or parts.username:
            host = parts.hostname or ""
            port = f":{parts.port}" if parts.port else ""
            netloc = f"***@{host}{port}"
            return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except Exception:
        pass
    return raw_url


async def check_redis() -> Dict[str, Any]:
    """Проверка доступности и производительности Redis."""
    start_time = time.perf_counter()
    safe_redis_url = _redact_url_credentials(settings.REDIS_URL)
    r = None
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=3.0,
            socket_timeout=3.0,
        )

        # Выполняем пинг и тестовую запись
        await r.ping()
        test_key = "health_check:test_key"
        await r.setex(test_key, 10, "ok")
        val = await r.get(test_key)
        await r.delete(test_key)

        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        if val == "ok":
            return {
                "name": "Redis Cache & FSM",
                "status": "OK",
                "latency_ms": latency_ms,
                "details": f"PING & Read/Write OK ({safe_redis_url})",
                "error": None,
            }
        else:
            return {
                "name": "Redis Cache & FSM",
                "status": "WARN",
                "latency_ms": latency_ms,
                "details": "Запись тестового ключа не вернула результат",
                "error": "Key mismatch",
            }
    except Exception as e:
        logger.error(f"Health check failed for Redis: {e}", exc_info=True)
        return {
            "name": "Redis Cache & FSM",
            "status": "ERROR",
            "latency_ms": None,
            "details": f"Не удалось подключиться к Redis ({safe_redis_url})",
            "error": str(e),
        }
    finally:
        if r is not None:
            try:
                await r.aclose()
            except Exception:
                pass


async def check_minio() -> Dict[str, Any]:
    """Проверка доступности S3 хранилища MinIO (без блокировки event loop)."""
    start_time = time.perf_counter()
    try:
        from bot.utils.minio_client import get_minio_client
        client = get_minio_client()

        bucket_name = getattr(settings, "MINIO_BUCKET_DOCUMENTS", "documents")
        bucket_exists = await asyncio.to_thread(client.bucket_exists, bucket_name)
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        if bucket_exists:
            return {
                "name": "MinIO S3 Storage",
                "status": "OK",
                "latency_ms": latency_ms,
                "details": f"Бакет '{bucket_name}' доступен ({settings.MINIO_ENDPOINT})",
                "error": None,
            }
        else:
            return {
                "name": "MinIO S3 Storage",
                "status": "WARN",
                "latency_ms": latency_ms,
                "details": f"Бакет '{bucket_name}' не найден в MinIO",
                "error": "Bucket missing",
            }
    except Exception as e:
        logger.error(f"Health check failed for MinIO: {e}", exc_info=True)
        return {
            "name": "MinIO S3 Storage",
            "status": "ERROR",
            "latency_ms": None,
            "details": f"Не удалось связаться с MinIO ({settings.MINIO_ENDPOINT})",
            "error": str(e),
        }


async def check_telegram_bot(bot) -> Dict[str, Any]:
    """Проверка валидности токена Telegram Bot API (основного и всех зеркал) и отклика."""
    start_time = time.perf_counter()
    try:
        me = await bot.get_me()
        extra_tokens = list(getattr(settings, "extra_bot_tokens", []) or [])
        ok_mirrors: List[str] = []
        failed_mirrors: List[str] = []

        if extra_tokens:
            from aiogram import Bot
            from bot.utils.multi_bot import extract_bot_id

            from bot.middlewares.retry import create_resilient_bot_session

            for tok in extra_tokens:
                extra_bot = Bot(token=tok, session=create_resilient_bot_session())
                try:
                    m_me = await extra_bot.get_me()
                    ok_mirrors.append(f"@{m_me.username}")
                except Exception as m_err:
                    bid = extract_bot_id(tok) or "?"
                    failed_mirrors.append(f"bot#{bid}: {m_err}")
                finally:
                    try:
                        await extra_bot.session.close()
                    except Exception:
                        pass

        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        if not extra_tokens:
            return {
                "name": "Telegram Bot API",
                "status": "OK",
                "latency_ms": latency_ms,
                "details": f"Бот: @{me.username} (ID: {me.id}, {me.first_name})",
                "error": None,
            }

        mirror_summary = f" + {len(ok_mirrors)} зеркал ({', '.join(ok_mirrors)})" if ok_mirrors else " + 0 рабочих зеркал"
        if failed_mirrors:
            return {
                "name": "Telegram Bot API",
                "status": "WARN",
                "latency_ms": latency_ms,
                "details": f"Бот: @{me.username}{mirror_summary} (ошибок зеркал: {len(failed_mirrors)})",
                "error": "; ".join(failed_mirrors),
            }

        return {
            "name": "Telegram Bot API",
            "status": "OK",
            "latency_ms": latency_ms,
            "details": f"Бот: @{me.username}{mirror_summary}",
            "error": None,
        }
    except Exception as e:
        logger.error(f"Health check failed for Telegram Bot API: {e}", exc_info=True)
        return {
            "name": "Telegram Bot API",
            "status": "ERROR",
            "latency_ms": None,
            "details": "Не удалось подключиться к Telegram Bot API",
            "error": str(e),
        }


async def check_smtp() -> Dict[str, Any]:
    """Проверка сетевой доступности SMTP-сервера верификации."""
    start_time = time.perf_counter()
    if not all((settings.SMTP_HOST, settings.SMTP_USER.strip(), settings.SMTP_PASSWORD)):
        return dict(name="SMTP Mailer (Email)", status="SKIP", latency_ms=None,
                    details="Почта не настроена · проверка отключена", error=None)
    host = settings.SMTP_HOST
    port = settings.SMTP_PORT
    try:
        # Проверяем сокет
        loop = asyncio.get_event_loop()
        def _connect():
            with socket.create_connection((host, port), timeout=4.0):
                pass

        await loop.run_in_executor(None, _connect)
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return {
            "name": "SMTP Mailer (Email)",
            "status": "OK",
            "latency_ms": latency_ms,
            "details": f"Сокет {host}:{port} открыт, отправитель: {settings.SMTP_USER}",
            "error": None,
        }
    except Exception as e:
        logger.warning(f"Health check warning for SMTP Mailer: {e}")
        return {
            "name": "SMTP Mailer (Email)",
            "status": "WARN",
            "latency_ms": None,
            "details": f"Соединение с SMTP {host}:{port} недоступно",
            "error": str(e),
        }


async def check_yookassa() -> Dict[str, Any]:
    """Проверка конфигурации платежного шлюза ЮKassa."""
    try:
        shop_id = getattr(settings, "YOOKASSA_SHOP_ID", None)
        secret_key = getattr(settings, "YOOKASSA_SECRET_KEY", None)

        if shop_id and secret_key and str(shop_id).strip() != "":
            return {
                "name": "YooKassa Payments",
                "status": "OK",
                "latency_ms": 0.0,
                "details": f"Shop ID: {shop_id} сконфигурирован",
                "error": None,
            }
        else:
            return {
                "name": "YooKassa Payments",
                "status": "WARN",
                "latency_ms": None,
                "details": "Ключи ЮKassa не заданы в .env (режим симуляции)",
                "error": "Not configured",
            }
    except Exception as e:
        return {
            "name": "YooKassa Payments",
            "status": "WARN",
            "latency_ms": None,
            "details": "Ошибка проверки конфигурации ЮKassa",
            "error": str(e),
        }


async def check_backups() -> Dict[str, Any]:
    """Проверка свежести, целостности и офсайт-выгрузки резервных копий."""
    start_time = time.perf_counter()
    name = "Backups (3-2-1)"
    try:
        from bot.services.backup_service import read_backup_manifest, _format_bytes

        if not getattr(settings, "BACKUP_ENABLED", True):
            return {
                "name": name,
                "status": "WARN",
                "latency_ms": round((time.perf_counter() - start_time) * 1000, 2),
                "details": "Бэкапы отключены (BACKUP_ENABLED=false)",
                "error": "Backups disabled",
            }

        manifest = read_backup_manifest()
        is_dev_sqlite = bool(getattr(settings, "DEBUG", False)) or str(
            getattr(settings, "DATABASE_URL", "")
        ).startswith("sqlite")

        if manifest is None:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            if is_dev_sqlite:
                return {
                    "name": name,
                    "status": "WARN",
                    "latency_ms": latency_ms,
                    "details": "Бэкапы не запускались (локальный dev-режим)",
                    "error": None,
                }
            return {
                "name": name,
                "status": "ERROR",
                "latency_ms": latency_ms,
                "details": "Нет ни одного выполненного бэкапа! Проверьте контейнер studmatch-backup",
                "error": "No backup manifest found",
            }

        raw_ts = manifest.get("timestamp_utc")
        if not raw_ts:
            return {
                "name": name,
                "status": "ERROR",
                "latency_ms": round((time.perf_counter() - start_time) * 1000, 2),
                "details": "Манифест бэкапа не содержит timestamp_utc",
                "error": "Invalid backup manifest",
            }

        last_dt = datetime.fromisoformat(str(raw_ts))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        age_hours = max(0.0, (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600.0)

        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        status_val = str(manifest.get("status", "error")).lower()
        if status_val in ("error", "partial"):
            errs = manifest.get("errors") or []
            joined_err = "; ".join(str(e) for e in errs) if errs else f"status={status_val}"
            return {
                "name": name,
                "status": "ERROR",
                "latency_ms": latency_ms,
                "details": f"Последний бэкап ({age_hours:.1f}ч назад) завершился со статусом {status_val.upper()}",
                "error": joined_err,
            }

        max_age_hours = float(getattr(settings, "BACKUP_MAX_AGE_HOURS", 30))
        if age_hours > max_age_hours:
            return {
                "name": name,
                "status": "ERROR",
                "latency_ms": latency_ms,
                "details": f"Последний бэкап устарел ({age_hours:.1f} ч назад, лимит {int(max_age_hours)} ч)",
                "error": "Backup stale",
            }

        if not manifest.get("offsite_ok"):
            return {
                "name": name,
                "status": "WARN",
                "latency_ms": latency_ms,
                "details": f"Локальный бэкап OK ({age_hours:.1f}ч назад), но НЕ настроена внешняя выгрузка (BACKUP_S3_* / BACKUP_TG_CHAT_ID)!",
                "error": "No off-site target configured",
            }

        db_info = manifest.get("db") or {}
        media_info = manifest.get("media") or {}
        db_size = _format_bytes(db_info.get("size_bytes", 0))
        media_size = _format_bytes(media_info.get("size_bytes", 0)) if media_info.get("included", True) else "выкл"

        targets_list = []
        if (manifest.get("s3") or {}).get("ok"):
            targets_list.append("S3")
        if (manifest.get("telegram") or {}).get("ok"):
            targets_list.append("Telegram")
        targets = " + ".join(targets_list) if targets_list else "Офсайт"
        enc = "AES-256" if manifest.get("encrypted") else "без шифрования"

        return {
            "name": name,
            "status": "OK",
            "latency_ms": latency_ms,
            "details": f"Свежий ({age_hours:.1f}ч назад) · БД {db_size} · Медиа {media_size} · Офсайт: {targets} · {enc}",
            "error": None,
        }
    except Exception as e:
        logger.error(f"Health check failed for Backups: {e}", exc_info=True)
        return {
            "name": name,
            "status": "ERROR",
            "latency_ms": None,
            "details": "Ошибка проверки состояния бэкапов",
            "error": str(e),
        }


async def run_full_diagnostics(bot, db: Optional[AsyncSession] = None) -> Dict[str, Any]:
    """Запустить полный комплекс проверок всех сервисов системы."""
    start_all = time.perf_counter()

    if db is None:
        async with AsyncSessionLocal() as session:
            db_res = await check_database(session)
    else:
        db_res = await check_database(db)

    redis_res = await check_redis()
    minio_res = await check_minio()
    bot_res = await check_telegram_bot(bot)
    smtp_res = await check_smtp()
    yookassa_res = await check_yookassa()
    backup_res = await check_backups()

    services = [db_res, redis_res, minio_res, bot_res, smtp_res, yookassa_res, backup_res]

    has_error = any(s["status"] == "ERROR" for s in services)
    has_warn = any(s["status"] == "WARN" for s in services)

    overall_status = "ERROR" if has_error else ("WARN" if has_warn else "OK")
    total_time_ms = round((time.perf_counter() - start_all) * 1000, 2)

    return {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "overall_status": overall_status,
        "total_time_ms": total_time_ms,
        "services": services,
    }


async def hourly_health_monitor(bot) -> None:
    """Фоновый периодический мониторинг здоровья системы (раз в час)."""
    logger.info("📡 Запущен фоновый авто-мониторинг состояния системы.")
    await asyncio.sleep(60)  # Даём боту 1 минуту при старте перед первой проверкой

    while True:
        try:
            diag = await run_full_diagnostics(bot)
            failed_list = [s for s in diag["services"]
                           if s["status"] == "ERROR" and s["name"] != "Telegram Bot API"]
            if failed_list:
                logger.error(f"🚨 ОБНАРУЖЕН СБОЙ СИСТЕМЫ: {diag}")

                # Находим суперадминов в БД с обязательным fallback на settings.admin_ids (если БД упала!)
                admin_tg_ids = set(getattr(settings, "admin_ids", []) or [])
                try:
                    async with AsyncSessionLocal() as db:
                        from database.models import Admin
                        from sqlalchemy import select
                        res = await db.execute(
                            select(Admin.tg_user_id).where(
                                Admin.tg_user_id.is_not(None),
                                Admin.is_active == True,
                            )
                        )
                        for tid in res.scalars().all():
                            if tid:
                                admin_tg_ids.add(int(tid))
                except Exception as db_err:
                    logger.warning(f"Could not query Admin IDs from DB during outage, using settings.admin_ids: {db_err}")

                failed_str = "\n".join(
                    f"• <b>{html.escape(str(s.get('name', '')))}</b>: {html.escape(str(s.get('error', '')))}"
                    for s in failed_list
                )

                alert_text = (
                    f"🚨 <b>ЭКСТРЕННЫЙ АЛЕРТ: СБОЙ СИСТЕМЫ!</b>\n\n"
                    f"Время: <code>{diag['timestamp']}</code>\n\n"
                    f"<b>Упавшие сервисы:</b>\n{failed_str}\n\n"
                    f"👉 Запусти <b>/health</b> в боте или проверь консоль VPS (<code>python check_health.py</code>)."
                )

                for admin_tid in admin_tg_ids:
                    try:
                        await bot.send_message(admin_tid, alert_text, parse_mode="HTML")
                    except Exception as send_err:
                        logger.warning(f"Failed to send health alert to {admin_tid}: {send_err}")
        except Exception as e:
            logger.error(f"Error in hourly_health_monitor: {e}", exc_info=True)

        # Интервал проверки: 1 час (3600 секунд)
        await asyncio.sleep(3600)

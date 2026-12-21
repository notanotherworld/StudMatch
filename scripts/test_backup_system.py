"""
Тесты автоматизированной системы резервного копирования и восстановления StudMatch (3-2-1).
"""
from __future__ import annotations

import gzip
import io
import os
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_BACKUP_SUITE")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test_backup_suite.db")
os.environ.setdefault("TESTING", "true")

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from bot.services import backup_service, health_checker


class _FakeMinioResponse:
    def __init__(self, payload: bytes):
        self._payload = io.BytesIO(payload)
        self.closed = False
        self.released = False

    def read(self, size=-1) -> bytes:
        return self._payload.read(size)

    def close(self) -> None:
        self.closed = True

    def release_conn(self) -> None:
        self.released = True


class _FakeMinioClient:
    def __init__(self, initial: Dict[str, Dict[str, bytes]] | None = None):
        self.buckets: Dict[str, Dict[str, bytes]] = {
            b: dict(objs) for b, objs in (initial or {}).items()
        }

    def list_buckets(self):
        return [SimpleNamespace(name=b) for b in sorted(self.buckets.keys())]

    def bucket_exists(self, bucket: str) -> bool:
        return bucket in self.buckets

    def make_bucket(self, bucket: str) -> None:
        self.buckets.setdefault(bucket, {})

    def list_objects(self, bucket: str, recursive: bool = True):
        for name, data in sorted(self.buckets.get(bucket, {}).items()):
            yield SimpleNamespace(object_name=name, size=len(data), is_dir=False)

    def get_object(self, bucket: str, object_name: str):
        return _FakeMinioResponse(self.buckets[bucket][object_name])

    def put_object(self, bucket_name: str, object_name: str, data: io.BytesIO, length: int, content_type: str = ""):
        self.buckets.setdefault(bucket_name, {})[object_name] = data.read(length)


class _FakeTelegramPostCtx:
    def __init__(self, session: "_FakeTelegramSession", url: str, kwargs: dict):
        self._session = session
        self._url = url
        self._kwargs = kwargs
        self.status = 200

    async def __aenter__(self):
        # Читаем поля формы пока открыт дескриптор файла в upload_to_telegram
        captured_fields: List[tuple[str, str | None, bytes | str]] = []
        data = self._kwargs.get("data")
        if data is not None and hasattr(data, "_fields"):
            for type_opts, _headers, value in data._fields:
                fname = type_opts.get("filename")
                name = type_opts.get("name", "")
                if hasattr(value, "read"):
                    content = value.read()
                else:
                    content = value
                captured_fields.append((name, fname, content))

        self._session.calls.append({
            "url": self._url,
            "json": self._kwargs.get("json"),
            "fields": captured_fields,
        })
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def text(self) -> str:
        return '{"ok": true}'


class _FakeTelegramSession:
    def __init__(self):
        self.calls: List[dict] = []

    def post(self, url: str, **kwargs):
        return _FakeTelegramPostCtx(self, url, kwargs)


def test_parse_pg_connection_variants():
    cfg = backup_service.parse_pg_connection(
        "postgresql+asyncpg://stud_user:p%40ss%2Fword%231@db.internal:5433/studmatch_prod"
    )
    assert cfg == {
        "host": "db.internal",
        "port": 5433,
        "user": "stud_user",
        "password": "p@ss/word#1",
        "database": "studmatch_prod",
    }

    cfg_std = backup_service.parse_pg_connection("postgresql://postgres:secret@postgres/studmatch")
    assert cfg_std["host"] == "postgres"
    assert cfg_std["port"] == 5432
    assert cfg_std["database"] == "studmatch"

    with pytest.raises(ValueError):
        backup_service.parse_pg_connection("sqlite+aiosqlite:///dev_studmatch.db")


def test_create_and_restore_media_archive_with_traversal_protection(tmp_path: Path):
    uploads_dir = tmp_path / "uploads"
    (uploads_dir / "avatars").mkdir(parents=True)
    (uploads_dir / "projects").mkdir(parents=True)
    (uploads_dir / "cache").mkdir(parents=True)

    (uploads_dir / "avatars" / "u1.jpg").write_bytes(b"avatar-bytes-1")
    (uploads_dir / "projects" / "deck.pdf").write_bytes(b"project-pdf-1")
    (uploads_dir / "cache" / "cached_tg.jpg").write_bytes(b"should-be-excluded")

    fake_minio = _FakeMinioClient({
        "documents": {"123/diploma.pdf": b"diploma-pdf-bytes"},
        "public": {"banner.png": b"banner-png-bytes"},
    })

    archive_path = tmp_path / "studmatch_media_test.tar.gz"
    res = backup_service.create_media_archive(
        archive_path,
        uploads_dir,
        include_minio=True,
        minio_client=fake_minio,
    )
    assert res["uploads_count"] == 2
    assert res["minio_objects_count"] == 2
    assert res["minio_error"] is None

    with tarfile.open(archive_path, "r:gz") as tar:
        names = set(tar.getnames())
    assert "uploads/avatars/u1.jpg" in names
    assert "uploads/projects/deck.pdf" in names
    assert all("cache/" not in n for n in names)
    assert "minio/documents/123/diploma.pdf" in names
    assert "minio/public/banner.png" in names

    # Восстанавливаем в чистые директории и чистый MinIO
    restored_uploads = tmp_path / "restored_uploads"
    restored_minio = _FakeMinioClient()
    stats = backup_service.restore_media_archive(
        archive_path,
        restored_uploads,
        minio_client=restored_minio,
    )
    assert stats == {"uploads_restored": 2, "minio_restored": 2}
    assert (restored_uploads / "avatars" / "u1.jpg").read_bytes() == b"avatar-bytes-1"
    assert (restored_uploads / "projects" / "deck.pdf").read_bytes() == b"project-pdf-1"
    assert restored_minio.buckets["documents"]["123/diploma.pdf"] == b"diploma-pdf-bytes"
    assert restored_minio.buckets["public"]["banner.png"] == b"banner-png-bytes"

    # Проверка защиты от path traversal
    evil_archive = tmp_path / "evil.tar.gz"
    with tarfile.open(evil_archive, "w:gz") as tar:
        ti = tarfile.TarInfo(name="../evil.txt")
        payload = b"pwned"
        ti.size = len(payload)
        tar.addfile(ti, io.BytesIO(payload))

    with pytest.raises(ValueError, match="path traversal"):
        backup_service.restore_media_archive(evil_archive, restored_uploads, minio_client=restored_minio)
    assert not (tmp_path / "evil.txt").exists()


def test_upload_to_s3_and_prune_s3_backups(tmp_path: Path):
    artifact = tmp_path / "studmatch_db_test.sql.gz"
    artifact.write_bytes(b"gz-payload-12345")

    mock_s3 = MagicMock()
    mock_s3.head_object.return_value = {"ContentLength": artifact.stat().st_size}

    uploaded_bytes = backup_service.upload_to_s3(mock_s3, "my-bucket", "studmatch/db/studmatch_db_test.sql.gz", artifact)
    assert uploaded_bytes == artifact.stat().st_size
    mock_s3.upload_file.assert_called_once_with(str(artifact), "my-bucket", "studmatch/db/studmatch_db_test.sql.gz")

    # Проверка несовпадения размера
    mock_s3.head_object.return_value = {"ContentLength": 1}
    with pytest.raises(RuntimeError, match="проверка размера"):
        backup_service.upload_to_s3(mock_s3, "my-bucket", "studmatch/db/studmatch_db_test.sql.gz", artifact)

    # Проверка ротации: старые удаляются, свежие и latest_status.json остаются
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    mock_s3.list_objects_v2.side_effect = [
        {
            "IsTruncated": True,
            "NextContinuationToken": "page2",
            "Contents": [
                {"Key": "studmatch/db/old.sql.gz", "LastModified": now - timedelta(days=45)},
                {"Key": "studmatch/latest_status.json", "LastModified": now - timedelta(days=90)},
            ],
        },
        {
            "IsTruncated": False,
            "Contents": [
                {"Key": "studmatch/db/fresh.sql.gz", "LastModified": now - timedelta(days=3)},
                {"Key": "studmatch/media/old_media.tar.gz", "LastModified": now - timedelta(days=31)},
            ],
        },
    ]

    deleted = backup_service.prune_s3_backups(mock_s3, "my-bucket", "studmatch", retention_days=30, now_utc=now)
    assert deleted == ["studmatch/db/old.sql.gz", "studmatch/media/old_media.tar.gz"]
    mock_s3.delete_objects.assert_called_once_with(
        Bucket="my-bucket",
        Delete={"Objects": [{"Key": "studmatch/db/old.sql.gz"}, {"Key": "studmatch/media/old_media.tar.gz"}]},
    )


@pytest.mark.asyncio
async def test_upload_to_telegram_single_and_chunked(tmp_path: Path):
    small_file = tmp_path / "small_db.sql.gz"
    small_file.write_bytes(b"small-content")

    sess = _FakeTelegramSession()
    sent_single = await backup_service.upload_to_telegram(
        "123:TOKEN", "-100999", small_file, "Single caption", session=sess, safe_file_bytes=100, chunk_bytes=40
    )
    assert sent_single == ["small_db.sql.gz"]
    assert len(sess.calls) == 1
    assert sess.calls[0]["fields"][-1][1] == "small_db.sql.gz"
    assert sess.calls[0]["fields"][-1][2] == b"small-content"

    # Крупный файл должен разбиться на 3 части (105 байт при чанке 40)
    big_file = tmp_path / "big_db.sql.gz"
    big_payload = b"A" * 40 + b"B" * 40 + b"C" * 25
    big_file.write_bytes(big_payload)

    sess_chunked = _FakeTelegramSession()
    sent_parts = await backup_service.upload_to_telegram(
        "123:TOKEN", "-100999", big_file, "Chunked caption", session=sess_chunked, safe_file_bytes=80, chunk_bytes=40
    )
    assert sent_parts == ["big_db.sql.gz.part00", "big_db.sql.gz.part01", "big_db.sql.gz.part02"]
    assert len(sess_chunked.calls) == 3
    reassembled = b"".join(call["fields"][-1][2] for call in sess_chunked.calls)
    assert reassembled == big_payload


@pytest.mark.asyncio
async def test_check_backups_all_health_states(tmp_path: Path):
    now = datetime.now(timezone.utc)

    # 1. Нет манифеста в dev/sqlite -> WARN
    with patch.object(health_checker.settings, "BACKUP_ENABLED", True), \
         patch.object(health_checker.settings, "BACKUP_DIR", str(tmp_path)), \
         patch.object(health_checker.settings, "DEBUG", True), \
         patch.object(health_checker.settings, "DATABASE_URL", "sqlite+aiosqlite:///dev.db"):
        res_dev = await health_checker.check_backups()
        assert res_dev["status"] == "WARN"

    # 2. Нет манифеста в prod -> ERROR
    with patch.object(health_checker.settings, "BACKUP_ENABLED", True), \
         patch.object(health_checker.settings, "BACKUP_DIR", str(tmp_path)), \
         patch.object(health_checker.settings, "DEBUG", False), \
         patch.object(health_checker.settings, "DATABASE_URL", "postgresql+asyncpg://u:p@postgres/db"):
        res_prod_missing = await health_checker.check_backups()
        assert res_prod_missing["status"] == "ERROR"

    # 3. Свежий полный бэкап с S3 + TG -> OK
    backup_service.write_backup_manifest({
        "timestamp_utc": (now - timedelta(hours=2)).isoformat(),
        "status": "ok",
        "encrypted": True,
        "db": {"ok": True, "size_bytes": 2048},
        "media": {"included": True, "ok": True, "size_bytes": 4096},
        "s3": {"configured": True, "ok": True},
        "telegram": {"configured": True, "ok": True},
        "offsite_ok": True,
        "errors": [],
    }, str(tmp_path))
    with patch.object(health_checker.settings, "BACKUP_ENABLED", True), \
         patch.object(health_checker.settings, "BACKUP_DIR", str(tmp_path)), \
         patch.object(health_checker.settings, "BACKUP_MAX_AGE_HOURS", 30):
        res_ok = await health_checker.check_backups()
        assert res_ok["status"] == "OK"
        assert "S3 + Telegram" in res_ok["details"]
        assert "AES-256" in res_ok["details"]

    # 4. Локальный OK, но без офсайта -> WARN
    backup_service.write_backup_manifest({
        "timestamp_utc": (now - timedelta(hours=1)).isoformat(),
        "status": "ok",
        "encrypted": False,
        "db": {"ok": True, "size_bytes": 1024},
        "media": {"included": True, "ok": True, "size_bytes": 512},
        "s3": {"configured": False, "ok": False},
        "telegram": {"configured": False, "ok": False},
        "offsite_ok": False,
        "errors": [],
    }, str(tmp_path))
    with patch.object(health_checker.settings, "BACKUP_ENABLED", True), \
         patch.object(health_checker.settings, "BACKUP_DIR", str(tmp_path)), \
         patch.object(health_checker.settings, "BACKUP_MAX_AGE_HOURS", 30):
        res_no_offsite = await health_checker.check_backups()
        assert res_no_offsite["status"] == "WARN"

    # 5. Устаревший бэкап -> ERROR
    backup_service.write_backup_manifest({
        "timestamp_utc": (now - timedelta(hours=40)).isoformat(),
        "status": "ok",
        "offsite_ok": True,
        "db": {"ok": True, "size_bytes": 1024},
        "media": {"included": False, "ok": True, "size_bytes": 0},
        "s3": {"configured": True, "ok": True},
        "telegram": {"configured": False, "ok": False},
        "errors": [],
    }, str(tmp_path))
    with patch.object(health_checker.settings, "BACKUP_ENABLED", True), \
         patch.object(health_checker.settings, "BACKUP_DIR", str(tmp_path)), \
         patch.object(health_checker.settings, "BACKUP_MAX_AGE_HOURS", 30):
        res_stale = await health_checker.check_backups()
        assert res_stale["status"] == "ERROR"
        assert res_stale["error"] == "Backup stale"

    # 6. Проваленный бэкап -> ERROR
    backup_service.write_backup_manifest({
        "timestamp_utc": now.isoformat(),
        "status": "error",
        "offsite_ok": False,
        "errors": ["S3: AccessDenied"],
    }, str(tmp_path))
    with patch.object(health_checker.settings, "BACKUP_ENABLED", True), \
         patch.object(health_checker.settings, "BACKUP_DIR", str(tmp_path)):
        res_failed = await health_checker.check_backups()
        assert res_failed["status"] == "ERROR"
        assert "AccessDenied" in (res_failed["error"] or "")


@pytest.mark.asyncio
async def test_run_backup_cycle_e2e_and_failure_alerting(tmp_path: Path):
    uploads = tmp_path / "uploads"
    (uploads / "avatars").mkdir(parents=True)
    (uploads / "avatars" / "pic.png").write_bytes(b"png-data")

    resumes = tmp_path / "private" / "resumes"
    resumes.mkdir(parents=True)
    (resumes / "123_cv.pdf").write_bytes(b"local-resume")
    fake_minio = _FakeMinioClient({"documents": {"u1/doc.pdf": b"pdf-data"}})
    mock_s3 = MagicMock()
    sizes: Dict[str, int] = {}

    def fake_upload_file(src, bkt, key):
        sizes[key] = Path(src).stat().st_size

    mock_s3.upload_file.side_effect = fake_upload_file
    mock_s3.head_object.side_effect = lambda Bucket, Key: {"ContentLength": sizes[Key]}
    mock_s3.list_objects_v2.return_value = {"IsTruncated": False, "Contents": []}

    def fake_dump(dest_path: Path, pg_cfg: dict) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(dest_path, "wb") as gz:
            gz.write(b"-- mock pg_dump SQL\nSELECT 1;\n")
        return dest_path

    tg_sess = _FakeTelegramSession()
    bdir = tmp_path / "backups"

    with patch.object(backup_service, "dump_postgres", side_effect=fake_dump), \
         patch.object(backup_service.settings, "BACKUP_DIR", str(bdir)), \
         patch.object(backup_service.settings, "BACKUP_ENCRYPTION_KEY", ""), \
         patch.object(backup_service.settings, "BACKUP_INCLUDE_MEDIA", True), \
         patch.object(backup_service.settings, "BACKUP_S3_ENDPOINT", "https://storage.yandexcloud.net"), \
         patch.object(backup_service.settings, "BACKUP_S3_BUCKET", "studmatch-offsite"), \
         patch.object(backup_service.settings, "BACKUP_S3_ACCESS_KEY", "ak"), \
         patch.object(backup_service.settings, "BACKUP_S3_SECRET_KEY", "sk"), \
         patch.object(backup_service.settings, "BACKUP_S3_PREFIX", "studmatch"), \
         patch.object(backup_service.settings, "BACKUP_TG_CHAT_ID", "-100777"), \
         patch.object(backup_service.settings, "BOT_TOKEN", "999:TEST"), \
         patch.object(backup_service.settings, "ADMIN_TG_IDS", "555"), \
         patch.object(backup_service.settings, "SUPERADMIN_ID", 149620234), \
         patch.object(backup_service.settings, "DEBUG", False):
        manifest = await backup_service.run_backup_cycle(
            backup_dir=str(bdir),
            uploads_dir=uploads,
            pg_cfg={"host": "postgres", "port": 5432, "user": "studmatch", "password": "pw", "database": "studmatch"},
            minio_client=fake_minio,
            resumes_dir=resumes,
            s3_client=mock_s3,
            tg_session=tg_sess,
        )

    assert manifest["status"] == "ok"
    assert manifest["db"]["ok"] is True
    assert manifest["media"]["ok"] is True
    assert manifest["media"]["resumes_count"] == 1
    target = tmp_path / "restored_private"
    restored = backup_service.restore_media_archive(
        bdir / manifest["media"]["file"], tmp_path / "restored_public",
        minio_client=_FakeMinioClient({}), resumes_dir=target,
    )
    assert restored["resumes_restored"] == 1
    assert (target / "123_cv.pdf").read_bytes() == b"local-resume"
    assert manifest["s3"]["ok"] is True
    assert manifest["telegram"]["ok"] is True
    assert manifest["offsite_ok"] is True
    assert len(manifest["s3"]["uploaded_keys"]) == 2
    assert any(k.endswith("/latest_status.json") for k in sizes)
    assert len(tg_sess.calls) == 2  # db + media
    assert backup_service.get_manifest_path(str(bdir)).is_file()

    # Сценарий сбоя S3 -> статус error и обязательный алерт в Telegram админам
    failing_s3 = MagicMock()
    failing_s3.upload_file.side_effect = RuntimeError("S3 network down")
    tg_sess_err = _FakeTelegramSession()

    with patch.object(backup_service, "dump_postgres", side_effect=fake_dump), \
         patch.object(backup_service.settings, "BACKUP_DIR", str(bdir)), \
         patch.object(backup_service.settings, "BACKUP_ENCRYPTION_KEY", ""), \
         patch.object(backup_service.settings, "BACKUP_INCLUDE_MEDIA", False), \
         patch.object(backup_service.settings, "BACKUP_S3_ENDPOINT", "https://storage.yandexcloud.net"), \
         patch.object(backup_service.settings, "BACKUP_S3_BUCKET", "studmatch-offsite"), \
         patch.object(backup_service.settings, "BACKUP_S3_ACCESS_KEY", "ak"), \
         patch.object(backup_service.settings, "BACKUP_S3_SECRET_KEY", "sk"), \
         patch.object(backup_service.settings, "BACKUP_TG_CHAT_ID", "-100777"), \
         patch.object(backup_service.settings, "BOT_TOKEN", "999:TEST"), \
         patch.object(backup_service.settings, "ADMIN_TG_IDS", "555"), \
         patch.object(backup_service.settings, "SUPERADMIN_ID", 149620234), \
         patch.object(backup_service.settings, "DEBUG", False):
        err_manifest = await backup_service.run_backup_cycle(
            backup_dir=str(bdir),
            uploads_dir=uploads,
            pg_cfg={"host": "postgres", "port": 5432, "user": "studmatch", "password": "pw", "database": "studmatch"},
            s3_client=failing_s3,
            tg_session=tg_sess_err,
        )

    assert err_manifest["status"] == "error"
    assert err_manifest["offsite_ok"] is False
    assert any("S3 network down" in e for e in err_manifest["errors"])
    alert_calls = [c for c in tg_sess_err.calls if c["url"].endswith("/sendMessage")]
    assert len(alert_calls) >= 2  # -100777, 149620234, 555
    assert any("СБОЙ РЕЗЕРВНОГО КОПИРОВАНИЯ" in c["json"]["text"] for c in alert_calls)


def test_infrastructure_files_and_shell_line_endings():
    compose_txt = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    assert "studmatch-backup" in compose_txt
    assert "Dockerfile.backup" in compose_txt
    assert "docker.sock" not in compose_txt

    deploy_txt = (ROOT_DIR / "deploy.sh").read_text(encoding="utf-8")
    assert "Dockerfile.backup" in deploy_txt
    assert "web bot backup" in deploy_txt

    gitignore_txt = (ROOT_DIR / ".gitignore").read_text(encoding="utf-8")
    assert "backups/" in gitignore_txt

    ssl_txt = (ROOT_DIR / "scripts" / "setup_domains_ssl.sh").read_text(encoding="utf-8")
    assert "|| true)" in ssl_txt
    assert 'elif [ -d "/etc/nginx/conf.d" ];' in ssl_txt

    restore_txt = (ROOT_DIR / "scripts" / "restore_db.sh").read_text(encoding="utf-8")
    assert "*.enc" in restore_txt
    assert "web bot backup" in restore_txt

    sh_paths = [
        ROOT_DIR / "deploy.sh",
        ROOT_DIR / "scripts" / "backup_db.sh",
        ROOT_DIR / "scripts" / "restore_db.sh",
        ROOT_DIR / "scripts" / "restore_media.sh",
        ROOT_DIR / "scripts" / "setup_domains_ssl.sh",
    ]
    for sh_path in sh_paths:
        assert sh_path.is_file(), f"Missing script {sh_path}"
        raw = sh_path.read_bytes()
        assert b"\r" not in raw, f"CR line ending detected in {sh_path}"

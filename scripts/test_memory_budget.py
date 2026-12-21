import tarfile
import tracemalloc
from types import SimpleNamespace
from scripts.test_backup_system import _FakeMinioClient, backup_service


import pytest


@pytest.mark.parametrize("known", [True, False])
def test_stream(tmp_path, known):
    size = 32 * 1024**2

    class Response:
        left = size
        closed = released = False

        def read(self, n=-1):
            n = self.left if n < 0 else min(n, self.left)
            self.left -= n
            return b"a" * n

        def close(self):
            self.closed = True

        def release_conn(self):
            self.released = True

    response = Response()
    if known:
        response.headers = {"Content-Length": str(size)}
    client = _FakeMinioClient({"media": {}})
    client.list_objects = lambda *a, **kw: [
        SimpleNamespace(object_name="large", size=size)
    ]
    client.get_object = lambda *a: response
    archive = tmp_path / "media.tar.gz"
    tracemalloc.start()
    try:
        result = backup_service.create_media_archive(
            archive, tmp_path / "uploads", True, client
        )
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print("PEAK_BYTES", peak)
    assert response.closed and response.released and not result["minio_error"]
    with tarfile.open(archive) as tar:
        stream = tar.extractfile("minio/media/large")
        for _ in range(512):
            assert stream.read(65536) == b"a" * 65536
        assert not stream.read(1)
    assert peak < 4 * 1024**2


def test_truncated(tmp_path):
    import io

    client = _FakeMinioClient({"media": {"short": b"a"}})
    response = io.BytesIO(b"a")
    response.headers = {"Content-Length": "999"}
    client.get_object = lambda *a: response
    dest = tmp_path / "media.tar.gz"
    dest.write_bytes(b"prior")
    with pytest.raises(OSError):
        backup_service.create_media_archive(dest, tmp_path / "uploads", True, client)
    assert response.closed and dest.read_bytes() == b"prior"


def test_pool():
    from database.session import pool_options
    from bot.config import settings

    assert pool_options("sqlite+aiosqlite://", settings) == {}
    opts = pool_options("postgresql+asyncpg://", settings)
    assert opts == dict(pool_size=4, max_overflow=6, pool_use_lifo=True)
    assert (
        pool_options(
            "postgresql+asyncpg://", settings.model_copy(update={"DB_POOL_SIZE": 8})
        )["pool_size"]
        == 8
    )

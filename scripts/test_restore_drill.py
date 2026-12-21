import io, tarfile, pytest
from scripts import restore_drill as drill
from pathlib import Path


def test_pg15_prologue():
    setting = b"SET transaction_timeout = 0;"
    data = b"-- dump\n" + setting + b"\n" + b"-- pad\n" * 30 + setting + b"\n"
    assert drill.compat(data) == data.replace(setting + b"\n", b"", 1)
    assert drill.compat(b"SELECT 1;") == b"SELECT 1;"
    assert "sed '1,25{/^SET transaction_timeout = 0;$/d;}'" in Path(
        "scripts/restore_db.sh"
    ).read_text("utf8")


@pytest.mark.parametrize(
    "name", ["../bad", "/tmp/bad", "uploads/../x", "other/x", "uploads/link"]
)
def test_unsafe(tmp_path, name):
    with pytest.raises(ValueError):
        drill.unpack(sample(name), tmp_path)
    assert not list(tmp_path.iterdir())


def sample(name):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as f:
        m = tarfile.TarInfo(name)
        m.size = 3
        if name.endswith("/link"):
            m.type = tarfile.SYMTYPE
        f.addfile(m, io.BytesIO(b"abc"))
    return data.getvalue()


def test_good(tmp_path):
    assert drill.unpack(sample("uploads/example"), tmp_path) == [1, 0, 0]
    assert (tmp_path / "uploads/example").read_bytes() == b"abc"

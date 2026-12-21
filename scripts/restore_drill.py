"""Run on VPS: python3 scripts/restore_drill.py. Only an ephemeral offline container receives SQL."""

import gzip, hashlib, io, json, os, subprocess as sp, sys, tarfile, tempfile, time
from pathlib import Path


def unpack(data, root):
    groups = ["uploads", "resumes", "minio"]
    totals = [0] * 3
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for item in archive:
            parts = item.name.split("/")
            if (
                not item.isfile()
                or parts[0] not in groups
                or len(parts) < 2
                or any(p in ("", ".", "..") or chr(92) in p or ":" in p for p in parts)
            ):
                raise ValueError("unsafe media entry")
            dest = root.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            content = archive.extractfile(item).read()
            with dest.open("xb") as f:
                f.write(content)
            if dest.read_bytes() != content:
                raise ValueError("media mismatch")
            totals[groups.index(parts[0])] += 1
    return totals


# Runs inside the existing backup service. Key never leaves that service.
reader = """
import os,subprocess,hashlib,sys,json,pathlib
root=pathlib.Path('/app/backups')
d=json.loads((root/'last_backup_status.json').read_text())
kind=sys.argv[1]
if not d['encrypted'] or d['status']!='ok' or not d[kind]['ok']:sys.exit(1)
x=d[kind]; p=root/pathlib.Path(x['file']).name
if p.is_symlink() or p.stat().st_size>64*1024**2:sys.exit(2)
blob=p.read_bytes()
if hashlib.sha256(blob).hexdigest()!=x['sha256']:sys.exit(3)
print(json.dumps([d['timestamp_utc'],[d['media'][k] for k in ('uploads_count','resumes_count','minio_objects_count')]]),flush=True)
subprocess.run(['openssl','enc','-d','-aes-256-cbc','-pbkdf2','-iter','100000','-pass','env:BACKUP_ENCRYPTION_KEY'],input=blob,check=True)
"""


def docker(*args, data=b""):
    return sp.run(
        ["docker", *args],
        input=data,
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        check=True,
        timeout=100,
    ).stdout


def compat(sql):
    lines = sql.split(b"\n", 25)
    # pg_dump 17 adds this prologue setting, unknown on PostgreSQL 15.
    return b"\n".join(
        [line for line in lines[:-1] if line != b"SET transaction_timeout = 0;"]
        + [lines[-1]]
    )


def main():
    if not os.path.ismount("/dev/shm"):
        raise RuntimeError("tmpfs required")

    def read(kind):
        meta, body = docker(
            "exec", "studmatch-backup", "python", "-B", "-c", reader, kind
        ).split(b"\n", 1)
        return json.loads(meta), body

    meta, media = read("media")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        totals = unpack(media, Path(tmp))
        if totals != meta[1]:
            raise ValueError("counts differ")
        print("media verified", meta, flush=True)
    other, blob = read("db")
    if other != meta:
        raise ValueError("snapshot changed")
    sql = gzip.decompress(blob)
    sql = compat(sql)
    image = docker("inspect", "-f", "{{.Image}}", "studmatch-postgres").decode().strip()
    cid = (
        docker(
            "run",
            "--rm",
            "-d",
            "--network=none",
            "--memory=192m",
            "--cpus=0.5",
            "--log-driver=none",
            "--tmpfs",
            "/var/lib/postgresql/data:size=128m",
            "-e",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            image,
            "postgres",
            "-c",
            "shared_buffers=16MB",
            "-c",
            "listen_addresses=",
        )
        .decode()
        .strip()
    )
    try:
        for _ in range(60):
            try:
                docker(
                    "exec",
                    cid,
                    "sh",
                    "-c",
                    'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres',
                )
                break
            except sp.CalledProcessError:
                time.sleep(1)
        else:
            raise TimeoutError("scratch postgres")

        def query(text):
            return docker(
                "exec",
                "-i",
                cid,
                "psql",
                "-X",
                "-qAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                "postgres",
                data=text,
            )

        query(sql)
        counts = list(
            map(
                int,
                query(
                    b"select count(*) from pg_tables where schemaname='public';select count(*) from users;select count(*) from profiles;select count(*) from alembic_version;select count(*) from pg_index where not indisvalid;"
                ).split(),
            )
        )
        if counts[0] < 2 or counts[3:] != [1, 0]:
            raise ValueError("catalog invalid")
        print("restored tables/users/profiles/version rows/invalid indexes", counts)
    finally:
        docker("rm", "-f", "-v", cid)
        if cid.encode() in docker("ps", "-aq", "--no-trunc"):
            raise RuntimeError("cleanup failed")
        print("scratch container removed")


if __name__ == "__main__":
    try:
        main()
    except sp.CalledProcessError as e:
        sys.exit("drill failed: " + str(e.cmd[1]) + " rc=" + str(e.returncode))

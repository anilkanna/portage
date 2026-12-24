"""Backup help, used by scripts/backup.sh and scripts/restore.sh:  export > tar | import < tar | after-restore | count"""
import io, pathlib, sys, tarfile
from . import storage as S
from .config import settings


def keys():
    c = settings()
    if c.s3_endpoint:
        for pg in S._s3().get_paginator("list_objects_v2").paginate(Bucket=c.s3_bucket):
            for o in pg.get("Contents", []): yield o["Key"]
    else:
        root = pathlib.Path(c.local_storage)
        yield from (str(f.relative_to(root)) for f in root.rglob("*") if f.is_file())


def blob(k):      # as stored, still encrypted
    return S._s3().get_object(Bucket=settings().s3_bucket, Key=k)["Body"].read() if settings().s3_endpoint else S._path(k).read_bytes()


def export(out):
    n = 0
    with tarfile.open(fileobj=out, mode="w|") as t:
        for k in keys():
            b = blob(k); i = tarfile.TarInfo(k); i.size = len(b); t.addfile(i, io.BytesIO(b)); n += 1
    print(f"{n} stored files", file=sys.stderr)


def load(src):
    n = 0
    with tarfile.open(fileobj=src, mode="r|") as t:
        for i in t:
            if not i.isfile(): continue
            b = t.extractfile(i).read(); n += 1
            if settings().s3_endpoint: S._s3().put_object(Bucket=settings().s3_bucket, Key=i.name, Body=b)
            else: p = S._path(i.name); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b)
    print(f"{n} stored files", file=sys.stderr)


def after_restore():
    """The database does not know what was copied after the backup. Nothing starts by itself, and every item is looked up first."""
    from . import models as M
    from .db import session_for
    with session_for() as db:
        for p in db.query(M.MigrationProject): p.config = {**p.config, "recheck": True}
        n = db.query(M.MigrationBatch).filter(M.MigrationBatch.status.in_(("running", "scheduled"))).update({"status": "paused"}, synchronize_session=False)
        k = db.query(M.Schedule).filter_by(enabled=True).update({"enabled": False}, synchronize_session=False)
        db.query(M.UserSession).delete()
    print(f"{n} run(s) paused, {k} schedule(s) switched off. All users sign in again.")


if __name__ == "__main__":
    {"export": lambda: export(sys.stdout.buffer), "import": lambda: load(sys.stdin.buffer), "after-restore": after_restore, "count": lambda: print(sum(1 for _ in keys()))}[sys.argv[1]]()

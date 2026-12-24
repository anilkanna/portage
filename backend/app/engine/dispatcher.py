"""Decides what runs next. The database is the queue of record, Celery only carries the job number."""
import logging
from datetime import timedelta
from sqlalchemy import func, or_, select, text
from .. import models as M
from ..config import settings
from ..db import session_for
from ..services.events import notify

log = logging.getLogger("portage.dispatch")
J, B = M.MigrationJob, M.MigrationBatch
FINAL = ("completed", "completed_errors", "failed", "cancelled")


def tick(send):
    """Called every few seconds and after each job. An advisory lock keeps two dispatchers apart."""
    with session_for() as db:
        if not db.execute(text("select pg_try_advisory_xact_lock(724501)")).scalar(): return 0
        n = M.now()
        # start batches whose time has come
        for b in db.query(B).filter(B.status == "scheduled", or_(B.scheduled_at.is_(None), B.scheduled_at <= n)):
            b.status, b.started_at = "running", n
            p = db.get(M.MigrationProject, b.project_id); p.status = "running"
            db.add(M.ProjectEvent(tenant_id=b.tenant_id, project_id=b.project_id, text=f"Run \"{b.name}\" started"))
        # give work of dead workers back
        for j in db.query(J).filter(J.status == "running", J.heartbeat_at < n - timedelta(seconds=settings().stale_seconds)):
            j.attempts += 1; j.lease_token = None
            j.status = "pending" if j.attempts < 10 else "failed"
            j.last_error = "The worker stopped. The job continues at the last checkpoint."
            db.add(M.MigrationLog(tenant_id=j.tenant_id, project_id=j.project_id, batch_id=j.batch_id, job_id=j.id, level="warning", message=f"Worker {j.worker} stopped, the job is taken over"))
        for j in db.query(J).filter(J.status == "queued", J.heartbeat_at < n - timedelta(minutes=15)): j.status = "pending"
        db.flush()
        out = []
        busy = {m for (m,) in db.query(J.mapping_id).filter(J.status.in_(("queued", "running")))}
        for b in db.query(B).filter(B.status == "running").order_by(B.created_at):
            cfg = db.get(M.MigrationProject, b.project_id).config or {}
            room = int(cfg.get("concurrency", 10)) - db.query(J).filter(J.project_id == b.project_id, J.status.in_(("queued", "running"))).count()
            if room > 0:
                seen = 0
                for j in db.query(J).filter(J.batch_id == b.id, J.status == "pending", or_(J.not_before.is_(None), J.not_before <= n)).order_by(J.priority, J.workload.desc(), J.created_at).limit(room * 4 + 200):
                    if j.mapping_id in busy: continue          # one job per mailbox keeps us inside the mailbox limits
                    busy.add(j.mapping_id); j.status, j.heartbeat_at = "queued", n
                    out.append((str(j.tenant_id), str(j.id))); seen += 1
                    if seen >= room: break
            open_jobs = db.query(J).filter(J.batch_id == b.id, J.status.notin_(FINAL)).count()
            if not open_jobs: _finish(db, b)
        db.commit()
    for t, j in out: send(t, j)
    return len(out)


def _finish(db, b):
    st = dict(db.query(J.status, func.count()).filter(J.batch_id == b.id).group_by(J.status).all())
    bad = st.get("failed", 0) + st.get("completed_errors", 0)
    b.status, b.finished_at = "completed_errors" if bad else "completed", M.now()
    p = db.get(M.MigrationProject, b.project_id)
    if not db.query(B).filter(B.project_id == p.id, B.id != b.id, B.status.in_(("running", "paused"))).count(): p.status = "attention" if bad else "synced"
    msg = f"Run \"{b.name}\" finished" + (f", {bad} job(s) need attention" if bad else " without errors") + ". Run a validation before you call it successful."
    db.add(M.ProjectEvent(tenant_id=b.tenant_id, project_id=b.project_id, text=msg))
    notify(db, b.tenant_id, b.project_id, "warning" if bad else "success", f"{p.name}: run finished", msg, "batch.finished", {"batch": str(b.id), "status": b.status})


def create_batch(db, project, *, name, run_type, mappings, workloads, filters=None, options=None, scheduled_at=None, user="", approved_by=""):
    b = B(tenant_id=project.tenant_id, project_id=project.id, name=name, run_type=run_type, filters=filters or {}, options=options or {}, scheduled_at=scheduled_at, created_by=user, approved_by=approved_by)
    db.add(b); db.flush()
    rows = [dict(tenant_id=project.tenant_id, project_id=project.id, batch_id=b.id, mapping_id=m.id, workload=w, priority=m.priority) for m in mappings for w in workloads if m.kind != "group"]
    if rows: db.execute(M.MigrationJob.__table__.insert(), [{"id": __import__("uuid").uuid4(), "status": "pending", "phase": "", "attempts": 0, "worker": "", "last_error": "", "created_at": M.now(), **{k: 0 for k in ("discovered", "migrated", "updated", "skipped", "failed", "attachments", "bytes")}, **r} for r in rows])
    db.add(M.ProjectEvent(tenant_id=project.tenant_id, project_id=project.id, author=user or "system", text=f"Run \"{name}\" created for {len(mappings)} mailbox(es)"))
    return b

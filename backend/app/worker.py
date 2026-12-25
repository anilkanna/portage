"""Background processes. Queues: migrate (mailbox jobs), default (scans, validation, reports), beat for the clock."""
import time
from datetime import date, timedelta
from celery import Celery
from celery.signals import setup_logging, worker_process_init
from sqlalchemy import delete, func, text
from . import models as M
from .config import settings
from .db import engine, session_for
from .logs import setup

LOCAL = not settings().redis_url      # desktop version: tasks run in threads of this process
if LOCAL: from .local import task_class
app = Celery("portage", broker="memory://", task_cls=task_class()) if LOCAL else Celery("portage", broker=settings().redis_url)
app.conf.update(task_ignore_result=True, task_acks_late=True, task_reject_on_worker_lost=False, worker_prefetch_multiplier=1, broker_connection_retry_on_startup=True, task_default_queue="default", timezone="UTC",
                task_routes={"job": {"queue": "migrate"}, "tick": {"queue": "clock"}, "housekeeping": {"queue": "clock"}}, broker_transport_options={"visibility_timeout": 86400}, worker_send_task_events=False,
                beat_schedule={"tick": {"task": "tick", "schedule": 5.0, "options": {"expires": 5}}, "housekeeping": {"task": "housekeeping", "schedule": 3600.0}}, worker_max_tasks_per_child=200)


@setup_logging.connect
def _logs(**_): setup()


@worker_process_init.connect
def _fork(**_): engine.dispose(close=False)


def send_job(tenant, job): run_job.apply_async(args=[tenant, job])


@app.task(name="job")
def run_job(tenant, job):
    from .engine.runner import run_job as go
    go(tenant, job)
    from .engine.dispatcher import tick as t
    t(send_job)


@app.task(name="tick")
def tick():
    from .engine.dispatcher import tick as t
    t(send_job)
    schedules()


@app.task(name="directory")
def directory(tenant, project, scan=True):
    from .engine.discovery import directory as go
    from .providers.errors import CATALOG, ProviderError
    try: todo = go(tenant, project)
    except ProviderError as e:
        with session_for(tenant) as db: db.add(M.ProjectEvent(tenant_id=tenant, project_id=project, text=f"Discovery failed. {CATALOG[e.code][0]}: {e.message}"))
        return
    if scan:
        for i in todo: scan_mailbox.apply_async(args=[tenant, i])


@app.task(name="scan")
def scan_mailbox(tenant, inventory, deep=False):
    from .engine.discovery import scan
    scan(tenant, inventory, deep)


@app.task(name="validate")
def validate(tenant, result, sample=200):
    from .engine.validation import validate as go
    go(tenant, result, sample)


@app.task(name="deliver")
def deliver(tenant, event, data):
    from .services.events import deliver_all
    with session_for(tenant) as db: deliver_all(db, tenant, event, data)


@app.task(name="report")
def report(tenant, project, kind, fmt, user):
    from .services.reports import create
    with session_for(tenant) as db: create(db, db.get(M.MigrationProject, project), kind, fmt, user)


def start_validation(db, p, mappings=None, sample=200):
    q = db.query(M.MigrationJob.mapping_id, M.MigrationJob.workload).filter_by(project_id=p.id).distinct()
    if mappings is not None: q = q.filter(M.MigrationJob.mapping_id.in_(mappings))
    rows = [M.ValidationResult(tenant_id=p.tenant_id, project_id=p.id, mapping_id=m, workload=w) for m, w in q]
    db.add_all(rows); db.flush()
    ids = [str(r.id) for r in rows]; t = str(p.tenant_id); db.commit()
    for i in ids: validate.apply_async(args=[t, i, sample])
    return len(ids)


def retry_failed(db, p, mapping_ids=None, item_ids=None, force=True):
    """Give failed items a new chance. Permanent errors only when a person asked for it."""
    I = M.MigrationItem
    q = db.query(I).filter(I.project_id == p.id, I.state.in_(("failed", "dead") if force else ("dead",)))
    if mapping_ids is not None: q = q.filter(I.mapping_id.in_(mapping_ids))
    if item_ids is not None: q = q.filter(I.id.in_(item_ids))
    hit = {(m, w) for m, w in q.with_entities(I.mapping_id, I.workload).distinct()}
    ok = {x for (x,) in db.query(I.id).join(M.ItemMapping, (M.ItemMapping.mapping_id == I.mapping_id) & (M.ItemMapping.workload == I.workload) & (M.ItemMapping.source_id == I.source_id)).filter(I.project_id == p.id, I.state.in_(("failed", "dead")))}
    n = 0
    for i in q: i.state, i.attempts, i.next_try_at = ("update" if i.id in ok else "pending"), 0, None; n += 1
    J = M.MigrationJob
    jobs = db.query(J).filter(J.project_id == p.id, J.status == "failed")
    if mapping_ids is not None: jobs = jobs.filter(J.mapping_id.in_(mapping_ids))
    if item_ids is None: hit |= {(j.mapping_id, j.workload) for j in jobs}
    if not hit: return 0, None
    from .engine.dispatcher import create_batch
    db.flush()
    names = {m.id: m for m in db.query(M.UserMapping).filter(M.UserMapping.id.in_([m for m, _ in hit]))}
    b = create_batch(db, p, name=f"Retry {M.now():%Y-%m-%d %H:%M}", run_type="incremental", mappings=[], workloads=[], user="retry")
    last = db.query(M.MigrationBatch).filter(M.MigrationBatch.project_id == p.id, M.MigrationBatch.id != b.id).order_by(M.MigrationBatch.created_at.desc()).first()
    if last: b.filters = last.filters
    for m, w in hit: db.add(J(tenant_id=p.tenant_id, project_id=p.id, batch_id=b.id, mapping_id=m, workload=w, priority=names[m].priority))
    return n, b


def schedules():
    with session_for() as db:
        for s in db.query(M.Schedule).filter(M.Schedule.enabled, M.Schedule.next_run_at <= M.now()).with_for_update(skip_locked=True):
            s.last_run_at, s.next_run_at = M.now(), M.now() + timedelta(minutes=s.every_minutes)
            p = db.get(M.MigrationProject, s.project_id)
            if p.archived_at or p.closed_at: s.enabled = False; s.last_result = "switched off, the project is closed"; continue
            s.last_result = run_schedule(db, s, p)


def run_schedule(db, s, p):
    t = str(p.tenant_id)
    if s.kind == "discovery": directory.apply_async(args=[t, str(p.id)], countdown=2); return "started"
    if s.kind == "report": report.apply_async(args=[t, str(p.id), s.params.get("report", "project"), s.params.get("format", "pdf"), "schedule"], countdown=2); return "started"
    if s.kind == "retry": n, _ = retry_failed(db, p, force=False); return f"{n} item(s)"
    if s.kind == "validation":
        return f"{start_validation(db, p)} check(s)"
    from .engine.dispatcher import create_batch
    from .engine.mapping import blocking
    if db.query(M.MigrationBatch).filter(M.MigrationBatch.project_id == p.id, M.MigrationBatch.status.in_(("scheduled", "running", "paused"))).count(): return "left out, another run is active"
    ids = {m for (m,) in db.query(M.MigrationJob.mapping_id).filter_by(project_id=p.id).distinct()}
    maps = [m for m in db.query(M.UserMapping).filter_by(project_id=p.id, excluded=False, status="valid") if m.id in ids]
    if b := blocking(db, p): return "left out: " + b[0][:200]
    if not maps: return "left out, no mailbox was started by a person yet"
    create_batch(db, p, name=f"Scheduled sync {M.now():%Y-%m-%d %H:%M}", run_type="incremental", mappings=maps, workloads=[w.kind for w in p.workloads if w.enabled], user="schedule")
    return f"{len(maps)} mailbox(es)"


@app.task(name="housekeeping")
def housekeeping():
    from . import storage
    n = M.now()
    with session_for() as db:
        db.execute(delete(M.UserSession).where(M.UserSession.expires_at < n))
        for t in db.query(M.Tenant):
            old = n - timedelta(days=t.retention_days)
            for r in db.query(M.MigrationReport).filter(M.MigrationReport.tenant_id == t.id, M.MigrationReport.created_at < old).limit(500): storage.delete(r.object_key); db.delete(r)
            for m in (M.MigrationLog, M.Notification, M.AssistantMessage): db.execute(delete(m).where(m.tenant_id == t.id, m.created_at < old))
            day = n.date()
            for k, v in (("items_done", db.query(M.MigrationItem).filter(M.MigrationItem.tenant_id == t.id, M.MigrationItem.state == "done").count()), ("mailboxes_used", used_mailboxes(db, t.id)),
                         ("bytes_done", db.query(func.coalesce(func.sum(M.MigrationJob.bytes), 0)).filter_by(tenant_id=t.id).scalar())):
                u = db.query(M.UsageMetric).filter_by(tenant_id=t.id, day=day, metric=k).one_or_none() or M.UsageMetric(tenant_id=t.id, day=day, metric=k)
                u.value = int(v); db.add(u)
        secrets_end(db)


def secrets_end(db):
    """One message 30, 7 and 1 day(s) before a secret or certificate ends, and one when it has ended."""
    from .services.events import notify
    for c in db.query(M.ProviderConnection).filter(M.ProviderConnection.details["secret_expires"].astext > ""):
        try: left = (date.fromisoformat(c.details["secret_expires"][:10]) - M.now().date()).days
        except ValueError: continue
        step = -1 if left < 0 else next((s for s in (1, 7, 30) if left <= s), None)
        if step is None or c.details.get("warned") == step: continue
        c.details = {**c.details, "warned": step}
        notify(db, c.tenant_id, None, "error" if left < 0 else "warning", f"The sign-in of \"{c.name}\" " + ("has ended" if left < 0 else f"ends in {left} day(s)"), "Open Connections and renew the sign-in. Runs stop when it is not valid any more.", "connection.secret_ends", {"connection": str(c.id)})


def used_mailboxes(db, tenant):
    J, U = M.MigrationJob, M.UserMapping
    return db.query(func.count(func.distinct(U.source_email))).join(J, J.mapping_id == U.id).filter(U.tenant_id == tenant).scalar() or 0

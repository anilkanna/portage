import asyncio, json, uuid
from datetime import datetime, timedelta
from typing import Literal
from email.message import EmailMessage
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, WebSocket
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, literal_column, or_
from .. import models as M, storage, worker
from ..config import settings
from ..db import SessionLocal, set_tenant
from ..engine import mapping as MP
from ..engine.dispatcher import create_batch
from ..engine.filters import Filters
from ..providers.errors import CATALOG, ProviderError
from ..providers.registry import build
from ..services import assistant, cutover as CO, insight as X, reports as RP
from ..services.events import audit, smtp_send
from .deps import COOKIE, actor, fetch, get_db, ip, like, load_session, need, page, project, throttle

r = APIRouter(prefix="/api")
HOUR = literal_column("'hour'")
P, WL = M.MigrationProject, ("mail", "calendar", "contacts")
PAIRS = {("google", "microsoft"), ("microsoft", "google"), ("google", "google"), ("microsoft", "microsoft"), ("imap", "microsoft"), ("imap", "google"), ("archive", "microsoft"), ("archive", "google")}


class Config(BaseModel):
    concurrency: int = Field(10, ge=1, le=500); item_concurrency: int = Field(4, ge=1, le=4); label_folders: bool = True; category_prefix: str = Field("", max_length=50); m365_native: bool = True; check_destination: bool = False
    calendar_sharing: bool = True; folder_map: dict[str, str] = {}


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200); organization_id: uuid.UUID; source_platform: str; dest_platform: str; source_connection_id: uuid.UUID | None = None; dest_connection_id: uuid.UUID | None = None
    workloads: list[Literal["mail", "calendar", "contacts"]] = ["mail", "calendar", "contacts"]; config: Config = Config(); owner_id: uuid.UUID | None = None; members: list[uuid.UUID] = []; is_template: bool = False; scheduled_start: datetime | None = None


def js(p, db, full=False):
    o, u = db.get(M.Organization, p.organization_id), db.get(M.User, p.owner_id) if p.owner_id else None
    d = {"id": str(p.id), "name": p.name, "organization": {"id": str(o.id), "name": o.name}, "source_platform": p.source_platform, "dest_platform": p.dest_platform, "status": p.status, "owner": {"id": str(u.id), "name": u.name} if u else None, "is_template": p.is_template, "created": p.created_at,
         "archived": bool(p.archived_at), "closed": p.closed_at, "workloads": sorted(w.kind for w in p.workloads if w.enabled), "scheduled_start": p.scheduled_start, "source_connection_id": p.source_connection_id, "dest_connection_id": p.dest_connection_id}
    if full:
        d.update(config=Config(**(p.config or {})).model_dump(), members=[str(m.user_id) for m in db.query(M.ProjectMember).filter_by(project_id=p.id)], blocking=MP.blocking(db, p), steps=steps(db, p))
    return d


def steps(db, p):
    """Position in the migration workflow, taken from facts."""
    c = lambda i: (x := db.get(M.ProviderConnection, i) if i else None) is not None and x.status == "connected"
    B, V = M.MigrationBatch, M.ValidationResult
    done = lambda *t: db.query(B).filter(B.project_id == p.id, B.run_type.in_(t), B.status.in_(("completed", "completed_errors"))).count() > 0
    cp = db.query(M.CutoverPlan).filter_by(project_id=p.id).one_or_none()
    ls = [("Connect the source", c(p.source_connection_id), "connections"), ("Connect the destination", c(p.dest_connection_id), "connections"), ("Discover mailboxes", db.query(M.SourceUser).filter_by(project_id=p.id).count() > 0, "discovery"),
          ("Map users", db.query(M.UserMapping).filter_by(project_id=p.id, excluded=False).count() > 0 and not db.query(M.UserMapping).filter(M.UserMapping.project_id == p.id, ~M.UserMapping.excluded, M.UserMapping.kind != "group", M.UserMapping.status != "valid").count(), "mapping"),
          ("Pilot run", done("pilot", "full", "prestage"), "jobs"), ("Validate the pilot", db.query(V).filter_by(project_id=p.id, status="done").count() > 0, "validation"), ("Pre-stage or full run", done("prestage", "full"), "jobs"), ("Incremental run", done("incremental", "final"), "jobs"),
          ("Approve the cutover", bool(cp and cp.approved_at), "cutover"), ("Final synchronisation", done("final"), "jobs"), ("Final validation", done("final") and db.query(V).join(B, B.project_id == V.project_id).filter(V.project_id == p.id, B.run_type == "final", V.finished_at > B.finished_at, V.status == "done").count() > 0, "validation"),
          ("Close the project", bool(p.closed_at), "overview")]
    return [{"text": t, "done": bool(d), "tab": tab} for t, d, tab in ls]


def check_in(b, db, a):
    if (b.source_platform, b.dest_platform) not in PAIRS: raise HTTPException(400, "This direction is not supported.")
    fetch(db, a, M.Organization, b.organization_id, "Organization")
    for cid, pl in ((b.source_connection_id, b.source_platform), (b.dest_connection_id, b.dest_platform)):
        if cid:
            c = fetch(db, a, M.ProviderConnection, cid, "Connection")
            if c.platform != pl or c.organization_id != b.organization_id: raise HTTPException(400, "The connection does not fit the platform or the organization.")
    if b.source_connection_id and b.source_connection_id == b.dest_connection_id: raise HTTPException(400, "Source and destination must be different connections.")
    for u in [b.owner_id, *b.members]:
        if u and ((x := db.get(M.User, u)) is None or x.tenant_id not in (a.tenant.id, None)): raise HTTPException(400, "User not found.")
    if not b.workloads: raise HTTPException(400, "Choose at least one workload.")
    if b.source_platform in ("imap", "archive"): b.workloads = ["mail"]


def apply(p, b, db, a):
    for k in ("name", "organization_id", "source_platform", "dest_platform", "source_connection_id", "dest_connection_id", "is_template", "scheduled_start"): setattr(p, k, getattr(b, k))
    p.owner_id, p.config = b.owner_id or p.owner_id or a.user.id, {**(p.config or {}), **b.config.model_dump()}
    db.add(p); db.flush()
    have = {w.kind: w for w in p.workloads}
    for k in WL:
        if k in have: have[k].enabled = k in b.workloads
        elif k in b.workloads: p.workloads.append(M.MigrationWorkload(tenant_id=p.tenant_id, kind=k))
    db.query(M.ProjectMember).filter_by(project_id=p.id).delete(); db.add_all(M.ProjectMember(tenant_id=p.tenant_id, project_id=p.id, user_id=u) for u in set(b.members)); db.flush()


def event(db, p, a, text, kind="activity"): db.add(M.ProjectEvent(tenant_id=p.tenant_id, project_id=p.id, author=a.email, text=text, kind=kind))


@r.get("/projects")
def projects(q: str = "", status: str = "", organization: str = "", archived: bool = False, templates: bool = False, offset: int = 0, limit: int = 50, a=Depends(need("project.view")), db=Depends(get_db)):
    x = db.query(P).filter(P.tenant_id == a.tenant.id, P.is_template == templates, P.archived_at.isnot(None) if archived else P.archived_at.is_(None))
    if a.org: x = x.filter(P.organization_id == a.org)
    if q: x = x.filter(P.name.ilike(like(q)))
    if status: x = x.filter(P.status == status)
    if organization: x = x.filter(P.organization_id == fetch(db, a, M.Organization, organization).id)
    return page(x.order_by(P.created_at.desc()), offset, limit, lambda p: js(p, db))


@r.post("/projects")
def add(b: ProjectIn, req: Request, a=Depends(need("project.manage")), db=Depends(get_db)):
    check_in(b, db, a); p = P(tenant_id=a.tenant.id); apply(p, b, db, a); event(db, p, a, "Project created"); audit(db, a, "project.created", p.id, ip(req), name=b.name); db.commit(); return js(p, db, True)


@r.get("/projects/{pid}")
def one(p=Depends(project), db=Depends(get_db)): return js(p, db, True)


def active(db, p): return db.query(M.MigrationBatch).filter(M.MigrationBatch.project_id == p.id, M.MigrationBatch.status.in_(("scheduled", "running", "paused"))).count()


@r.put("/projects/{pid}")
def edit(b: ProjectIn, req: Request, p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)):
    check_in(b, db, a)
    moved = (b.source_platform, b.dest_platform, b.source_connection_id, b.dest_connection_id) != (p.source_platform, p.dest_platform, p.source_connection_id, p.dest_connection_id)
    if moved and (p.source_connection_id and p.dest_connection_id) and db.query(M.ItemMapping).filter_by(project_id=p.id).count(): raise HTTPException(409, "Items were already copied. Create a new project for other connections.")
    apply(p, b, db, a); event(db, p, a, "Project settings changed"); audit(db, a, "project.changed", p.id, ip(req)); db.commit(); return js(p, db, True)


@r.post("/projects/{pid}/clone")
def clone(req: Request, p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)):
    n = P(tenant_id=p.tenant_id, organization_id=p.organization_id, name=("Copy of " + p.name)[:200], source_platform=p.source_platform, dest_platform=p.dest_platform, source_connection_id=p.source_connection_id, dest_connection_id=p.dest_connection_id, config=p.config, owner_id=a.user.id)
    db.add(n); db.flush(); n.workloads.extend(M.MigrationWorkload(tenant_id=p.tenant_id, kind=w.kind, enabled=w.enabled) for w in p.workloads); event(db, n, a, f"Created from {p.name}"); audit(db, a, "project.cloned", n.id, ip(req), source=str(p.id)); db.commit(); return js(n, db, True)


class Act(BaseModel): action: Literal["archive", "restore", "close", "reopen"]


@r.post("/projects/{pid}/state")
def state(b: Act, req: Request, p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)):
    if b.action in ("archive", "close") and active(db, p): raise HTTPException(409, "A run is still active.")
    if b.action == "archive": p.archived_at = M.now()
    if b.action == "restore": p.archived_at = None
    if b.action == "close": p.closed_at, p.status = M.now(), "closed"
    if b.action == "reopen": p.closed_at, p.status = None, "synced"
    event(db, p, a, f"Project: {b.action}"); audit(db, a, "project." + b.action, p.id, ip(req)); db.commit(); return js(p, db, True)


class Confirm(BaseModel): name: str


@r.delete("/projects/{pid}")
def delete(b: Confirm, req: Request, p=Depends(project), a=Depends(need("project.delete")), db=Depends(get_db)):
    if b.name != p.name: raise HTTPException(400, "Type the exact project name to delete it.")
    if active(db, p): raise HTTPException(409, "A run is still active. Cancel it first.")
    for x in db.query(M.MigrationReport).filter_by(project_id=p.id): storage.delete(x.object_key)
    db.query(P).filter_by(id=p.id).delete(); audit(db, a, "project.deleted", p.id, ip(req), name=p.name); db.commit(); return {}


class Note(BaseModel): text: str = Field(min_length=1, max_length=5000)


@r.get("/projects/{pid}/timeline")
def timeline(p=Depends(project), db=Depends(get_db)): return [{"time": e.created_at, "author": e.author, "text": e.text, "kind": e.kind} for e in db.query(M.ProjectEvent).filter_by(project_id=p.id).order_by(M.ProjectEvent.created_at.desc()).limit(200)]


@r.post("/projects/{pid}/notes")
def note(b: Note, p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)): event(db, p, a, b.text, "note"); db.commit(); return {}


# ----- discovery -----
@r.post("/projects/{pid}/discover")
def discover(req: Request, p=Depends(project), a=Depends(need("discovery.run")), db=Depends(get_db)):
    if not p.source_connection_id: raise HTTPException(409, "Choose a source connection first.")
    throttle(f"disc:{p.id}", 5, 60); worker.directory.apply_async(args=[str(p.tenant_id), str(p.id)]); event(db, p, a, "Discovery started"); audit(db, a, "discovery.started", p.id, ip(req)); db.commit(); return {}


def inv_js(u, i):
    return {"id": str(u.id), "email": u.email, "name": u.name, "kind": u.kind, "status": u.status, "aliases": u.aliases, "selected": u.selected, "scan": i.status if i else "", "size": i.size_bytes if i else None, "quota": i.quota_bytes if i else None, "messages": i.message_count if i else None,
            "folders": i.folder_count if i else None, "attachments": i.attachment_messages if i else None, "large": i.large_messages if i else None, "duplicates": i.duplicate_messages if i else None, "calendars": i.calendar_count if i else None, "contacts": i.contact_count if i else None, "archive": i.has_archive if i else None, "warnings": i.warnings if i else []}


def src_q(db, p, q="", kind="", status="", selected=None):
    S, I = M.SourceUser, M.MailboxInventory
    x = db.query(S, I).outerjoin(I, I.source_user_id == S.id).filter(S.project_id == p.id)
    if q: x = x.filter(or_(S.email.ilike(like(q)), S.name.ilike(like(q))))
    if kind: x = x.filter(S.kind == kind)
    if status: x = x.filter(S.status == status) if status in ("active", "suspended", "deleted") else x.filter(I.status == status)
    if selected is not None: x = x.filter(S.selected == selected)
    return x


@r.get("/projects/{pid}/inventory")
def inventory(q: str = "", kind: str = "", status: str = "", selected: bool | None = None, sort: str = "email", offset: int = 0, limit: int = 50, p=Depends(project), db=Depends(get_db)):
    S, I = M.SourceUser, M.MailboxInventory
    order = {"email": S.email, "size": I.size_bytes.desc().nullslast(), "messages": I.message_count.desc().nullslast()}.get(sort, S.email)
    scan = dict(db.query(I.status, func.count()).filter_by(project_id=p.id).group_by(I.status).all())
    return {**page(src_q(db, p, q, kind, status, selected).order_by(order, S.id), offset, limit, lambda x: inv_js(*x)), "scan": scan, "kinds": dict(db.query(S.kind, func.count()).filter_by(project_id=p.id).group_by(S.kind).all()), "states": dict(db.query(S.status, func.count()).filter_by(project_id=p.id).group_by(S.status).all()),
            "destination": db.query(M.DestinationUser).filter_by(project_id=p.id).count(), "summary": X.environment(db, p)}


@r.get("/projects/{pid}/inventory/{uid}")
def inv_one(uid: str, p=Depends(project), a=Depends(need("project.view")), db=Depends(get_db)):
    u = fetch(db, a, M.SourceUser, uid); i = db.query(M.MailboxInventory).filter_by(source_user_id=u.id).one_or_none(); return {**inv_js(u, i), "folder_list": i.folders if i else [], "details": i.details if i else {}, "directory": u.details}


class Select(BaseModel): ids: list[uuid.UUID] = Field([], max_length=5000); all: bool = False; selected: bool = True; q: str = ""; kind: str = ""


@r.post("/projects/{pid}/inventory/select")
def select(b: Select, p=Depends(project), a=Depends(need("discovery.run")), db=Depends(get_db)):
    ids = [u.id for u, _ in src_q(db, p, b.q, b.kind)] if b.all else b.ids
    n = db.query(M.SourceUser).filter(M.SourceUser.project_id == p.id, M.SourceUser.id.in_(ids)).update({"selected": b.selected}, synchronize_session=False); db.commit(); return {"changed": n}


class Rescan(BaseModel): ids: list[uuid.UUID] = Field(max_length=5000); deep: bool = False


@r.post("/projects/{pid}/inventory/rescan")
def rescan(b: Rescan, p=Depends(project), a=Depends(need("discovery.run")), db=Depends(get_db)):
    inv = db.query(M.MailboxInventory).filter(M.MailboxInventory.project_id == p.id, M.MailboxInventory.source_user_id.in_(b.ids)).all()
    for i in inv: i.status = "pending"
    db.commit(); [worker.scan_mailbox.apply_async(args=[str(p.tenant_id), str(i.id), b.deep]) for i in inv]; return {"started": len(inv)}


# ----- mapping -----
def map_js(m): return {"id": str(m.id), "source": m.source_email, "destination": m.dest_email, "kind": m.kind, "method": m.method, "status": m.status, "issues": m.issues, "priority": m.priority, "excluded": m.excluded, "group": m.group_name}


@r.get("/projects/{pid}/mapping")
def mapping(q: str = "", status: str = "", group: str = "", offset: int = 0, limit: int = 50, p=Depends(project), db=Depends(get_db)):
    U = M.UserMapping; x = db.query(U).filter_by(project_id=p.id)
    if q: x = x.filter(or_(U.source_email.ilike(like(q)), U.dest_email.ilike(like(q))))
    if status == "excluded": x = x.filter(U.excluded)
    elif status: x = x.filter(U.status == status, ~U.excluded)
    if group: x = x.filter(U.group_name == group)
    mapped = db.query(U.source_email).filter_by(project_id=p.id)
    return {**page(x.order_by(U.status, U.source_email), offset, limit, map_js), "valid": db.query(U).filter_by(project_id=p.id, status="valid", excluded=False).count(), "invalid": db.query(U).filter_by(project_id=p.id, excluded=False).filter(U.status != "valid", U.kind != "group").count(), "excluded": db.query(U).filter_by(project_id=p.id, excluded=True).count(),
            "unmapped": db.query(M.SourceUser).filter(M.SourceUser.project_id == p.id, M.SourceUser.selected, M.SourceUser.kind.in_(("user", "shared")), M.SourceUser.email.notin_(mapped)).count(), "groups": sorted(g for (g,) in db.query(U.group_name).filter_by(project_id=p.id).distinct() if g), "blocking": MP.blocking(db, p)}


class Auto(BaseModel): domains: dict[str, str] = {}; match: list[Literal["email", "alias", "local", "name"]] = ["email", "alias", "local"]; overwrite: bool = False; only_selected: bool = True


@r.post("/projects/{pid}/mapping/auto")
def auto(b: Auto, req: Request, p=Depends(project), a=Depends(need("mapping.edit")), db=Depends(get_db)):
    n = MP.auto_map(db, p, b.model_dump()); event(db, p, a, f"Automatic mapping found {n} destination(s)"); audit(db, a, "mapping.auto", p.id, ip(req)); db.commit(); return {"matched": n}


class MapIn(BaseModel): source: str = Field(max_length=320); destination: str = Field("", max_length=320); kind: Literal["user", "shared", "group", "resource"] = "user"


@r.post("/projects/{pid}/mapping")
def map_add(b: MapIn, req: Request, p=Depends(project), a=Depends(need("mapping.edit")), db=Depends(get_db)):
    s = b.source.strip().lower()
    if not MP.MAIL_RE.match(s): raise HTTPException(400, "The source address is not valid.")
    if db.query(M.UserMapping).filter_by(project_id=p.id, source_email=s).count(): raise HTTPException(409, "This source address is already mapped.")
    m = M.UserMapping(tenant_id=p.tenant_id, project_id=p.id, source_email=s, dest_email=b.destination.strip().lower(), kind=b.kind); db.add(m); db.flush(); MP.revalidate(db, p); audit(db, a, "mapping.added", p.id, ip(req)); db.commit(); return map_js(m)


class MapBulk(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=5000); destination: str | None = Field(None, max_length=320); excluded: bool | None = None; priority: int | None = Field(None, ge=1, le=9999); group: str | None = Field(None, max_length=80); delete: bool = False


@r.patch("/projects/{pid}/mapping")
def map_bulk(b: MapBulk, req: Request, p=Depends(project), a=Depends(need("mapping.edit")), db=Depends(get_db)):
    ms = db.query(M.UserMapping).filter(M.UserMapping.project_id == p.id, M.UserMapping.id.in_(b.ids)).all()
    used = {m for (m,) in db.query(M.ItemMapping.mapping_id).filter(M.ItemMapping.mapping_id.in_(b.ids)).distinct()}
    for m in ms:
        if (b.delete or b.destination is not None and b.destination.strip().lower() != m.dest_email) and m.id in used: raise HTTPException(409, f"{m.source_email} was already copied. Exclude it instead of changing it.")
        if b.delete: db.delete(m); continue
        if b.destination is not None:
            if len(ms) > 1: raise HTTPException(400, "A destination can be set for one mapping only.")
            m.dest_email, m.method = b.destination.strip().lower(), "manual"
        if b.excluded is not None: m.excluded = b.excluded
        if b.priority: m.priority = b.priority
        if b.group is not None: m.group_name = b.group
    db.flush(); MP.revalidate(db, p); audit(db, a, "mapping.changed", p.id, ip(req), count=len(ms)); db.commit(); return {"changed": len(ms)}


@r.post("/projects/{pid}/mapping/import")
def map_import(req: Request, file: UploadFile = File(), p=Depends(project), a=Depends(need("mapping.edit")), db=Depends(get_db)):
    if not (file.filename or "").lower().endswith((".csv", ".xlsx")): raise HTTPException(400, "Use a CSV or XLSX file.")
    d = file.file.read(20 * 1048576 + 1)
    if len(d) > 20 * 1048576: raise HTTPException(413, "The file is larger than 20 MB.")
    try: res = MP.import_table(db, p, file.filename, d)
    except Exception as e: db.rollback(); raise HTTPException(400, f"The file could not be read ({type(e).__name__}).")
    event(db, p, a, f"{res['imported']} mapping(s) imported"); audit(db, a, "mapping.imported", p.id, ip(req), count=res["imported"]); db.commit(); return res


@r.get("/mapping-template.{fmt}")
def template(fmt: Literal["csv", "xlsx"], a=Depends(actor)): return Response(MP.template(fmt), media_type="application/octet-stream", headers={"Content-Disposition": f"attachment; filename=mapping-template.{fmt}"})


# ----- runs -----
class FilterIn(BaseModel):
    after: datetime | None = None; before: datetime | None = None; min_size: int = Field(0, ge=0); max_size: int = Field(0, ge=0); include: list[str] = []; exclude: list[str] = []; exclude_junk: bool = False; exclude_trash: bool = False; exclude_duplicates: bool = False


class RunIn(BaseModel):
    name: str = Field("", max_length=200); run_type: Literal["pilot", "prestage", "full", "incremental", "final"]; mapping_ids: list[uuid.UUID] = Field([], max_length=20000); group: str = ""; workloads: list[Literal["mail", "calendar", "contacts"]] = []; filters: FilterIn = FilterIn(); scheduled_at: datetime | None = None
    item_limit: int = Field(0, ge=0, le=100000); confirm: bool = False


def batch_js(b, db):
    J = M.MigrationJob; st = dict(db.query(J.status, func.count()).filter_by(batch_id=b.id).group_by(J.status).all())
    s = db.query(*(func.coalesce(func.sum(getattr(J, k)), 0) for k in ("migrated", "updated", "bytes"))).filter_by(batch_id=b.id).one()
    return {"id": str(b.id), "name": b.name, "run_type": b.run_type, "status": b.status, "filters": b.filters, "options": b.options, "scheduled_at": b.scheduled_at, "started": b.started_at, "finished": b.finished_at, "created": b.created_at, "created_by": b.created_by, "approved_by": b.approved_by, "jobs": st, "migrated": int(s[0]), "updated": int(s[1]), "bytes": int(s[2])}


@r.get("/projects/{pid}/runs")
def runs(p=Depends(project), db=Depends(get_db)): return [batch_js(b, db) for b in db.query(M.MigrationBatch).filter_by(project_id=p.id).order_by(M.MigrationBatch.created_at.desc()).limit(100)]


@r.post("/projects/{pid}/runs")
def run_add(b: RunIn, req: Request, p=Depends(project), a=Depends(need("migration.run")), db=Depends(get_db)):
    if p.archived_at or p.closed_at or p.is_template: raise HTTPException(409, "The project is closed, archived or a template.")
    if bl := MP.blocking(db, p): raise HTTPException(409, " ".join(bl))
    q = db.query(M.UserMapping).filter_by(project_id=p.id, excluded=False)
    if b.mapping_ids: q = q.filter(M.UserMapping.id.in_(b.mapping_ids))
    if b.group: q = q.filter_by(group_name=b.group)
    maps = [m for m in q if m.kind != "group"]
    if not maps: raise HTTPException(400, "No mailbox is selected.")
    appr = ""
    if b.run_type == "final":
        c = db.query(M.CutoverPlan).filter_by(project_id=p.id).one_or_none()
        if not a.can("migration.approve") and not (c and c.approved_at): raise HTTPException(409, "The final run needs an approved cutover.")
        if not b.confirm: raise HTTPException(409, "Confirm the final run.")
        appr = c.approved_by if c and c.approved_at else a.email
    if b.run_type == "pilot" and len(maps) > 50: raise HTTPException(400, "A pilot has at most 50 mailboxes.")
    sub = db.query(M.Subscription).filter_by(tenant_id=p.tenant_id).one_or_none()
    used = {e for (e,) in db.query(M.UserMapping.source_email).join(M.MigrationJob, M.MigrationJob.mapping_id == M.UserMapping.id).distinct()}
    total = len(used | {m.source_email for m in maps})
    if not sub or sub.status != "active" or sub.valid_until and sub.valid_until < M.now(): raise HTTPException(402, "The subscription is not active.")
    if total > sub.mailbox_limit: raise HTTPException(402, f"The plan allows {sub.mailbox_limit} mailboxes, this run would need {total}.")
    f = json.loads(b.filters.model_dump_json()); Filters(f); en = [w.kind for w in p.workloads if w.enabled]
    ws = [w for w in (b.workloads or en) if w in en]
    if not ws: raise HTTPException(400, "Choose at least one workload.")
    x = create_batch(db, p, name=b.name or f"{b.run_type.capitalize()} {M.now():%Y-%m-%d %H:%M}", run_type=b.run_type, mappings=maps, workloads=ws, filters={k: v for k, v in f.items() if v}, options={"item_limit": b.item_limit} if b.item_limit else {}, scheduled_at=b.scheduled_at or p.scheduled_start, user=a.email, approved_by=appr)
    audit(db, a, "run.created", x.id, ip(req), project=str(p.id), type=b.run_type, mailboxes=len(maps)); db.commit()
    if not x.scheduled_at: worker.tick.apply_async()
    return batch_js(x, db)


class RunAct(BaseModel): action: Literal["pause", "resume", "cancel"]


@r.post("/runs/{bid}/state")
def run_state(bid: str, b: RunAct, req: Request, a=Depends(need("migration.run")), db=Depends(get_db)):
    x = fetch(db, a, M.MigrationBatch, bid, "Run"); ok = {"pause": ("running", "scheduled"), "resume": ("paused",), "cancel": ("running", "scheduled", "paused")}[b.action]
    if x.status not in ok: raise HTTPException(409, f"This is not possible, the run is {x.status}.")
    J = M.MigrationJob
    if b.action == "cancel":
        x.status, x.finished_at = "cancelled", M.now(); db.query(J).filter(J.batch_id == x.id, J.status.in_(("pending", "queued"))).update({"status": "cancelled"}, synchronize_session=False)
        p = db.get(P, x.project_id); p.status = "attention"
    else: x.status = "paused" if b.action == "pause" else "running" if x.started_at else "scheduled"
    event(db, db.get(P, x.project_id), a, f"Run \"{x.name}\": {b.action}"); audit(db, a, "run." + b.action, x.id, ip(req), project=str(x.project_id)); db.commit(); return batch_js(x, db)


@r.get("/projects/{pid}/jobs")
def jobs(batch: str = "", status: str = "", workload: str = "", q: str = "", offset: int = 0, limit: int = 50, p=Depends(project), db=Depends(get_db)):
    J, U = M.MigrationJob, M.UserMapping; x = db.query(J, U).join(U, U.id == J.mapping_id).filter(J.project_id == p.id)
    if batch: x = x.filter(J.batch_id == uuid.UUID(batch))
    if status: x = x.filter(J.status == status)
    if workload: x = x.filter(J.workload == workload)
    if q: x = x.filter(or_(U.source_email.ilike(like(q)), U.dest_email.ilike(like(q))))
    return page(x.order_by(J.created_at.desc(), U.source_email, J.workload), offset, limit, lambda t: {"id": str(t[0].id), "mapping_id": str(t[1].id), "source": t[1].source_email, "destination": t[1].dest_email, **{k: getattr(t[0], k) for k in ("workload", "status", "phase", "priority", "attempts", "worker", "discovered", "migrated", "updated", "skipped", "failed", "attachments", "bytes", "last_error", "started_at", "finished_at", "not_before")}})


@r.get("/projects/{pid}/logs")
def logs(job: str = "", p=Depends(project), db=Depends(get_db)):
    q = db.query(M.MigrationLog).filter_by(project_id=p.id)
    if job: q = q.filter_by(job_id=uuid.UUID(job))
    return [{"time": l.created_at, "level": l.level, "message": l.message} for l in q.order_by(M.MigrationLog.created_at.desc()).limit(200)]


@r.get("/projects/{pid}/progress")
def progress(p=Depends(project), db=Depends(get_db)): return X.progress(db, p)


@r.websocket("/ws/projects/{pid}")
async def ws(s: WebSocket, pid: str):
    """Pushes the progress every two seconds when something changed. The session is checked again on every round."""
    org = s.headers.get("origin", "")
    if org.split("://")[-1] != s.headers.get("host", ""): return await s.close(4403)

    def snap():
        db = SessionLocal()
        try:
            a = load_session(db, s.cookies.get(COOKIE))
            if not a or not a.tenant or not a.can("project.view"): return None
            set_tenant(db, a.tenant.id)
            try: p = fetch(db, a, P, pid)
            except HTTPException: return None
            return json.dumps({"progress": X.progress(db, p), "runs": [batch_js(b, db) for b in db.query(M.MigrationBatch).filter(M.MigrationBatch.project_id == p.id).order_by(M.MigrationBatch.created_at.desc()).limit(5)]}, default=str)
        finally: db.close()
    await s.accept(); last = None
    try:
        while True:
            m = await run_in_threadpool(snap)
            if m is None: return await s.close(4401)
            if m != last: await s.send_text(m); last = m
            try: await asyncio.wait_for(s.receive_text(), 2)
            except asyncio.TimeoutError: pass
    except Exception: return


@r.get("/dashboard")
def dashboard(a=Depends(need("project.view")), db=Depends(get_db)):
    q = db.query(P).filter(P.tenant_id == a.tenant.id, P.archived_at.is_(None), ~P.is_template)
    if a.org: q = q.filter(P.organization_id == a.org)
    ps = q.order_by(P.created_at.desc()).all(); ids = [p.id for p in ps]; I, J = M.MigrationItem, M.MigrationJob
    it = dict(db.query(I.state, func.count()).filter(I.project_id.in_(ids)).group_by(I.state).all()) if ids else {}
    by = {}
    for p in ps: by[p.status] = by.get(p.status, 0) + 1
    n = M.now(); hrs = {}
    for h, c, s in db.query(func.date_trunc(HOUR, I.updated_at), func.count(), func.coalesce(func.sum(I.size), 0)).filter(I.project_id.in_(ids), I.state == "done", I.updated_at > n - timedelta(hours=24)).group_by(func.date_trunc(HOUR, I.updated_at)): hrs[h.strftime("%Y-%m-%dT%H")] = (c, int(s))
    slots = [(n - timedelta(hours=k)).strftime("%Y-%m-%dT%H") for k in range(23, -1, -1)]
    W = M.MigrationJob
    return {"projects": len(ps), "by_status": by, "running": [js(p, db) for p in ps if p.status == "running"][:10], "recent": [js(p, db) for p in ps[:6]], "items": {"done": it.get("done", 0) + it.get("update", 0), "waiting": it.get("pending", 0) + it.get("writing", 0), "skipped": it.get("skipped", 0), "failed": it.get("failed", 0) + it.get("dead", 0)},
            "bytes": int(db.query(func.coalesce(func.sum(J.bytes), 0)).filter(J.project_id.in_(ids)).scalar()) if ids else 0, "mailboxes": db.query(func.count(func.distinct(J.mapping_id))).filter(J.project_id.in_(ids)).scalar() if ids else 0, "hours": [{"hour": s, "items": hrs.get(s, (0, 0))[0], "bytes": hrs.get(s, (0, 0))[1]} for s in slots],
            "open_errors": db.query(M.MigrationError).filter(M.MigrationError.project_id.in_(ids), ~M.MigrationError.resolved).count() if ids else 0, "active_jobs": db.query(W).filter(W.project_id.in_(ids), W.status == "running").count() if ids else 0}


# ----- errors -----
@r.get("/projects/{pid}/errors")
def errors(code: str = "", q: str = "", resolved: bool = False, offset: int = 0, limit: int = 50, p=Depends(project), db=Depends(get_db)):
    E = M.MigrationError; x = db.query(E).filter_by(project_id=p.id, resolved=resolved)
    if code: x = x.filter_by(code=code)
    if q: x = x.filter(or_(E.user_email.ilike(like(q)), E.description.ilike(like(q))))
    return {**page(x.order_by(E.updated_at.desc()), offset, limit, lambda e: {"id": str(e.id), "code": e.code, "name": CATALOG[e.code][0], "user": e.user_email, "workload": e.workload, "source_item": e.source_item, "dest_item": e.dest_item, "time": e.updated_at, "description": e.description, "cause": CATALOG[e.code][2], "solution": CATALOG[e.code][3],
            "retryable": e.retryable, "retry_count": e.retry_count, "item_id": e.item_id, "mapping_id": e.mapping_id}), "groups": X.errors(db, p)}


class Retry(BaseModel): item_ids: list[uuid.UUID] | None = Field(None, max_length=5000); mapping_ids: list[uuid.UUID] | None = Field(None, max_length=5000)


@r.post("/projects/{pid}/retry")
def retry(b: Retry, req: Request, p=Depends(project), a=Depends(need("migration.run")), db=Depends(get_db)):
    if p.archived_at or p.closed_at: raise HTTPException(409, "The project is closed or archived.")
    if db.query(M.MigrationBatch).filter(M.MigrationBatch.project_id == p.id, M.MigrationBatch.status.in_(("running", "paused"))).count(): raise HTTPException(409, "A run is active. Wait until it is finished.")
    if bl := MP.blocking(db, p): raise HTTPException(409, " ".join(bl))
    n, x = worker.retry_failed(db, p, b.mapping_ids, b.item_ids)
    if not x: raise HTTPException(409, "There is nothing to retry.")
    audit(db, a, "run.retry", x.id, ip(req), project=str(p.id), items=n); db.commit(); worker.tick.apply_async(); return {"items": n, "run": str(x.id)}


# ----- validation -----
class ValIn(BaseModel): mapping_ids: list[uuid.UUID] | None = None; sample: int = Field(200, ge=1, le=100000)


@r.post("/projects/{pid}/validate")
def validate(b: ValIn, req: Request, p=Depends(project), a=Depends(need("validation.run")), db=Depends(get_db)):
    audit(db, a, "validation.started", p.id, ip(req)); n = worker.start_validation(db, p, b.mapping_ids, b.sample)
    if not n: raise HTTPException(409, "Nothing was copied yet.")
    return {"started": n}


@r.get("/projects/{pid}/validation")
def validation(result: str = "", offset: int = 0, limit: int = 50, p=Depends(project), db=Depends(get_db)):
    V, U = M.ValidationResult, M.UserMapping; last = db.query(func.max(V.created_at)).filter(V.project_id == p.id).group_by(V.mapping_id, V.workload)
    x = db.query(V, U).join(U, U.id == V.mapping_id).filter(V.project_id == p.id, V.created_at.in_(last))
    if result: x = x.filter(or_(V.integrity == result, V.status == result))
    return {**page(x.order_by(U.source_email, V.workload), offset, limit, lambda t: {"id": str(t[0].id), "source": t[1].source_email, "destination": t[1].dest_email, **{k: getattr(t[0], k) for k in ("workload", "status", "integrity", "source_count", "dest_count", "success_count", "missing_count", "failed_count", "skipped_count", "duplicate_count", "checked_count", "mismatch_count", "details", "finished_at")}}), "summary": X.validation(db, p)}


# ----- reports -----
class RepIn(BaseModel): kind: str; format: Literal["pdf", "xlsx", "csv", "json"]


@r.get("/projects/{pid}/reports")
def reports(p=Depends(project), db=Depends(get_db)): return {"kinds": RP.KINDS, "items": [{"id": str(x.id), "kind": x.kind, "name": RP.KINDS.get(x.kind, x.kind), "format": x.format, "size": x.size, "created": x.created_at, "by": x.created_by} for x in db.query(M.MigrationReport).filter_by(project_id=p.id).order_by(M.MigrationReport.created_at.desc()).limit(200)]}


@r.post("/projects/{pid}/reports")
def report_add(b: RepIn, req: Request, p=Depends(project), a=Depends(need("report.create")), db=Depends(get_db)):
    if b.kind not in RP.KINDS: raise HTTPException(400, "Unknown report.")
    if b.kind == "audit" and not a.can("audit.view"): raise HTTPException(403, "You have no permission for this.")
    x = RP.create(db, p, b.kind, b.format, a.email); audit(db, a, "report.created", p.id, ip(req), kind=b.kind); db.commit(); return {"id": str(x.id)}


@r.get("/reports/{rid}/download")
def report_get(rid: str, req: Request, a=Depends(need("report.create")), db=Depends(get_db)):
    x = fetch(db, a, M.MigrationReport, rid, "Report")
    if x.kind == "audit" and not a.can("audit.view"): raise HTTPException(403, "You have no permission for this.")
    audit(db, a, "report.downloaded", x.id, ip(req), kind=x.kind, project=str(x.project_id)); db.commit()
    ct = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "csv": "text/csv", "json": "application/json"}[x.format]
    return Response(storage.get(x.object_key), media_type=ct, headers={"Content-Disposition": f"attachment; filename={x.kind}-{x.created_at:%Y%m%d-%H%M}.{x.format}", "X-Content-Type-Options": "nosniff"})


# ----- assistant -----
class Ask(BaseModel): question: str = Field(min_length=1, max_length=4000)


@r.get("/projects/{pid}/insight")
def insight(p=Depends(project), a=Depends(need("ai.use")), db=Depends(get_db)):
    return {"risk": X.risk(db, p), "estimate": X.estimate(db, p), "batches": X.batches(db, p), "compatibility": X.compatibility(db, p), "outliers": X.outliers(db, p), "anomalies": X.anomalies(db, p), "cutover": X.cutover_time(db, p), "powershell": X.powershell(db, p), "summary": X.summary(db, p)}


@r.get("/projects/{pid}/assistant")
def chat(p=Depends(project), a=Depends(need("ai.use")), db=Depends(get_db)):
    return {"external": bool(settings().anthropic_api_key and db.get(M.Tenant, a.tenant.id).ai_external), "messages": [{"role": m.role, "text": m.text, "engine": m.engine, "evidence": m.evidence, "time": m.created_at} for m in reversed(db.query(M.AssistantMessage).filter_by(project_id=p.id, user_id=a.user.id).order_by(M.AssistantMessage.created_at.desc()).limit(60).all())]}


@r.post("/projects/{pid}/assistant")
def ask(b: Ask, p=Depends(project), a=Depends(need("ai.use")), db=Depends(get_db)):
    throttle(f"ai:{a.user.id}", 20, 60); A = M.AssistantMessage
    hist = [{"role": m.role, "text": m.text} for m in reversed(db.query(A).filter_by(project_id=p.id, user_id=a.user.id).order_by(A.created_at.desc()).limit(10).all())]
    while hist and hist[0]["role"] != "user": hist.pop(0)
    res = assistant.answer(db, db.get(M.Tenant, a.tenant.id), p, b.question, hist); t = M.now()
    db.add(A(tenant_id=p.tenant_id, project_id=p.id, user_id=a.user.id, role="user", text=b.question, created_at=t)); db.add(A(tenant_id=p.tenant_id, project_id=p.id, user_id=a.user.id, role="assistant", text=res["text"], engine=res["engine"], evidence=res["evidence"], created_at=t + timedelta(milliseconds=1))); db.commit()
    res["actions"] = [x for x in res["actions"] if a.can(x["permission"])]; return res


@r.post("/projects/{pid}/waves")
def waves(req: Request, p=Depends(project), a=Depends(need("mapping.edit")), db=Depends(get_db)):
    n = 0
    for w in X.batches(db, p): n += db.query(M.UserMapping).filter(M.UserMapping.project_id == p.id, M.UserMapping.source_email.in_(w["mailboxes"])).update({"group_name": w["name"]}, synchronize_session=False)
    event(db, p, a, f"Suggested waves applied to {n} mapping(s)"); audit(db, a, "mapping.waves", p.id, ip(req)); db.commit(); return {"changed": n}


# ----- cutover -----
def plan(db, p):
    c = db.query(M.CutoverPlan).filter_by(project_id=p.id).one_or_none()
    if not c: c = M.CutoverPlan(tenant_id=p.tenant_id, project_id=p.id, checklist=CO.fresh_list(), domain=db.get(M.Organization, p.organization_id).domain); db.add(c); db.flush()
    return c


def co_js(c, p): return {"domain": c.domain, "checklist": c.checklist, "checks": c.checks, "original_dns": c.original_dns, "approved_by": c.approved_by, "approved_at": c.approved_at, "target": CO.target(p.dest_platform, c.domain) if c.domain else [], "mail": CO.user_mail(p, c.domain, p.dest_platform), "rollback": CO.rollback(c.original_dns, c.domain) if c.original_dns else "", "smtp": bool(settings().smtp_host)}


@r.get("/projects/{pid}/cutover")
def co_get(p=Depends(project), db=Depends(get_db)): c = plan(db, p); db.commit(); return co_js(c, p)


class CoIn(BaseModel): domain: str | None = Field(None, max_length=253); key: str = ""; done: bool = False


@r.put("/projects/{pid}/cutover")
def co_put(b: CoIn, req: Request, p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)):
    c = plan(db, p)
    if b.domain is not None:
        d = b.domain.strip().lower()
        if not CO.DOMAIN.match(d): raise HTTPException(400, "The domain is not valid.")
        if d != c.domain: c.domain, c.checks, c.original_dns, c.approved_at, c.approved_by = d, {}, {}, None, ""
    if b.key == "approval": raise HTTPException(400, "Use the approval button for this step.")
    if b.key: c.checklist = [{**x, "done": b.done, "by": a.email if b.done else "", "at": M.now().strftime("%Y-%m-%d %H:%M") if b.done else ""} if x["key"] == b.key else x for x in c.checklist]
    audit(db, a, "cutover.changed", p.id, ip(req), step=b.key); db.commit(); return co_js(c, p)


@r.post("/projects/{pid}/cutover/check")
def co_check(p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)):
    c = plan(db, p); throttle(f"dns:{p.id}", 10, 60)
    if not CO.DOMAIN.match(c.domain or ""): raise HTTPException(400, "Enter the domain first.")
    c.checks = CO.check(c.domain, p.dest_platform)
    if not c.original_dns and any(v for v in c.checks["raw"].values()): c.original_dns = c.checks["raw"]; c.checklist = [{**x, "done": True, "by": "system", "at": M.now().strftime("%Y-%m-%d %H:%M")} if x["key"] == "backup_dns" else x for x in c.checklist]
    db.commit(); return co_js(c, p)


class Approve(BaseModel): approve: bool; confirm: bool = False


@r.post("/projects/{pid}/cutover/approve")
def co_ok(b: Approve, req: Request, p=Depends(project), a=Depends(need("migration.approve")), db=Depends(get_db)):
    c, ready = plan(db, p), X.cutover_time(db, p)
    if b.approve and not ready["ready"] and not b.confirm: raise HTTPException(409, "Open points: " + "; ".join(ready["blocking"]) + ". Confirm to approve anyway.")
    c.approved_by, c.approved_at = (a.email, M.now()) if b.approve else ("", None)
    c.checklist = [{**x, "done": b.approve, "by": c.approved_by, "at": M.now().strftime("%Y-%m-%d %H:%M") if b.approve else ""} if x["key"] == "approval" else x for x in c.checklist]
    event(db, p, a, "Cutover approved" if b.approve else "Cutover approval withdrawn"); audit(db, a, "cutover.approved" if b.approve else "cutover.withdrawn", p.id, ip(req), open=ready["blocking"]); db.commit(); return co_js(c, p)


class FlowIn(BaseModel): recipient: str = Field(max_length=320)


@r.post("/projects/{pid}/cutover/mailflow")
def flow(b: FlowIn, req: Request, p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)):
    """Send one test mail to a destination mailbox of this project. The arrival is checked with the next call."""
    if not settings().smtp_host: raise HTTPException(409, "No mail server is set for this platform. Send a test mail by hand and check it here.")
    m = db.query(M.UserMapping).filter_by(project_id=p.id, dest_email=b.recipient.lower()).first()
    if not m: raise HTTPException(400, "Choose a destination mailbox of this project.")
    throttle(f"flow:{p.id}", 10, 600); mid = f"<flow-{uuid.uuid4()}@portage.invalid>"; e = EmailMessage(); e["Subject"], e["From"], e["To"], e["Message-ID"] = "Mail flow test", settings().smtp_from, m.dest_email, mid; e.set_content("This message tests the mail delivery to the new mailbox.")
    try: smtp_send(e)
    except Exception as x: raise HTTPException(502, f"The mail server refused the message ({type(x).__name__}).")
    audit(db, a, "cutover.mailflow", p.id, ip(req)); db.commit(); return {"message_id": mid}


class FlowCheck(BaseModel): recipient: str = Field(max_length=320); message_id: str = Field(max_length=300)


@r.post("/projects/{pid}/cutover/mailflow/check")
def flow_check(b: FlowCheck, p=Depends(project), a=Depends(need("project.manage")), db=Depends(get_db)):
    from ..providers.base import Item
    if not db.query(M.UserMapping).filter_by(project_id=p.id, dest_email=b.recipient.lower()).count(): raise HTTPException(400, "Choose a destination mailbox of this project.")
    try: d = build(db, db.get(M.ProviderConnection, p.dest_connection_id)); hit = d.find_existing(b.recipient.lower(), "mail", Item("native" if d.platform == "microsoft" else "mail", message_id=b.message_id.strip()), "none")
    except ProviderError as e: raise HTTPException(502, e.message)
    return {"arrived": bool(hit)}


# ----- automation -----
class SchedIn(BaseModel): kind: Literal["discovery", "incremental", "report", "retry", "validation"]; every_minutes: int = Field(ge=15, le=43200); params: dict = {}; enabled: bool = True; first_run: datetime | None = None


def s_js(s): return {"id": str(s.id), "kind": s.kind, "every_minutes": s.every_minutes, "params": s.params, "enabled": s.enabled, "next_run": s.next_run_at, "last_run": s.last_run_at, "last_result": s.last_result}


@r.get("/projects/{pid}/schedules")
def scheds(p=Depends(project), db=Depends(get_db)): return [s_js(s) for s in db.query(M.Schedule).filter_by(project_id=p.id).order_by(M.Schedule.created_at)]


@r.post("/projects/{pid}/schedules")
def sched_add(b: SchedIn, req: Request, p=Depends(project), a=Depends(need("automation.manage")), db=Depends(get_db)):
    if b.kind == "incremental" and not a.can("migration.run"): raise HTTPException(403, "You have no permission for this.")
    if b.kind == "report" and (b.params.get("report") not in RP.KINDS or b.params.get("format") not in ("pdf", "xlsx", "csv", "json")): raise HTTPException(400, "Choose a report and a format.")
    s = M.Schedule(tenant_id=p.tenant_id, project_id=p.id, kind=b.kind, every_minutes=b.every_minutes, params={k: str(v)[:50] for k, v in b.params.items() if k in ("report", "format")}, enabled=b.enabled, next_run_at=b.first_run or M.now() + timedelta(minutes=b.every_minutes)); db.add(s); db.flush(); audit(db, a, "schedule.created", s.id, ip(req), project=str(p.id), kind=b.kind); db.commit(); return s_js(s)


class SchedPatch(BaseModel): enabled: bool


@r.patch("/schedules/{sid}")
def sched_set(sid: str, b: SchedPatch, req: Request, a=Depends(need("automation.manage")), db=Depends(get_db)): s = fetch(db, a, M.Schedule, sid); s.enabled = b.enabled; audit(db, a, "schedule.changed", sid, ip(req)); db.commit(); return s_js(s)


@r.delete("/schedules/{sid}")
def sched_del(sid: str, req: Request, a=Depends(need("automation.manage")), db=Depends(get_db)): db.delete(fetch(db, a, M.Schedule, sid)); audit(db, a, "schedule.deleted", sid, ip(req)); db.commit(); return {}

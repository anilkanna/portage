import re, uuid
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_
from .. import models as M, netguard, storage
from ..config import settings
from ..db import SYSTEM, set_tenant
from ..providers.errors import ProviderError
from ..security import encrypt, hash_password, new_token, password_problem
from ..services.events import audit
from ..worker import used_mailboxes
from .deps import PERMS, SYSTEM_ROLES, actor, fetch, get_db, ip, like, need, page, superadmin

r = APIRouter(prefix="/api")
PLANS = {"trial": 10, "business": 100, "professional": 1000, "enterprise": 10000, "unlimited": 1_000_000}


def seed_roles(db, tenant_id):
    codes = {p.code: p for p in db.query(M.Permission)}
    for n, (d, ps) in SYSTEM_ROLES.items(): db.add(M.Role(tenant_id=tenant_id, name=n, description=d, is_system=True, permissions=[codes[c] for c in ps]))


# ----- platform -----
class TenantIn(BaseModel):
    name: str = Field(min_length=1, max_length=200); plan: str = "trial"; mailbox_limit: int | None = Field(None, ge=1, le=10_000_000); status: str = Field("active", pattern="^(active|suspended)$"); valid_until: datetime | None = None


@r.get("/platform/tenants")
def tenants(a=Depends(superadmin), db=Depends(get_db)):
    subs = {s.tenant_id: s for s in db.query(M.Subscription)}
    return [{"id": str(t.id), "name": t.name, "status": t.status, "created": t.created_at, "users": db.query(M.User).filter_by(tenant_id=t.id).count(), "projects": db.query(M.MigrationProject).filter_by(tenant_id=t.id).count(), "used": used_mailboxes(db, t.id),
             "plan": subs[t.id].plan if t.id in subs else "", "mailbox_limit": subs[t.id].mailbox_limit if t.id in subs else 0, "valid_until": subs[t.id].valid_until if t.id in subs else None} for t in db.query(M.Tenant).order_by(M.Tenant.name)]


@r.post("/platform/tenants")
def tenant_add(b: TenantIn, req: Request, a=Depends(superadmin), db=Depends(get_db)):
    if b.plan not in PLANS: raise HTTPException(400, "Unknown plan.")
    t = M.Tenant(name=b.name); db.add(t); db.flush(); seed_roles(db, t.id)
    db.add(M.Subscription(tenant_id=t.id, plan=b.plan, mailbox_limit=b.mailbox_limit or PLANS[b.plan], valid_until=b.valid_until)); audit(db, a, "tenant.created", t.id, ip(req), t.id); db.commit()
    return {"id": str(t.id)}


@r.put("/platform/tenants/{tid}")
def tenant_edit(tid: uuid.UUID, b: TenantIn, req: Request, a=Depends(superadmin), db=Depends(get_db)):
    t = db.get(M.Tenant, tid)
    if not t or b.plan not in PLANS: raise HTTPException(404, "Tenant or plan not found.")
    t.name, t.status = b.name, b.status
    s = db.query(M.Subscription).filter_by(tenant_id=tid).one(); s.plan, s.mailbox_limit, s.valid_until = b.plan, b.mailbox_limit or PLANS[b.plan], b.valid_until
    audit(db, a, "tenant.changed", tid, ip(req), tid, plan=b.plan, status=b.status); db.commit(); return {}


@r.post("/platform/switch/{tid}")
def switch(tid: uuid.UUID, req: Request, a=Depends(superadmin), db=Depends(get_db)):
    if not db.get(M.Tenant, tid): raise HTTPException(404, "Tenant not found.")
    db.get(M.UserSession, a.sess.id).active_tenant_id = tid; audit(db, a, "tenant.entered", tid, ip(req), tid); db.commit(); return {}


class Branding(BaseModel):
    name: str = Field("", max_length=60); color: str = Field("", pattern="^(#[0-9a-fA-F]{6})?$"); support_email: str = Field("", max_length=200); hide_vendor: bool = False


@r.get("/platform/settings")
def p_settings(a=Depends(superadmin), db=Depends(get_db)):
    b = db.get(M.SystemSetting, "branding"); s = settings()
    return {"branding": b.value if b else {}, "smtp": bool(s.smtp_host), "ai_key": bool(s.anthropic_api_key), "ai_model": s.ai_model, "storage": "S3" if s.s3_endpoint else "local volume", "public_url": s.public_url, "secure_cookie": s.cookie_secure}


@r.put("/platform/branding")
def p_brand(b: Branding, req: Request, a=Depends(superadmin), db=Depends(get_db)):
    s = db.get(M.SystemSetting, "branding") or M.SystemSetting(key="branding", value={}); s.value = {**s.value, **b.model_dump()}; db.add(s); audit(db, a, "platform.branding", "", ip(req)); db.commit(); return {}


@r.get("/plans")
def plans(a=Depends(actor)): return PLANS


# ----- tenant settings -----
class SettingsIn(BaseModel):
    branding: Branding; require_mfa: bool; ai_external: bool; retention_days: int = Field(ge=7, le=3650)


@r.get("/settings")
def get_settings(a=Depends(need()), db=Depends(get_db)):
    t = db.get(M.Tenant, a.tenant.id); s = db.query(M.Subscription).filter_by(tenant_id=t.id).one_or_none()
    use = db.query(M.UsageMetric).filter_by(tenant_id=t.id).order_by(M.UsageMetric.day.desc()).limit(90).all()
    return {"branding": t.branding, "require_mfa": t.require_mfa, "ai_external": t.ai_external, "ai_available": bool(settings().anthropic_api_key), "retention_days": t.retention_days, "smtp": bool(settings().smtp_host),
            "subscription": {"plan": s.plan, "limit": s.mailbox_limit, "used": used_mailboxes(db, t.id), "valid_until": s.valid_until} if s else None, "usage": [{"day": u.day, "metric": u.metric, "value": u.value} for u in use]}


@r.put("/settings")
def put_settings(b: SettingsIn, req: Request, a=Depends(need("settings.manage")), db=Depends(get_db)):
    t = db.get(M.Tenant, a.tenant.id); t.branding = {**(t.branding or {}), **b.branding.model_dump()}; t.require_mfa, t.ai_external, t.retention_days = b.require_mfa, b.ai_external, b.retention_days
    audit(db, a, "settings.changed", t.id, ip(req), ai_external=b.ai_external, require_mfa=b.require_mfa); db.commit(); return {}


IMG = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"\x00\x00\x01\x00": "image/x-icon"}


@r.post("/settings/image/{kind}")
def image(kind: str, req: Request, file: UploadFile = File(), a=Depends(need("settings.manage")), db=Depends(get_db)):
    if kind not in ("logo", "favicon"): raise HTTPException(404, "Unknown image.")
    d = file.file.read(524289)
    ct = next((c for m, c in IMG.items() if d.startswith(m)), None)
    if not ct or len(d) > 524288: raise HTTPException(400, "Use a PNG, JPEG or ICO file up to 512 KB.")
    key = f"branding/{a.tenant.id}/{kind}"; storage.put(key, d); t = db.get(M.Tenant, a.tenant.id)
    t.branding = {**(t.branding or {}), kind: f"/api/branding/{t.id}/{kind}?v={uuid.uuid4().hex[:8]}", kind + "_type": ct}; audit(db, a, "settings.image", kind, ip(req)); db.commit(); return {"url": t.branding[kind]}


@r.get("/branding/{tid}/{kind}")
def image_get(tid: uuid.UUID, kind: str, db=Depends(get_db)):
    db.info["tenant"] = SYSTEM; t = db.get(M.Tenant, tid)
    if kind not in ("logo", "favicon") or not t or not (t.branding or {}).get(kind): raise HTTPException(404, "Not found.")
    return Response(storage.get(f"branding/{tid}/{kind}"), media_type=t.branding[kind + "_type"], headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})


# ----- organizations -----
class OrgIn(BaseModel):
    name: str = Field(min_length=1, max_length=200); domain: str = Field("", max_length=253); contact_email: str = Field("", max_length=320); notes: str = Field("", max_length=5000); archived: bool = False


def org_json(o, n=0): return {"id": str(o.id), "name": o.name, "domain": o.domain, "contact_email": o.contact_email, "notes": o.notes, "archived": o.archived, "projects": n, "created": o.created_at}


@r.get("/organizations")
def orgs(q: str = "", offset: int = 0, limit: int = 100, a=Depends(need("project.view")), db=Depends(get_db)):
    x = db.query(M.Organization).filter(M.Organization.tenant_id == a.tenant.id)
    if a.org: x = x.filter(M.Organization.id == a.org)
    if q: x = x.filter(or_(M.Organization.name.ilike(like(q)), M.Organization.domain.ilike(like(q))))
    n = dict(db.query(M.MigrationProject.organization_id, func.count()).group_by(M.MigrationProject.organization_id).all())
    return page(x.order_by(M.Organization.name), offset, limit, lambda o: org_json(o, n.get(o.id, 0)))


@r.post("/organizations")
def org_add(b: OrgIn, req: Request, a=Depends(need("org.manage")), db=Depends(get_db)):
    if a.org: raise HTTPException(403, "Your account is limited to one organization.")
    o = M.Organization(tenant_id=a.tenant.id, **b.model_dump()); db.add(o); db.flush(); audit(db, a, "organization.created", o.id, ip(req), name=b.name); db.commit(); return org_json(o)


@r.put("/organizations/{oid}")
def org_edit(oid: str, b: OrgIn, req: Request, a=Depends(need("org.manage")), db=Depends(get_db)):
    o = fetch(db, a, M.Organization, oid, "Organization")
    for k, v in b.model_dump().items(): setattr(o, k, v)
    audit(db, a, "organization.changed", o.id, ip(req)); db.commit(); return org_json(o)


@r.delete("/organizations/{oid}")
def org_del(oid: str, req: Request, a=Depends(need("org.manage")), db=Depends(get_db)):
    o = fetch(db, a, M.Organization, oid, "Organization")
    if db.query(M.MigrationProject).filter_by(organization_id=o.id).count() or db.query(M.ProviderConnection).filter_by(organization_id=o.id).count(): raise HTTPException(409, "Delete its projects and connections first, or archive it.")
    db.delete(o); audit(db, a, "organization.deleted", oid, ip(req), name=o.name); db.commit(); return {}


# ----- users and roles -----
class UserIn(BaseModel):
    email: EmailStr; name: str = Field(min_length=1, max_length=200); roles: list[uuid.UUID] = []; organization_id: uuid.UUID | None = None; is_active: bool = True; password: str = Field("", max_length=200)
    reset_mfa: bool = False


def user_json(u): return {"id": str(u.id), "email": u.email, "name": u.name, "active": u.is_active, "mfa": u.mfa_enabled, "roles": [{"id": str(x.id), "name": x.name} for x in u.roles], "organization_id": u.organization_id, "last_login": u.last_login_at}


@r.get("/users")
def users(a=Depends(need("project.view")), db=Depends(get_db)):
    return [user_json(u) if a.can("user.manage") else {"id": str(u.id), "name": u.name, "email": u.email} for u in db.query(M.User).filter_by(tenant_id=a.tenant.id).order_by(M.User.name)]


def _roles(db, a, ids):
    rs = db.query(M.Role).filter(M.Role.id.in_(ids), M.Role.tenant_id == a.tenant.id).all()
    if len(rs) != len(set(ids)): raise HTTPException(400, "Role not found.")
    if {p.code for x in rs for p in x.permissions} - a.perms: raise HTTPException(403, "You cannot give more rights than you have.")
    return rs


@r.post("/users")
def user_add(b: UserIn, req: Request, a=Depends(need("user.manage")), db=Depends(get_db)):
    if p := password_problem(b.password): raise HTTPException(400, p)
    if b.organization_id: fetch(db, a, M.Organization, b.organization_id)
    roles = _roles(db, a, b.roles); email = b.email.lower()
    set_tenant(db, SYSTEM)
    if db.query(M.User).filter(func.lower(M.User.email) == email).count(): raise HTTPException(409, "This e-mail address cannot be used.")
    set_tenant(db, a.tenant.id)
    u = M.User(tenant_id=a.tenant.id, email=email, name=b.name, password_hash=hash_password(b.password), must_change_password=True, organization_id=a.org or b.organization_id, roles=roles); db.add(u); db.flush()
    audit(db, a, "user.created", u.id, ip(req), email=email); db.commit(); return user_json(u)


@r.put("/users/{uid}")
def user_edit(uid: uuid.UUID, b: UserIn, req: Request, a=Depends(need("user.manage")), db=Depends(get_db)):
    u = db.get(M.User, uid)
    if not u or u.tenant_id != a.tenant.id or a.org and u.organization_id != a.org: raise HTTPException(404, "User not found.")
    if {p.code for x in u.roles for p in x.permissions} - a.perms: raise HTTPException(403, "This user has more rights than you.")
    if u.id == a.user.id and not b.is_active: raise HTTPException(400, "You cannot switch off your own account.")
    if b.organization_id: fetch(db, a, M.Organization, b.organization_id)
    u.name, u.is_active, u.roles, u.organization_id = b.name, b.is_active, _roles(db, a, b.roles), a.org or b.organization_id
    if b.password:
        if p := password_problem(b.password): raise HTTPException(400, p)
        u.password_hash, u.must_change_password = hash_password(b.password), True
    if b.reset_mfa:
        if u.id == a.user.id: raise HTTPException(400, "For your own account use My account.")
        u.mfa_enabled, u.mfa_secret = False, None; audit(db, a, "user.mfa_reset", uid, ip(req))
    if b.password or b.reset_mfa or not b.is_active: db.query(M.UserSession).filter_by(user_id=u.id).delete()
    audit(db, a, "user.changed", uid, ip(req), active=b.is_active, password=bool(b.password)); db.commit(); return user_json(u)


class RoleIn(BaseModel): name: str = Field(min_length=1, max_length=80); description: str = Field("", max_length=300); permissions: list[str]


@r.get("/roles")
def roles(a=Depends(need("user.manage")), db=Depends(get_db)):
    return {"permissions": PERMS, "roles": [{"id": str(x.id), "name": x.name, "description": x.description, "system": x.is_system, "permissions": [p.code for p in x.permissions]} for x in db.query(M.Role).filter_by(tenant_id=a.tenant.id).order_by(M.Role.is_system.desc(), M.Role.name)]}


def _perm(db, a, codes):
    if set(codes) - a.perms: raise HTTPException(403, "You cannot give more rights than you have.")
    return db.query(M.Permission).filter(M.Permission.code.in_(codes)).all()


@r.post("/roles")
def role_add(b: RoleIn, req: Request, a=Depends(need("role.manage")), db=Depends(get_db)):
    if db.query(M.Role).filter_by(tenant_id=a.tenant.id, name=b.name).count(): raise HTTPException(409, "This name exists.")
    x = M.Role(tenant_id=a.tenant.id, name=b.name, description=b.description, permissions=_perm(db, a, b.permissions)); db.add(x); db.flush(); audit(db, a, "role.created", x.id, ip(req), name=b.name); db.commit(); return {"id": str(x.id)}


@r.put("/roles/{rid}")
def role_edit(rid: uuid.UUID, b: RoleIn, req: Request, a=Depends(need("role.manage")), db=Depends(get_db)):
    x = db.get(M.Role, rid)
    if not x or x.tenant_id != a.tenant.id or x.is_system: raise HTTPException(404, "Own role not found. Built-in roles cannot be changed.")
    if {p.code for p in x.permissions} - a.perms: raise HTTPException(403, "This role has more rights than you.")
    x.name, x.description, x.permissions = b.name, b.description, _perm(db, a, b.permissions); audit(db, a, "role.changed", rid, ip(req)); db.commit(); return {}


@r.delete("/roles/{rid}")
def role_del(rid: uuid.UUID, req: Request, a=Depends(need("role.manage")), db=Depends(get_db)):
    x = db.get(M.Role, rid)
    if not x or x.tenant_id != a.tenant.id or x.is_system: raise HTTPException(404, "Own role not found. Built-in roles cannot be deleted.")
    db.delete(x); audit(db, a, "role.deleted", rid, ip(req)); db.commit(); return {}


@r.get("/audit")
def audit_list(q: str = "", offset: int = 0, limit: int = 50, a=Depends(need("audit.view")), db=Depends(get_db)):
    if a.org: raise HTTPException(403, "The audit log covers the whole tenant, your account is limited to one organization.")
    x = db.query(M.AuditLog).filter(M.AuditLog.tenant_id == a.tenant.id)
    if q: x = x.filter(or_(M.AuditLog.action.ilike(like(q)), M.AuditLog.user_email.ilike(like(q)), M.AuditLog.target.ilike(like(q))))
    return page(x.order_by(M.AuditLog.created_at.desc()), offset, limit, lambda l: {"time": l.created_at, "user": l.user_email, "action": l.action, "target": l.target, "ip": l.ip, "details": l.details})


# ----- notifications and webhooks -----
@r.get("/notifications")
def notes(a=Depends(need("project.view")), db=Depends(get_db)):
    N = M.Notification; q = db.query(N).filter(N.tenant_id == a.tenant.id, or_(N.user_id.is_(None), N.user_id == a.user.id))
    if a.org: q = q.join(M.MigrationProject, M.MigrationProject.id == N.project_id).filter(M.MigrationProject.organization_id == a.org)
    return {"unread": q.filter(N.read_at.is_(None)).count(), "items": [{"id": str(n.id), "level": n.level, "title": n.title, "body": n.body, "time": n.created_at, "read": bool(n.read_at), "project": n.project_id} for n in q.order_by(N.created_at.desc()).limit(30)]}


@r.post("/notifications/read")
def notes_read(a=Depends(need("project.view")), db=Depends(get_db)):
    db.query(M.Notification).filter_by(tenant_id=a.tenant.id, read_at=None).update({"read_at": M.now()}); db.commit(); return {}


class HookIn(BaseModel): url: str = Field(max_length=1000, pattern="^https://")


@r.get("/webhooks")
def hooks(a=Depends(need("settings.manage")), db=Depends(get_db)): return [{"id": str(w.id), "url": w.url, "enabled": w.enabled, "last_status": w.last_status} for w in db.query(M.Webhook).filter_by(tenant_id=a.tenant.id)]


@r.post("/webhooks")
def hook_add(b: HookIn, req: Request, a=Depends(need("settings.manage")), db=Depends(get_db)):
    import httpx
    try: u = httpx.URL(b.url); netguard.public_ip(u.host, u.port or 443)
    except (httpx.InvalidURL, ProviderError) as e: raise HTTPException(400, getattr(e, "message", "The address is not valid."))
    s = new_token(); w = M.Webhook(tenant_id=a.tenant.id, url=b.url, secret=encrypt(s.encode())); db.add(w); db.flush(); audit(db, a, "webhook.created", w.id, ip(req)); db.commit(); return {"id": str(w.id), "secret": s}


@r.delete("/webhooks/{wid}")
def hook_del(wid: str, req: Request, a=Depends(need("settings.manage")), db=Depends(get_db)):
    db.delete(fetch(db, a, M.Webhook, wid)); audit(db, a, "webhook.deleted", wid, ip(req)); db.commit(); return {}

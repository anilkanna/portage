import hmac, time, uuid
from datetime import timedelta
import redis
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session
from .. import models as M
from ..config import settings
from ..db import SYSTEM, SessionLocal, set_tenant
from ..providers.limiter import client
from ..security import sha

PERMS = {"org.manage": "Create and change customer organizations", "user.manage": "Manage users", "role.manage": "Manage roles", "connection.view": "See connections", "connection.manage": "Create, authorise and delete connections",
         "project.view": "See projects", "project.manage": "Create and change projects", "project.delete": "Delete projects and their data", "discovery.run": "Run discovery", "mapping.edit": "Change user mapping", "migration.run": "Start, pause, cancel and retry runs",
         "migration.approve": "Approve cutover and final runs", "validation.run": "Run validations", "report.create": "Create and download reports", "audit.view": "See the audit log", "settings.manage": "Change settings, branding and webhooks", "automation.manage": "Manage schedules", "ai.use": "Use the assistant"}
_all = set(PERMS)
SYSTEM_ROLES = {"Organization Admin": ("Everything inside the tenant", _all), "Migration Project Manager": ("Plans and approves projects", _all - {"user.manage", "role.manage", "settings.manage"}),
                "Migration Engineer": ("Runs migrations", {"connection.view", "connection.manage", "project.view", "project.manage", "discovery.run", "mapping.edit", "migration.run", "validation.run", "report.create", "automation.manage", "ai.use"}),
                "Read-only Auditor": ("Sees everything, changes nothing", {"connection.view", "project.view", "audit.view", "report.create"})}
COOKIE = "portage_session"


def ip(req: Request) -> str:
    return (req.headers.get("x-real-ip") or (req.client.host if req.client else ""))[:64]


def throttle(key: str, limit: int, seconds: int):
    try:
        k = f"api:{key}:{int(time.time()) // seconds}"
        n = client().incr(k)
        if n == 1: client().expire(k, seconds + 5)
    except redis.RedisError: return
    if n > limit: raise HTTPException(429, "Too many requests. Wait a moment.")


def get_db():
    db = SessionLocal()
    try: yield db
    except BaseException: db.rollback(); raise
    finally: db.close()


class Actor:
    def __init__(self, user, sess, tenant):
        self.user, self.sess, self.tenant, self.email = user, sess, tenant, user.email
        self.org = user.organization_id
        self.perms = _all if user.is_superadmin else {p.code for r in user.roles for p in r.permissions}
    def can(self, p): return p in self.perms


def load_session(db, token):
    db.info["tenant"] = SYSTEM
    s = db.query(M.UserSession).filter_by(token_hash=sha(token)).one_or_none() if token else None
    n = M.now()
    if not s or s.expires_at < n or s.last_seen_at < n - timedelta(minutes=settings().session_idle_minutes): return None
    u = db.get(M.User, s.user_id)
    if not u or not u.is_active: return None
    tid = s.active_tenant_id if u.is_superadmin else u.tenant_id
    t = db.get(M.Tenant, tid) if tid else None
    if not u.is_superadmin and (not t or t.status != "active"): return None
    if (n - s.last_seen_at).total_seconds() > 60: s.last_seen_at = n
    return Actor(u, s, t)


def actor(req: Request, db: Session = Depends(get_db)) -> Actor:
    a = load_session(db, req.cookies.get(COOKIE))
    if not a: raise HTTPException(401, "Sign in first.")
    if req.method not in ("GET", "HEAD") and not hmac.compare_digest(req.headers.get("x-csrf-token", ""), a.sess.csrf): raise HTTPException(403, "The security token is missing. Load the page again.")
    throttle(f"u:{a.user.id}", 900, 60)
    path = req.url.path
    if not path.startswith("/api/auth/"):
        if a.user.must_change_password: raise HTTPException(403, "password_change_required")
        if a.tenant and a.tenant.require_mfa and not a.user.mfa_enabled: raise HTTPException(403, "mfa_required")
    set_tenant(db, a.tenant.id if a.tenant else "")
    db.info["actor_tenant"] = a.tenant.id if a.tenant else None
    return a


def need(*perms):
    def dep(a: Actor = Depends(actor)):
        if not a.tenant: raise HTTPException(409, "Choose a tenant first.")
        if not all(a.can(p) for p in perms): raise HTTPException(403, "You have no permission for this.")
        return a
    return dep


def superadmin(a: Actor = Depends(actor), db: Session = Depends(get_db)):
    if not a.user.is_superadmin: raise HTTPException(403, "Only a platform administrator can do this.")
    set_tenant(db, SYSTEM)
    return a


def fetch(db, a, model, id_, name="Entry"):
    """Load one row of the active tenant and check the organization limit of the user."""
    try: x = db.get(model, uuid.UUID(str(id_)))
    except ValueError: x = None
    if not x or getattr(x, "tenant_id", None) != a.tenant.id: raise HTTPException(404, f"{name} not found.")
    if a.org:
        org = x.id if model is M.Organization else getattr(x, "organization_id", None)
        if org is None and hasattr(x, "project_id"): org = db.get(M.MigrationProject, x.project_id).organization_id
        if org != a.org: raise HTTPException(404, f"{name} not found.")
    return x


def project(pid: str, db: Session = Depends(get_db), a: Actor = Depends(need("project.view"))):
    return fetch(db, a, M.MigrationProject, pid, "Project")


def page(q, offset, limit, f): return {"total": q.order_by(None).count(), "items": [f(x) for x in q.offset(max(0, offset)).limit(min(max(1, limit), 500))]}


def like(s): return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

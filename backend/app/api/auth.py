from datetime import timedelta
import pyotp, segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from .. import models as M
from ..config import settings
from ..db import SYSTEM, set_tenant
from ..security import check_password, check_totp, decrypt, encrypt, hash_password, new_token, password_problem, sha
from ..services.events import audit
from .deps import COOKIE, PERMS, actor, get_db, ip, throttle

r = APIRouter(prefix="/api/auth")


class Login(BaseModel):
    email: str = Field(max_length=320); password: str = Field(max_length=200); code: str = Field("", max_length=10)


def me(a, db):
    t, g = a.tenant, db.get(M.SystemSetting, "branding")
    return {"id": str(a.user.id), "email": a.email, "name": a.user.name, "superadmin": a.user.is_superadmin, "permissions": sorted(a.perms), "mfa": a.user.mfa_enabled, "must_change_password": a.user.must_change_password, "mfa_required": bool(t and t.require_mfa and not a.user.mfa_enabled),
            "csrf": a.sess.csrf, "tenant": {"id": str(t.id), "name": t.name} if t else None, "branding": {**(g.value if g else {}), **{k: v for k, v in ((t.branding if t else {}) or {}).items() if v}}, "simulated": settings().simulated, "permission_names": PERMS}


@r.post("/login")
def login(b: Login, req: Request, res: Response, db=Depends(get_db)):
    from .deps import load_session
    throttle("login:" + ip(req), 100, 300); throttle("login:" + sha(b.email.lower()), 20, 300)   # one office often shares one address
    db.info["tenant"] = SYSTEM
    u = db.query(M.User).filter(func.lower(M.User.email) == b.email.strip().lower()).one_or_none()
    ok = check_password(u.password_hash if u else None, b.password)
    n = M.now()
    if u and u.locked_until and u.locked_until > n: raise HTTPException(429, "The account is locked for some minutes after wrong sign-ins.")
    step = None
    if ok and u.mfa_enabled:
        if not b.code: raise HTTPException(401, "mfa_code_required")
        step = check_totp(decrypt(u.mfa_secret).decode(), b.code, u.mfa_last_step)
        ok = step is not None
    if not ok or not u.is_active:
        if u:
            u.failed_logins += 1
            if u.failed_logins >= 8: u.locked_until, u.failed_logins = n + timedelta(minutes=15), 0
            audit(db, u, "login.failed", u.id, ip(req), u.tenant_id)
        db.commit(); raise HTTPException(401, "E-mail, password or code is wrong.")
    if step: u.mfa_last_step = step
    u.failed_logins, u.locked_until, u.last_login_at = 0, None, n
    tok = new_token()
    first = db.query(M.Tenant).order_by(M.Tenant.created_at).first() if u.is_superadmin else None
    db.add(M.UserSession(user_id=u.id, token_hash=sha(tok), csrf=new_token(), expires_at=n + timedelta(hours=settings().session_hours), ip=ip(req), user_agent=req.headers.get("user-agent", "")[:300], active_tenant_id=first.id if first else None))
    audit(db, u, "login", u.id, ip(req), u.tenant_id); db.commit()
    res.set_cookie(COOKIE, tok, httponly=True, samesite="lax", secure=settings().cookie_secure, max_age=settings().session_hours * 3600, path="/")
    return me(load_session(db, tok), db)


@r.get("/me")
def whoami(a=Depends(actor), db=Depends(get_db)): return me(a, db)


@r.post("/logout")
def logout(res: Response, a=Depends(actor), db=Depends(get_db)):
    db.query(M.UserSession).filter_by(id=a.sess.id).delete(); db.commit(); res.delete_cookie(COOKIE, path="/"); return {}


class Password(BaseModel): current: str = Field(max_length=200); new: str = Field(max_length=200)


@r.post("/password")
def password(b: Password, req: Request, a=Depends(actor), db=Depends(get_db)):
    set_tenant(db, SYSTEM); u = db.get(M.User, a.user.id)
    throttle(f"pw:{u.id}", 10, 300)
    if not check_password(u.password_hash, b.current): raise HTTPException(400, "The present password is wrong.")
    if p := password_problem(b.new): raise HTTPException(400, p)
    if b.new == b.current: raise HTTPException(400, "Choose a new password.")
    u.password_hash, u.must_change_password = hash_password(b.new), False
    db.query(M.UserSession).filter(M.UserSession.user_id == u.id, M.UserSession.id != a.sess.id).delete()
    audit(db, u, "password.changed", u.id, ip(req)); db.commit(); return {}


@r.post("/mfa/setup")
def mfa_setup(a=Depends(actor), db=Depends(get_db)):
    set_tenant(db, SYSTEM); u = db.get(M.User, a.user.id)
    if u.mfa_enabled: raise HTTPException(409, "Two-step sign-in is already on.")
    s = pyotp.random_base32(); u.mfa_secret = encrypt(s.encode()); db.commit()
    return {"secret": s, "qr": segno.make(pyotp.TOTP(s).provisioning_uri(u.email, issuer_name=settings().app_name)).svg_data_uri(scale=5)}


class Code(BaseModel): code: str = Field(max_length=10); password: str = Field("", max_length=200)


@r.post("/mfa/enable")
def mfa_enable(b: Code, req: Request, a=Depends(actor), db=Depends(get_db)):
    set_tenant(db, SYSTEM); u = db.get(M.User, a.user.id); throttle(f"mfa:{u.id}", 10, 300)
    s = check_totp(decrypt(u.mfa_secret).decode(), b.code, 0) if u.mfa_secret else None
    if not s: raise HTTPException(400, "The code is wrong.")
    u.mfa_enabled, u.mfa_last_step = True, s; audit(db, u, "mfa.enabled", u.id, ip(req)); db.commit(); return {}


@r.post("/mfa/disable")
def mfa_disable(b: Code, req: Request, a=Depends(actor), db=Depends(get_db)):
    set_tenant(db, SYSTEM); u = db.get(M.User, a.user.id); throttle(f"mfa:{u.id}", 10, 300)
    if not check_password(u.password_hash, b.password) or not u.mfa_enabled or not check_totp(decrypt(u.mfa_secret).decode(), b.code, u.mfa_last_step): raise HTTPException(400, "Password or code is wrong.")
    u.mfa_enabled, u.mfa_secret = False, None; audit(db, u, "mfa.disabled", u.id, ip(req)); db.commit(); return {}


@r.get("/sessions")
def sessions(a=Depends(actor), db=Depends(get_db)):
    set_tenant(db, SYSTEM)
    return [{"id": str(s.id), "ip": s.ip, "agent": s.user_agent, "created": s.created_at, "last_seen": s.last_seen_at, "current": s.id == a.sess.id} for s in db.query(M.UserSession).filter_by(user_id=a.user.id).order_by(M.UserSession.last_seen_at.desc())]


@r.post("/sessions/revoke-others")
def revoke(a=Depends(actor), db=Depends(get_db)):
    set_tenant(db, SYSTEM); db.query(M.UserSession).filter(M.UserSession.user_id == a.user.id, M.UserSession.id != a.sess.id).delete(); db.commit(); return {}

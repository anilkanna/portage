import json, re, uuid
from typing import Literal
from urllib.parse import urlencode
import httpx, jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from .. import models as M, storage
from ..config import settings
from ..db import set_tenant
from ..engine.discovery import check_connection
from ..engine.mapping import MAIL_RE
from ..providers.errors import CATALOG, ProviderError
from ..providers.google import SCOPES
from ..providers.microsoft import ROLES
from ..providers.registry import build
from ..security import decrypt_json, encrypt_json, read_state, sign_state
from ..services.events import audit
from ..services.insight import google_steps
from .deps import actor, fetch, get_db, ip, need, throttle

r = APIRouter(prefix="/api")
C = M.ProviderConnection
GUID = re.compile(r"^[0-9a-fA-F-]{36}$")


def js(c, db):
    n = db.query(M.MigrationProject).filter(or_(M.MigrationProject.source_connection_id == c.id, M.MigrationProject.dest_connection_id == c.id)).count()
    return {"id": str(c.id), "name": c.name, "platform": c.platform, "auth_mode": c.auth_mode, "status": c.status, "account": c.account, "tenant": c.external_tenant, "granted": c.granted, "missing": c.missing, "access": (c.details or {}).get("access", "read"), "last_ok": c.last_ok_at,
            "error": c.last_error, "token_expires": c.token_expires_at, "organization_id": str(c.organization_id), "projects": n, "created": c.created_at, "secret_expires": (c.details or {}).get("secret_expires", "")}


@r.get("/connections")
def listing(a=Depends(need("connection.view")), db=Depends(get_db)):
    q = db.query(C).filter_by(tenant_id=a.tenant.id)
    if a.org: q = q.filter_by(organization_id=a.org)
    return [js(c, db) for c in q.order_by(C.created_at)]


@r.get("/connections/guide")
def guide(a=Depends(need("connection.view"))):
    u = settings().public_url
    return {"google": {"read": google_steps(False), "write": google_steps(True), "redirect": u + "/api/oauth/google/callback", "scopes": {k: {"why": v[0], "read": v[1], "write": v[2]} for k, v in SCOPES.items()}},
            "microsoft": {"redirect": u + "/api/oauth/microsoft/callback", "roles": {k: {"why": v[0], "read": v[1], "write": v[2]} for k, v in ROLES.items()},
                          "steps": ["Open entra.microsoft.com, App registrations, New registration. Choose accounts in this directory only.", f"Add the web redirect address {u}/api/oauth/microsoft/callback.", "Open API permissions, Microsoft Graph, Application permissions. Add the permissions from this page.",
                                    "Create a client secret or upload a certificate.", "Copy the tenant ID, the application ID and the secret value into this form.", "Press \"Give admin consent\" after saving and sign in as a Global Administrator."]}}


class Conn(BaseModel):
    organization_id: uuid.UUID; name: str = Field(min_length=1, max_length=200); platform: Literal["google", "microsoft", "imap"]; access: Literal["read", "write"] = "read"
    mode: Literal["service_account", "oauth", "secret", "certificate", "app_password"]
    admin: str = Field("", max_length=320); key: str = Field("", max_length=20000); client_id: str = Field("", max_length=300); client_secret: str = Field("", max_length=2000); tenant: str = Field("", max_length=300)
    certificate: str = Field("", max_length=20000); private_key: str = Field("", max_length=20000); secret_expires: str = Field("", max_length=20); host: str = Field("", max_length=253); port: int = Field(993, ge=1, le=65535); accounts: str = Field("", max_length=1_000_000)


def creds(b: Conn) -> tuple[dict, str]:
    """Validate the form. Returns (secret part, status)."""
    if b.platform == "google" and b.mode == "service_account":
        try: k = json.loads(b.key); assert k["type"] == "service_account" and k["private_key"] and k["client_email"]
        except Exception: raise HTTPException(400, "This is not a service account key file (JSON).")
        if not MAIL_RE.match(b.admin): raise HTTPException(400, "Enter the address of an administrator that the service account acts for.")
        return {"mode": "service_account", "admin": b.admin.lower(), "key": {x: k.get(x, "") for x in ("client_email", "private_key", "private_key_id", "client_id")}}, "new"
    if b.platform == "google" and b.mode == "oauth":
        if not b.client_id or not b.client_secret: raise HTTPException(400, "Enter the client ID and the client secret.")
        return {"mode": "oauth", "client_id": b.client_id, "client_secret": b.client_secret, "admin": b.admin.lower(), "refresh_token": "", "scopes": []}, "authorise"
    if b.platform == "microsoft" and b.mode in ("secret", "certificate"):
        if not GUID.match(b.client_id): raise HTTPException(400, "The application ID is not valid.")
        if not (GUID.match(b.tenant) or re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", b.tenant.lower())): raise HTTPException(400, "The tenant ID is not valid.")
        c = {"tenant": b.tenant.lower(), "client_id": b.client_id}
        if b.mode == "secret":
            if not b.client_secret: raise HTTPException(400, "Enter the client secret.")
            return {**c, "client_secret": b.client_secret}, "new"
        if "BEGIN CERTIFICATE" not in b.certificate or "PRIVATE KEY" not in b.private_key: raise HTTPException(400, "Certificate and private key must be in PEM format.")
        return {**c, "certificate": b.certificate, "private_key": b.private_key}, "new"
    if b.platform == "imap" and b.mode == "app_password":
        acc = [{"email": x[0].strip(), "app_password": x[1].strip()} for l in b.accounts.splitlines() if l.strip() and len(x := re.split(r"[,;\t]", l, maxsplit=1)) == 2]
        if not b.host or not acc: raise HTTPException(400, "Enter the server and one line for each mailbox: address,app password")
        return {"host": b.host, "port": b.port, "tls": True, "accounts": acc}, "new"
    raise HTTPException(400, "Platform and sign-in type do not fit.")


def test(db, c):
    try: check_connection(db, c)
    except ProviderError: pass


@r.post("/connections")
def add(b: Conn, req: Request, a=Depends(need("connection.manage")), db=Depends(get_db)):
    fetch(db, a, M.Organization, b.organization_id, "Organization")
    if b.platform == "imap" and b.access == "write": raise HTTPException(400, "IMAP can only be a source.")
    data, st = creds(b)
    c = C(tenant_id=a.tenant.id, organization_id=b.organization_id, name=b.name, platform=b.platform, auth_mode=b.mode, status=st, details={"access": b.access, "secret_expires": b.secret_expires}, account=b.admin); db.add(c); db.flush()
    db.add(M.EncryptedCredential(tenant_id=a.tenant.id, connection_id=c.id, ciphertext=encrypt_json(data))); db.flush(); audit(db, a, "connection.created", c.id, ip(req), name=b.name, platform=b.platform)
    if st == "new": test(db, c)
    db.commit(); return js(c, db)


@r.put("/connections/{cid}/credential")
def renew(cid: str, b: Conn, req: Request, a=Depends(need("connection.manage")), db=Depends(get_db)):
    c = fetch(db, a, C, cid, "Connection")
    if b.platform != c.platform: raise HTTPException(400, "The platform cannot be changed.")
    data, st = creds(b); db.query(M.EncryptedCredential).filter_by(connection_id=c.id).one().ciphertext = encrypt_json(data)
    c.name, c.auth_mode, c.status, c.details = b.name, b.mode, st, {"access": b.access, "secret_expires": b.secret_expires}; audit(db, a, "connection.renewed", c.id, ip(req))
    if st == "new": test(db, c)
    db.commit(); return js(c, db)


@r.post("/connections/{cid}/test")
def retest(cid: str, a=Depends(need("connection.manage")), db=Depends(get_db)):
    c = fetch(db, a, C, cid, "Connection"); throttle(f"test:{c.id}", 20, 60)
    if c.status != "authorise": test(db, c); db.commit()
    return js(c, db)


@r.delete("/connections/{cid}")
def remove(cid: str, req: Request, a=Depends(need("connection.manage")), db=Depends(get_db)):
    c = fetch(db, a, C, cid, "Connection")
    if db.query(M.MigrationBatch).join(M.MigrationProject, M.MigrationProject.id == M.MigrationBatch.project_id).filter(or_(M.MigrationProject.source_connection_id == c.id, M.MigrationProject.dest_connection_id == c.id), M.MigrationBatch.status.in_(("running", "paused", "scheduled"))).count():
        raise HTTPException(409, "A run uses this connection. Cancel it first.")
    cred = db.query(M.EncryptedCredential).filter_by(connection_id=c.id).one_or_none()
    try:
        if cred and c.platform == "google" and c.auth_mode == "oauth": build(db, c).disconnect()
        if cred and c.platform == "archive":
            for f in decrypt_json(cred.ciphertext)["files"]: storage.delete(f["key"])
    except ProviderError: pass
    db.delete(c); audit(db, a, "connection.deleted", cid, ip(req), name=c.name); db.commit(); return {}


@r.post("/connections/upload")
def upload(req: Request, organization_id: str = Form(), email: str = Form(), name: str = Form("Uploaded mail", max_length=200), connection_id: str = Form(""), file: UploadFile = File(), a=Depends(need("connection.manage")), db=Depends(get_db)):
    """MBOX, EML or ZIP file as a source mailbox. It is stored encrypted and removed with the connection."""
    o = fetch(db, a, M.Organization, organization_id, "Organization"); fn = (file.filename or "").lower()
    if not MAIL_RE.match(email): raise HTTPException(400, "Enter the address that the mails belong to.")
    if not fn.endswith((".mbox", ".eml", ".zip")): raise HTTPException(400, "Use a MBOX, EML or ZIP file. PST files must be converted first, see the manual.")
    data = file.file.read(settings().max_upload_mb * 1048576 + 1)
    if len(data) > settings().max_upload_mb * 1048576: raise HTTPException(413, f"The file is larger than {settings().max_upload_mb} MB.")
    if not data: raise HTTPException(400, "The file is empty.")
    if fn.endswith(".zip") and data[:4] != b"PK\x03\x04" or fn.endswith(".mbox") and data[:5] != b"From ": raise HTTPException(400, "The content does not fit the file type.")
    key = f"uploads/{a.tenant.id}/{uuid.uuid4()}"; storage.put(key, data); f = {"key": key, "email": email.lower(), "name": (file.filename or "")[:200], "size": len(data)}
    if connection_id:
        c = fetch(db, a, C, connection_id, "Connection")
        if c.platform != "archive": raise HTTPException(400, "Files can only be added to a file connection.")
        cr = db.query(M.EncryptedCredential).filter_by(connection_id=c.id).one(); d = decrypt_json(cr.ciphertext)
        if any(x["email"] == f["email"] for x in d["files"]): storage.delete(key); raise HTTPException(409, "There is already a file for this address.")
        cr.ciphertext = encrypt_json({"files": d["files"] + [f]})
    else:
        c = C(tenant_id=a.tenant.id, organization_id=o.id, name=name, platform="archive", auth_mode="upload", details={"access": "read"}); db.add(c); db.flush(); db.add(M.EncryptedCredential(tenant_id=a.tenant.id, connection_id=c.id, ciphertext=encrypt_json({"files": [f]}))); db.flush()
    test(db, c); audit(db, a, "connection.upload", c.id, ip(req), size=len(data)); db.commit(); return js(c, db)


# ----- consent flows -----
@r.get("/connections/{cid}/authorise")
def authorise(cid: str, a=Depends(need("connection.manage")), db=Depends(get_db)):
    c = fetch(db, a, C, cid, "Connection"); d = decrypt_json(db.query(M.EncryptedCredential).filter_by(connection_id=c.id).one().ciphertext)
    st = sign_state({"c": str(c.id), "s": str(a.sess.id)})
    if c.platform == "google" and c.auth_mode == "oauth":
        wr = (c.details or {}).get("access") == "write"
        sc = [s for s, (_, rd, w) in SCOPES.items() if (w if wr else rd) and "admin." not in s]
        return {"url": settings().google_auth_url + "?" + urlencode({"client_id": d["client_id"], "redirect_uri": settings().public_url + "/api/oauth/google/callback", "response_type": "code", "access_type": "offline", "prompt": "consent", "scope": " ".join(sc), "state": st, **({"login_hint": d["admin"]} if d.get("admin") else {})})}
    if c.platform == "microsoft":
        return {"url": f"{settings().ms_login_url}/{d['tenant']}/adminconsent?" + urlencode({"client_id": d["client_id"], "state": st, "redirect_uri": settings().public_url + "/api/oauth/microsoft/callback"})}
    raise HTTPException(400, "This connection needs no consent page.")


def _state(db, a, state):
    try: s = read_state(state)
    except jwt.PyJWTError: raise HTTPException(400, "The link is too old. Start again.")
    if s["s"] != str(a.sess.id): raise HTTPException(403, "The consent was started in another session.")
    if not a.can("connection.manage"): raise HTTPException(403, "You have no permission for this.")
    return fetch(db, a, C, s["c"], "Connection")


@r.get("/oauth/google/callback")
def g_back(req: Request, state: str, code: str = "", error: str = "", a=Depends(actor), db=Depends(get_db)):
    c = _state(db, a, state); cr = db.query(M.EncryptedCredential).filter_by(connection_id=c.id).one(); d = decrypt_json(cr.ciphertext)
    if error or not code: c.last_error = "Google consent was not given."; db.commit(); return RedirectResponse("/connections")
    try: j = httpx.post(settings().google_token_url, data={"code": code, "client_id": d["client_id"], "client_secret": d["client_secret"], "redirect_uri": settings().public_url + "/api/oauth/google/callback", "grant_type": "authorization_code"}, timeout=30).json()
    except (httpx.TransportError, ValueError): j = {}
    if not j.get("refresh_token"): c.status, c.last_error = "error", "Google gave no permanent access. Remove the app in the Google account and authorise again."; db.commit(); return RedirectResponse("/connections")
    d.update(refresh_token=j["refresh_token"], scopes=j.get("scope", "").split())
    if not d["admin"]:
        try: d["admin"] = httpx.get(settings().gmail_api_url + "/gmail/v1/users/me/profile", headers={"Authorization": "Bearer " + j["access_token"]}, timeout=30).json().get("emailAddress", "").lower()
        except (httpx.TransportError, ValueError): pass
    cr.ciphertext, c.status = encrypt_json(d), "new"; test(db, c); audit(db, a, "connection.authorised", c.id, ip(req)); db.commit(); return RedirectResponse("/connections")


@r.get("/oauth/microsoft/callback")
def m_back(req: Request, state: str, admin_consent: str = "", error: str = "", error_description: str = "", a=Depends(actor), db=Depends(get_db)):
    c = _state(db, a, state)
    if error or admin_consent.lower() != "true": c.status, c.last_error = "error", "Admin consent was not given. " + error_description[:300]
    else: test(db, c); audit(db, a, "connection.consent", c.id, ip(req))
    db.commit(); return RedirectResponse("/connections")

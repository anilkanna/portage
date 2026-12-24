import io, json, uuid, pytest, pyotp
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from app import models as M, worker
from app.api.admin import seed_roles
from app.api.deps import PERMS
from app.db import session_for
from app.main import app
from app.security import hash_password
from simulators.app import raw_msg

PW = "Correct-Horse-7-Battery"


def test_secret_reminder(w):
    from datetime import timedelta
    c = w.conn("google", "read", "a@a.example", check=False)
    with session_for(w.t) as db:
        x = db.get(M.ProviderConnection, c); x.details = {**x.details, "secret_expires": (M.now() + timedelta(days=5)).date().isoformat()}
    for _ in range(2):
        with session_for() as db: worker.secrets_end(db)
    n = [x for x in w.q(M.Notification) if "ends in 5 day(s)" in x.title]; assert len(n) == 1


class User:
    def __init__(self, email, pw=PW, code=""):
        self.c = TestClient(app, base_url="http://testserver"); self.r = self.c.post("/api/auth/login", json={"email": email, "password": pw, "code": code}, headers={"x-real-ip": str(uuid.uuid4())}); self.csrf = self.r.json().get("csrf", "") if self.r.status_code == 200 else ""
    def __call__(self, method, url, want=200, **k):
        r = self.c.request(method, "/api" + url, headers={"x-csrf-token": self.csrf}, **k); assert r.status_code == want, (method, url, r.status_code, r.text[:600]); return r.json() if "json" in r.headers.get("content-type", "") else r


@pytest.fixture
def env(w, monkeypatch):
    run = lambda t: lambda args=(), **k: t(*args)
    for t in (worker.directory, worker.scan_mailbox, worker.validate, worker.report): monkeypatch.setattr(t, "apply_async", run(t))
    w.users = {}
    with session_for() as db:
        for k, v in PERMS.items(): db.merge(M.Permission(code=k, description=v))
        db.flush(); seed_roles(db, w.t); db.flush()
        for key, role in (("admin", "Organization Admin"), ("eng", "Migration Engineer"), ("audit", "Read-only Auditor")):
            u = M.User(tenant_id=w.t, email=f"{key}-{uuid.uuid4().hex[:6]}@t.example", name=key, password_hash=hash_password(PW), roles=db.query(M.Role).filter_by(tenant_id=w.t, name=role).all()); db.add(u); w.users[key] = u.email
        s = M.User(email=f"root-{uuid.uuid4().hex[:6]}@t.example", name="root", password_hash=hash_password(PW), is_superadmin=True); db.add(s); w.users["root"] = s.email
    return w


def test_sign_in_rules(env):
    e = env.users["admin"]; assert User(e, "wrong").r.status_code == 401 and User("nobody@t.example").r.status_code == 401
    a = User(e); assert "httponly" in a.r.headers["set-cookie"].lower() and "samesite=lax" in a.r.headers["set-cookie"].lower() and PW not in a.r.text
    assert a.c.post("/api/organizations", json={"name": "x"}).status_code == 403, "a write without the security token must fail"
    assert TestClient(app).get("/api/projects").status_code == 401
    s = a("POST", "/auth/mfa/setup"); a("POST", "/auth/mfa/enable", 400, json={"code": "000000"}); t = pyotp.TOTP(s["secret"]); code = t.now(); a("POST", "/auth/mfa/enable", json={"code": code})
    assert User(e).r.json()["detail"] == "mfa_code_required" and User(e, code=code).r.status_code == 401, "a code works only once"
    root = User(env.users["root"]); root("POST", f"/platform/switch/{env.t}"); me = next(u for u in root("GET", "/users") if u["email"] == e)      # phone lost: another administrator helps
    ch = {"email": e, "name": me["name"], "roles": [x["id"] for x in me["roles"]], "reset_mfa": True}; a("PUT", f"/users/{me['id']}", 400, json=ch); root("PUT", f"/users/{me['id']}", json=ch); a("GET", "/projects", 401); a = User(e); assert a.r.status_code == 200
    a("POST", "/auth/password", 400, json={"current": PW, "new": "short"}); b = User(env.users["eng"]); b("POST", "/auth/password", json={"current": PW, "new": PW + "x"}); assert User(env.users["eng"]).r.status_code == 401
    for _ in range(8): User(env.users["audit"], "bad")
    assert User(env.users["audit"]).r.status_code == 429


def test_roles_and_tenant_borders(env):
    from tests.conftest import World
    root, adm, eng, aud = (User(env.users[k]) for k in ("root", "admin", "eng", "audit")); o = str(env.o)
    aud("POST", "/organizations", 403, json={"name": "x"}); eng("GET", "/audit", 403); eng("GET", "/platform/tenants", 403); adm("GET", "/platform/tenants", 403); aud("GET", "/audit"); eng("POST", "/users", 403, json={"email": "a@b.example", "name": "x", "password": PW})
    b = World.__new__(World); b.c = env.c
    with session_for() as db: t = M.Tenant(name="Other"); db.add(t); db.flush(); x = M.Organization(tenant_id=t.id, name="Secret org"); db.add(x); db.flush(); oid, tid = str(x.id), str(t.id)
    adm("PUT", f"/organizations/{oid}", 404, json={"name": "stolen"}); assert "Secret org" not in json.dumps(adm("GET", "/organizations"))
    adm("POST", f"/platform/switch/{tid}", 403); root("POST", f"/platform/switch/{tid}"); assert "Secret org" in json.dumps(root("GET", "/organizations"))
    # own role: nobody may give more rights than they have
    rid = adm("POST", "/roles", json={"name": "Helper", "permissions": ["project.view", "user.manage", "role.manage"]})["id"]
    adm("POST", "/users", json={"email": f"h{uuid.uuid4().hex[:5]}@t.example", "name": "H", "password": PW, "roles": [rid]}); mail = [u for u in adm("GET", "/users") if u["name"] == "H"][0]["email"]
    h = User(mail); h("GET", "/users", 403); h("POST", "/auth/password", json={"current": PW, "new": PW + "2"}); h("GET", "/users"); h("POST", "/roles", 403, json={"name": "Big", "permissions": ["settings.manage"]})
    admin_role = next(x["id"] for x in adm("GET", "/roles")["roles"] if x["name"] == "Organization Admin"); h("POST", "/users", 403, json={"email": "z@t.example", "name": "Z", "password": PW, "roles": [admin_role]})
    # a user limited to one organization sees only that one
    o2 = adm("POST", "/organizations", json={"name": "Second"})["id"]; r = next(x["id"] for x in adm("GET", "/roles")["roles"] if x["name"] == "Migration Engineer"); m = f"l{uuid.uuid4().hex[:5]}@t.example"
    adm("POST", "/users", json={"email": m, "name": "L", "password": PW, "roles": [r], "organization_id": o2}); l = User(m); l("POST", "/auth/password", json={"current": PW, "new": PW + "2"}); assert [x["id"] for x in l("GET", "/organizations")["items"]] == [o2]
    l("GET", "/connections/guide"); l("POST", "/projects", 404, json={"name": "p", "organization_id": o, "source_platform": "google", "dest_platform": "microsoft"})


def test_whole_project(env):
    w = env; w.seed("google", ["a@a.example", "b@a.example"]); w.seed("microsoft", ["a@n.example", "b@n.example"], "empty"); a = User(w.users["eng"]); o = str(w.o); key = json.dumps(w.c.get("/_sim/service-account").json())
    a("POST", "/connections", 400, json={"organization_id": o, "name": "bad", "platform": "google", "mode": "service_account", "key": "{}"})
    g = a("POST", "/connections", json={"organization_id": o, "name": "G", "platform": "google", "mode": "service_account", "key": key, "admin": "a@a.example"})
    bad = a("POST", "/connections", json={"organization_id": o, "name": "M", "platform": "microsoft", "access": "write", "mode": "secret", "tenant": str(uuid.uuid4()), "client_id": str(uuid.uuid4()), "client_secret": "top-secret-value"})
    assert g["status"] == "connected" and bad["status"] == "error" and bad["error"] and "top-secret-value" not in json.dumps(a("GET", "/connections")) and "PRIVATE KEY" not in json.dumps(a("GET", "/connections"))
    m = a("PUT", f"/connections/{bad['id']}/credential", json={"organization_id": o, "name": "M", "platform": "microsoft", "access": "write", "mode": "secret", "tenant": str(uuid.uuid4()), "client_id": str(uuid.uuid4()), "client_secret": "sim-secret"}); assert m["status"] == "connected", m
    w.c.post("/_sim/set", json={"roles": ["User.Read.All", "Mail.Read"]}); t = a("POST", f"/connections/{m['id']}/test"); assert t["status"] == "incomplete" and any(x["required"] for x in t["missing"]); w.c.post("/_sim/set", json={"roles": ["User.Read.All", "Organization.Read.All", "Group.Read.All", "Reports.Read.All", "MailboxSettings.Read", "Mail.ReadWrite", "Calendars.ReadWrite", "Contacts.ReadWrite", "MailboxItem.ImportExport.All"]}); a("POST", f"/connections/{m['id']}/test")
    P = a("POST", "/projects", json={"name": "Move", "organization_id": o, "source_platform": "google", "dest_platform": "microsoft", "source_connection_id": g["id"], "dest_connection_id": m["id"]}); p = f"/projects/{P['id']}"
    a("POST", p + "/runs", 409, json={"run_type": "full"}); a("POST", p + "/discover"); inv = a("GET", p + "/inventory"); assert inv["total"] >= 2 and all(i["scan"] == "done" for i in inv["items"] if i["kind"] == "user" and i["status"] == "active"); uid = next(i["id"] for i in inv["items"] if i["email"] == "a@a.example"); assert a("GET", f"{p}/inventory/{uid}")["folder_list"]
    # mapping by rule, CSV and XLSX
    a("POST", p + "/mapping/auto", json={"domains": {"a.example": "n.example"}}); mp = a("GET", p + "/mapping"); assert mp["valid"] == 2, mp
    r = a("POST", p + "/mapping/import", files={"file": ("m.csv", "Source Email;Destination Email;Group\na@a.example;b@n.example;Pilot\nb@a.example;b@n.example;\nxx;yy;\n")}); assert r["imported"] == 2 and len(r["errors"]) == 1; assert a("GET", p + "/mapping")["invalid"] == 2; a("POST", p + "/runs", 409, json={"run_type": "full"})
    wb = Workbook(); [wb.active.append(x) for x in (["Source Email", "Destination Email"], ["a@a.example", "a@n.example"], ["b@a.example", "b@n.example"])]; f = io.BytesIO(); wb.save(f); a("POST", p + "/mapping/import", files={"file": ("m.xlsx", f.getvalue())}); assert a("GET", p + "/mapping")["valid"] == 2
    for x in ("csv", "xlsx"): assert a("GET", "/mapping-template." + x).content
    a("GET", p + "/insight"); a("POST", p + "/waves")
    run = a("POST", p + "/runs", json={"run_type": "full"}); a("DELETE", p, 403, json={"name": "Move"}); assert w.drive(uuid.UUID(run["id"])) == "completed_errors"
    a("POST", f"/runs/{run['id']}/state", 409, json={"action": "pause"}); pr = a("GET", p + "/progress"); assert pr; js = a("GET", p + "/jobs"); assert js["total"] == 6; assert a("GET", p + "/logs")
    er = a("GET", p + "/errors"); assert er["total"] == 2 and er["items"][0]["solution"] and er["items"][0]["cause"]; a("POST", p + "/retry", json={}); 
    with session_for(w.t) as db: b = db.query(M.MigrationBatch).filter_by(project_id=uuid.UUID(P["id"])).order_by(M.MigrationBatch.created_at.desc()).first().id
    w.drive(b); a("POST", p + "/validate", json={"sample": 100}); v = a("GET", p + "/validation"); assert v["total"] == 6 and {x["integrity"] for x in v["items"] if x["workload"] != "calendar"} == {"verified"}, v
    for n, k in enumerate(a("GET", p + "/reports")["kinds"]):
        for fm in ("pdf", "xlsx", "csv", "json"):
            if k == "audit": a("POST", p + "/reports", 403, json={"kind": k, "format": fm}); continue
            i = a("POST", p + "/reports", json={"kind": k, "format": fm})["id"]; d = a.c.get(f"/api/reports/{i}/download").content
            assert d.startswith({"pdf": b"%PDF", "xlsx": b"PK"}.get(fm, b"")) and len(d) > 20; fm != "json" or json.loads(d); fm != "xlsx" or load_workbook(io.BytesIO(d))
    for q in ("Why did the migration fail?", "How long will it take?", "Which mailboxes are the largest?", "Give me PowerShell", "Is the cutover ready?", "Write an executive summary"): x = a("POST", p + "/assistant", json={"question": q}); assert x["text"] and x["engine"] == "rules", x
    a("POST", p + "/runs", 409, json={"run_type": "final"}); a("GET", p + "/cutover"); a("PUT", p + "/cutover", json={"domain": "a.example"}); a("POST", p + "/cutover/approve", 403, json={"approve": True}); adm = User(w.users["admin"]); adm("POST", p + "/cutover/approve", 409, json={"approve": True}); adm("POST", p + "/cutover/approve", json={"approve": True, "confirm": True}); a("POST", p + "/runs", json={"run_type": "final", "confirm": True})
    s = a("POST", p + "/schedules", json={"kind": "report", "every_minutes": 60, "params": {"report": "project", "format": "pdf"}}); a("PATCH", f"/schedules/{s['id']}", json={"enabled": False}); a("DELETE", f"/schedules/{s['id']}")
    a("GET", "/dashboard"); a("GET", p + "/timeline"); a("POST", p + "/notes", json={"text": "hello"}); a("GET", "/notifications"); a("GET", p)
    with a.c.websocket_connect(f"/api/ws/projects/{P['id']}", headers={"origin": "http://testserver"}) as s: assert json.loads(s.receive_text())["runs"]
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with a.c.websocket_connect(f"/api/ws/projects/{P['id']}", headers={"origin": "http://evil.example"}) as s: s.receive_text()
    adm("DELETE", p, 400, json={"name": "wrong"}); adm("DELETE", p, 409, json={"name": "Move"}); logs = adm("GET", "/audit?limit=200"); assert {"run.created", "cutover.approved", "connection.created"} <= {l["action"] for l in logs["items"]} and "sim-secret" not in json.dumps(logs)


def test_upload_and_limits(env):
    w = env; a = User(w.users["admin"]); o = str(w.o); up = lambda n, d, want=200, **k: a("POST", "/connections/upload", want, data={"organization_id": o, "email": "u@x.example", **k}, files={"file": (n, d)})
    up("mail.pst", b"!BDN", 400); up("x.zip", b"nope", 400); c = up("x.eml", raw_msg(1)); assert c["status"] == "connected"; a("DELETE", f"/connections/{c['id']}")
    a("POST", "/webhooks", 422, json={"url": "http://x.example"})
    for u in ("https://127.0.0.1/x", "https://169.254.169.254/latest", "https://10.0.0.5/"): a("POST", "/webhooks", 400, json={"url": u})
    a("POST", "/connections", 400, json={"organization_id": o, "name": "i", "platform": "imap", "mode": "app_password", "access": "write", "host": "h", "accounts": "a@b.example,x"})
    i = a("POST", "/connections", json={"organization_id": o, "name": "i", "platform": "imap", "mode": "app_password", "host": "127.0.0.1", "accounts": "a@b.example,x"}); assert i["status"] == "error"
    a("PUT", "/settings", json={"branding": {"name": "ACME", "color": "#112233"}, "require_mfa": True, "ai_external": False, "retention_days": 30}); a("GET", "/projects", 403); assert a("GET", "/auth/me")["mfa_required"]
    with session_for(w.t) as db: db.query(M.Tenant).filter_by(id=w.t).update({"require_mfa": False})
    a("POST", "/settings/image/logo", 400, files={"file": ("a.svg", b"<svg onload=alert(1)>")}); u = a("POST", "/settings/image/logo", files={"file": ("a.png", b"\x89PNG\r\n\x1a\n123")})["url"]; assert a.c.get(u).content.startswith(b"\x89PNG")
    h = a.c.get("/api/health"); assert h.status_code == 200 and h.json(); assert a.c.get("/metrics").status_code in (401, 403, 404)


def test_mailbox_limit_of_the_plan(env):
    w = env; w.seed("google", ["a@a.example", "b@a.example"], "empty"); w.seed("microsoft", ["a@n.example", "b@n.example"], "empty"); pid = w.project("google", "microsoft", w.conn("google", "read", "a@a.example"), w.conn("microsoft", "write"), {"a@a.example": "a@n.example", "b@a.example": "b@n.example"})
    with session_for() as db: db.query(M.Subscription).filter_by(tenant_id=w.t).update({"mailbox_limit": 1})
    a = User(w.users["admin"])
    with session_for(w.t) as db:
        from app.engine import mapping; mapping.revalidate(db, db.get(M.MigrationProject, pid))
    a("POST", f"/projects/{pid}/runs", 402, json={"run_type": "full"})

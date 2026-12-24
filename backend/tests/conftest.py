import base64, os, subprocess, sys, time, uuid
from concurrent.futures import ThreadPoolExecutor
import httpx, pytest
SIM = "http://127.0.0.1:9000"
for k, v in {"GOOGLE_TOKEN_URL": "/google/token", "GOOGLE_API_URL": "/google", "GMAIL_API_URL": "/google", "PEOPLE_API_URL": "/google/people", "ADMIN_API_URL": "/google", "MS_LOGIN_URL": "/ms", "GRAPH_URL": "/graph/v1.0"}.items(): os.environ["PORTAGE_" + k] = SIM + v
os.environ.setdefault("PORTAGE_SECRET_KEY", base64.urlsafe_b64encode(b"t" * 32).decode()); os.environ["PORTAGE_LOCAL_STORAGE"] = "/tmp/objects"; os.environ["PORTAGE_STALE_SECONDS"] = "30"; os.environ["PORTAGE_SIM_RATE_SCALE"] = "1000"
from app import models as M, worker                      # noqa: E402
from app.db import session_for                          # noqa: E402
from app.engine import discovery, dispatcher, mapping, runner, validation  # noqa: E402
from app.providers import http as H                     # noqa: E402
from app.security import encrypt_json                   # noqa: E402

H.Api._sleep = staticmethod(lambda attempt, wait: time.sleep(0.02))        # the retry logic stays, only the waiting is short
for t in (worker.deliver, worker.tick, worker.directory, worker.scan_mailbox, worker.validate, worker.report): t.apply_async = lambda *a, **k: None


@pytest.fixture(scope="session", autouse=True)
def sim():
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "simulators.app:app", "--port", "9000", "--log-level", "warning"])
    for _ in range(100):
        try: httpx.get(SIM + "/_sim/stats"); break
        except httpx.TransportError: time.sleep(.1)
    yield; p.kill()


class World:
    """Small helper to build projects against the stand-in providers."""
    def __init__(self):
        self.c = httpx.Client(base_url=SIM, timeout=60); self.c.post("/_sim/reset")
        with session_for() as db:
            t = M.Tenant(name="T " + uuid.uuid4().hex[:6]); db.add(t); db.flush(); db.add(M.Subscription(tenant_id=t.id, plan="unlimited", mailbox_limit=10**6)); o = M.Organization(tenant_id=t.id, name="O"); db.add(o); db.flush(); self.t, self.o = t.id, o.id

    def seed(self, platform, names, kind="rich", **k): self.c.post("/_sim/seed", json={"platform": platform, "mailboxes": names, "kind": kind, **k}).raise_for_status()
    def faults(self, **k): self.c.post("/_sim/faults", json=k)
    def stats(self): return self.c.get("/_sim/stats").json()
    def dump(self, m): return self.c.get("/_sim/dump/" + m).json()
    def mutate(self, m, **k): self.c.post("/_sim/mutate", json={"mailbox": m, **k}).raise_for_status()

    def conn(self, platform, access, admin="", data=None, check=True):
        d = data or ({"mode": "service_account", "admin": admin, "key": self.c.get("/_sim/service-account").json()} if platform == "google" else {"tenant": "sim", "client_id": str(uuid.uuid4()), "client_secret": "sim-secret"})
        with session_for(self.t) as db:
            c = M.ProviderConnection(tenant_id=self.t, organization_id=self.o, name=platform, platform=platform, auth_mode="x", details={"access": access}); db.add(c); db.flush(); db.add(M.EncryptedCredential(tenant_id=self.t, connection_id=c.id, ciphertext=encrypt_json(d))); db.flush()
            if check: discovery.check_connection(db, c); assert c.status == "connected", c.missing
            return c.id

    def project(self, sp, dp, src, dst, maps, workloads=("mail", "calendar", "contacts"), discover=True, **config):
        with session_for(self.t) as db:
            p = M.MigrationProject(tenant_id=self.t, organization_id=self.o, name="P", source_platform=sp, dest_platform=dp, source_connection_id=src, dest_connection_id=dst, config={"retry_scale": 0.001, **config}); db.add(p); db.flush()
            for w in workloads: db.add(M.MigrationWorkload(tenant_id=self.t, project_id=p.id, kind=w))
            for s, d in maps.items(): db.add(M.UserMapping(tenant_id=self.t, project_id=p.id, source_email=s, dest_email=d))
            pid = p.id
        if discover:
            for i in discovery.directory(self.t, pid): discovery.scan(self.t, i)
        return pid

    def start(self, pid, run_type="full", filters=None, options=None, workloads=None):
        with session_for(self.t) as db:
            p = db.get(M.MigrationProject, pid); mapping.revalidate(db, p); assert not mapping.blocking(db, p), mapping.blocking(db, p)
            return dispatcher.create_batch(db, p, name=run_type, run_type=run_type, mappings=db.query(M.UserMapping).filter_by(project_id=pid, excluded=False).all(), workloads=workloads or [w.kind for w in p.workloads], filters=filters, options=options).id

    def drive(self, bid, limit=60, parallel=4):
        end = time.time() + limit
        with ThreadPoolExecutor(parallel) as ex:
            while time.time() < end:
                fs = []; dispatcher.tick(lambda t, j: fs.append(ex.submit(runner.run_job, t, j))); [f.result() for f in fs]
                with session_for(self.t) as db:
                    st = db.get(M.MigrationBatch, bid).status
                    if st not in ("running", "scheduled"): return st
                    db.query(M.MigrationJob).filter_by(batch_id=bid, status="pending").update({"not_before": None})
                if not fs: time.sleep(.1)
        raise AssertionError("run did not finish")

    def run(self, pid, *a, **k): return self.drive(self.start(pid, *a, **k))

    def validate(self, pid, sample=500):
        with session_for(self.t) as db:
            js = db.query(M.MigrationJob.mapping_id, M.MigrationJob.workload).filter_by(project_id=pid).distinct().all(); vs = [M.ValidationResult(tenant_id=self.t, project_id=pid, mapping_id=m, workload=w) for m, w in js]; db.add_all(vs); db.flush(); ids = [v.id for v in vs]
        for i in ids: validation.validate(self.t, i, sample)
        with session_for(self.t) as db: return {v.workload: v for v in db.query(M.ValidationResult).filter(M.ValidationResult.id.in_(ids))}

    def q(self, model, **f):
        with session_for(self.t) as db: return db.query(model).filter_by(**f).all()


@pytest.fixture
def w(): return World()


def pytest_collection_modifyitems(items):
    """SHARD=1/3 runs every third test, so a slow file can run in several containers at the same time."""
    s = os.environ.get("SHARD")
    if s: k, n = map(int, s.split("/")); items[:] = items[k - 1::n]

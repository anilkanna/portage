import threading, time, pytest
from collections import Counter
from datetime import timedelta
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from app import models as M
from app.db import session_for
from app.engine import dispatcher, runner
from app.providers.errors import ProviderError
from app.worker import retry_failed
from tests.test_flows import pair, problems

DIRS = [("google", "microsoft"), ("microsoft", "google"), ("google", "google"), ("microsoft", "microsoft")]


def same(w, maps, workload_counts=("messages", "events", "contacts")):
    for s, d in maps.items():
        a, b = w.dump(s), w.dump(d)
        assert Counter(m["subject"] for m in a["messages"]) == Counter(m["subject"] for m in b["messages"])


@pytest.mark.parametrize("sp,dp", DIRS)
def test_faults_do_not_lose_or_double(w, sp, dp):
    """Throttling, server errors and lost answers at the same time."""
    src, dst, maps = pair(w, sp, dp); pid = w.project(sp, dp, src, dst, maps, ("mail", "contacts"))
    w.faults(throttle=.1, error=.08, lost_answer=.15); st = w.run(pid); w.faults()
    assert st == "completed", problems(w)
    same(w, maps); s = w.stats(); assert s["throttled"] + s["errors"] >= 4   # chance decides how many of each kind
    for s, d in maps.items(): assert len(w.dump(s)["contacts"]) == len(w.dump(d)["contacts"])


@pytest.mark.parametrize("sp,dp", DIRS)
def test_lost_answers_with_twins_and_missing_ids(w, sp, dp):
    """Double copies in two folders and messages without Message-ID stay exactly as they are, each in its own folder."""
    src, dst, maps = pair(w, sp, dp, "twins", ("a",), messages=10); pid = w.project(sp, dp, src, dst, maps, ("mail",))
    w.faults(lost_answer=.45); st = w.run(pid); w.faults(); (s, d), = maps.items()
    assert st == "completed", problems(w)
    place = lambda m: (m["subject"], m["where"][0] if isinstance(m["where"], list) else m["where"])
    a, b = (Counter(place(m) for m in w.dump(x)["messages"]) for x in (s, d)); assert a == b and len(a) == 20
    assert w.validate(pid)["mail"].integrity == "verified"


@pytest.mark.parametrize("sp,dp", DIRS)
def test_older_backup_does_not_copy_twice(w, sp, dp):
    """The database is older than the copies: the platform has forgotten them, the destination has them."""
    src, dst, maps = pair(w, sp, dp, "rich", ("a",)); pid = w.project(sp, dp, src, dst, maps); w.run(pid); (d,) = maps.values()
    n = lambda: {k: len(w.dump(d)[k]) for k in ("messages", "events", "contacts")}
    before = n(); done = len(w.q(M.ItemMapping, project_id=pid))
    with session_for(w.t) as db:
        for T in (M.MigrationError, M.ItemMapping, M.MigrationItem): db.query(T).filter(T.project_id == pid).delete()
        db.query(M.SyncCheckpoint).delete()
        p = db.get(M.MigrationProject, pid); p.config = {**p.config, "recheck": True}
    w.run(pid); assert n() == before and len(w.q(M.ItemMapping, project_id=pid)) == done; same(w, maps)


@pytest.mark.parametrize("sp,dp", DIRS)
def test_worker_dies_in_the_middle(w, sp, dp, monkeypatch):
    src, dst, maps = pair(w, sp, dp, "plain", ("a",), messages=60); pid = w.project(sp, dp, src, dst, maps, ("mail",)); bid = w.start(pid)
    real, n = runner.Run.commit, {"c": 0}
    class Dead(BaseException): pass
    def commit(self, **v):          # items are already in the destination, the worker dies before it can store this
        if "migrated" in v: n["c"] += 1
        if "migrated" in v and n["c"] == 2: self.db.rollback(); raise Dead()
        return real(self, **v)
    monkeypatch.setattr(runner.Run, "commit", commit); got = []
    dispatcher.tick(lambda t, j: got.append((t, j)))
    with pytest.raises(Dead): runner.run_job(*got[0])
    monkeypatch.setattr(runner.Run, "commit", real); (d,) = maps.values()
    assert len(w.dump(d)["messages"]) == 40 and len(w.q(M.ItemMapping, project_id=pid)) == 20 and len(w.q(M.MigrationItem, project_id=pid, state="writing")) == 20
    with session_for(w.t) as db: db.query(M.MigrationJob).filter_by(batch_id=bid).update({"heartbeat_at": M.now() - timedelta(minutes=5)})
    assert w.drive(bid) == "completed"; same(w, maps); assert len(w.dump(d)["messages"]) == 60
    assert w.validate(pid)["mail"].integrity == "verified"


def test_two_workers_cannot_own_one_job(w):
    src, dst, maps = pair(w, "google", "google", "plain", ("a",), messages=30); pid = w.project("google", "google", src, dst, maps, ("mail",)); w.start(pid); got = []
    dispatcher.tick(lambda t, j: got.append((t, j))); rs = []
    ts = [threading.Thread(target=lambda: rs.append(runner.run_job(*got[0]))) for _ in range(4)]; [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(rs) == ["completed"] + ["not claimed"] * 3; same(w, maps)


def test_lost_lease_stops_the_old_worker(w):
    src, dst, maps = pair(w, "google", "google", "plain", ("a",), messages=5); pid = w.project("google", "google", src, dst, maps, ("mail",)); w.start(pid); got = []
    dispatcher.tick(lambda t, j: got.append((t, j))); t, j = got[0]; tok = runner.claim(t, j)
    with session_for(t) as db:
        r = runner.Run(db, t, j, tok)
        with session_for(t) as o: o.query(M.MigrationJob).filter_by(id=j).update({"lease_token": None, "status": "pending"})
        with pytest.raises(runner.LeaseLost): r.commit(phase="x")
        r.close()


def test_pause_resume_cancel(w):
    src, dst, maps = pair(w, "google", "microsoft", "plain", ("a",), messages=300); pid = w.project("google", "microsoft", src, dst, maps, ("mail",)); bid = w.start(pid); (d,) = maps.values()
    def later(s):
        while not w.dump(d)["messages"]: time.sleep(.02)
        with session_for(w.t) as db: db.get(M.MigrationBatch, bid).status = s
    t = threading.Thread(target=later, args=("paused",)); t.start(); assert w.drive(bid) == "paused"; t.join(); n = len(w.dump(d)["messages"]); assert 0 < n < 300
    with session_for(w.t) as db: db.get(M.MigrationBatch, bid).status = "running"
    assert w.drive(bid) == "completed" and len(w.dump(d)["messages"]) == 300


def test_expired_sign_in_is_reported_and_can_continue(w):
    src, dst, maps = pair(w, "google", "microsoft", names=("a",)); pid = w.project("google", "microsoft", src, dst, maps, ("mail",))
    w.faults(revoked=True); st = w.run(pid); assert st == "completed_errors"
    e = w.q(M.MigrationError, resolved=False); assert len(e) == 1 and e[0].code == "auth_failure" and "secret" not in e[0].description
    w.faults()
    with session_for(w.t) as db: n, b = retry_failed(db, db.get(M.MigrationProject, pid)); bid = b.id
    assert w.drive(bid) == "completed" and not problems(w); same(w, maps)


def test_token_expires_during_the_run(w):
    src, dst, maps = pair(w, "microsoft", "google", "plain", ("a",), messages=200); pid = w.project("microsoft", "google", src, dst, maps, ("mail",)); w.faults(token_life=1)
    assert w.run(pid) == "completed", problems(w); w.faults(); same(w, maps)


def test_one_blocked_mailbox_does_not_stop_the_others(w):
    src, dst, maps = pair(w, "google", "microsoft", "plain", ("a", "b", "c"), messages=5); pid = w.project("google", "microsoft", src, dst, maps, ("mail",))
    w.faults(deny=["b@n.example"]); assert w.run(pid) == "completed_errors"
    assert len(w.dump("a@n.example")["messages"]) == len(w.dump("c@n.example")["messages"]) == 5 and not w.dump("b@n.example")["messages"]
    assert {x[1] for x in problems(w)} == {"insufficient_permissions"}


def test_tenants_are_separated(w):
    from tests.conftest import World
    a, b = w, World.__new__(World); World.__init__(b)
    with session_for(a.t) as db:
        assert db.query(M.Organization).filter_by(id=b.o).count() == 0 and db.query(M.Tenant).count() == 1
        assert db.execute(text("update organizations set name='x' where id=:i"), {"i": b.o}).rowcount == 0
        with pytest.raises(DBAPIError): db.execute(text("insert into organizations (id, tenant_id, name, created_at) values (gen_random_uuid(), :t, 'x', now())"), {"t": b.t})
        db.rollback()
    with session_for("") as db: assert db.query(M.Organization).count() == 0


def test_audit_log_cannot_be_changed(w):
    with session_for(w.t) as db: db.add(M.AuditLog(tenant_id=w.t, action="x"))
    for q in ("update audit_logs set action='y'", "delete from audit_logs"):
        with session_for(w.t) as db:
            with pytest.raises(DBAPIError): db.execute(text(q))
            db.rollback()

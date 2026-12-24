import io, zipfile, mailbox as MB, pytest, tempfile
from collections import Counter
from app import models as M
from simulators.app import raw_msg

GA, GB = "a@a.example", "b@a.example"
DOM = {"google": ("a.example", "g.example"), "microsoft": ("m.example", "n.example")}


def pair(w, sp, dp, kind="rich", names=("a", "b"), **k):
    s, d = DOM[sp][0], DOM[dp][1]
    w.seed(sp, [f"{n}@{s}" for n in names], kind, **k); w.seed(dp, [f"{n}@{d}" for n in names], "empty")
    maps = {f"{n}@{s}": f"{n}@{d}" for n in names}
    return w.conn(sp, "read", f"a@{s}"), w.conn(dp, "write", f"a@{d}"), maps


def problems(w):
    return [(e.workload, e.code, e.description, e.source_item) for e in w.q(M.MigrationError, resolved=False)]


@pytest.mark.parametrize("sp,dp", [("google", "microsoft"), ("microsoft", "google"), ("google", "google"), ("microsoft", "microsoft")])
def test_direction(w, sp, dp):
    src, dst, maps = pair(w, sp, dp); s, d = list(maps.items())[0]
    before = w.dump(s)
    pid = w.project(sp, dp, src, dst, maps); st = w.run(pid); errs = problems(w)
    # Google source has one event that Microsoft cannot store: it has to be reported, not dropped
    odd = [e for e in errs if e[1] == "unsupported_message"]
    if (sp, dp) == ("google", "microsoft"): assert st == "completed_errors" and len(odd) == 2 and len(errs) == 2, errs
    else: assert st == "completed" and not errs, errs
    a, b = w.dump(s), w.dump(d)
    assert a == before, "the source was changed"
    assert len(b["messages"]) == len(a["messages"]) == 14
    assert Counter(m["subject"] for m in a["messages"]) == Counter(m["subject"] for m in b["messages"])
    assert all(abs(x - y) < 2 for x, y in zip(sorted(m["ts"] for m in a["messages"]), sorted(m["ts"] for m in b["messages"]))), "dates were lost"
    where = {m["subject"]: m["where"] for m in b["messages"]}; name = "Message 9"
    if dp == "microsoft":
        assert where[name] == "Projects/2024/Alpha" and where["Message 4"] == "Sent Items" and where["Message 5"] == "Drafts" and where["Message 6"] == "Deleted Items" and where["Message 7"] == "Junk Email" and where["Message 8"] == "Archive"
        x = {m["subject"]: m for m in b["messages"]}; assert not x["Message 2"]["isRead"] and x["Message 2"]["flag"] == "flagged" and x["Message 1"]["isRead"] and x["Message 5"]["isDraft"] and not x["Message 1"]["isDraft"]
        assert "Finance" in x["Message 9"]["categories"]
    else:
        assert "Projects/2024/Alpha" in where[name] and "SENT" in where["Message 4"] and "DRAFT" in where["Message 5"] and "TRASH" in where["Message 6"] and "SPAM" in where["Message 7"] and not {"INBOX", "TRASH"} & set(where["Message 8"])
        assert {"UNREAD", "STARRED", "INBOX"} <= set(where["Message 2"]) and "UNREAD" not in where["Message 1"] and any("Finance" in l for l in where[name])
    assert len(b["contacts"]) == len(a["contacts"]) and w.stats()["invites"] == 0
    tit = lambda e: e.get("summary", e.get("subject")); want = {tit(e) for e in a["events"] if not e.get("recurringEventId")} - ({"Twice a month"} if dp == "microsoft" else set())
    assert want <= {tit(e) for e in b["events"]}
    v = w.validate(pid)
    for k, r in v.items():
        assert r.status == "done", r.details
        assert r.mismatch_count == 0 and r.missing_count == 0, (k, r.details)
        assert r.integrity == ("incomplete" if k == "calendar" and odd else "verified"), (k, r.integrity, r.details)
    # A second run copies nothing again
    n = len(b["messages"]), len(b["events"]), len(b["contacts"]); w.run(pid, "incremental"); b2 = w.dump(d)
    assert (len(b2["messages"]), len(b2["events"]), len(b2["contacts"])) == n


@pytest.mark.parametrize("sp,dp", [("google", "microsoft"), ("microsoft", "google"), ("google", "google"), ("microsoft", "microsoft")])
def test_changes_between_runs(w, sp, dp):
    src, dst, maps = pair(w, sp, dp, names=("a",)); (s, d), = maps.items()
    pid = w.project(sp, dp, src, dst, maps); w.run(pid); n = len(w.dump(d)["messages"])
    w.mutate(s, add="Brand new", read="Message 2", delete="Message 1", move="Message 10", event=["Dentist", "Dentist later"])
    w.run(pid, "incremental"); b = w.dump(d); x = {m["subject"]: m for m in b["messages"]}
    assert len(b["messages"]) == n + 1 and "Brand new" in x and "Message 1" in x, "new mail must arrive and nothing may be deleted in the destination"
    if dp == "microsoft": assert x["Message 2"]["isRead"] and not x["Brand new"]["isRead"] and x["Message 10"]["where"] != "Inbox"
    else: assert "UNREAD" not in x["Message 2"]["where"] and "UNREAD" in x["Brand new"]["where"] and "INBOX" not in x["Message 10"]["where"]
    t = [e.get("summary", e.get("subject")) for e in b["events"]]; assert "Dentist later" in t and "Dentist" not in t
    assert any(i.source_deleted for i in w.q(M.MigrationItem, workload="mail"))
    # The provider forgot the history: full comparison, still no copy twice
    w.mutate(s, add="After gap", expire_history=True); w.run(pid, "incremental"); b = w.dump(d)
    assert len(b["messages"]) == n + 2 and sum(m["subject"] == "After gap" for m in b["messages"]) == 1


def test_empty_and_large_mailbox(w):
    w.seed("google", ["a@a.example"], "empty"); w.seed("google", ["b@a.example"], "plain", messages=1200); w.seed("microsoft", ["a@n.example", "b@n.example"], "empty")
    pid = w.project("google", "microsoft", w.conn("google", "read", GA), w.conn("microsoft", "write"), {GA: "a@n.example", GB: "b@n.example"}, ("mail",))
    assert w.run(pid) == "completed" and len(w.dump("b@n.example")["messages"]) == 1200 and not w.dump("a@n.example")["messages"]
    v = w.q(M.MigrationJob); assert sorted(j.migrated for j in v) == [0, 1200]


def test_filters_pilot_and_rerun(w):
    src, dst, maps = pair(w, "google", "microsoft", names=("a",))
    pid = w.project("google", "microsoft", src, dst, maps, ("mail",)); d = maps[GA]
    assert w.run(pid, "pilot", options={"item_limit": 3}) == "completed" and len(w.dump(d)["messages"]) == 3
    w.run(pid, filters={"exclude_junk": True, "exclude_trash": True}); x = {m["subject"] for m in w.dump(d)["messages"]}
    assert "Message 7" not in x and "Message 6" not in x and len(w.dump(d)["messages"]) == 12
    assert {i.reason for i in w.q(M.MigrationItem, state="skipped")} and all(i.reason for i in w.q(M.MigrationItem, state="skipped")), "every skipped message needs a reason"
    w.run(pid); assert len(w.dump(d)["messages"]) == 14


def test_mbox_archive_upload(w):
    w.seed("google", ["a@g.example"], "empty")
    f = tempfile.mktemp(suffix=".mbox"); mb = MB.mbox(f); [mb.add(raw_msg(i, "Ärchiv %d" % i)) for i in range(30)]; mb.close()
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as o: o.write(f, "old/user@x.example.mbox"); o.writestr("old/one.eml", raw_msg(99, "Single"))
    from app import storage
    key = f"{w.t}/uploads/test.zip"; storage.put(key, z.getvalue())
    src = w.conn("archive", "read", data={"files": [{"key": key, "name": "test.zip", "email": "user@x.example", "size": 1}]}, check=False)
    from app.db import session_for
    from app.engine import discovery
    with session_for(w.t) as db: c = db.get(M.ProviderConnection, src); discovery.check_connection(db, c); assert c.status == "connected", c.missing
    with session_for(w.t) as db:
        from app.providers.registry import build
        us = build(db, db.get(M.ProviderConnection, src)).discover_users()
    pid = w.project("archive", "google", src, w.conn("google", "write", "a@g.example"), {us[0]["email"]: "a@g.example"}, ("mail",))
    assert w.run(pid) == "completed", problems(w)
    assert len(w.dump("a@g.example")["messages"]) == 31

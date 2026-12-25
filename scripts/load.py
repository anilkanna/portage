"""Load test through the public interface against the test stack:  scripts/load.sh 1 100 1000
For every size: seeds stand-in mailboxes, runs discovery, mapping, a full mail run and counts every message in the destination."""
import json, os, statistics as st, sys, time
import httpx
B, SIM, PER = os.environ.get("BASE", "http://proxy:8080") + "/api", "http://sim:9000", int(os.environ.get("MESSAGES", "5"))
c = httpx.Client(timeout=300); s = httpx.Client(timeout=600)


def api(m, p, b=None, **k):
    r = c.request(m, B + p, json=b, **k)
    if r.status_code >= 400: sys.exit(f"{m} {p}: {r.status_code} {r.text[:300]}")
    return r.json()


me = api("POST", "/auth/login", {"email": os.environ["ADMIN_EMAIL"], "password": os.environ["NEW_PW"], "code": ""}); c.headers["X-CSRF-Token"] = me["csrf"]
key = s.get(SIM + "/_sim/service-account").json()


def wait(f, limit=1500, every=1.0):
    t = time.time()
    while time.time() - t < limit:
        try:
            if (x := f()) is not None: return x
        except httpx.TransportError:      # the crash test of the desktop version stops the engine on purpose
            if not os.environ.get("CRASH"): raise
        time.sleep(every)
    sys.exit("time limit reached")


for n in map(int, sys.argv[1:]):
    s.post(SIM + "/_sim/reset", json={}); a, b = "src.example", "dst.example"
    for pl, d, k in (("google", a, PER), ("microsoft", b, 0)): s.post(SIM + "/_sim/seed", json={"platform": pl, "count": n, "domain": d, "prefix": "u", "messages": k, "kind": "plain", "size": 2000}).raise_for_status()
    tag = f"{n}-{int(time.time())}"; org = api("POST", "/organizations", {"name": "Load " + tag, "domain": a})["id"]
    base = {"organization_id": org, "host": "", "port": 993}
    src = api("POST", "/connections", {**base, "name": "G" + tag, "platform": "google", "mode": "service_account", "access": "read", "admin": f"u00000@{a}", "key": json.dumps(key)})
    dst = api("POST", "/connections", {**base, "name": "M" + tag, "platform": "microsoft", "mode": "secret", "access": "write", "tenant": b, "client_id": "11111111-2222-3333-4444-555555555555", "client_secret": "sim-secret"})
    assert src["status"] == dst["status"] == "connected", (src, dst)
    p = api("POST", "/projects", {"name": "Load " + tag, "organization_id": org, "source_platform": "google", "dest_platform": "microsoft", "source_connection_id": src["id"], "dest_connection_id": dst["id"], "workloads": ["mail"], "config": {"concurrency": 500}})["id"]
    t0 = time.time(); api("POST", f"/projects/{p}/discover", {})
    def found():
        i = api("GET", f"/projects/{p}/inventory?limit=1"); return i if i["total"] >= n and i["destination"] >= n and i["summary"]["messages"] >= n * PER and not i["scan"].get("pending", 0) + i["scan"].get("scanning", 0) else None
    found_ = wait(found); t1 = time.time()
    api("POST", f"/projects/{p}/mapping/auto", {"domains": {a: b}, "match": [], "overwrite": True}); t2 = time.time()
    m = api("GET", f"/projects/{p}/mapping?limit=1"); assert m["valid"] == n and not m["blocking"], m["blocking"]
    run = api("POST", f"/projects/{p}/runs", {"run_type": "full", "name": "", "workloads": ["mail"], "filters": {}}); t3 = time.time(); lat, peak = [], 0
    def finished():
        global peak
        x = time.time(); g = api("GET", f"/projects/{p}/progress"); lat.append(time.time() - x); peak = max(peak, g["speed"]["items_per_second"])
        r = next(r for r in api("GET", f"/projects/{p}/runs") if r["id"] == run["id"]); return r if r["status"] not in ("running", "scheduled") else None
    r = wait(finished, every=.5 if n < 1000 else 3); t4 = time.time(); v = s.get(SIM + "/_sim/stats").json(); want = n * PER
    x = {"mailboxes": n, "messages": want, "discovery_s": round(t1 - t0, 1), "mapping_s": round(t2 - t1, 1), "start_s": round(t3 - t2, 1), "copy_s": round(t4 - t3, 1), "messages_per_s": round(want / (t4 - t3), 1), "mailboxes_per_min": round(n / (t4 - t3) * 60),
         "state": r["status"], "copied": r["migrated"], "failed_jobs": r["jobs"].get("failed", 0), "messages_in_all_mailboxes": v["messages"], "exactly_once": v["messages"] == 2 * want and r["migrated"] == want,
         "progress_ms_median": round(st.median(lat) * 1000), "progress_ms_max": round(max(lat) * 1000)}
    print(json.dumps(x), flush=True)

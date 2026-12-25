"""The engine is killed in the middle of a copy (like a power cut) and started again. Every message must arrive exactly once.
Runs inside the test container, see crash.sh. PARTS and DATA are folders."""
import json, os, pathlib, subprocess, sys, threading, time
P, D = os.environ["PARTS"], os.environ["DATA"]; py = P + "/python/bin/python3"; port = "8197"; W = os.environ.get("WIN")      # WIN = folder with the Windows parts, started with wine


def start():
    exe, pg, cwd = (["wine", f"Z:{W}/python/python.exe"], f"Z:{W}/pg/bin", W + "/engine") if W else ([py], P + "/pg/bin", P + "/engine")
    p = subprocess.Popen([*exe, "-m", "app.desktop", "--data", D, "--pg", pg, "--port", port, "--public", "http://localhost:" + port], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
    for l in p.stdout:
        if not l.startswith("@@"): continue
        m = json.loads(l[2:])
        if m.get("state") == "need_admin": p.stdin.write(json.dumps({"email": os.environ["ADMIN_EMAIL"], "password": os.environ["NEW_PW"]}) + "\n"); p.stdin.flush()
        if m.get("state") == "failed": sys.exit(str(m))
        if m.get("state") == "ready": break
    p.busy = False
    def read():
        for l in p.stdout: p.busy = json.loads(l[2:]).get("busy", p.busy) if l.startswith("@@") else p.busy
    threading.Thread(target=read, daemon=True).start(); return p


sim = subprocess.Popen([py, "-B", "-m", "uvicorn", "simulators.app:app", "--host", "0.0.0.0", "--port", "9000", "--log-level", "warning"], cwd="/srv"); time.sleep(2)
e = start(); load = subprocess.Popen([py, "-B", "/load.py", os.environ.get("BOXES", "300")], env={**os.environ, "CRASH": "1", "BASE": "http://127.0.0.1:" + port})
for k in range(int(os.environ.get("KILLS", "2"))):
    t = time.time()
    while not e.busy and time.time() - t < 60: time.sleep(.2)
    time.sleep(5); hard = k % 2; print("kill", "engine and database" if hard else "engine only", flush=True); e.kill(); e.wait()
    if hard: subprocess.run(["kill", "-9", pathlib.Path(D, "database", "postmaster.pid").read_text().split()[0]]); time.sleep(1)
    t = time.time(); e = start(); print("ready again after", round(time.time() - t, 1), "s", flush=True)
r = load.wait(); e.stdin.close(); e.wait(60); sim.kill(); sys.exit(r)

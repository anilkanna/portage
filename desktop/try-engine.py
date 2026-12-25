"""Test helper: runs the desktop engine without a window. python3 desktop/try-engine.py PARTS DATA PORT [seconds]"""
import json, os, subprocess, sys, time
parts, data, port = sys.argv[1:4]; pw = "Correct-Horse-7-Battery"
exe = next(p for p in (parts + "/python/bin/python3", parts + "/python/python.exe") if os.path.exists(p)); t = time.time()
p = subprocess.Popen([exe, "-m", "app.desktop", "--data", data, "--pg", parts + "/pg/bin", "--port", port, "--public", f"http://localhost:{port}"], cwd=parts + "/engine", stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
for l in p.stdout:
    if not l.startswith("@@"): continue
    m = json.loads(l[2:]); print(round(time.time() - t, 1), m, flush=True)
    if m.get("state") == "need_admin": p.stdin.write(json.dumps({"email": "admin@portage.example", "password": pw}) + "\n"); p.stdin.flush()
    if m.get("state") == "ready":
        import urllib.request as u
        print(u.urlopen(f"http://127.0.0.1:{port}/api/health").read(), flush=True)
        r = u.urlopen(u.Request(f"http://127.0.0.1:{port}/api/auth/login", json.dumps({"email": "admin@portage.example", "password": pw}).encode(), {"Content-Type": "application/json"})); print("sign-in", r.status, json.load(r).get("must_change_password"), flush=True)
        time.sleep(float(sys.argv[4]) if len(sys.argv) > 4 else 7); t = time.time(); p.stdin.close()
    if m.get("state") in ("failed", "stopped"): break
print("exit", p.wait(20))

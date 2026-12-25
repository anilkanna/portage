"""Desktop version: starts the own database, the engine and the API in one go.   python -m app.desktop --data DIR --pg DIR --port N --public URL

Talks with the window over standard input and output, one JSON object per line that starts with @@.
When the window closes (or crashes) standard input ends, and everything stops in order."""
import argparse, base64, json, os, pathlib, secrets, shutil, signal, socket, subprocess, sys, threading, time

out = sys.stdout


def say(**k): out.write("@@" + json.dumps(k) + "\n"); out.flush()


def free_port():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


class Database:
    def __init__(self, bindir, data, owner_pw):
        self.bin, self.dir, self.pw, self.port, self.log = pathlib.Path(bindir), data / "database", owner_pw, 0, data / "logs" / "database-start.log"
        self.server_log = data / "logs" / "database.log"      # an own file, Windows does not let two programs write to one
        self.env = {**os.environ, "LC_ALL": "C", "PGPASSWORD": owner_pw}

    def run(self, name, *a, timeout=120):
        exe = self.bin / (name + (".exe" if os.name == "nt" else ""))
        with open(self.log, "ab") as f:      # no pipes: the server would inherit them and keep them open
            return subprocess.run([str(exe), *map(str, a)], stdin=subprocess.DEVNULL, stdout=f, stderr=f, env=self.env, timeout=timeout, **({"creationflags": 0x08000000} if os.name == "nt" else {})).returncode

    def start(self):
        if not (self.dir / "PG_VERSION").exists():
            new = self.dir.with_name("database.new"); shutil.rmtree(new, ignore_errors=True)      # a first start that was interrupted
            pw = self.dir.with_name("pw.tmp"); pw.write_text(self.pw)
            try: rc = self.run("initdb", "-D", new, "-U", "portage_owner", "-E", "UTF8", "--locale=C", "--locale-provider=builtin", "--builtin-locale=C.UTF-8", "-A", "scram-sha-256", f"--pwfile={pw}", timeout=300)
            finally: pw.unlink()
            if rc: raise RuntimeError("The database could not be created. See logs/database-start.log")
            new.rename(self.dir)
        elif self.run("pg_ctl", "status", "-D", self.dir) == 0: self.stop()                       # left over from a crash of the window
        for f in (self.log, self.server_log):
            if f.exists() and f.stat().st_size > 20_000_000: f.unlink()
        self.port = free_port()
        opt = f"-p {self.port} -c listen_addresses=127.0.0.1 -c max_connections=120 -c shared_buffers=128MB" + ("" if os.name == "nt" else " -c unix_socket_directories=''")
        if self.run("pg_ctl", "start", "-w", "-t", "90", "-D", self.dir, "-l", self.server_log, "-o", opt): raise RuntimeError("The database did not start. See logs/database.log")

    def stop(self): self.run("pg_ctl", "stop", "-m", "fast", "-w", "-t", "30", "-D", self.dir)
    def url(self, user, pw, db="portage"): return f"postgresql+psycopg://{user}:{pw}@127.0.0.1:{self.port}/{db}"


def load_secrets(data):
    f = data / "secrets.json"
    if f.exists(): return json.loads(f.read_text())
    if (data / "database" / "PG_VERSION").exists(): raise RuntimeError("The file secrets.json is missing in the data folder. Put it back from your copy.")
    s = {"key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(), "owner": secrets.token_hex(24), "app": secrets.token_hex(24)}
    t = f.with_suffix(".tmp"); fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h: json.dump(s, h)
    os.replace(t, f); return s


def recover():
    """Nothing can be running at the start. What was open when the program ended goes on at its checkpoint."""
    from . import models as M, worker
    from .db import session_for
    with session_for() as db:
        J = M.MigrationJob
        db.query(J).filter(J.status.in_(("running", "queued"))).update({"status": "pending", "lease_token": None}, synchronize_session=False)
        scans = [(str(i.tenant_id), str(i.id)) for i in db.query(M.MailboxInventory).filter(M.MailboxInventory.status.in_(("pending", "scanning")))]
        checks = [(str(v.tenant_id), str(v.id)) for v in db.query(M.ValidationResult).filter(M.ValidationResult.status.in_(("pending", "running")))]
    for a in scans: worker.scan_mailbox.apply_async(args=a)
    for a in checks: worker.validate.apply_async(args=a)


def clock(stop):
    from . import models as M, worker
    from .db import session_for
    n, busy = 0, None
    while not stop.wait(5):
        worker.tick.apply_async(); n += 1
        if n % 720 == 2: worker.housekeeping.apply_async()
        try:
            with session_for() as db: b = bool(db.query(M.MigrationBatch.id).filter(M.MigrationBatch.status == "running").first())
            if b != busy: busy = b; say(busy=b)
        except Exception: pass


def main():
    p = argparse.ArgumentParser(); [p.add_argument("--" + x, required=True) for x in ("data", "pg", "port", "public")]; a = p.parse_args()
    data = pathlib.Path(a.data).resolve(); [(data / d).mkdir(parents=True, exist_ok=True) for d in ("logs", "files")]
    if os.name != "nt": os.chmod(data, 0o700); signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    sys.stdout = sys.stderr = open(data / "logs" / "engine-start.log", "w", encoding="utf-8", buffering=1)
    db, server = None, None
    try:
        s = load_secrets(data); say(state="database"); db = Database(a.pg, data, s["owner"]); db.start()
        os.environ.update(PORTAGE_DATABASE_URL=db.url("portage_app", s["app"]), PORTAGE_OWNER_DATABASE_URL=db.url("portage_owner", s["owner"]), PORTAGE_APP_DB_PASSWORD=s["app"], PORTAGE_REDIS_URL="", PORTAGE_SECRET_KEY=s["key"],
                          PORTAGE_LOCAL_STORAGE=str(data / "files"), PORTAGE_S3_ENDPOINT="", PORTAGE_PUBLIC_URL=a.public, PORTAGE_DB_POOL="30", PORTAGE_LOG_FILE=str(data / "logs" / "portage.log"))
        import psycopg
        with psycopg.connect(host="127.0.0.1", port=db.port, user="portage_owner", password=s["owner"], dbname="postgres", autocommit=True) as c:
            if not c.execute("select 1 from pg_database where datname='portage'").fetchone(): c.execute("create database portage")
        say(state="prepare")
        from alembic import command
        from alembic.config import Config
        root = pathlib.Path(__file__).resolve().parent.parent; cfg = Config(); cfg.set_main_option("script_location", str(root / "migrations").replace("%", "%%")); command.upgrade(cfg, "head")
        from . import models as M, setup
        from .db import session_for
        from .security import password_problem
        with session_for() as d: first = not d.query(M.User).filter_by(is_superadmin=True).count()
        while first:
            say(state="need_admin"); line = sys.stdin.readline()
            if not line: return
            x = json.loads(line); mail, pw = str(x.get("email", "")).strip().lower(), str(x.get("password", ""))
            from email_validator import EmailNotValidError, validate_email
            try: validate_email(mail, check_deliverability=False)
            except EmailNotValidError: say(state="admin_error", text="Please enter a valid e-mail address."); continue
            if q := password_problem(pw): say(state="admin_error", text=q); continue
            setup.run(mail, pw, own_password=True); first = False
        setup.run("", "")
        say(state="start"); recover()
        import uvicorn
        from .main import app
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(a.port), access_log=False, log_config=None, ws_max_size=65536, timeout_graceful_shutdown=3))
        stop = threading.Event()

        def ready():
            while not server.started: time.sleep(.05)
            say(state="ready")

        def window_gone():
            while sys.stdin.readline(): pass
            stop.set(); server.should_exit = True
        for f, k in ((ready, ()), (window_gone, ()), (clock, (stop,))): threading.Thread(target=f, args=k, daemon=True).start()
        server.run()
    except SystemExit: pass
    except Exception as e:
        import traceback; traceback.print_exc(); say(state="failed", text=str(e)[:500] if isinstance(e, RuntimeError) else f"{type(e).__name__}. See logs/engine-start.log")
    finally:
        if db and db.port: db.stop()      # open work ends here, the next start goes on at the last checkpoint
        say(state="stopped"); os._exit(0)


if __name__ == "__main__": main()

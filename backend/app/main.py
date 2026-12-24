import hmac, logging, os, time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, CollectorRegistry, Counter, Gauge, Histogram, generate_latest, multiprocess
from sqlalchemy import func, text
from . import models as M
from .api import admin, auth, connections, projects
from .config import settings
from .db import session_for
from .logs import setup
from .providers.limiter import client

setup(); log = logging.getLogger("portage.api")
app = FastAPI(title="Portage API", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
for x in (auth, admin, connections, projects): app.include_router(x.r)
LAT = Histogram("portage_api_seconds", "API time", ["method", "route", "status"])


@app.middleware("http")
async def wrap(req: Request, call):
    t = time.perf_counter()
    try: res = await call(req)
    except Exception as e:
        log.exception("request failed"); res = JSONResponse({"detail": "Internal error. The administrator finds details in the log."}, 500)
    rt = req.scope.get("route"); LAT.labels(req.method, getattr(rt, "path", "other"), res.status_code).observe(time.perf_counter() - t)
    res.headers.setdefault("Cache-Control", "no-store"); res.headers["X-Content-Type-Options"] = "nosniff"; res.headers["Referrer-Policy"] = "same-origin"
    return res


@app.get("/api/health")
def health():
    try:
        with session_for() as db: db.execute(text("select 1"))
        client().ping()
    except Exception as e: raise HTTPException(503, type(e).__name__)
    return {"status": "ok"}


@app.get("/metrics")
def metrics(req: Request):
    t = settings().metrics_token
    if not t or not hmac.compare_digest(req.headers.get("authorization", ""), "Bearer " + t): raise HTTPException(404)
    web = REGISTRY
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"): web = CollectorRegistry(); multiprocess.MultiProcessCollector(web)
    reg = CollectorRegistry(); G = lambda n, d, l=(): Gauge(n, d, l, registry=reg)
    with session_for() as db:
        for n, d, c in (("portage_jobs", "Jobs by state", M.MigrationJob.status), ("portage_connections", "Connections by state", M.ProviderConnection.status), ("portage_runs", "Runs by state", M.MigrationBatch.status)):
            g = G(n, d, ["status"]); [g.labels(k).set(v) for k, v in db.query(c, func.count()).group_by(c)]
        G("portage_open_errors", "Open errors").set(db.query(M.MigrationError).filter_by(resolved=False).count()); G("portage_running_workers", "Processes with a running job").set(db.query(func.count(func.distinct(M.MigrationJob.worker))).filter(M.MigrationJob.status == "running").scalar())
        old = db.query(func.min(M.MigrationJob.heartbeat_at)).filter(M.MigrationJob.status == "running").scalar(); G("portage_oldest_heartbeat_seconds", "Age of the oldest sign of life of a running job").set((M.now() - old).total_seconds() if old else 0)
    r = client()
    for n, l in (("requests", ["provider", "outcome"]), ("items", ["workload", "result"]), ("bytes", ["source", "destination"])):
        c = Counter("portage_" + n, "Counted by the workers", l, registry=reg)
        for k, v in r.hgetall("metrics:" + n).items(): c.labels(*k.decode().split("|")).inc(float(v))
    q = G("portage_queue", "Waiting tasks", ["queue"]); [q.labels(k).set(r.llen(k)) for k in ("migrate", "default", "clock")]
    return Response(generate_latest(web) + generate_latest(reg), media_type=CONTENT_TYPE_LATEST)

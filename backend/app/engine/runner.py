"""Migration engine. One call of run_job works on one mailbox and one workload.

Safety rules
* The ledger row of an item is set to "writing" and committed before the destination is called. After a crash such rows
  are looked up in the destination first, so a restart never creates a second copy.
* A job holds a lease. A worker that lost its lease stops at the next commit.
* Listing position and change cursor are stored after every page.
* Source mailboxes are only read, nothing in the engine can delete or change them."""
import hashlib, logging, os, random, socket, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from .. import models as M
from ..config import settings
from ..db import session_for
from ..providers import calendar as C, contacts as K, mime
from ..providers.base import CAL, CON, MAIL, Ref
from ..providers.errors import CATALOG, ProviderError
from ..providers.limiter import count
from ..providers.registry import build
from .filters import Filters
from .transform import place

log = logging.getLogger("portage.engine")
WORKER = f"{socket.gethostname()}:{os.getpid()}"
MAX_ATTEMPTS = 5
now = M.now


class LeaseLost(Exception): pass
class Stopped(Exception):
    def __init__(self, status): self.status = status


class _Heartbeat(threading.Thread):
    def __init__(self, tenant, job_id, token):
        super().__init__(daemon=True); self.a = (tenant, job_id, token); self.stop_ev = threading.Event()

    def run(self):
        while not self.stop_ev.wait(20):
            try:
                with session_for(self.a[0]) as db:
                    db.execute(update(M.MigrationJob).where(M.MigrationJob.id == self.a[1], M.MigrationJob.lease_token == self.a[2]).values(heartbeat_at=now()))
            except Exception as e:
                log.warning("heartbeat failed: %s", type(e).__name__)


def claim(tenant, job_id):
    """Take the lease. Only a queued job can be claimed, so a message delivered twice does no harm."""
    token = uuid.uuid4()
    with session_for(tenant) as db:
        n = db.execute(update(M.MigrationJob).where(M.MigrationJob.id == job_id, M.MigrationJob.status == "queued").values(
            status="running", lease_token=token, worker=WORKER, heartbeat_at=now(), started_at=func.coalesce(M.MigrationJob.started_at, now()))).rowcount
    return token if n else None


def run_job(tenant, job_id):
    token = claim(tenant, job_id)
    if not token: return "not claimed"
    hb = _Heartbeat(tenant, job_id, token); hb.start()
    try:
        with session_for(tenant) as db:
            run = Run(db, tenant, job_id, token)
            try:
                return run.execute()
            finally:
                run.close()
    except LeaseLost:
        return "lease lost"
    finally:
        hb.stop_ev.set()


class Run:
    def __init__(self, db, tenant, job_id, token):
        self.db, self.tenant, self.token = db, tenant, token
        self.job = db.get(M.MigrationJob, job_id)
        self.batch, self.project, self.map = db.get(M.MigrationBatch, self.job.batch_id), db.get(M.MigrationProject, self.job.project_id), db.get(M.UserMapping, self.job.mapping_id)
        self.w, self.cfg, self.opt = self.job.workload, self.project.config or {}, self.batch.options or {}
        self.filters = Filters(self.batch.filters)
        self.src = self.dst = None
        self.pool = ThreadPoolExecutor(max_workers=max(1, min(4, int(self.cfg.get("item_concurrency", 4)))))
        self.containers, self.clock = {}, threading.RLock()
        self.src_user, self.dst_user = self.map.source_email, self.map.dest_email
        self.done_now = 0
        self.claimed = {}      # copies in the destination that this run gave to an item

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)
        for p in (self.src, self.dst):
            if p and p.platform != "google": p.disconnect()          # Google's disconnect would revoke the access
            elif p: p.api.close()

    # ----- helpers -----
    def commit(self, **values):
        """Every commit proves that we still own the job."""
        n = self.db.execute(update(M.MigrationJob).where(M.MigrationJob.id == self.job.id, M.MigrationJob.lease_token == self.token, M.MigrationJob.status == "running")
                            .values(heartbeat_at=now(), **values), execution_options={"synchronize_session": False}).rowcount
        if not n:
            self.db.rollback(); raise LeaseLost()
        self.db.commit()

    def log(self, message, level="info"):
        self.db.add(M.MigrationLog(tenant_id=self.tenant, project_id=self.project.id, batch_id=self.batch.id, job_id=self.job.id, level=level, message=message))

    def control(self):
        st = self.db.execute(select(M.MigrationBatch.status).where(M.MigrationBatch.id == self.batch.id)).scalar()
        if st in ("paused", "cancelled"): raise Stopped(st)

    def error(self, e: ProviderError, item=None, dest=""):
        code = self._side(e)
        old = self.db.query(M.MigrationError).filter_by(item_id=item.id, resolved=False).first() if item is not None else self.db.query(M.MigrationError).filter_by(mapping_id=self.map.id, workload=self.w, item_id=None, code=code, resolved=False).first()
        if old:
            old.code, old.description, old.retry_count, old.retryable, old.batch_id, old.updated_at = code, e.message, old.retry_count + 1, e.retryable, self.batch.id, now()
        else:
            self.db.add(M.MigrationError(tenant_id=self.tenant, project_id=self.project.id, batch_id=self.batch.id, mapping_id=self.map.id, item_id=item.id if item is not None else None, workload=self.w, code=code,
                                         user_email=self.src_user, source_item=item.source_id if item is not None else "", dest_item=dest, description=e.message, retryable=e.retryable))

    @staticmethod
    def _side(e):
        if getattr(e, "side", "") == "dest" and e.code == "source_unavailable": return "dest_unavailable"
        if getattr(e, "side", "") == "source" and e.code == "dest_unavailable": return "source_unavailable"
        return e.code

    def checkpoint(self, scope):
        c = self.db.query(M.SyncCheckpoint).filter_by(mapping_id=self.map.id, workload=self.w, scope=scope).one_or_none()
        return c.value if c else None

    def save(self, scope, value):
        q = insert(M.SyncCheckpoint).values(id=uuid.uuid4(), tenant_id=self.tenant, mapping_id=self.map.id, workload=self.w, scope=scope, value=value, updated_at=now())
        self.db.execute(q.on_conflict_do_update(index_elements=["mapping_id", "workload", "scope"], set_={"value": value, "updated_at": now()}))

    def items(self): return self.db.query(M.MigrationItem).filter_by(mapping_id=self.map.id, workload=self.w)

    # ----- main -----
    def execute(self):
        P = M.ProviderConnection
        try:
            self.src, self.dst = build(self.db, self.db.get(P, self.project.source_connection_id)), build(self.db, self.db.get(P, self.project.dest_connection_id))
            self.native = (self.src.platform == self.dst.platform == "microsoft" and self.cfg.get("m365_native", True) and self.w in (MAIL, CAL)
                           and self.src.has("MailboxItem.Export.All") and self.dst.has("MailboxItem.ImportExport.All"))
            self.people = {a.lower(): b for a, b in self.db.query(M.UserMapping.source_email, M.UserMapping.dest_email).filter(M.UserMapping.project_id == self.project.id, M.UserMapping.dest_email != "")} if self.w == CAL else {}      # only calendars need it, and it grows with the project
            self.table = {k.lower(): v for k, v in (self.cfg.get("folder_map") or {}).items()}
            self.limit = int(self.opt.get("item_limit") or 0)
            self.log(f"{self.w} {self.src_user} to {self.dst_user} started" + (", complete copies" if self.native else ""))
            self.commit(phase="containers")
            with self.pool_errors("source"): self.src_containers = {c.id: c for c in self.src.containers(self.src_user, self.w)}
            self.items().filter(M.MigrationItem.state == "skipped", M.MigrationItem.reason.like("filter%")).update({"state": "pending", "reason": ""}, synchronize_session=False)
            self.discover()
            self.transfer()
            if self.w == CAL and self.cfg.get("calendar_sharing", True): self.sharing()
            return self.finish()
        except Stopped as s:
            back = "pending" if s.status == "paused" else "cancelled"
            self.release_writing()
            self.commit_final(back, "paused by the administrator" if back == "pending" else "cancelled by the administrator")
            return back
        except LeaseLost:
            raise
        except ProviderError as e:
            self.db.rollback()
            return self.job_failed(e)
        except Exception as e:
            log.exception("job %s", self.job.id)
            self.db.rollback()
            return self.job_failed(ProviderError("internal_error", f"{type(e).__name__}: {str(e)[:300]}"))

    class _Side:
        def __init__(self, side): self.side = side
        def __enter__(self): return self
        def __exit__(self, t, e, tb):
            if isinstance(e, ProviderError) and not hasattr(e, "side"): e.side = self.side
    def pool_errors(self, side): return self._Side(side)

    def job_failed(self, e: ProviderError):
        self.release_writing()
        self.error(e)
        tries = self.job.attempts + 1
        if e.retryable and tries < MAX_ATTEMPTS:
            wait = max(e.retry_after, min(1800, 30 * 2 ** tries)) * random.uniform(.8, 1.2)
            self.log(f"{self.w} {self.src_user}: {CATALOG[self._side(e)][0]}, next try in {int(wait)} seconds", "warning")
            self.commit_final("pending", e.message, attempts=tries, not_before=now() + timedelta(seconds=wait))
            return "pending"
        self.log(f"{self.w} {self.src_user} failed: {CATALOG[self._side(e)][0]}", "error")
        self.commit_final("failed", e.message, attempts=tries, finished_at=now())
        return "failed"

    def release_writing(self):
        """Rows whose write was never started keep the mark, the next run checks them in the destination."""
        self.db.flush()

    def commit_final(self, status, err="", **kw):
        self.commit(status=status, last_error=err, worker="", phase="", **self.counters(), **kw)

    def counters(self):
        r = dict(self.items().with_entities(M.MigrationItem.state, func.count()).group_by(M.MigrationItem.state).all())
        return {"discovered": sum(r.values()), "skipped": r.get("skipped", 0), "failed": r.get("failed", 0) + r.get("dead", 0)}

    def finish(self):
        c = self.counters()
        left = self.items().filter(M.MigrationItem.state.in_(("pending", "writing", "update"))).count()
        if left and not self.limit:
            soon = self.items().filter(M.MigrationItem.state.in_(("pending", "update"))).with_entities(func.min(M.MigrationItem.next_try_at)).scalar()
            self.log(f"{self.w} {self.src_user}: {left} item(s) wait for another try", "warning")
            self.commit_final("pending", "", not_before=soon or now() + timedelta(seconds=30))
            return "pending"
        st = "completed_errors" if c["failed"] else "completed"
        for x in self.db.query(M.MigrationError).filter_by(mapping_id=self.map.id, workload=self.w, item_id=None, resolved=False): x.resolved = True
        self.log(f"{self.w} {self.src_user} finished: {self.done_now} item(s) in this run, {c['skipped']} skipped, {c['failed']} failed", "warning" if c["failed"] else "info")
        self.commit_final(st, "", finished_at=now())
        return st

    # ----- find work -----
    def upsert(self, refs, changes=False):
        if not refs: return
        have = {i.source_id: i for i in self.items().filter(M.MigrationItem.source_id.in_([r.id for r in refs]))}
        new = {}
        for r in refs:
            i = have.get(r.id)
            meta = {**r.meta, **({"ck": r.change_key} if r.change_key else {})}
            if r.deleted:
                if i:
                    i.source_deleted = True
                    if i.state == "pending": i.state, i.reason = "skipped", "deleted in the source before it was copied"
                continue
            if i is None:
                new[r.id] = dict(id=uuid.uuid4(), tenant_id=self.tenant, project_id=self.project.id, mapping_id=self.map.id, workload=self.w, source_id=r.id, container=r.container, size=r.size, meta=meta, state="pending", created_at=now(), updated_at=now())
            elif changes and (meta.get("ck") != (i.meta or {}).get("ck")):
                i.meta, i.container, i.source_deleted = meta, r.container or i.container, False
                if i.state == "done": i.state, i.attempts, i.next_try_at = "update", 0, None
        if new:
            self.db.execute(insert(M.MigrationItem).values(list(new.values())).on_conflict_do_nothing(index_elements=["mapping_id", "workload", "source_id"]))

    def discover(self):
        self.commit(phase="listing")
        key = "list:" + self.filters.key()
        state = self.checkpoint(key) or {}
        delta = self.checkpoint("delta")
        fresh = delta is None
        with self.pool_errors("source"):
            if fresh:           # remember the change position before listing, so nothing in between is lost
                delta = self.src.create_checkpoint(self.src_user, self.w)
                if delta: self.save("delta", delta)
            while not state.get("done"):
                self.control()
                if self.limit and self.items().count() >= self.limit: break
                page = self.src.discover_items(self.src_user, self.w, state.get("cursor", {}), self.filters)
                self.upsert(page.refs)
                state = {"cursor": page.cursor, "done": page.done}
                self.save(key, state if not page.done else {"done": True})
                if page.done and not delta: self.save("delta", page.cursor)
                self.commit(discovered=self.items().count())
            if not fresh and delta and (self.batch.run_type != "pilot"): self.changes(delta, key)

    def changes(self, cursor, key):
        self.commit(phase="changes")
        full, seen, n = bool(cursor.get("full")), set(), 0
        if self.checkpoint("delta:run"): cursor = self.checkpoint("delta:run") or cursor
        while True:
            self.control()
            try:
                page = self.src.list_changes(self.src_user, self.w, cursor)
            except ProviderError as e:
                if e.code != "checkpoint_expired": raise
                self.log("The change history expired, the mailbox is listed again", "warning")
                self.db.query(M.SyncCheckpoint).filter(M.SyncCheckpoint.mapping_id == self.map.id, M.SyncCheckpoint.workload == self.w).delete()
                self.commit()
                return self.relist()
            self.upsert(page.refs, changes=True)
            n += len(page.refs); seen |= {r.id for r in page.refs}
            cursor = page.cursor
            if page.done: break
            if not full: self.save("delta:run", cursor)
            self.commit()
        if full:
            for i in self.items().filter(M.MigrationItem.source_deleted.is_(False)):
                if i.source_id not in seen:
                    i.source_deleted = True
                    if i.state == "pending": i.state, i.reason = "skipped", "deleted in the source before it was copied"
        else:
            self.save("delta", cursor)
            self.db.query(M.SyncCheckpoint).filter_by(mapping_id=self.map.id, workload=self.w, scope="delta:run").delete()
        self.commit()

    def relist(self):
        """Full comparison after a lost change history: new items are added, known ones are refreshed."""
        delta = self.src.create_checkpoint(self.src_user, self.w)
        cur, done = {}, False
        while not done:
            self.control()
            page = self.src.discover_items(self.src_user, self.w, cur, Filters({}))
            self.upsert(page.refs)
            self.items().filter(M.MigrationItem.source_id.in_([r.id for r in page.refs]), M.MigrationItem.state == "done").update({"state": "update", "attempts": 0}, synchronize_session=False)
            cur, done = page.cursor, page.done
            self.commit()
        self.save("delta", delta or cur); self.save("list:all", {"done": True}); self.commit()

    # ----- copy -----
    def transfer(self):
        self.commit(phase="copying")
        chunk = 1 if self.src.platform == "archive" and self.w != MAIL else int(self.cfg.get("chunk", 20))
        first = True
        while True:
            self.control()
            I = M.MigrationItem
            q = self.items().filter(I.state == "writing") if first else self.items().filter(I.state.in_(("pending", "update")), (I.next_try_at.is_(None)) | (I.next_try_at <= now()))
            if self.limit and not first:
                handled = self.items().filter(I.state.in_(("done", "skipped", "failed", "dead"))).count()
                if handled >= self.limit: return
                chunk = min(chunk, self.limit - handled)
            rows = q.order_by(I.created_at, I.id).limit(chunk).all()
            if not rows:
                if first: first = False; continue
                wait = self.items().filter(I.state.in_(("pending", "update"))).with_entities(func.min(I.next_try_at)).scalar()
                if wait and (wait - now()).total_seconds() < 20:
                    time.sleep(max(0.1, (wait - now()).total_seconds())); continue
                return
            self.chunk(rows, recover=first)

    def chunk(self, rows, recover):
        exist = {m.source_id: m for m in self.db.query(M.ItemMapping).filter(M.ItemMapping.mapping_id == self.map.id, M.ItemMapping.workload == self.w, M.ItemMapping.source_id.in_([r.source_id for r in rows]))}
        work = []
        for r in rows:
            early = "" if r.source_id in exist else self.filters.early(r.meta or {})
            if early: r.state, r.reason = "skipped", early; continue
            r.state = "writing"
            work.append((r, Ref(r.source_id, r.container, r.size, meta={k: v for k, v in (r.meta or {}).items() if k != "ck"}), exist[r.source_id].dest_id if r.source_id in exist else None))
        self.commit()
        futs = [(r, dest, self.pool.submit(self.one, r.id, ref, dest, recover or bool((r.meta or {}).get("ambiguous")))) for r, ref, dest in work]
        tally, made = {}, {f.result()["dest_id"] for _, _, f in futs if not f.exception() and f.result()["result"] == "migrated" and not f.result()["found"]}
        fatal, inc = None, {"migrated": 0, "updated": 0, "attachments": 0, "bytes": 0}
        for r, dest, f in futs:
            try:
                res = f.result()
                if res.get("found") and res["dest_id"] in made: raise ProviderError("dest_write_failure", "The copy that was found belongs to another item, it is looked up again", retryable=True, ambiguous=True)
            except ProviderError as e:
                fatal = self.item_failed(r, e, dest) or fatal
                continue
            except Exception as e:
                log.error("item failed: %s", type(e).__name__)
                self.item_failed(r, ProviderError("internal_error", f"{type(e).__name__} while the item was converted", retryable=False), dest)
                continue
            r.size, r.next_try_at = res.get("size") or r.size, None
            if res["result"] == "skipped":
                r.state, r.reason = "skipped", res["reason"]
            else:
                r.state, r.reason = "done", ""
                if (r.meta or {}).get("ambiguous"): r.meta = {k: v for k, v in r.meta.items() if k != "ambiguous"}
                vals = dict(dest_id=res["dest_id"], fingerprint=res["fp"], notes=res["notes"], message_id_hash=res["mid"])
                self.db.execute(insert(M.ItemMapping).values(id=uuid.uuid4(), tenant_id=self.tenant, project_id=self.project.id, mapping_id=self.map.id, workload=self.w, source_id=r.source_id, created_at=now(), **vals)
                                .on_conflict_do_update(index_elements=["mapping_id", "workload", "source_id"], set_=vals))
                inc["updated" if dest else "migrated"] += 1
                if not dest: inc["bytes"] += r.size; inc["attachments"] += res["atts"]
                self.done_now += 1
            tally[res["result"]] = tally.get(res["result"], 0) + 1
            if r.attempts: self.db.query(M.MigrationError).filter_by(item_id=r.id, resolved=False).update({"resolved": True})
        J = M.MigrationJob
        self.commit(**{k: getattr(J, k) + v for k, v in inc.items() if v}, **{k: v for k, v in self.counters().items() if k != "discovered"})
        for k, v in tally.items(): count("items", self.w, k, n=v)
        if inc["bytes"]: count("bytes", self.src.platform, self.dst.platform, n=inc["bytes"])
        if fatal: raise fatal

    def item_failed(self, r, e, dest):
        if e.account_level or (e.code == "auth_failure"):      # not the fault of the item
            r.state = "update" if dest else "pending"
            return e
        if e.code == "item_gone" and getattr(e, "side", "") == "source":
            r.state, r.reason, r.source_deleted = "skipped", "deleted in the source before it was copied", True
            return None
        r.attempts += 1
        if e.ambiguous: r.meta = {**(r.meta or {}), "ambiguous": True}
        if e.retryable and r.attempts < MAX_ATTEMPTS:
            r.state = "update" if dest else "pending"
            r.next_try_at = now() + timedelta(seconds=max(e.retry_after, min(900, 5 * 3 ** r.attempts)) * random.uniform(.8, 1.2) * float(self.cfg.get("retry_scale", 1)))
        else:
            r.state = "dead" if e.retryable else "failed"      # dead: retries are used up, waits for a person
            count("items", self.w, "failed")
        r.reason = CATALOG[self._side(e)][0]
        self.error(e, r, dest or "")
        return None

    def one(self, item_id, ref, dest, recover):
        """Runs in a thread: network and conversion only, no database."""
        # The mark depends only on the source item, so it is the same again after a restore of an older database
        stamp = f"{self.map.id.hex[:12]}-{hashlib.sha256(f'{self.w}:{ref.id}'.encode()).hexdigest()[:32]}"
        recover = recover or bool(self.cfg.get("recheck"))
        with self.pool_errors("source"):
            it = self.src.read_item(self.src_user, self.w, ref, "native" if self.native else self.dst.platform)
        if not dest and self.w == MAIL and (why := self.filters.check(it)): return {"result": "skipped", "reason": why, "size": it.size}
        fp, atts = {}, 0
        if it.kind == "mail":
            it.received = it.received or 0
            it.raw, extra = mime.ensure_identity(it.raw, stamp, it.received)
            it.message_id = it.message_id or mime.message_id(it.raw); it.notes += extra
            fp = {**mime.fingerprint(it.raw), "read": it.read, "flagged": it.flagged}; atts = len(fp["atts"])
        elif it.kind == "event":
            C.map_people(it.data, self.people); fp = C.event_fingerprint(it.data)
        elif it.kind == "contact":
            fp = K.fingerprint(it.data)
        with self.pool_errors("dest"):
            folder, known, tags, notes = place(it, self.dst.platform, self.cfg, self.table) if self.w == MAIL else ([], "", [], [])
            if self.w == MAIL: it.tags = tags
            cid = self.container(ref, folder, known)
            tag_ids = [self.label(t) for t in tags] if self.dst.platform == "google" and self.w == MAIL else []
            if dest: new = self.dst.update_destination_item(self.dst_user, self.w, dest, it, cid, tag_ids, stamp)
            else:
                have = None
                if recover or self.cfg.get("check_destination") and self.w == MAIL:
                    have = self.free(self.dst.find_existing(self.dst_user, self.w, it, stamp), item_id)
                    if have and not recover: return {"result": "skipped", "reason": "already in the destination", "size": it.size}
                if self.filters.d.get("exclude_duplicates") and self.w == MAIL and it.message_id and self.dst.find_existing(self.dst_user, self.w, it, stamp) and not recover:
                    return {"result": "skipped", "reason": "duplicate message", "size": it.size}
                if have:
                    from ..providers.base import Created
                    # two copies with one Message-ID can lie in different folders, so the folder and the marks are set again
                    new = self.dst.update_destination_item(self.dst_user, self.w, have, it, cid, tag_ids, stamp) if self.w == MAIL else Created(have)
                    new.notes = [*new.notes, "found after an interruption"]
                else: new = self.dst.create_destination_item(self.dst_user, self.w, it, cid, tag_ids, stamp)
                with self.clock: self.claimed.setdefault(new.id, item_id)
        return {"found": not dest and bool(have), "result": "updated" if dest else "migrated", "dest_id": new.id, "fp": fp, "notes": list(dict.fromkeys(it.notes + notes + new.notes)), "atts": atts, "size": it.size, "mid": mime.h16(it.message_id) if it.message_id else ""}

    def free(self, ids, item_id):
        """The first copy that does not belong to another item. Two real copies of a message share one Message-ID."""
        if not ids: return None
        with session_for(self.tenant) as db:
            used = {x for x, in db.query(M.ItemMapping.dest_id).filter(M.ItemMapping.mapping_id == self.map.id, M.ItemMapping.workload == self.w, M.ItemMapping.dest_id.in_(ids))}
        with self.clock:
            for i in ids:
                if i not in used and self.claimed.get(i, item_id) == item_id: self.claimed[i] = item_id; return i
        return None

    def label(self, name): return self._cont(("label", name.lower()), name.split("/"), "", None)

    def container(self, ref, folder, known):
        if self.w == MAIL: return self._cont(("mail", known, "/".join(folder).lower()), folder, known, None)
        c = self.src_containers.get(ref.container)
        path, known, det = (c.path, c.known, c.details) if c else (["Recovered"], "", {})
        return self._cont((self.w, ref.container), path, known, det)

    def _cont(self, key, path, known, details):
        with self.clock:
            if key not in self.containers: self.containers[key] = self.dst.ensure_container(self.dst_user, self.w, path, known, details)
            return self.containers[key]

    def sharing(self):
        """Calendar permissions, only for people who are part of the mapping."""
        if not self.src.can_write: return
        for c in self.src_containers.values():
            rules = [{**a, "email": self.people[a["email"].lower()]} for a in c.details.get("acl", []) if a["type"] in ("user", "group") and a["email"].lower() in self.people]
            lost = len(c.details.get("acl", [])) - len(rules)
            if lost: self.log(f"Calendar {self.src_user}: {lost} share(s) with people outside the mapping were not copied", "warning")
            if rules:
                try:
                    with self.pool_errors("dest"): self.dst.set_acl(self.dst_user, self._cont((self.w, c.id), c.path, c.known, c.details), rules)
                except ProviderError as e: self.error(e); self.log("Calendar shares could not be set", "warning")

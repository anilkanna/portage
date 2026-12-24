"""Independent check after a migration. It reads the destination again and does not trust the counters of the engine."""
import random
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import func
from .. import models as M
from ..db import session_for
from ..providers import calendar as C, contacts as K, mime
from ..providers.base import CAL, MAIL
from ..providers.errors import CATALOG, ProviderError
from ..providers.registry import build
from .filters import Filters


def listing(p, user, workload):
    cur, out = {}, {}
    while True:
        page = p.discover_items(user, workload, cur, Filters({}))
        for r in page.refs:
            if not r.deleted: out[r.id] = r
        cur = page.cursor
        if page.done: return out


def validate(tenant, result_id, sample=200):
    with session_for(tenant) as db:
        v = db.get(M.ValidationResult, result_id)
        m, pr = db.get(M.UserMapping, v.mapping_id), db.get(M.MigrationProject, v.project_id)
        v.status = "running"; db.commit()
        src = dst = None
        try:
            src, dst = (build(db, db.get(M.ProviderConnection, c)) for c in (pr.source_connection_id, pr.dest_connection_id))
            _run(db, v, m, src, dst, sample)
            v.status = "done"
        except ProviderError as e:
            db.rollback(); v.status, v.integrity, v.details = "error", "incomplete", {"error": f"{CATALOG[e.code][0]}: {e.message}"}
        except Exception as e:
            db.rollback(); v.status, v.integrity, v.details = "error", "incomplete", {"error": type(e).__name__}
        finally:
            for p in (src, dst):
                if getattr(p, "api", None): p.api.close()
        v.finished_at = M.now()


def _run(db, v, m, src, dst, sample):
    w, I = v.workload, M.MigrationItem
    s_ids, d_ids = listing(src, m.source_email, w), listing(dst, m.dest_email, w)
    items = {i.source_id: i for i in db.query(I).filter_by(mapping_id=m.id, workload=w)}
    maps = {x.source_id: x for x in db.query(M.ItemMapping).filter_by(mapping_id=m.id, workload=w)}
    db.commit()
    norm = (lambda i: i.split("|", 1)[1]) if dst.platform == "google" and w == CAL else (lambda i: i)   # "primary" and the address are the same calendar
    have = {norm(i) for i in d_ids}
    lost = [s for s, x in maps.items() if norm(x.dest_id) not in have]
    unseen = [s for s in s_ids if s not in items]
    st = {}
    for i in items.values(): st[i.state] = st.get(i.state, 0) + 1
    good = [x for s, x in maps.items() if norm(x.dest_id) in have]
    pick = good if len(good) <= sample else random.sample(good, sample)
    cmp = {MAIL: mime.compare, CAL: C.compare_events}.get(w, K.compare)

    def check(x):
        now = dst.validate_item(m.dest_email, w, x.dest_id)
        if now is None: return x, ["missing"]
        ref = x.fingerprint
        if not ref:                       # complete copies carry no hash from the transfer: read the source again
            i = items.get(x.source_id)
            if i is None or i.source_deleted: return x, None
            from ..providers.base import Ref
            it = src.read_item(m.source_email, w, Ref(x.source_id, i.container, meta={k: z for k, z in i.meta.items() if k != "ck"}), "neutral")
            ref = {**mime.fingerprint(it.raw), "read": it.read, "flagged": it.flagged} if w == MAIL else C.event_fingerprint(it.data)
        bad = cmp(ref, now)
        if w == MAIL and "read" in ref: bad += [k for k in ("read", "flagged") if ref[k] != now[k]]
        return x, bad
    with ThreadPoolExecutor(4) as ex: res = list(ex.map(check, pick))
    bad = [(x, b) for x, b in res if b]
    content = [(x, b) for x, b in bad if set(b) - {"read", "flagged"}]
    dup = db.query(func.count()).select_from(db.query(M.ItemMapping.dest_id).filter_by(mapping_id=m.id, workload=w).group_by(M.ItemMapping.dest_id).having(func.count() > 1).subquery()).scalar()
    folders = {}
    try:
        sc, dc = src.containers(m.source_email, w), dst.containers(m.dest_email, w)
        folders = {"source": len(sc), "destination": len(dc)}
    except ProviderError: pass
    v.source_count, v.dest_count, v.success_count = len(s_ids), len(d_ids), len(good)
    v.missing_count, v.failed_count, v.skipped_count, v.duplicate_count = len(lost) + len(unseen), st.get("failed", 0) + st.get("dead", 0), st.get("skipped", 0), dup
    v.checked_count, v.mismatch_count = sum(b is not None for _, b in res), len(content)
    waiting = sum(st.get(k, 0) for k in ("pending", "writing", "update"))
    v.integrity = ("mismatch" if content or lost else "incomplete" if v.failed_count or unseen or waiting else
                   "nothing_to_check" if not maps else "verified" if v.checked_count == len(maps) else "sample_verified")
    kinds = {}
    for _, b in bad:
        for k in b: kinds[k] = kinds.get(k, 0) + 1
    v.details = {"differences": kinds, "examples": [{"source": x.source_id, "destination": x.dest_id, "parts": b} for x, b in bad[:20]], "missing_examples": lost[:20], "not_copied_yet": len(unseen) + waiting,
                 "not_copied_examples": unseen[:20], "folders": folders, "deleted_in_source_after_copy": sum(1 for s in maps if s not in s_ids), "extra_in_destination": len(have - {norm(x.dest_id) for x in maps.values()}),
                 "kept_with_notes": sum(1 for x in maps.values() if x.notes)}

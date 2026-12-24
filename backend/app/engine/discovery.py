import logging
from sqlalchemy.dialects.postgresql import insert
from .. import models as M
from ..db import session_for
from ..providers.errors import CATALOG, ProviderError
from ..providers.registry import build
from .mapping import revalidate

log = logging.getLogger("portage.discovery")


def check_connection(db, conn):
    """Test the sign-in and compare the permissions. Raises ProviderError after storing the result."""
    p = None
    try:
        p = build(db, conn)
        r = p.validate_connection()
        conn.granted, conn.missing, conn.account, conn.external_tenant = r["granted"], r["missing"], r["account"], r["tenant"]
        conn.details = {**(conn.details or {}), **{k: r[k] for k in ("granted_scopes", "roles") if k in r}}
        from datetime import datetime, timezone
        conn.token_expires_at = datetime.fromtimestamp(r["token_expires_at"], timezone.utc) if r["token_expires_at"] else None
        conn.last_ok_at, conn.last_error = M.now(), ""
        conn.status = "incomplete" if any(m["required"] for m in r["missing"]) else "connected"
    except ProviderError as e:
        conn.status, conn.last_error = "error", f"{CATALOG[e.code][0]}: {e.message}"
        raise
    finally:
        if p: getattr(p, "api", None) and p.api.close()


def directory(tenant, project_id):
    """Read users of both sides. Returns the ids of source users whose mailbox should be scanned."""
    with session_for(tenant) as db:
        pr = db.get(M.MigrationProject, project_id)
        for side, cid in (("source", pr.source_connection_id), ("dest", pr.dest_connection_id)):
            conn = db.get(M.ProviderConnection, cid) if cid else None
            if not conn: continue
            db.commit()
            users = {u["email"]: u for u in build(db, conn).discover_users()}
            model = M.SourceUser if side == "source" else M.DestinationUser
            rows = [dict(tenant_id=pr.tenant_id, project_id=pr.id, external_id=u["external_id"], email=u["email"], name=u["name"], kind=u["kind"], status=u["status"], aliases=u["aliases"], details=u["details"],
                         **({"selected": u["status"] == "active" and u["kind"] in ("user", "shared")} if side == "source" else {})) for u in users.values()]
            for i in range(0, len(rows), 1000):
                q = insert(model).values([{"id": __import__("uuid").uuid4(), "created_at": M.now(), **r} for r in rows[i:i + 1000]])
                db.execute(q.on_conflict_do_update(index_elements=["project_id", "email"], set_={k: q.excluded[k] for k in ("external_id", "name", "kind", "status", "aliases", "details")}))
            for x in db.query(model).filter_by(project_id=pr.id):
                if x.email not in users: db.delete(x)
            db.add(M.ProjectEvent(tenant_id=pr.tenant_id, project_id=pr.id, text=f"Discovery found {len(rows)} entries in the {'source' if side == 'source' else 'destination'}"))
            db.commit()
        todo = []
        for u in db.query(M.SourceUser).filter(M.SourceUser.project_id == pr.id, M.SourceUser.kind.in_(("user", "shared"))):
            inv = db.query(M.MailboxInventory).filter_by(source_user_id=u.id).one_or_none() or M.MailboxInventory(tenant_id=pr.tenant_id, project_id=pr.id, source_user_id=u.id)
            inv.size_bytes, inv.quota_bytes, inv.has_archive = u.details.get("size_bytes"), u.details.get("quota_bytes"), u.details.get("has_archive")
            inv.message_count = u.details.get("items") if inv.message_count is None else inv.message_count
            if u.status != "active": inv.status, inv.warnings = "skipped", [f"account is {u.status}, its mailbox cannot be read"]
            elif not u.details.get("mailbox", True): inv.status, inv.warnings = "skipped", ["no mailbox or licence"]
            else: inv.status = "pending"; db.add(inv); db.flush(); todo.append(str(inv.id))
            db.add(inv)
        if pr.status == "draft": pr.status = "discovered"
        revalidate(db, pr)
        return todo


def scan(tenant, inventory_id, deep=False):
    with session_for(tenant) as db:
        inv = db.get(M.MailboxInventory, inventory_id)
        if not inv: return
        u, pr = db.get(M.SourceUser, inv.source_user_id), db.get(M.MigrationProject, inv.project_id)
        p = build(db, db.get(M.ProviderConnection, pr.source_connection_id))
        inv.status = "scanning"; db.commit()
        try:
            r = p.discover_mailboxes(u.email, deep)
            warn = r.pop("warnings", [])
            for k, v in r.items():
                if v is not None: setattr(inv, k, v)
            if inv.large_messages: warn.append(f"{inv.large_messages} message(s) are larger than 25 MB, check the size limit of the destination")
            if inv.has_archive: warn.append("the online archive is not read by Microsoft Graph mail access and needs a separate step")
            if inv.quota_bytes and inv.size_bytes and inv.size_bytes > .9 * inv.quota_bytes: warn.append("the mailbox is almost full")
            inv.warnings, inv.status, inv.scanned_at = warn, "done", M.now()
        except ProviderError as e:
            inv.status, inv.warnings = "error", [f"{CATALOG[e.code][0]}: {e.message}"[:400]]
        finally:
            if getattr(p, "api", None): p.api.close()

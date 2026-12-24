"""Evidence based analysis. Every number comes from the database of the project and every result names its reasons."""
import statistics
from datetime import timedelta
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import distinct_on
from .. import models as M
from ..providers.errors import CATALOG
from ..providers.mime import esc

GB = 1024 ** 3


def _rows(db, p, everyone=False):
    q = db.query(M.SourceUser, M.MailboxInventory).join(M.MailboxInventory, M.MailboxInventory.source_user_id == M.SourceUser.id).filter(M.SourceUser.project_id == p.id)
    return q.all() if everyone else q.filter(M.SourceUser.selected).all()


def gb(b): return round((b or 0) / GB, 2)


def environment(db, p):
    r = _rows(db, p)
    big = sorted(r, key=lambda x: -(x[1].size_bytes or 0))[:10]
    return {"mailboxes": len(r), "total_gb": gb(sum(i.size_bytes or 0 for _, i in r)), "messages": sum(i.message_count or 0 for _, i in r), "contacts": sum(i.contact_count or 0 for _, i in r), "calendars": sum(i.calendar_count or 0 for _, i in r),
            "shared_mailboxes": sum(u.kind == "shared" for u, _ in r), "groups": db.query(M.SourceUser).filter_by(project_id=p.id, kind="group").count(), "scan_errors": sum(i.status == "error" for _, i in r),
            "size_unknown": sum(i.size_bytes is None for _, i in r), "largest": [{"mailbox": u.email, "gb": gb(i.size_bytes), "messages": i.message_count} for u, i in big]}


def outliers(db, p):
    r = [(u, i) for u, i in _rows(db, p) if i.size_bytes]
    if len(r) < 5: return []
    med = statistics.median(i.size_bytes for _, i in r)
    return [{"mailbox": u.email, "gb": gb(i.size_bytes), "times_median": round(i.size_bytes / med, 1)} for u, i in sorted(r, key=lambda x: -x[1].size_bytes) if i.size_bytes > max(5 * med, GB)][:50]


UNSUP = {("google", "microsoft"): ["Attendees of events become text, because Microsoft 365 always sends invitations.", "One label becomes the folder, further labels become categories.", "Some recurrence rules (several month days, extra dates) have no equivalent and are reported as failed.", "Mail filters, signatures and delegates are not copied.", "Google Drive files stay in Drive, links are kept.", "Original internet headers are kept as a message property. The message structure is rebuilt."],
         ("microsoft", "google"): ["Files attached to events are not copied.", "Categories of events have no equivalent.", "Inbox rules, signatures and mailbox permissions are not copied.", "The status 'out of office' or 'tentative' becomes 'busy'.", "Online archive mailboxes are not read."],
         ("google", "google"): ["Filters, signatures and delegates are not copied.", "Chat messages are not copied.", "Special events such as working locations become normal events."],
         ("microsoft", "microsoft"): ["Inbox rules, signatures and mailbox permissions are not copied, a script for permissions can be created.", "Online archive mailboxes are not read.", "Without the import and export permissions, mail is rebuilt from its parts and attendees become text."]}


def compatibility(db, p):
    out = list(UNSUP.get((p.source_platform, p.dest_platform), ["Only mail is available from this source."]))
    r = _rows(db, p)
    big, arch = sum(i.large_messages or 0 for _, i in r), sum(bool(i.has_archive) for _, i in r)
    if big: out.append(f"{big} message(s) are larger than 25 MB. Microsoft 365 accepts 35 MB by default and up to 150 MB, Gmail import accepts 150 MB.")
    if arch: out.append(f"{arch} mailbox(es) have an online archive that needs a separate step.")
    return out


def risk(db, p):
    f, env, r = [], environment(db, p), _rows(db, p)
    add = lambda pts, why, do: f.append({"points": pts, "reason": why, "advice": do})
    if not r: return {"score": None, "level": "unknown", "factors": [], "note": "Run a discovery first."}
    bad = db.query(M.UserMapping).filter_by(project_id=p.id, excluded=False).filter(M.UserMapping.status != "valid", M.UserMapping.kind != "group").count()
    mapped = db.query(M.UserMapping).filter_by(project_id=p.id, excluded=False).count()
    if not mapped: add(15, "No mailbox is mapped", "Create the mapping")
    if bad: add(min(25, 5 + 100 * bad // max(1, mapped) // 4), f"{bad} of {mapped} mappings have problems", "Correct them on the mapping page")
    if env["scan_errors"]: add(min(20, 5 + env["scan_errors"]), f"{env['scan_errors']} mailbox(es) could not be scanned", "Check licences and permissions")
    big = [x for x in env["largest"] if x["gb"] > 50]
    if big: add(10, f"{len(big)} mailbox(es) in the top ten are larger than 50 GB", "Start them first with a pre-stage run")
    if env["total_gb"] > 1000: add(10, f"{env['total_gb']} GB in total", "Plan several weeks of pre-stage runs")
    if env["size_unknown"]: add(5, f"The size of {env['size_unknown']} mailbox(es) is unknown", "Grant the report permission")
    n = sum(i.large_messages or 0 for _, i in r)
    if n: add(5, f"{n} very large message(s)", "Check the size limit of the destination")
    if any(i.has_archive for _, i in r): add(10, "Online archives exist", "Plan a separate step for them")
    for cid, side in ((p.source_connection_id, "source"), (p.dest_connection_id, "destination")):
        c = db.get(M.ProviderConnection, cid) if cid else None
        if not c or c.status != "connected": add(20, f"The {side} connection is not ready", "Open the connection page")
    if {p.source_platform, p.dest_platform} == {"google", "microsoft"}: add(8, "Different platforms: some properties change", "Read the compatibility list")
    if not db.query(M.ValidationResult).filter_by(project_id=p.id, status="done").count(): add(7, "Nothing is validated yet", "Run a pilot and validate it")
    s = min(100, sum(x["points"] for x in f))
    return {"score": s, "level": "high" if s >= 50 else "medium" if s >= 25 else "low", "factors": sorted(f, key=lambda x: -x["points"])}


def throughput(db, p):
    """Measured speed of finished jobs in this project, per mailbox."""
    J = M.MigrationJob
    rows = [(j.migrated / s, j.bytes / s) for j in db.query(J).filter(J.project_id == p.id, J.finished_at.isnot(None), J.workload == "mail", J.migrated >= 50) if (s := (j.finished_at - j.started_at).total_seconds()) > 5]
    if len(rows) < 3: return None
    return {"messages_per_second": round(statistics.median(r[0] for r in rows), 2), "bytes_per_second": int(statistics.median(r[1] for r in rows)), "jobs": len(rows)}


def estimate(db, p):
    r = _rows(db, p)
    if not r: return {"hours": None, "note": "Run a discovery first."}
    t, par = throughput(db, p), int((p.config or {}).get("concurrency", 10))
    if t: mps, bps, basis = t["messages_per_second"], max(1, t["bytes_per_second"]), f"measured in {t['jobs']} finished job(s) of this project"
    else:       # published limits per mailbox: Gmail 6000 units per minute, Microsoft 10000 requests per 10 minutes and 150 MB upload per 5 minutes
        mps, bps, basis = (1.6 if p.source_platform == "google" else 3.0), 480_000, "published provider limits, no measured speed yet"
    secs = sorted((max((i.message_count or 0) / mps, (i.size_bytes or 0) / bps) + 60 for _, i in r), reverse=True)
    lanes = [0.0] * max(1, par)
    for s in secs: k = lanes.index(min(lanes)); lanes[k] += s
    return {"hours": round(max(lanes) / 3600, 1), "low": round(max(lanes) / 3600 * .7, 1), "high": round(max(lanes) / 3600 * 1.6, 1), "basis": basis, "parallel_mailboxes": par, "longest_mailbox_hours": round(secs[0] / 3600, 1), "mailboxes": len(r)}


def batches(db, p, size=None):
    """Pilot with simple mailboxes, then waves of similar work, very large ones start first."""
    r = _rows(db, p)
    if not r: return []
    w = lambda i: (i.size_bytes or 0) / 480_000 + (i.message_count or 0) / 2
    r.sort(key=lambda x: w(x[1]))
    mid = r[len(r) // 4:]
    pilot = mid[:max(1, min(10, len(r) // 20 or 1))]
    rest = [x for x in r if x not in pilot]
    big = {o["mailbox"] for o in outliers(db, p)}
    out = [{"name": "Pilot", "mailboxes": [u.email for u, _ in pilot], "gb": gb(sum(i.size_bytes or 0 for _, i in pilot)), "why": "Small number of typical mailboxes to test the whole way"}]
    large, normal = [x for x in rest if x[0].email in big], [x for x in rest if x[0].email not in big]
    if large: out.append({"name": "Large mailboxes", "mailboxes": [u.email for u, _ in large], "gb": gb(sum(i.size_bytes or 0 for _, i in large)), "why": "They need the longest time, so their pre-stage run starts first"})
    size = size or max(25, min(250, (len(normal) + 3) // 4 or 1))
    n = max(1, -(-len(normal) // size)) if normal else 0
    waves = [[] for _ in range(n)]
    for k, x in enumerate(sorted(normal, key=lambda x: -w(x[1]))): waves[k % n if (k // n) % 2 == 0 else n - 1 - k % n].append(x)
    out += [{"name": f"Wave {k + 1}", "mailboxes": [u.email for u, _ in x], "gb": gb(sum(i.size_bytes or 0 for _, i in x)), "why": "Equal share of the remaining data"} for k, x in enumerate(waves)]
    return out


def errors(db, p):
    E = M.MigrationError
    rows = db.query(E.code, func.count(), func.count(func.distinct(E.user_email))).filter_by(project_id=p.id, resolved=False).group_by(E.code).order_by(func.count().desc()).all()
    return [{"code": c, "name": CATALOG[c][0], "count": n, "mailboxes": u, "cause": CATALOG[c][2], "solution": CATALOG[c][3], "retry_helps": CATALOG[c][1],
             "example": db.query(E.description).filter_by(project_id=p.id, resolved=False, code=c).first()[0][:300]} for c, n, u in rows]


def progress(db, p):
    J, I = M.MigrationJob, M.MigrationItem
    by = {}
    for m, _, st in db.query(J.mapping_id, J.workload, J.status).filter_by(project_id=p.id).ext(distinct_on(J.mapping_id, J.workload)).order_by(J.mapping_id, J.workload, J.created_at.desc()): by.setdefault(m, []).append(st)
    cls = lambda s: "failed" if "failed" in s else "in_progress" if any(x in ("running", "queued") for x in s) else "pending" if "pending" in s else "attention" if "completed_errors" in s else "cancelled" if "cancelled" in s else "completed"
    users = {k: 0 for k in ("completed", "attention", "pending", "in_progress", "failed", "cancelled")}
    for s in by.values(): users[cls(s)] += 1
    wl = {}
    for w, st, n, b in db.query(I.workload, I.state, func.count(), func.coalesce(func.sum(I.size), 0)).filter_by(project_id=p.id).group_by(I.workload, I.state):
        x = wl.setdefault(w, {"discovered": 0, "done": 0, "skipped": 0, "failed": 0, "waiting": 0, "bytes": 0})
        x["discovered"] += n
        x["done" if st in ("done", "update") else "skipped" if st == "skipped" else "failed" if st in ("failed", "dead") else "waiting"] += n
        if st in ("done", "update"): x["bytes"] += int(b)
    n = M.now()
    c, b = db.query(func.count(), func.coalesce(func.sum(I.size), 0)).filter(I.project_id == p.id, I.state == "done", I.updated_at > n - timedelta(minutes=5)).one()
    tot = {k: sum(x[k] for x in wl.values()) for k in ("discovered", "done", "skipped", "failed", "waiting", "bytes")}
    speed = c / 300
    att = db.query(func.coalesce(func.sum(J.attachments), 0)).filter_by(project_id=p.id).scalar()
    listing = db.query(J).filter(J.project_id == p.id, J.status.in_(("pending", "queued"))).count()
    return {"users": {**users, "total": db.query(M.SourceUser).filter(M.SourceUser.project_id == p.id, M.SourceUser.kind.in_(("user", "shared"))).count(), "selected": db.query(M.UserMapping).filter_by(project_id=p.id, excluded=False).filter(M.UserMapping.kind != "group").count(), "started": len(by)},
            "workloads": wl, "items": tot, "attachments": int(att), "source_bytes": int(db.query(func.coalesce(func.sum(M.MailboxInventory.size_bytes), 0)).filter_by(project_id=p.id).scalar()),
            "speed": {"items_per_second": round(speed, 2), "bytes_per_second": int(int(b) / 300)}, "eta_seconds": int(tot["waiting"] / speed) if speed and tot["waiting"] and not listing else None,
            "open_errors": db.query(M.MigrationError).filter_by(project_id=p.id, resolved=False).count(),
            "workers": [{"worker": w, "jobs": k} for w, k in db.query(J.worker, func.count()).filter(J.project_id == p.id, J.status == "running").group_by(J.worker)]}


def validation(db, p):
    V, last = M.ValidationResult, {}
    for v in db.query(V).filter_by(project_id=p.id).order_by(V.created_at): last[(v.mapping_id, v.workload)] = v
    out = {}
    for v in last.values(): k = v.integrity if v.status == "done" else v.status; out[k] = out.get(k, 0) + 1
    return {"checked": len(last), "results": out, "missing": sum(v.missing_count for v in last.values()), "mismatch": sum(v.mismatch_count for v in last.values())}


def anomalies(db, p):
    out = []
    J = M.MigrationJob
    for j in db.query(J).filter(J.project_id == p.id, J.attempts >= 3, J.status.notin_(("completed", "cancelled"))).limit(20): out.append(f"A {j.workload} job was started {j.attempts} times: {j.last_error[:150]}")
    for j in db.query(J).filter(J.project_id == p.id, J.status == "running", J.started_at < M.now() - timedelta(hours=24)).limit(20): out.append(f"A {j.workload} job runs for more than 24 hours")
    I = M.MigrationItem
    tot = db.query(I).filter_by(project_id=p.id).count()
    for w, r, n in db.query(I.workload, I.reason, func.count()).filter_by(project_id=p.id, state="skipped").group_by(I.workload, I.reason):
        if tot and n > .5 * tot: out.append(f"More than half of all items are skipped: {r}. Check the filters")
    d = db.query(I).filter_by(project_id=p.id, source_deleted=True).count()
    if tot and d > .1 * tot: out.append(f"{d} items disappeared from the source during the project. Ask whether somebody is cleaning up mailboxes")
    for v in db.query(M.ValidationResult).filter(M.ValidationResult.project_id == p.id, M.ValidationResult.integrity == "mismatch").limit(5): out.append(f"A validation of {v.workload} found differences")
    return out


def cutover_time(db, p):
    pr, v = progress(db, p), validation(db, p)
    block = []
    if pr["items"]["waiting"]: block.append(f"{pr['items']['waiting']} item(s) still wait")
    if pr["users"]["started"] < pr["users"]["selected"]: block.append(f"{pr['users']['selected'] - pr['users']['started']} mailbox(es) were never copied")
    if pr["users"]["failed"]: block.append(f"{pr['users']['failed']} mailbox(es) failed")
    if pr["items"]["failed"]: block.append(f"{pr['items']['failed']} item(s) could not be copied")
    if not v["checked"]: block.append("no validation was made")
    if v["mismatch"] or v["missing"]: block.append("the validation found differences")
    return {"ready": not block, "blocking": block, "advice": "Friday evening after a last incremental run, with the final run directly after the MX change" if not block else "Solve the open points first"}


def powershell(db, p):
    """Commands for Exchange Online that Microsoft Graph cannot do. The administrator reads and runs them."""
    q = lambda s: "'" + str(s).replace("'", "''").replace("\r", "").replace("\n", " ") + "'"
    out = ["# Review before you run it. Needs the ExchangeOnlineManagement module.", "Connect-ExchangeOnline", ""]
    maps = {m.source_email: m for m in db.query(M.UserMapping).filter_by(project_id=p.id, excluded=False)}
    src = {u.email: u for u in db.query(M.SourceUser).filter_by(project_id=p.id)}
    dst = {u.email for u in db.query(M.DestinationUser).filter_by(project_id=p.id)}
    if p.dest_platform == "microsoft":
        for e, m in maps.items():
            u = src.get(e)
            if not u or not m.dest_email: continue
            if m.dest_email not in dst and m.kind in ("shared", "group"):
                out.append(f"New-Mailbox -Shared -Name {q(u.name or e)} -PrimarySmtpAddress {q(m.dest_email)}" if m.kind == "shared" else f"New-DistributionGroup -Name {q(u.name or e)} -PrimarySmtpAddress {q(m.dest_email)}")
            inv = db.query(M.MailboxInventory).filter_by(source_user_id=u.id).one_or_none()
            for d in (inv.details.get("delegates", []) if inv else []):
                t = maps.get(d.lower())
                if t and t.dest_email: out.append(f"Add-MailboxPermission -Identity {q(m.dest_email)} -User {q(t.dest_email)} -AccessRights FullAccess -AutoMapping $true")
        if db.query(func.sum(M.MailboxInventory.large_messages)).filter_by(project_id=p.id).scalar(): out += ["", "# Some messages are larger than 25 MB", "Get-Mailbox -ResultSize Unlimited | Set-Mailbox -MaxReceiveSize 150MB -MaxSendSize 150MB"]
    else:
        out += ["# Source Microsoft 365: list permissions and rules, to create them again in Google Workspace", "Get-Mailbox -ResultSize Unlimited | Get-MailboxPermission | Where-Object { $_.User -notlike 'NT AUTHORITY*' } | Export-Csv permissions.csv -NoTypeInformation",
                "Get-Mailbox -ResultSize Unlimited | ForEach-Object { Get-InboxRule -Mailbox $_.PrimarySmtpAddress } | Export-Csv rules.csv -NoTypeInformation"]
    return "\n".join(out + ["", "Disconnect-ExchangeOnline -Confirm:$false"])


def google_steps(write):
    from ..providers.google import SCOPES
    sc = [s for s, (_, r, w) in SCOPES.items() if (w if write else r) or not (r or w)]
    return {"scopes": ",".join(sc), "steps": ["Create a project in the Google Cloud console.", "Enable these APIs: Gmail, Google Calendar, People, Admin SDK.", "Create a service account and a JSON key for it.", "Copy the unique ID (client ID) of the service account.",
            "Open admin.google.com, Security, Access and data control, API controls, Manage domain-wide delegation, Add new.", "Paste the client ID and the scope list from this page.", "Wait some minutes, then test the connection here with the address of a super administrator."]}


WORDS = {"google": "Google Workspace", "microsoft": "Microsoft 365", "imap": "IMAP server", "archive": "uploaded files", "completed_errors": "completed with errors", "prestage": "pre-stage", "attention": "needs attention", "synced": "synchronised"}
word = lambda x: WORDS.get(x, x)


def summary(db, p):
    e, pr, v = environment(db, p), progress(db, p), validation(db, p)
    i = pr["items"]
    t = [f"Project {p.name}: migration from {word(p.source_platform)} to {word(p.dest_platform)}.", f"Scope: {pr['users']['selected']} mailbox(es), {e['total_gb']} GB known size.",
         f"Copied so far: {i['done']} of {i['discovered']} found items ({gb(i['bytes'])} GB). Skipped by rule: {i['skipped']}. Failed: {i['failed']}. Waiting: {i['waiting']}."]
    t.append("No validation was made, so the result is not confirmed yet." if not v["checked"] else "Validation: " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in v["results"].items()) + f". Missing items: {v['missing']}. Items with differences: {v['mismatch']}.")
    return " ".join(t)

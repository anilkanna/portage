import csv, io, json, re
from datetime import datetime, timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func
from .. import models as M, storage
from ..providers.errors import CATALOG
from . import insight as X

KINDS = {"project": "Project report", "users": "User migration report", "mailbox": "Mailbox report", "calendar": "Calendar report", "contacts": "Contact report", "errors": "Error report", "failed": "Failed items report", "skipped": "Skipped items report",
         "transfer": "Data transfer report", "performance": "Migration performance report", "validation": "Validation report", "audit": "Audit report", "cutover": "Cutover report", "discovery": "Discovery report", "degraded": "Changed properties report"}
LIMIT = 200_000
d = lambda t: t.strftime("%Y-%m-%d %H:%M") if t else ""
mb = lambda b: round((b or 0) / 1048576, 1)


def build(db, p, kind):
    """Return (intro lines, columns, rows)."""
    J, I = M.MigrationJob, M.MigrationItem
    maps = {m.id: m for m in db.query(M.UserMapping).filter_by(project_id=p.id)}
    who = lambda i: maps[i].source_email if i in maps else ""
    intro = []
    if kind == "project":
        r = X.risk(db, p); intro = [X.summary(db, p)]
        cols, rows = ["Topic", "Value"], [["Source", X.word(p.source_platform)], ["Destination", X.word(p.dest_platform)], ["Status", X.word(p.status)], ["Created", d(p.created_at)], ["Closed", d(p.closed_at) or "not yet"], ["Risk score", f"{r['score']} ({r['level']})"]]
        rows += [["Run: " + b.name, f"{X.word(b.run_type)}, {X.word(b.status)}, {d(b.started_at)} to {d(b.finished_at)}"] for b in db.query(M.MigrationBatch).filter_by(project_id=p.id).order_by(M.MigrationBatch.created_at)]
        rows += [["Known change", x] for x in X.compatibility(db, p)]
    elif kind in ("users", "calendar", "contacts", "transfer"):
        cols = ["Source", "Destination", "Workload", "Found", "Copied", "Skipped", "Failed", "Waiting", "MB"]
        agg = {}
        for m, w, s, n, b in db.query(I.mapping_id, I.workload, I.state, func.count(), func.coalesce(func.sum(I.size), 0)).filter_by(project_id=p.id).group_by(I.mapping_id, I.workload, I.state):
            a = agg.setdefault((m, w), [0, 0, 0, 0, 0, 0]); a[0] += n
            a[1 if s in ("done", "update") else 2 if s == "skipped" else 3 if s in ("failed", "dead") else 4] += n
            if s in ("done", "update"): a[5] += int(b)
        only = {"calendar": "calendar", "contacts": "contacts"}.get(kind)
        rows = [[who(m), maps[m].dest_email if m in maps else "", w, *a[:5], mb(a[5])] for (m, w), a in sorted(agg.items(), key=lambda x: (who(x[0][0]), x[0][1])) if not only or w == only]
        if kind == "transfer": intro = [f"Total: {sum(r[4] for r in rows)} items, {round(sum(r[8] for r in rows), 1)} MB"]
    elif kind in ("mailbox", "discovery"):
        cols = ["Address", "Name", "Type", "Status", "Size MB", "Quota MB", "Messages", "Folders", "With attachments", "Over 25 MB", "Duplicates", "Calendars", "Contacts", "Archive", "Aliases", "Scanned", "Notes"]
        q = db.query(M.SourceUser, M.MailboxInventory).outerjoin(M.MailboxInventory, M.MailboxInventory.source_user_id == M.SourceUser.id).filter(M.SourceUser.project_id == p.id).order_by(M.SourceUser.email)
        nz = lambda v: "unknown" if v is None else v
        rows = [[u.email, u.name, u.kind, u.status, *(([mb(i.size_bytes) if i.size_bytes is not None else "unknown", mb(i.quota_bytes) if i.quota_bytes else "unknown", nz(i.message_count), nz(i.folder_count), nz(i.attachment_messages), nz(i.large_messages), nz(i.duplicate_messages), nz(i.calendar_count), nz(i.contact_count), nz(i.has_archive)]) if i else [""] * 10),
                 ", ".join(u.aliases), d(i.scanned_at) if i else "", "; ".join(i.warnings) if i else ""] for u, i in q]
    elif kind == "errors":
        cols = ["Time", "Mailbox", "Workload", "Error", "Source item", "Description", "Cause", "Solution", "Retry helps", "Retries", "Solved"]
        rows = [[d(e.created_at), e.user_email, e.workload, CATALOG[e.code][0], e.source_item, e.description, CATALOG[e.code][2], CATALOG[e.code][3], e.retryable, e.retry_count, e.resolved] for e in db.query(M.MigrationError).filter_by(project_id=p.id).order_by(M.MigrationError.created_at.desc()).limit(LIMIT)]
    elif kind in ("failed", "skipped"):
        cols = ["Mailbox", "Workload", "Source item", "Folder", "Reason", "Tries", "KB"]
        st = ("failed", "dead") if kind == "failed" else ("skipped",)
        rows = [[who(i.mapping_id), i.workload, i.source_id, i.container, i.reason, i.attempts, round(i.size / 1024, 1)] for i in db.query(I).filter(I.project_id == p.id, I.state.in_(st)).limit(LIMIT)]
    elif kind == "degraded":
        cols = ["Mailbox", "Workload", "Source item", "Destination item", "What changed"]
        rows = [[who(i.mapping_id), i.workload, i.source_id, i.dest_id, "; ".join(i.notes)] for i in db.query(M.ItemMapping).filter(M.ItemMapping.project_id == p.id, func.jsonb_array_length(M.ItemMapping.notes) > 0).limit(LIMIT)]
    elif kind == "performance":
        cols = ["Mailbox", "Workload", "Started", "Finished", "Minutes", "Items", "MB", "Items per second", "Starts"]
        rows = []
        for j in db.query(J).filter(J.project_id == p.id, J.finished_at.isnot(None), J.started_at.isnot(None)).limit(LIMIT):
            s = max(.001, (j.finished_at - j.started_at).total_seconds()); rows.append([who(j.mapping_id), j.workload, d(j.started_at), d(j.finished_at), round(s / 60, 1), j.migrated, mb(j.bytes), round(j.migrated / s, 2), j.attempts + 1])
    elif kind == "validation":
        intro = ["Equal counts alone prove nothing. 'verified' means that every copied item was read again and its content hashes are equal. 'sample verified' means this for a random sample."]
        cols = ["Mailbox", "Workload", "Result", "In source", "In destination", "Confirmed present", "Missing", "Failed", "Skipped", "Double", "Content checked", "Different", "Time", "Details"]
        rows = [[who(v.mapping_id), v.workload, (v.integrity or v.status).replace("_", " "), v.source_count, v.dest_count, v.success_count, v.missing_count, v.failed_count, v.skipped_count, v.duplicate_count, v.checked_count, v.mismatch_count, d(v.finished_at), json.dumps(v.details.get("differences") or v.details.get("error") or "")] for v in db.query(M.ValidationResult).filter_by(project_id=p.id).order_by(M.ValidationResult.created_at.desc()).limit(LIMIT)]
    elif kind == "audit":
        cols = ["Time", "User", "Action", "Target", "Address"]
        rows = [[d(a.created_at), a.user_email, a.action, a.target, a.ip] for a in db.query(M.AuditLog).filter(M.AuditLog.tenant_id == p.tenant_id, (M.AuditLog.target == str(p.id)) | (M.AuditLog.details["project"].astext == str(p.id))).order_by(M.AuditLog.created_at.desc()).limit(LIMIT)]
    elif kind == "cutover":
        c = db.query(M.CutoverPlan).filter_by(project_id=p.id).one_or_none()
        cols, rows = ["Step", "State", "By", "Time"], [[x["text"], "done" if x["done"] else "open", x["by"], x["at"]] for x in (c.checklist if c else [])]
        rows += [[f"DNS {r['name']}", r["status"], r["value"], ""] for r in ((c.checks or {}).get("records", []) if c else [])]
        intro = [f"Domain: {c.domain}. Approved by: {c.approved_by or 'nobody'}"] if c else ["There is no cutover plan."]
    else: raise ValueError(kind)
    return intro, cols, rows


def safe(v):
    """A cell from a mailbox name must not run as a formula in a spreadsheet."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v[:1] else v


def render(title, intro, cols, rows, fmt, name="Portage"):
    rows = [["yes" if v is True else "no" if v is False else "" if v is None else v for v in r] for r in rows]
    if fmt == "json": return json.dumps({"title": title, "created": datetime.now(timezone.utc).isoformat(), "notes": intro, "rows": [dict(zip(cols, r)) for r in rows]}, indent=1, default=str).encode()
    if fmt == "csv":
        o = io.StringIO(); w = csv.writer(o); w.writerow(cols); w.writerows([safe(v) for v in r] for r in rows); return o.getvalue().encode("utf-8-sig")
    if fmt == "xlsx":
        import re
        wb = Workbook(); ws = wb.active; ws.title = re.sub(r'[\\\[\]:*?/]', ' ', title)[:31]
        for t in intro: ws.append([t])
        if intro: ws.append([])
        ws.append(cols); top = ws.max_row
        for c in ws[top]: c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E79")
        for r in rows: ws.append([re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", safe(v)) if isinstance(v, str) else v for v in r])
        ws.freeze_panes = f"A{top + 1}"; ws.auto_filter.ref = f"A{top}:{ws.cell(top, len(cols)).column_letter}{ws.max_row}"
        for k, c in enumerate(cols, 1): ws.column_dimensions[ws.cell(top, k).column_letter].width = min(60, max(len(c), *(len(str(r[k - 1])) for r in rows[:200]), 8) + 2)
        o = io.BytesIO(); wb.save(o); return o.getvalue()
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    st, o = getSampleStyleSheet(), io.BytesIO()
    small = ParagraphStyle("s", parent=st["Normal"], fontSize=7.5 if len(cols) < 9 else 6.5, leading=9.5 if len(cols) < 9 else 8, wordWrap="CJK")
    body = [Paragraph(X.esc(title), st["Title"]), Paragraph(f"{X.esc(name)}, {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", st["Normal"]), Spacer(1, 8), *[Paragraph(X.esc(t), st["Normal"]) for t in intro], Spacer(1, 8)]
    if len(rows) > 2000: body.append(Paragraph(f"The first 2000 of {len(rows)} rows are shown. Use Excel or CSV for the complete list.", st["Normal"]))
    doc = SimpleDocTemplate(o, pagesize=landscape(A4), leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28, title=title)
    weight = [max(5, min(30, max([len(c), *(len(str(r[k])) for r in rows[:100])]))) for k, c in enumerate(cols)]
    t = Table([[Paragraph(f"<b>{X.esc(c)}</b>", small) for c in cols]] + [[Paragraph(X.esc(str(v)[:400]), small) for v in r] for r in rows[:2000]], colWidths=[doc.width * w / sum(weight) for w in weight], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .3, colors.lightgrey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dbe7f3")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fb")])]))
    doc.build(body + ([t] if rows else [Paragraph("No entries.", st["Normal"])]))
    return o.getvalue()


def create(db, p, kind, fmt, user=""):
    t = db.get(M.Tenant, p.tenant_id)
    data = render(f"{KINDS[kind]}: {p.name}", *build(db, p, kind), fmt, (t.branding or {}).get("name") or "Portage")
    r = M.MigrationReport(id=__import__("uuid").uuid4(), tenant_id=p.tenant_id, project_id=p.id, kind=kind, format=fmt, size=len(data), created_by=user, object_key="")
    r.object_key = f"reports/{p.tenant_id}/{p.id}/{r.id}.{fmt}"
    storage.put(r.object_key, data); db.add(r); db.flush()
    return r

"""Source to destination mapping with validation."""
import csv, io, re
from collections import Counter
from openpyxl import Workbook, load_workbook
from .. import models as M

MAIL_RE = re.compile(r"^[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+$")
MAX_ROWS = 100_000


def auto_map(db, project, rules: dict, by=""):
    """rules: domains {old: new}, match (list of email, alias, local, name), only_selected, kinds, overwrite"""
    dest = {d.email: d for d in db.query(M.DestinationUser).filter_by(project_id=project.id) if d.status == "active"}
    alias = {a: d.email for d in dest.values() for a in d.aliases}
    local, names = {}, {}
    for d in dest.values():
        local.setdefault(d.email.split("@")[0], []).append(d.email)
        if d.name: names.setdefault(d.name.strip().lower(), []).append(d.email)
    domains = {k.lower().strip(): v.lower().strip() for k, v in (rules.get("domains") or {}).items() if k and v}
    match, kinds = rules.get("match") or ["email", "alias", "local"], rules.get("kinds") or ["user", "shared", "group", "resource"]
    have = {m.source_email: m for m in db.query(M.UserMapping).filter_by(project_id=project.id)}
    n = 0
    for s in db.query(M.SourceUser).filter(M.SourceUser.project_id == project.id, M.SourceUser.kind.in_(kinds)):
        if s.status != "active" or rules.get("only_selected", True) and not s.selected and s.kind in ("user", "shared"): continue
        old = have.get(s.email)
        if old and old.dest_email and not rules.get("overwrite"): continue
        lp, dom = s.email.split("@", 1)
        target, how = "", ""
        if dom in domains: target, how = f"{lp}@{domains[dom]}", "domain rule"
        if not target or (dest and target not in dest and target not in alias):
            for m in match:
                hit = {"email": s.email if s.email in dest else "", "alias": alias.get(s.email, "") or next((alias.get(a) or (a if a in dest else "") for a in s.aliases if a in alias or a in dest), ""),
                       "local": local[lp][0] if len(local.get(lp, [])) == 1 else "", "name": names[s.name.strip().lower()][0] if s.name and len(names.get(s.name.strip().lower(), [])) == 1 else ""}.get(m, "")
                if hit: target, how = hit, m; break
        elif target in alias: target, how = alias[target], "alias"
        if old: old.dest_email, old.method, old.kind = target, how or "none", s.kind
        else: db.add(M.UserMapping(tenant_id=project.tenant_id, project_id=project.id, source_email=s.email, dest_email=target, kind=s.kind, method=how or "none"))
        n += bool(target)
    db.flush(); revalidate(db, project)
    return n


def revalidate(db, project):
    src = {u.email: u for u in db.query(M.SourceUser).filter_by(project_id=project.id)}
    dst = {u.email: u for u in db.query(M.DestinationUser).filter_by(project_id=project.id)}
    alias = {a: d.email for d in dst.values() for a in d.aliases}
    maps = db.query(M.UserMapping).filter_by(project_id=project.id).all()
    used = Counter(m.dest_email for m in maps if m.dest_email and not m.excluded)
    for m in maps:
        issues, s, d = [], src.get(m.source_email), dst.get(m.dest_email)
        if src and not s: issues.append("source address not found")
        elif s and s.status != "active" and s.kind != "group": issues.append(f"source account is {s.status}")
        if not m.dest_email: issues.append("no destination address")
        elif not MAIL_RE.match(m.dest_email): issues.append("destination address is not valid")
        elif dst and not d: issues.append(f"destination is only an alias of {alias[m.dest_email]}" if m.dest_email in alias else "destination does not exist")
        elif d and d.status != "active": issues.append("destination account is not active")
        elif d and m.kind != "group" and not d.details.get("mailbox", True): issues.append("destination has no mailbox or licence")
        if m.dest_email and used[m.dest_email] > 1 and not m.excluded: issues.append("destination is used more than once")
        if m.dest_email and not dst: issues.append("destination was not discovered yet")
        m.issues, m.status = issues, "invalid" if issues else "valid"
    db.flush()


def blocking(db, project) -> list[str]:
    """Why a migration may not start."""
    out = []
    for n, c in (("source", project.source_connection_id), ("destination", project.dest_connection_id)):
        conn = db.get(M.ProviderConnection, c) if c else None
        if not conn: out.append(f"The {n} connection is missing.")
        elif conn.status != "connected": out.append(f"The {n} connection is not ready: {conn.last_error or 'required permissions are missing'}.")
    dest = db.get(M.ProviderConnection, project.dest_connection_id) if project.dest_connection_id else None
    if dest and (dest.details or {}).get("access") != "write": out.append("The destination connection may only read. Create it with write access.")
    q = db.query(M.UserMapping).filter_by(project_id=project.id, excluded=False)
    if not q.count(): out.append("There is no user mapping.")
    bad = q.filter(M.UserMapping.status != "valid", M.UserMapping.kind != "group").count()      # groups are only used to translate addresses
    if bad: out.append(f"{bad} mapping(s) are not resolved. Correct or exclude them.")
    return out


def read_table(name: str, data: bytes) -> list[dict]:
    if name.lower().endswith(".xlsx"):
        ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        rows = [["" if c is None else str(c) for c in r] for r in ws.iter_rows(values_only=True, max_row=MAX_ROWS + 1, max_col=20)]
    else:
        t = data.decode("utf-8-sig", "replace")
        try: d = csv.Sniffer().sniff(t[:4096], ",;\t")
        except csv.Error: d = csv.excel
        rows = list(csv.reader(io.StringIO(t), d))
    if not rows: return []
    head = [re.sub(r"[^a-z]", "", h.lower()) for h in rows[0]]
    return [dict(zip(head, (c.strip() for c in r))) for r in rows[1:MAX_ROWS + 1] if any(c.strip() for c in r)]


def import_table(db, project, name, data) -> dict:
    rows, errs, n, seen = read_table(name, data), [], 0, set()
    if rows and "sourceemail" not in rows[0]: return {"imported": 0, "errors": ["The column \"Source Email\" is missing. Use the template."]}
    have = {m.source_email: m for m in db.query(M.UserMapping).filter_by(project_id=project.id)}
    kinds = {u.email: u.kind for u in db.query(M.SourceUser).filter_by(project_id=project.id)}
    for i, r in enumerate(rows, 2):
        s, d = r.get("sourceemail", "").lower(), r.get("destinationemail", "").lower()
        if not MAIL_RE.match(s): errs.append(f"Row {i}: source address is not valid"); continue
        if d and not MAIL_RE.match(d): errs.append(f"Row {i}: destination address is not valid"); continue
        if s in seen: errs.append(f"Row {i}: {s} appears more than once"); continue
        seen.add(s)
        m = have.get(s) or M.UserMapping(tenant_id=project.tenant_id, project_id=project.id, source_email=s)
        m.dest_email, m.method, m.kind = d, "import", r.get("type", "").lower() or kinds.get(s, "user")
        if m.kind not in ("user", "shared", "group", "resource"): m.kind = "user"
        if r.get("priority", "").isdigit(): m.priority = min(int(r["priority"]), 9999)
        if r.get("group"): m.group_name = r["group"][:80]
        db.add(m); n += 1
    db.flush(); revalidate(db, project)
    return {"imported": n, "errors": errs[:200]}


def template(fmt: str) -> bytes:
    rows = [["Source Email", "Destination Email", "Type", "Priority", "Group"], ["user1@company.com", "user1@company365.com", "user", "100", "Pilot"], ["user2@company.com", "user2@company365.com", "user", "100", "Wave 1"]]
    if fmt == "csv":
        o = io.StringIO(); csv.writer(o).writerows(rows); return o.getvalue().encode()
    wb = Workbook(); [wb.active.append(r) for r in rows]; o = io.BytesIO(); wb.save(o)
    return o.getvalue()

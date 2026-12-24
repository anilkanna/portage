"""Stand-in for the Google and Microsoft APIs. FOR TESTS ONLY, never part of the product image.
Written from the public API documentation. It checks tokens, permissions and required fields, and can inject faults."""
import base64, email, email.policy, hashlib, json, random, re, time, uuid
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime, parsedate_to_datetime
from zoneinfo import ZoneInfo
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from dateutil.rrule import rrulestr
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from tzlocal.windows_tz import win_tz

app = FastAPI()
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
UTC = timezone.utc
S = {}
ALLROLES = ["User.Read.All", "Organization.Read.All", "Group.Read.All", "Reports.Read.All", "MailboxSettings.Read", "Mail.ReadWrite", "Calendars.ReadWrite", "Contacts.ReadWrite", "MailboxItem.ImportExport.All"]


def reset(): S.clear(); S.update(boxes={}, faults={}, tokens={}, stats={}, roles=list(ALLROLES), scopes=None, sessions={}, invites=0, groups=[])
reset()
nid = lambda: uuid.uuid4().hex[:16]
def err(st, code, msg="", g=False, **h):
    b = {"error": {"code": st, "message": msg or code, "errors": [{"reason": code}], "status": code}} if g else {"error": {"code": code, "message": msg or code}}
    return JSONResponse(b, st, headers=h)


class Stop(Exception):
    def __init__(self, r): self.r = r
@app.exception_handler(Stop)
async def _stop(_, e): return e.r


def raw_msg(i, subject="", size=0, frm="sender@partner.example", to="user@a.example", when=None, html=True, att=None, mid=None, extra=None):
    m = EmailMessage(policy=email.policy.SMTP)
    m["From"], m["To"], m["Subject"], m["Date"] = f"Sender <{frm}>", to, subject or f"Message {i}", format_datetime(when or datetime(2026, 1, 1, 8, tzinfo=UTC) + timedelta(hours=i))
    if mid != "": m["Message-ID"] = mid or f"<m{i}-{nid()}@partner.example>"
    for k, v in (extra or {}).items(): m[k] = v
    m.set_content(f"Hello, this is message {i}.\n" + "x" * size)
    if html: m.add_alternative(f"<html><head><style>p{{}}</style></head><body><p>Hello, this is <b>message</b> {i}.</p>" + "x" * size + "</body></html>", subtype="html")
    for n, c, d in att or []: m.add_attachment(d, maintype=c.split("/")[0], subtype=c.split("/")[1], filename=n)
    return m.as_bytes()


class Box:
    def __init__(s, mail, platform):
        s.mail, s.p, s.hist, s.log, s.seq, s.quota = mail, platform, 1000, [], 0, None
        s.msgs, s.cals, s.events, s.contacts, s.cgroups = {}, {}, {}, {}, {}
        if platform == "google":
            s.labels = {i: {"id": i, "name": i, "type": "system"} for i in ("INBOX", "SENT", "DRAFT", "TRASH", "SPAM", "UNREAD", "STARRED", "IMPORTANT", "CHAT", "CATEGORY_UPDATES")}
            s.cals[mail] = {"id": mail, "summary": mail, "primary": True, "accessRole": "owner", "timeZone": "Europe/Berlin"}
        else:
            s.folders = {}
            for w, n in (("inbox", "Inbox"), ("sentitems", "Sent Items"), ("drafts", "Drafts"), ("archive", "Archive"), ("deleteditems", "Deleted Items"), ("junkemail", "Junk Email"), ("outbox", "Outbox")): s.folder(n, None, w)
            i = nid(); s.cals[i] = {"id": i, "name": "Calendar", "isDefaultCalendar": True, "canEdit": True, "owner": {"address": mail}}
        s.acl = {}

    def folder(s, name, parent=None, well=""):
        i = "F" + nid(); s.folders[i] = {"id": i, "displayName": name, "parent": parent, "well": well}; return i

    def note(s, kind, mid, **k): s.hist += 1; s.log.append((s.hist, kind, mid, k))


def box(mail, platform):
    b = S["boxes"].get(mail.lower())
    return b if b and b.p == platform else None


# ---------- control ----------
@app.post("/_sim/reset")
async def _r(): reset(); return {}
@app.post("/_sim/faults")
async def _f(r: Request): S["faults"] = await r.json(); return S["faults"]
@app.post("/_sim/set")
async def _set(r: Request): S.update({k: v for k, v in (await r.json()).items() if k in ("roles", "scopes")}); return {}
@app.get("/_sim/stats")
async def _st(): return {**S["stats"], "invites": S["invites"], "messages": sum(len(b.msgs) for b in S["boxes"].values())}
@app.get("/_sim/service-account")
async def _sa(): return {"type": "service_account", "client_email": "sa@sim.iam.gserviceaccount.com", "client_id": "1234567890", "private_key_id": "k1", "private_key": PEM}


def gmail_put(b, raw, labels, when=None):
    m = email.message_from_bytes(raw, policy=email.policy.default); i = nid()
    try: ts = parsedate_to_datetime(str(m["Date"])).timestamp()
    except Exception: ts = time.time()
    b.msgs[i] = {"id": i, "threadId": i, "raw": raw, "labels": set(labels), "ts": when or ts, "mid": str(m["Message-ID"] or "").strip()}; b.note("messagesAdded", i); return i


def graph_put(b, raw, folder, **k):
    m = email.message_from_bytes(raw, policy=email.policy.default); i = "M" + nid()
    try: ts = parsedate_to_datetime(str(m["Date"])).timestamp()
    except Exception: ts = time.time()
    b.msgs[i] = {"id": i, "raw": raw, "folder": folder, "isRead": True, "isDraft": False, "importance": "normal", "categories": [], "flag": "notFlagged", "ts": ts, "mid": str(m["Message-ID"] or "").strip(), "props": {}, "atts": [], "ck": nid(), "bcc": [], **k}; b.note("set", i, f=folder); return i


@app.post("/_sim/seed")
async def seed(r: Request):
    """{"platform","mailboxes":[...], "messages": n, "kind": "rich"|"plain"|"empty", "count", "domain", "prefix"}"""
    d = await r.json(); pl, names = d["platform"], d.get("mailboxes") or [f"{d.get('prefix', 'user')}{i:05d}@{d['domain']}" for i in range(d["count"])]
    for n in names:
        b = S["boxes"][n.lower()] = Box(n.lower(), pl); b.shared = "shared" in n
        if d.get("kind") == "rich": rich(b)
        elif d.get("kind") == "twins":      # real double copies in two places, and messages without a Message-ID
            two = [b.folder("One"), b.folder("Two")] if pl == "microsoft" else ["One", "Two"]
            if pl == "google":
                for x in two: b.labels[x] = {"id": x, "name": x, "type": "user"}
            for i in range(d.get("messages", 8)):
                for k, f in enumerate(two):
                    raw = raw_msg(i, to=n, mid=f"<twin{i}@partner.example>" if i % 2 else "")
                    gmail_put(b, raw, [f]) if pl == "google" else graph_put(b, raw, f, isRead=bool(k))
        else:
            for i in range(d.get("messages", 0)):
                raw = raw_msg(i, to=n, size=d.get("size", 0))
                gmail_put(b, raw, ["INBOX"] + (["UNREAD"] if i % 3 == 0 else [])) if pl == "google" else graph_put(b, raw, next(f for f, x in b.folders.items() if x["well"] == "inbox"), isRead=i % 3 != 0)
    return {"count": len(names)}


def rich(b):
    n, big = b.mail, base64.b64encode(random.Random(1).randbytes(3_700_000))
    inline = EmailMessage(policy=email.policy.SMTP); inline["From"], inline["To"], inline["Cc"], inline["Subject"], inline["Date"], inline["Message-ID"] = "Ünal <u@partner.example>", f"{n}, second@partner.example", "cc@partner.example", "Grüße mit Bild 😀", "Tue, 03 Feb 2026 10:00:00 +0530", "<inline-1@partner.example>"
    inline.set_content("Text äöü"); inline.add_alternative('<p>Bild äöü <img src="cid:pic1"></p>', subtype="html"); inline.get_payload()[1].add_related(b"\x89PNG....", "image", "png", cid="<pic1>", filename="pic.png")
    ms = [("inbox", raw_msg(1, to=n), {}), ("inbox", raw_msg(2, to=n, att=[("a.pdf", "application/pdf", b"%PDF-1.4 abc"), ("b ü.txt", "application/octet-stream", b"data\r\nmore")]), {"unread": 1, "star": 1}), ("inbox", inline.as_bytes(), {"cats": ["Finance"]}),
          ("sent", raw_msg(4, frm=n, to="x@partner.example", extra={"Bcc": "hidden@partner.example"}), {}), ("drafts", raw_msg(5, frm=n), {}), ("trash", raw_msg(6, to=n), {}), ("junk", raw_msg(7, to=n), {}), ("archive", raw_msg(8, to=n), {}), ("Projects/2024/Alpha", raw_msg(9, to=n, html=False), {"cats": ["Finance", "Red"]}),
          ("inbox", raw_msg(10, to=n, att=[("big.bin", "application/octet-stream", base64.b64decode(big))]), {}), ("inbox", raw_msg(11, to=n, mid=""), {}), ("inbox", raw_msg(12, to=n, mid="<dup@partner.example>"), {}), ("Projects", raw_msg(12, to=n, mid="<dup@partner.example>"), {})]
    signed = b"From: s@partner.example\r\nTo: " + n.encode() + b"\r\nSubject: Signed\r\nDate: Mon, 02 Mar 2026 09:00:00 +0000\r\nMessage-ID: <signed-1@partner.example>\r\nMIME-Version: 1.0\r\nContent-Type: multipart/signed; protocol=\"application/pkcs7-signature\"; micalg=sha-256; boundary=\"b1\"\r\n\r\n--b1\r\nContent-Type: text/plain\r\n\r\nSigned text\r\n--b1\r\nContent-Type: application/pkcs7-signature; name=smime.p7s\r\nContent-Transfer-Encoding: base64\r\nContent-Disposition: attachment; filename=smime.p7s\r\n\r\nMIIB\r\n--b1--\r\n"
    ms.append(("inbox", signed, {}))
    ev = [dict(uid="single-1@x", title="Dentist", loc="Berlin", s="2026-03-02T09:00:00", e="2026-03-02T10:00:00", att=["b@a.example", "ext@partner.example"]), dict(uid="allday-1@x", title="Holiday", day=("2026-04-06", "2026-04-07")),
          dict(uid="weekly-1@x", title="Team", s="2026-03-23T09:00:00", e="2026-03-23T09:30:00", rule="FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20260430T215959Z", att=["b@a.example"], cancel="2026-03-30T09:00:00", move=("2026-04-01T09:00:00", "2026-04-01T14:00:00", "2026-04-01T14:30:00")),
          dict(uid="monthly-1@x", title="Board", s="2026-01-13T15:00:00", e="2026-01-13T16:00:00", rule="FREQ=MONTHLY;BYDAY=2TU;COUNT=6")]
    if b.p == "google":
        L = {"inbox": "INBOX", "sent": "SENT", "drafts": "DRAFT", "trash": "TRASH", "junk": "SPAM"}
        def lab(name):
            hit = next((i for i, l in b.labels.items() if l["name"] == name), None)
            if not hit: hit = "Label_" + nid(); b.labels[hit] = {"id": hit, "name": name, "type": "user"}
            return hit
        lab("Projects")
        for f, raw, x in ms: gmail_put(b, raw, ([L[f]] if f in L else [] if f == "archive" else [lab(f)]) + [lab(c) for c in x.get("cats", [])] + (["UNREAD"] if x.get("unread") else []) + (["STARRED"] if x.get("star") else []))
        c2 = nid() + "@group.calendar.google.com"; b.cals[c2] = {"id": c2, "summary": "Private plans", "accessRole": "owner", "timeZone": "Europe/Berlin"}; b.cals["holidays"] = {"id": "holidays", "summary": "Holidays", "accessRole": "reader"}; b.acl[b.mail] = [{"id": "1", "role": "reader", "scope": {"type": "user", "value": "b@a.example"}}, {"id": "2", "role": "owner", "scope": {"type": "user", "value": b.mail}}]
        ev.append(dict(uid="odd-1@x", title="Twice a month", s="2026-01-10T15:00:00", e="2026-01-10T16:00:00", rule="FREQ=MONTHLY;BYMONTHDAY=10,20"))
        for v in ev:
            t = lambda x: {"dateTime": x + "+00:00" if False else x, "timeZone": "Europe/Berlin"}
            i = nid(); e = {"id": i, "iCalUID": v["uid"], "status": "confirmed", "summary": v["title"], "location": v.get("loc", ""), "description": "Text", "updated": "1", "organizer": {"email": b.mail}, "attendees": [{"email": a, "responseStatus": "accepted"} for a in v.get("att", [])], "start": {"date": v["day"][0]} if "day" in v else t(v["s"]), "end": {"date": v["day"][1]} if "day" in v else t(v["e"]), **({"recurrence": ["RRULE:" + v["rule"]]} if "rule" in v else {})}
            cal = b.events.setdefault(b.mail, {}); cal[i] = e
            if "cancel" in v: cal[i + "_c"] = {"id": i + "_c", "recurringEventId": i, "iCalUID": v["uid"], "status": "cancelled", "originalStartTime": t(v["cancel"]), "updated": "1"}
            if "move" in v: cal[i + "_m"] = {**e, "id": i + "_m", "recurringEventId": i, "originalStartTime": t(v["move"][0]), "start": t(v["move"][1]), "end": t(v["move"][2]), "summary": "Team moved"}; cal[i + "_m"].pop("recurrence")
        b.events[c2] = {"p1": {"id": "p1", "iCalUID": "p1@x", "status": "confirmed", "summary": "Trip", "updated": "1", "start": {"date": "2026-07-01"}, "end": {"date": "2026-07-05"}}}
        b.cgroups["contactGroups/g1"] = "Friends"
        b.contacts["people/c1"] = {"names": [{"givenName": "Zoë", "familyName": "Müller", "displayName": "Zoë Müller"}], "emailAddresses": [{"value": f"z{k}@partner.example", "type": "work"} for k in range(5)], "phoneNumbers": [{"value": "+49 30 123", "type": "mobile"}, {"value": "+49 30 456", "type": "work"}], "organizations": [{"name": "ACME", "title": "CTO"}], "birthdays": [{"date": {"month": 5, "day": 4}}], "biographies": [{"value": "Note"}], "userDefined": [{"key": "Customer no", "value": "77"}], "addresses": [{"streetAddress": "Street 1", "city": "Berlin", "type": "home"}], "memberships": [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g1"}}], "etag": "1"}
        b.contacts["people/c2"] = {"emailAddresses": [{"value": "only@partner.example"}], "etag": "1"}
    else:
        def fo(path):
            par = None
            for nme in path.split("/"): par = next((i for i, x in b.folders.items() if x["displayName"] == nme and x["parent"] == par), None) or b.folder(nme, par)
            return par
        W = {"inbox": "inbox", "sent": "sentitems", "drafts": "drafts", "trash": "deleteditems", "junk": "junkemail", "archive": "archive"}
        for f, raw, x in ms:
            fid = next(i for i, y in b.folders.items() if y["well"] == W[f]) if f in W else fo(f)
            graph_put(b, raw.replace(b"Bcc: hidden@partner.example\r\n", b""), fid, isRead=not x.get("unread"), flag="flagged" if x.get("star") else "notFlagged", categories=x.get("cats", []), isDraft=f == "drafts", bcc=["hidden@partner.example"] if f == "sent" else [])
        cal = next(iter(b.cals))
        for v in ev:
            i = "E" + nid(); u = lambda x: datetime.fromisoformat(x).replace(tzinfo=ZoneInfo("Europe/Berlin")).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.0000000")
            e = {"id": i, "cal": cal, "iCalUId": v["uid"], "subject": v["title"], "location": {"displayName": v.get("loc", "")}, "body": {"contentType": "html", "content": "<p>Text</p>"}, "originalStartTimeZone": "W. Europe Standard Time", "isAllDay": "day" in v, "start": {"dateTime": (v["day"][0] + "T00:00:00.0000000") if "day" in v else u(v["s"]), "timeZone": "UTC"}, "end": {"dateTime": (v["day"][1] + "T00:00:00.0000000") if "day" in v else u(v["e"]), "timeZone": "UTC"},
                 "organizer": {"emailAddress": {"address": b.mail}}, "attendees": [{"type": "required", "status": {"response": "accepted"}, "emailAddress": {"address": a, "name": a}} for a in v.get("att", [])], "showAs": "busy", "isReminderOn": True, "reminderMinutesBeforeStart": 15, "changeKey": nid(), "type": "seriesMaster" if "rule" in v else "singleInstance", "x": {}, "props": {}}
            if v["uid"].startswith("weekly"): e["recurrence"] = {"pattern": {"type": "weekly", "interval": 1, "daysOfWeek": ["monday", "wednesday"], "firstDayOfWeek": "sunday"}, "range": {"type": "endDate", "startDate": "2026-03-23", "endDate": "2026-04-30"}}
            if v["uid"].startswith("monthly"): e["recurrence"] = {"pattern": {"type": "relativeMonthly", "interval": 1, "daysOfWeek": ["tuesday"], "index": "second"}, "range": {"type": "numbered", "startDate": "2026-01-13", "numberOfOccurrences": 6}}
            if "cancel" in v: e["x"][u(v["cancel"])[:16]] = None
            if "move" in v: e["x"][u(v["move"][0])[:16]] = {"subject": "Team moved", "start": {"dateTime": u(v["move"][1]), "timeZone": "UTC"}, "end": {"dateTime": u(v["move"][2]), "timeZone": "UTC"}}
            b.events[i] = e
        b.contacts["C1"] = {"id": "C1", "givenName": "Zoë", "surname": "Müller", "displayName": "Zoë Müller", "emailAddresses": [{"address": "z0@partner.example"}], "mobilePhone": "+49 30 123", "businessPhones": ["+49 30 456"], "companyName": "ACME", "jobTitle": "CTO", "birthday": "1980-05-04T11:59:00Z", "personalNotes": "Note", "categories": ["Friends"], "homeAddress": {"street": "Street 1", "city": "Berlin"}, "changeKey": "1", "photo": b"\xff\xd8\xffJPG", "folder": "contacts", "props": {}}


@app.post("/_sim/mutate")
async def mutate(r: Request):
    """Changes that a user makes in the source between two runs."""
    d = await r.json(); b = S["boxes"][d["mailbox"]]; g = b.p == "google"
    if d.get("add"): raw = raw_msg(100, d["add"], to=b.mail); gmail_put(b, raw, ["INBOX", "UNREAD"]) if g else graph_put(b, raw, next(f for f, x in b.folders.items() if x["well"] == "inbox"), isRead=False)
    for k, subj in (("read", d.get("read")), ("delete", d.get("delete")), ("move", d.get("move"))):
        if not subj: continue
        i = next(i for i, m in b.msgs.items() if f"Subject: {subj}\r\n".encode() in m["raw"]); m = b.msgs[i]
        if k == "read":
            if g: m["labels"].discard("UNREAD"); b.note("labelsRemoved", i)
            else: m["isRead"], m["ck"] = True, nid(); b.note("set", i, f=m["folder"])
        if k == "delete":
            del b.msgs[i]; b.note("messagesDeleted", i) if g else b.note("del", i, f=m["folder"])
        if k == "move":
            if g: m["labels"] ^= {"INBOX", "TRASH"}; b.note("labelsAdded", i)
            else: old = m["folder"]; m["folder"], m["ck"] = next(f for f, x in b.folders.items() if x["well"] == "archive"), nid(); b.note("del", i, f=old); b.note("set", i, f=m["folder"])
    if d.get("event"):
        for c in (b.events.get(b.mail, {}) if g else b.events).values():
            if c.get("summary", c.get("subject")) == d["event"][0]: c["summary" if g else "subject"] = d["event"][1]; c["updated"], c["changeKey"] = nid(), nid()
    if d.get("expire_history"): b.log, b.floor = [], b.hist + 1; b.hist += 5
    return {}


@app.get("/_sim/dump/{mail}")
async def dump(mail: str):
    b = S["boxes"][mail]; g = b.p == "google"; name = lambda f: "/".join(path(b, f))
    ms = [{"subject": str(email.message_from_bytes(m["raw"], policy=email.policy.default)["Subject"]), "where": sorted(b.labels[l]["name"] for l in m["labels"]) if g else name(m["folder"]), "ts": m["ts"], "mid": m["mid"], **({} if g else {k: m[k] for k in ("isRead", "isDraft", "flag", "categories")}), "natts": len(m.get("atts", []))} for m in b.msgs.values()]
    return {"messages": ms, "events": [{k: v for k, v in e.items() if k not in ("photo",)} for e in ([e for c in b.events.values() for e in c.values()] if g else b.events.values())], "contacts": [{k: v for k, v in c.items() if k != "photo"} for c in b.contacts.values()], "acl": b.acl, "cals": list(b.cals.values())}


def path(b, f):
    p = []
    while f: p.insert(0, b.folders[f]["displayName"]); f = b.folders[f]["parent"]
    return p


# ---------- faults and authentication ----------
def gate(r, create=False, user=""):
    st, f = S["stats"], S["faults"]; st["requests"] = st.get("requests", 0) + 1; g = "graph" not in r.url.path
    if f.get("only") and f["only"] not in r.url.path: f = {}
    if random.random() < f.get("throttle", 0): st["throttled"] = st.get("throttled", 0) + 1; raise Stop(err(429, "rateLimitExceeded" if g else "TooManyRequests", g=g, **{"Retry-After": "1"}))
    if random.random() < f.get("error", 0): st["errors"] = st.get("errors", 0) + 1; raise Stop(err(503, "backendError" if g else "ServiceUnavailable", g=g))
    if f.get("deny") and user in f["deny"]: raise Stop(err(403, "forbidden" if g else "ErrorAccessDenied", "Access is denied", g=g))
    return create and random.random() < f.get("lost_answer", 0)      # the item is stored but the answer is an error


def auth(r, scope=None):
    t = S["tokens"].get(r.headers.get("authorization", "")[7:]); g = "graph" not in r.url.path
    if not t or t["exp"] < time.time(): raise Stop(err(401, "authError" if g else "InvalidAuthenticationToken", g=g))
    if g and scope and not any(x in t["scopes"] for x in scope): raise Stop(err(403, "insufficientPermissions", g=True))
    return t


@app.post("/google/token")
async def g_token(r: Request):
    f = await r.form()
    try: a = jwt.decode(f["assertion"], KEY.public_key(), ["RS256"], audience="https://oauth2.googleapis.com/token")
    except Exception as e: return JSONResponse({"error": "invalid_grant", "error_description": str(e)}, 400)
    if S["faults"].get("revoked"): return JSONResponse({"error": "invalid_grant", "error_description": "Token has been revoked"}, 400)
    if not box(a["sub"], "google"): return JSONResponse({"error": "invalid_grant", "error_description": "Invalid email or User ID"}, 400)
    sc = [s.rsplit("/", 1)[-1] for s in a["scope"].split()]
    if S["scopes"] is not None and set(sc) - set(S["scopes"]): return JSONResponse({"error": "unauthorized_client", "error_description": "Client is unauthorized to retrieve access tokens using this method, or client not authorized for any of the scopes requested."}, 401)
    t = nid(); S["tokens"][t] = {"user": a["sub"], "scopes": sc, "exp": time.time() + S["faults"].get("token_life", 3600)}; return {"access_token": t, "expires_in": 3600, "token_type": "Bearer"}


@app.post("/ms/{tenant}/oauth2/v2.0/token")
async def m_token(tenant: str, r: Request):
    f = await r.form()
    if f.get("client_secret") != "sim-secret": return JSONResponse({"error": "invalid_client", "error_description": "AADSTS7000215: Invalid client secret provided."}, 401)
    t = jwt.encode({"roles": S["roles"], "n": nid()}, "x" * 32, "HS256"); S["tokens"][t] = {"exp": time.time() + S["faults"].get("token_life", 3600), "scopes": S["roles"]}; return {"access_token": t, "expires_in": 3599}


# ---------- Google ----------
def pg(items, r, key, size):
    n = int(r.query_params.get("maxResults") or r.query_params.get("pageSize") or size); o = int(r.query_params.get("pageToken") or 0)
    return {key: items[o:o + n], **({"nextPageToken": str(o + n)} if o + n < len(items) else {})}


@app.get("/google/admin/directory/v1/users")
async def g_users(r: Request):
    auth(r, ["admin.directory.user.readonly"]); gate(r)
    if r.query_params.get("showDeleted"): return {"users": [{"id": "d1", "primaryEmail": "gone@a.example", "name": {"fullName": "Gone"}}]} if any(m.endswith("@a.example") and b.p == "google" for m, b in S["boxes"].items()) else {}
    dom = auth(r)["user"].split("@")[1]
    return pg([{"id": m, "primaryEmail": m, "name": {"fullName": m.split("@")[0]}, "aliases": ["alias." + m], "isMailboxSetup": True} for m, b in S["boxes"].items() if b.p == "google" and m.endswith("@" + dom)], r, "users", 100)


@app.get("/google/admin/directory/v1/groups")
async def g_groups(r: Request): auth(r); return {"groups": [{"id": "g", "email": "all@" + auth(r)["user"].split("@")[1], "name": "All", "directMembersCount": "3"}]}
@app.get("/google/admin/directory/v1/customer/my_customer/resources/calendars")
async def g_res(r: Request): auth(r); return {"items": []}
@app.get("/google/admin/reports/v1/usage/users/all/dates/{d}")
async def g_usage(d: str, r: Request):
    auth(r); return pg([{"entity": {"userEmail": m}, "parameters": [{"name": "accounts:gmail_used_quota_in_mb", "intValue": str(1 + sum(len(x["raw"]) for x in b.msgs.values()) // 1048576)}, {"name": "accounts:total_quota_in_mb", "intValue": "30720"}]} for m, b in S["boxes"].items() if b.p == "google"], r, "usageReports", 1000)


G = "/google/gmail/v1/users/me"
def gb_(r, *sc): t = auth(r, sc or ["gmail.readonly", "gmail.modify"]); return box(t["user"], "google")
def lost(): return err(500, "backendError", g=True)


@app.get(G + "/profile")
async def g_prof(r: Request): b = gb_(r); gate(r, user=b.mail); return {"emailAddress": b.mail, "messagesTotal": len(b.msgs), "historyId": str(b.hist)}
@app.get(G + "/labels")
async def g_lab(r: Request): return {"labels": list(gb_(r).labels.values())}
@app.post(G + "/labels")
async def g_labn(r: Request):
    b, d = gb_(r, "gmail.modify"), await r.json()
    if any(l["name"].lower() == d["name"].lower() for l in b.labels.values()): return err(409, "aborted", "Label name exists or conflicts", g=True)
    i = "Label_" + nid(); b.labels[i] = {"id": i, "name": d["name"], "type": "user"}; return b.labels[i]
@app.get(G + "/settings/delegates")
async def g_del(r: Request): return {"delegates": [{"delegateEmail": "b@a.example"}] if gb_(r).mail == "a@a.example" else []}
@app.get(G + "/settings/filters")
async def g_fil(r: Request): return {}


@app.get(G + "/messages")
async def g_list(r: Request):
    b = gb_(r); gate(r, user=b.mail); ms = list(b.msgs.values())[::-1]
    for t in (r.query_params.get("q") or "").split():
        k, v = t.split(":", 1)
        if k == "after": ms = [m for m in ms if m["ts"] >= int(v)]
        if k == "before": ms = [m for m in ms if m["ts"] < int(v)]
        if k == "rfc822msgid": ms = [m for m in ms if m["mid"].strip("<>") == v]
        if k == "has": ms = [m for m in ms if b"attachment" in m["raw"]]
        if k == "larger": ms = [m for m in ms if len(m["raw"]) > 25 * 1048576]
    j = pg([{"id": m["id"], "threadId": m["threadId"]} for m in ms], r, "messages", 100); j["resultSizeEstimate"] = len(ms); return j


@app.get(G + "/messages/{i}")
async def g_get(i: str, r: Request):
    b = gb_(r); gate(r, user=b.mail); m = b.msgs.get(i)
    if not m: return err(404, "notFound", "Requested entity was not found.", g=True)
    j = {"id": i, "threadId": i, "labelIds": sorted(m["labels"]), "internalDate": str(int(m["ts"] * 1000)), "sizeEstimate": len(m["raw"])}
    f = r.query_params.get("format")
    if f == "raw": j["raw"] = base64.urlsafe_b64encode(m["raw"]).decode().rstrip("=")
    if f == "metadata": j["payload"] = {"headers": [{"name": "Message-ID", "value": m["mid"]}]}
    return j


@app.post(G + "/messages/{i}/modify")
async def g_mod(i: str, r: Request):
    b, d = gb_(r, "gmail.modify"), await r.json(); m = b.msgs[i]
    if set(d.get("addLabelIds", []) + d.get("removeLabelIds", [])) & {"SENT", "DRAFT"}: return err(400, "invalidArgument", "Invalid label", g=True)
    m["labels"] |= set(d.get("addLabelIds", [])); m["labels"] -= set(d.get("removeLabelIds", [])); return {}


def related(body, ct):
    bd = re.search(r"boundary=\"?([^\";]+)", ct).group(1).encode(); a, raw = body.split(b"--" + bd + b"\r\n")[1:3]
    return json.loads(a.split(b"\r\n\r\n", 1)[1]), raw.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--" + bd + b"--", 1)[0]


@app.post("/google/upload/gmail/v1/users/me/messages/import")
async def g_imp(r: Request):
    b = gb_(r, "gmail.modify", "gmail.insert"); bad = gate(r, True, b.mail); d, raw = related(await r.body(), r.headers["content-type"])
    if b.quota and sum(len(m["raw"]) for m in b.msgs.values()) > b.quota: return err(403, "storageQuotaExceeded", "The user's storage quota has been exceeded.", g=True)
    if "DRAFT" in d.get("labelIds", []) or [x for x in d.get("labelIds", []) if x not in b.labels]: return err(400, "invalidArgument", "Invalid label", g=True)
    if "From:" not in raw[:20000].decode("latin1"): return err(400, "invalidArgument", "From header required", g=True)
    i = gmail_put(b, raw, d.get("labelIds", [])); return lost() if bad else {"id": i, "threadId": i, "labelIds": d.get("labelIds", [])}


@app.post("/google/upload/gmail/v1/users/me/drafts")
async def g_dra(r: Request): b = gb_(r, "gmail.modify"); bad = gate(r, True); _, raw = related(await r.body(), r.headers["content-type"]); i = gmail_put(b, raw, ["DRAFT"]); return lost() if bad else {"id": "r" + i, "message": {"id": i}}


@app.get(G + "/history")
async def g_his(r: Request):
    b, s = gb_(r), int(r.query_params["startHistoryId"]); gate(r)
    if s < getattr(b, "floor", 0): return err(404, "notFound", g=True)
    return {**pg([{"id": str(h), k: [{"message": {"id": i, "threadId": i}}]} for h, k, i, _ in b.log if h > s], r, "history", 100), "historyId": str(b.hist)}


GC = "/google/calendar/v3"
def gc(r, w=False): return box(auth(r, ["calendar"] if w else ["calendar", "calendar.readonly"])["user"], "google")
def cid(b, c): return b.mail if c == "primary" else c
@app.get(GC + "/users/me/calendarList")
async def c_list(r: Request): return {"items": list(gc(r).cals.values())}
@app.post(GC + "/calendars")
async def c_new(r: Request): b, d = gc(r, True), await r.json(); i = nid() + "@group.calendar.google.com"; b.cals[i] = {**d, "id": i, "accessRole": "owner"}; return b.cals[i]
@app.get(GC + "/calendars/{c}/acl")
async def c_acl(c: str, r: Request): b = gc(r); return {"items": b.acl.get(cid(b, c), [])}
@app.post(GC + "/calendars/{c}/acl")
async def c_acln(c: str, r: Request): b = gc(r, True); b.acl.setdefault(cid(b, c), []).append({"id": nid(), **await r.json()}); S["invites"] += r.query_params.get("sendNotifications") != "false"; return {}
@app.get(GC + "/calendars/{c}/events")
async def e_list(c: str, r: Request):
    b = gc(r); gate(r); es = list(b.events.get(cid(b, c), {}).values()); u = r.query_params.get("iCalUID")
    return pg([e for e in es if not u or e["iCalUID"] == u], r, "items", 250)
@app.get(GC + "/calendars/{c}/events/{i}")
async def e_get(c: str, i: str, r: Request): b = gc(r); e = b.events.get(cid(b, c), {}).get(i); return e or err(404, "notFound", g=True)


def occ(e):
    s = e["start"]; d0 = datetime.fromisoformat(s.get("date") or s["dateTime"][:19]); z = ZoneInfo(s.get("timeZone") or "UTC"); rule = e["recurrence"][0][6:]
    m = re.search(r"UNTIL=(\d{8}T\d{6})Z", rule)
    if m: rule = rule.replace(m.group(0), "UNTIL=" + datetime.strptime(m.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=UTC).astimezone(z).strftime("%Y%m%dT%H%M%S"))
    return [(x, x.replace(tzinfo=z)) for x in list(rrulestr(rule, dtstart=d0))[:500]]


@app.post(GC + "/calendars/{c}/events/import")
async def e_imp(c: str, r: Request):
    b, d = gc(r, True), await r.json(); gate(r)
    if not all(k in d for k in ("iCalUID", "start", "end")): return err(400, "required", g=True)
    es = b.events.setdefault(cid(b, c), {}); old = next((k for k, e in es.items() if e["iCalUID"] == d["iCalUID"] and "recurringEventId" not in e), None); i = old or nid()
    es[i] = {**d, "id": i, "status": "confirmed", "updated": nid()}; return es[i]


@app.get(GC + "/calendars/{c}/events/{i}/instances")
async def e_ins(c: str, i: str, r: Request):
    b = gc(r); es = b.events[cid(b, c)]; e, want = es[i], r.query_params["originalStart"]
    for l, z in occ(e):
        if (want == l.date().isoformat()) if len(want) == 10 else datetime.fromisoformat(want) == z:
            k = f"{i}_{l:%Y%m%dT%H%M%S}"; return {"items": [es.get(k) or {**{a: v for a, v in e.items() if a != "recurrence"}, "id": k, "recurringEventId": i, "originalStartTime": {"date": want} if len(want) == 10 else {"dateTime": l.isoformat(), "timeZone": e["start"]["timeZone"]}}]}
    return {"items": []}
@app.patch(GC + "/calendars/{c}/events/{i}")
async def e_pat(c: str, i: str, r: Request):
    b, d = gc(r, True), await r.json(); es = b.events[cid(b, c)]; S["invites"] += r.query_params.get("sendUpdates") != "none"
    if i not in es:
        m, k = i.split("_"); e = es[m]; l = datetime.strptime(k, "%Y%m%dT%H%M%S"); es[i] = {**{a: v for a, v in e.items() if a != "recurrence"}, "id": i, "recurringEventId": m, "originalStartTime": {"date": l.date().isoformat()} if "date" in e["start"] else {"dateTime": l.isoformat(), "timeZone": e["start"]["timeZone"]}}
    es[i].update(d); return es[i]


PV = "/google/people/v1"
def gp(r, w=False): return box(auth(r, ["contacts"] if w else ["contacts", "contacts.readonly"])["user"], "google")
@app.get(PV + "/people/me/connections")
async def p_list(r: Request): b = gp(r); gate(r); j = pg([{"resourceName": k, "etag": v["etag"], **({"clientData": v.get("clientData", [])} if "clientData" in r.query_params["personFields"] else {})} for k, v in b.contacts.items()], r, "connections", 100); j["totalItems"] = len(b.contacts); return j
@app.get(PV + "/contactGroups")
async def p_gr(r: Request): return {"contactGroups": [{"resourceName": k, "name": v, "groupType": "USER_CONTACT_GROUP"} for k, v in gp(r).cgroups.items()] + [{"resourceName": "contactGroups/myContacts", "name": "myContacts", "groupType": "SYSTEM_CONTACT_GROUP"}]}
@app.post(PV + "/contactGroups")
async def p_grn(r: Request): b = gp(r, True); i = "contactGroups/" + nid(); b.cgroups[i] = (await r.json())["contactGroup"]["name"]; return {"resourceName": i}
@app.post(PV + "/contactGroups/{g}/members:modify")
async def p_mem(g: str, r: Request):
    b = gp(r, True)
    for x in (await r.json())["resourceNamesToAdd"]: b.contacts[x].setdefault("memberships", []).append({"contactGroupMembership": {"contactGroupResourceName": "contactGroups/" + g}})
    return {}
@app.post(PV + "/people:createContact")
async def p_new(r: Request): b = gp(r, True); bad = gate(r, True); i = "people/" + nid(); b.contacts[i] = {**await r.json(), "etag": nid()}; return lost() if bad else {"resourceName": i, "etag": "x"}
@app.get(PV + "/people/{i}")
async def p_get(i: str, r: Request): c = gp(r).contacts.get("people/" + i); return {"resourceName": "people/" + i, **{k: v for k, v in c.items() if k != "photo"}} if c else err(404, "notFound", g=True)
@app.patch(PV + "/people/{i}")
async def p_pat(i: str, r: Request):
    b, d = gp(r, True), await r.json(); i, op = i.split(":")
    if op == "updateContactPhoto": b.contacts["people/" + i]["photo"] = d["photoBytes"]; return {}
    b.contacts["people/" + i].update(d, etag=nid()); return {}


# ---------- Microsoft ----------
M = "/graph/v1.0"
def mb(r, u, *roles):
    auth(r)
    if roles and not any(x in S["roles"] for x in roles): raise Stop(err(403, "ErrorAccessDenied", "Access is denied. Check credentials and try again."))
    b = box(u, "microsoft")
    if not b: raise Stop(err(404, "ErrorInvalidUser", "The requested user is invalid."))
    return b
def R(r, i): return i[2:] if i.startswith("R-") else i
def link(r, **q):
    from urllib.parse import urlencode
    return str(r.url.replace(query=urlencode({**dict(r.query_params), **q})))
def mp(items, r, size=10):
    n, o = int(r.query_params.get("$top") or size), int(r.query_params.get("$skip") or 0); return {"value": items[o:o + n], **({"@odata.nextLink": link(r, **{"$skip": o + n})} if o + n < len(items) else {}), **({"@odata.count": len(items)} if r.query_params.get("$count") else {})}


@app.get(M + "/organization")
async def m_org(r: Request): auth(r); return {"value": [{"displayName": "Sim", "verifiedDomains": [{"name": "m.example", "isDefault": True}]}]}
@app.get(M + "/users")
async def m_users(r: Request): auth(r); gate(r); return mp([{"id": m, "displayName": m.split("@")[0], "mail": m, "userPrincipalName": m, "proxyAddresses": ["SMTP:" + m, "smtp:alias." + m], "accountEnabled": not getattr(b, "shared", False), "assignedPlans": [{"service": "exchange", "capabilityStatus": "Enabled"}], "userType": "Member"} for m, b in S["boxes"].items() if b.p == "microsoft"], r, 100)
@app.get(M + "/groups")
async def m_gr(r: Request): auth(r); return {"value": []}
@app.get(M + "/reports/getMailboxUsageDetail(period='D7')")
async def m_us(r: Request):
    auth(r); return Response("\ufeffReport Refresh Date,User Principal Name,Storage Used (Byte),Prohibit Send/Receive Quota (Byte),Item Count,Has Archive,Recipient Type\n" + "\n".join(f"2026-01-01,{m},{sum(len(x['raw']) for x in b.msgs.values())},53687091200,{len(b.msgs)},False,{'Shared' if getattr(b, 'shared', False) else 'User'}" for m, b in S["boxes"].items() if b.p == "microsoft"))
@app.get(M + "/users/{u}/mailboxSettings")
async def m_set(u: str, r: Request): mb(r, u); return {"userPurpose": "user"}
@app.get(M + "/users/{u}/settings/exchange")
async def m_ex(u: str, r: Request): mb(r, u); return {"primaryMailboxId": "MBX:" + u}


def fj(b, i): f = b.folders[i]; return {"id": i, "displayName": f["displayName"], "childFolderCount": sum(x["parent"] == i for x in b.folders.values()), "totalItemCount": sum(m["folder"] == i for m in b.msgs.values()), "type": "IPF.Note"}
def ff(b, f): return next((i for i, x in b.folders.items() if i == f or x["well"] == f), None)


@app.get(M + "/users/{u}/mailFolders")
async def f_list(u: str, r: Request): b = mb(r, u, "Mail.ReadWrite", "Mail.Read"); gate(r, user=u); return mp([fj(b, i) for i, x in b.folders.items() if not x["parent"]], r)
@app.post(M + "/users/{u}/mailFolders")
@app.post(M + "/users/{u}/mailFolders/{f}/childFolders")
async def f_new(u: str, r: Request, f: str | None = None):
    b, n = mb(r, u, "Mail.ReadWrite"), (await r.json())["displayName"]
    if any(x["displayName"].lower() == n.lower() and x["parent"] == f for x in b.folders.values()): return err(409, "ErrorFolderExists", "A folder with the specified name already exists.")
    return JSONResponse(fj(b, b.folder(n, f)), 201)
@app.get(M + "/users/{u}/mailFolders/{f}/childFolders")
async def f_ch(u: str, f: str, r: Request): b = mb(r, u); return mp([fj(b, i) for i, x in b.folders.items() if x["parent"] == f], r)
@app.get(M + "/users/{u}/mailFolders/inbox/messageRules")
async def f_ru(u: str, r: Request): return {"value": []}
@app.get(M + "/users/{u}/mailFolders/{f}")
async def f_get(u: str, f: str, r: Request): b = mb(r, u); i = ff(b, f); return fj(b, i) if i else err(404, "ErrorItemNotFound")


def mj(m): return {"id": m["id"], "parentFolderId": m["folder"], "receivedDateTime": datetime.fromtimestamp(m["ts"], UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "isRead": m["isRead"], "isDraft": m["isDraft"], "importance": m["importance"], "categories": m["categories"], "flag": {"flagStatus": m["flag"]}, "internetMessageId": m["mid"], "changeKey": m["ck"], "bccRecipients": [{"emailAddress": {"address": a}} for a in m["bcc"]]}


@app.get(M + "/users/{u}/mailFolders/{f}/messages/delta")
async def m_delta(u: str, f: str, r: Request):
    b = mb(r, u, "Mail.ReadWrite", "Mail.Read"); gate(r, user=u); q = r.query_params; n = int((re.search(r"maxpagesize=(\d+)", r.headers.get("prefer", "")) or [0, "10"])[1])
    if f not in b.folders: return err(404, "ErrorItemNotFound")
    if "$deltatoken" in q:
        t = int(q["$deltatoken"])
        if t < getattr(b, "floor", 0): return err(410, "SyncStateNotFound", "The sync state generation is not found")
        last = {}
        for h, k, i, x in b.log:
            if h > t and x.get("f") == f: last[i] = k
        return {"value": [{"id": i, "@removed": {"reason": "deleted"}} if k == "del" else mj(b.msgs[i]) for i, k in last.items() if k == "del" or i in b.msgs], "@odata.deltaLink": str(r.url).split("?")[0] + f"?$deltatoken={b.hist}"}
    o, h = int(q.get("$skiptoken", "0:0").split(":")[0]), int(q.get("$skiptoken", f"0:{b.hist}").split(":")[1]); ms = [m for m in b.msgs.values() if m["folder"] == f]; base = str(r.url).split("?")[0]
    return {"value": [mj(m) for m in ms[o:o + n]], **({"@odata.nextLink": f"{base}?$skiptoken={o + n}:{h}"} if o + n < len(ms) else {"@odata.deltaLink": f"{base}?$deltatoken={h}"})}


def flt(q, x, mid):
    if m := re.search(r"ep/value eq '([^']+)'", q): return m.group(1) in x["props"].values()
    if m := re.search(r"(?:internetMessageId|iCalUId) eq '([^']+)'", q): return mid == m.group(1)
    if "hasAttachments" in q: return b"attachment" in x["raw"]
    return True


@app.get(M + "/users/{u}/messages")
async def m_list(u: str, r: Request): b = mb(r, u); q = r.query_params.get("$filter", ""); return mp([mj(m) for m in b.msgs.values() if flt(q, m, m["mid"])], r)


def compose(d):
    m = EmailMessage(policy=email.policy.SMTP); ad = lambda k: ", ".join(email.utils.formataddr((x["emailAddress"].get("name", ""), x["emailAddress"]["address"])) for x in d.get(k, []))
    from email.headerregistry import Address
    def al(k): return tuple(Address(display_name=x["emailAddress"].get("name", ""), addr_spec=x["emailAddress"]["address"]) for x in d.get(k, []))
    if d.get("from"): f = d["from"]["emailAddress"]; m["From"] = Address(display_name=f.get("name", ""), addr_spec=f["address"])
    for h, k in (("To", "toRecipients"), ("Cc", "ccRecipients")):
        if d.get(k): m[h] = al(k)
    m["Subject"] = d.get("subject", ""); m["Message-ID"] = d.get("internetMessageId") or f"<{nid()}@outlook.example>"
    p = {x["id"]: x["value"] for x in d.get("singleValueExtendedProperties", [])}
    if "SystemTime 0x0039" in p: m["Date"] = format_datetime(datetime.fromisoformat(p["SystemTime 0x0039"].replace("Z", "+00:00")))
    m.set_content(d["body"]["content"], subtype="html" if d["body"]["contentType"] == "html" else "plain", cte="base64"); return m, p


@app.post(M + "/users/{u}/mailFolders/{f}/messages")
async def m_new(u: str, f: str, r: Request):
    b = mb(r, u, "Mail.ReadWrite"); bad = gate(r, True, u); raw = await r.body()
    if len(raw) > 4 * 1048576 + 200000: return err(413, "RequestEntityTooLarge")
    d = json.loads(raw); m, p = compose(d); ts = datetime.fromisoformat(p.get("SystemTime 0x0E06", datetime.now(UTC).isoformat()).replace("Z", "+00:00")).timestamp(); fl = int(p.get("Integer 0x0E07", "8"))
    i = "M" + nid(); b.msgs[i] = {"id": i, "raw": b"", "msg": d, "folder": f, "isRead": bool(fl & 1), "isDraft": bool(fl & 8), "importance": d.get("importance", "normal"), "categories": d.get("categories", []), "flag": d.get("flag", {}).get("flagStatus", "notFlagged"), "ts": ts, "mid": str(m["Message-ID"]), "props": p, "atts": [], "ck": nid(), "bcc": [x["emailAddress"]["address"] for x in d.get("bccRecipients", [])]}
    b.msgs[i]["atts"] = [{"name": a["name"], "type": a["contentType"], "data": base64.b64decode(a["contentBytes"]), "cid": a.get("contentId"), "inline": a["isInline"]} for a in d.get("attachments", [])]; build(b.msgs[i]); b.note("set", i, f=f)
    return err(500, "ErrorInternalServerError") if bad else JSONResponse(mj(b.msgs[i]), 201)


def build(x):
    m, _ = compose(x["msg"])
    for a in x["atts"]:
        if a["type"] == "message/rfc822": m.add_attachment(email.message_from_bytes(a["data"], policy=email.policy.SMTP), filename=a["name"])
        else: t = (a["type"] or "application/octet-stream").split("/"); m.add_attachment(a["data"], maintype=t[0], subtype=t[1], filename=a["name"], **({"cid": f"<{a['cid']}>"} if a["cid"] else {}))
    x["raw"] = m.as_bytes()


def getm(b, i):
    m = b.msgs.get(R(None, i))
    if not m: raise Stop(err(404, "ErrorItemNotFound", "The specified object was not found in the store."))
    return m
@app.get(M + "/users/{u}/messages/{i}")
async def m_get(u: str, i: str, r: Request): return mj(getm(mb(r, u), i))
@app.get(M + "/users/{u}/messages/{i}/$value")
async def m_val(u: str, i: str, r: Request): b = mb(r, u); gate(r, user=u); return Response(getm(b, i)["raw"], media_type="text/plain")
@app.patch(M + "/users/{u}/messages/{i}")
async def m_pat(u: str, i: str, r: Request):
    m, d = getm(mb(r, u, "Mail.ReadWrite"), i), await r.json()
    for k in ("isRead", "categories", "importance"):
        if k in d: m[k] = d[k]
    if "flag" in d: m["flag"] = d["flag"]["flagStatus"]
    for p in d.get("singleValueExtendedProperties", []): m["props"][p["id"]] = p["value"]
    return mj(m)
@app.delete(M + "/users/{u}/messages/{i}")
async def m_delete(u: str, i: str, r: Request): b = mb(r, u); m = getm(b, i); del b.msgs[m["id"]]; return Response(status_code=204)
@app.post(M + "/users/{u}/messages/{i}/move")
async def m_move(u: str, i: str, r: Request): m = getm(mb(r, u), i); m["folder"] = (await r.json())["destinationId"]; return mj(m)
@app.post(M + "/users/{u}/messages/{i}/attachments")
async def m_att(u: str, i: str, r: Request): m, a = getm(mb(r, u), i), await r.json(); m["atts"].append({"name": a["name"], "type": a["contentType"], "data": base64.b64decode(a["contentBytes"]), "cid": a.get("contentId"), "inline": a["isInline"]}); build(m); return {}
@app.post(M + "/users/{u}/messages/{i}/attachments/createUploadSession")
async def m_ups(u: str, i: str, r: Request):
    a = (await r.json())["AttachmentItem"]; getm(mb(r, u), i)
    if a["size"] < 3_000_000 - 200_000: return err(400, "ErrorAttachmentSizeShouldNotBeLessThanMinimumSize")
    s = nid(); S["sessions"][s] = {"u": u, "i": i, "a": a, "d": b""}; return JSONResponse({"uploadUrl": str(r.base_url) + "upload/" + s}, 201)
@app.put("/upload/{s}")
async def up(s: str, r: Request):
    x, d = S["sessions"][s], await r.body(); a, z, n = map(int, re.match(r"bytes (\d+)-(\d+)/(\d+)", r.headers["content-range"]).groups())
    if "authorization" in r.headers or a != len(x["d"]) or len(d) != z - a + 1 or len(d) > 4 * 1048576: return err(400, "InvalidRange")
    x["d"] += d
    if len(x["d"]) == n: m = box(x["u"], "microsoft").msgs[x["i"]]; m["atts"].append({"name": x["a"]["name"], "type": x["a"].get("contentType"), "data": x["d"], "cid": x["a"].get("contentId"), "inline": x["a"]["isInline"]}); build(m); return Response(status_code=201)
    return {"nextExpectedRanges": [f"{len(x['d'])}-"]}


@app.get(M + "/users/{u}/calendars")
async def k_list(u: str, r: Request): return mp(list(mb(r, u, "Calendars.ReadWrite", "Calendars.Read").cals.values()), r)
@app.post(M + "/users/{u}/calendars")
async def k_new(u: str, r: Request): b = mb(r, u, "Calendars.ReadWrite"); i = nid(); b.cals[i] = {"id": i, **await r.json(), "canEdit": True, "owner": {"address": u}}; return JSONResponse(b.cals[i], 201)
@app.get(M + "/users/{u}/calendars/{c}/calendarPermissions")
async def k_perm(u: str, c: str, r: Request): return {"value": mb(r, u).acl.get(c, [{"role": "freeBusyRead", "emailAddress": {"name": "My Organization"}}])}
@app.post(M + "/users/{u}/calendars/{c}/calendarPermissions")
async def k_permn(u: str, c: str, r: Request): mb(r, u).acl.setdefault(c, []).append(await r.json()); return JSONResponse({}, 201)


def inst(e):
    """Occurrences as [(original UTC, dict or None)]."""
    p, g = e["recurrence"]["pattern"], e["recurrence"]["range"]; z = ZoneInfo(win_tz.get(e.get("originalStartTimeZone"), "UTC")); s = datetime.fromisoformat(e["start"]["dateTime"][:19]).replace(tzinfo=UTC); l = s.astimezone(z).replace(tzinfo=None) if not e["isAllDay"] else s.replace(tzinfo=None); D = lambda ds: ",".join(x[:2].upper() for x in ds)
    t = p["type"]; rule = {"daily": "DAILY", "weekly": "WEEKLY;BYDAY=" + D(p.get("daysOfWeek", [])), "absoluteMonthly": f"MONTHLY;BYMONTHDAY={p.get('dayOfMonth')}", "relativeMonthly": f"MONTHLY;BYDAY={D(p.get('daysOfWeek', []))};BYSETPOS={ {'first': 1, 'second': 2, 'third': 3, 'fourth': 4, 'last': -1}.get(p.get('index'), 1)}", "absoluteYearly": f"YEARLY;BYMONTH={p.get('month')};BYMONTHDAY={p.get('dayOfMonth')}"}[t]
    rule = f"FREQ={rule};INTERVAL={p['interval']}" + (f";COUNT={g['numberOfOccurrences']}" if g["type"] == "numbered" else f";UNTIL={g['endDate'].replace('-', '')}T235959" if g["type"] == "endDate" else ";COUNT=300")
    for x in rrulestr(rule, dtstart=l):
        o = (x.replace(tzinfo=z).astimezone(UTC) if not e["isAllDay"] else x.replace(tzinfo=UTC)).strftime("%Y-%m-%dT%H:%M:%S"); yield o, e["x"].get(o[:16], {}) if o[:16] in e["x"] else {}


def ej(e): return {k: v for k, v in e.items() if k not in ("x", "props", "cal")} | {"lastModifiedDateTime": e["changeKey"]}
@app.get(M + "/users/{u}/calendars/{c}/events")
async def v_list(u: str, c: str, r: Request): b = mb(r, u); gate(r); return mp([ej(e) for e in b.events.values() if e["cal"] == c], r)
@app.get(M + "/users/{u}/events")
async def v_find(u: str, r: Request): b = mb(r, u); q = r.query_params.get("$filter", ""); return mp([ej(e) for e in b.events.values() if flt(q, e, e["iCalUId"])], r)
def gete(b, i):
    e = b.events.get(R(None, i))
    if not e: raise Stop(err(404, "ErrorItemNotFound"))
    return e
@app.get(M + "/users/{u}/events/{i}")
async def v_get(u: str, i: str, r: Request):
    e = gete(mb(r, u), i); j = ej(e)
    if "cancelledOccurrences" in r.query_params.get("$select", ""):
        j["cancelledOccurrences"] = [f"OID.{i}.{datetime.fromisoformat(o).replace(tzinfo=UTC).astimezone(ZoneInfo(win_tz.get(e['originalStartTimeZone'], 'UTC'))).date()}" for o, x in e["x"].items() if x is None]
        j["exceptionOccurrences"] = [{**ej(e), "recurrence": None, "type": "exception", **x, "originalStart": o + ":00Z"} for o, x in e["x"].items() if x is not None] if "exceptionOccurrences" in r.query_params.get("$expand", "") else None
    return j


def utc(t, day): z = ZoneInfo(win_tz.get(t["timeZone"], t["timeZone"])); d = datetime.fromisoformat(t["dateTime"][:19]); return {"dateTime": (d if day else d.replace(tzinfo=z).astimezone(UTC).replace(tzinfo=None)).strftime("%Y-%m-%dT%H:%M:%S.0000000"), "timeZone": "UTC"}
@app.post(M + "/users/{u}/calendars/{c}/events")
async def v_new(u: str, c: str, r: Request):
    b, d = mb(r, u, "Calendars.ReadWrite"), await r.json(); bad = gate(r, True); S["invites"] += len(d.get("attendees") or []); i = "E" + nid()
    e = {**d, "id": i, "cal": c, "iCalUId": nid(), "originalStartTimeZone": d["start"]["timeZone"], "start": utc(d["start"], d["isAllDay"]), "end": utc(d["end"], d["isAllDay"]), "changeKey": nid(), "type": "seriesMaster" if d.get("recurrence") else "singleInstance", "x": {}, "props": {p["id"]: p["value"] for p in d.pop("singleValueExtendedProperties", [])}, "attendees": [], "organizer": {"emailAddress": {"address": u}}}
    b.events[i] = e; return err(500, "ErrorInternalServerError") if bad else JSONResponse(ej(e), 201)
@app.get(M + "/users/{u}/events/{i}/instances")
async def v_ins(u: str, i: str, r: Request):
    e, a, z = gete(mb(r, u), i), r.query_params["startDateTime"][:19], r.query_params["endDateTime"][:19]; return mp([{"id": f"{i}~{o[:16]}", "originalStart": o + "Z", "start": (x or e)["start"]} for o, x in inst(e) if x is not None and a <= o <= z], r)
@app.patch(M + "/users/{u}/events/{i}")
async def v_pat(u: str, i: str, r: Request):
    b, d = mb(r, u), await r.json()
    if "~" in i:
        m, o = i.split("~"); e = b.events[m]; day = e["isAllDay"]; e["x"][o] = {**d, "start": utc(d["start"], day), "end": utc(d["end"], day)}; return {}
    e = gete(b, i)
    for p in d.pop("singleValueExtendedProperties", []): e["props"][p["id"]] = p["value"]
    e.update(d); return ej(e)
@app.delete(M + "/users/{u}/events/{i}")
async def v_del(u: str, i: str, r: Request):
    b = mb(r, u)
    if "~" in i: m, o = i.split("~"); b.events[m]["x"][o] = None
    else: gete(b, i); del b.events[R(None, i)]
    return Response(status_code=204)


@app.get(M + "/users/{u}/contactFolders")
async def o_f(u: str, r: Request): mb(r, u); return {"value": []}
@app.get(M + "/users/{u}/contacts")
async def o_l(u: str, r: Request): b = mb(r, u); q = r.query_params.get("$filter", ""); return mp([{"id": c["id"], "changeKey": c["changeKey"]} for c in b.contacts.values() if flt(q, c, "")], r)
@app.post(M + "/users/{u}/contacts")
async def o_n(u: str, r: Request):
    b, d = mb(r, u, "Contacts.ReadWrite"), await r.json(); bad = gate(r, True); i = "C" + nid()
    if len(d.get("emailAddresses", [])) > 3: return err(400, "ErrorInvalidArgument")
    b.contacts[i] = {**d, "id": i, "changeKey": nid(), "props": {p["id"]: p["value"] for p in d.pop("singleValueExtendedProperties", [])}}; return err(500, "x") if bad else JSONResponse({"id": i}, 201)
@app.get(M + "/users/{u}/contacts/{i}")
async def o_g(u: str, i: str, r: Request): c = mb(r, u).contacts.get(i); return {k: v for k, v in c.items() if k != "photo"} if c else err(404, "ErrorItemNotFound")
@app.delete(M + "/users/{u}/contacts/{i}")
async def o_d(u: str, i: str, r: Request): mb(r, u).contacts.pop(i, None); return Response(status_code=204)
@app.get(M + "/users/{u}/contacts/{i}/photo/$value")
async def o_p(u: str, i: str, r: Request): c = mb(r, u).contacts[i]; return Response(c["photo"]) if c.get("photo") else err(404, "ErrorItemNotFound")
@app.put(M + "/users/{u}/contacts/{i}/photo/$value")
async def o_pp(u: str, i: str, r: Request): mb(r, u).contacts[i]["photo"] = await r.body(); return {}


@app.post(M + "/users/{u}/translateExchangeIds")
async def x_t(u: str, r: Request): d = await r.json(); return {"value": [{"sourceId": i, "targetId": "R-" + R(None, i) if d["targetIdType"] == "restId" else R(None, i)} for i in d["inputIds"]]}
def mx(r, m): return mb(r, m.removeprefix("MBX:"), "MailboxItem.ImportExport.All")
@app.get(M + "/admin/exchange/mailboxes/{m}/folders")
async def x_f(m: str, r: Request): b = mx(r, m); return mp([fj(b, i) for i, x in b.folders.items() if not x["parent"]] + [{"id": "XC" + i, "displayName": c["name"], "type": "IPF.Appointment", "childFolderCount": 0} for i, c in b.cals.items()], r)
@app.get(M + "/admin/exchange/mailboxes/{m}/folders/{f}/childFolders")
async def x_fc(m: str, f: str, r: Request): b = mx(r, m); return mp([fj(b, i) for i, x in b.folders.items() if x["parent"] == f], r)
@app.post(M + "/admin/exchange/mailboxes/{m}/exportItems")
async def x_e(m: str, r: Request):
    b, out = mx(r, m), []; gate(r, user=b.mail)
    for i in (await r.json())["itemIds"]:
        if not i.startswith("R-"): return err(400, "ErrorInvalidIdMalformed")
        x = b.msgs.get(i[2:]) or b.events.get(i[2:]); k = nid(); S["sessions"]["x" + k] = json.dumps({**x, "raw": base64.b64encode(x["raw"]).decode()} if "raw" in x else x, default=lambda o: base64.b64encode(o).decode()); out.append({"itemId": i, "changeKey": "1", "data": base64.b64encode(("x" + k).encode()).decode()})
    return {"value": out}
@app.post(M + "/admin/exchange/mailboxes/{m}/createImportSession")
async def x_s(m: str, r: Request): b = mx(r, m); return {"importUrl": str(r.base_url) + "import/" + b.mail, "expirationDateTime": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
@app.post("/import/{u}")
async def x_i(u: str, r: Request):
    b, d = box(u, "microsoft"), await r.json()
    if "authorization" in r.headers: return err(400, "BadRequest")
    if (d["Mode"] == "create") == ("ItemId" in d): return err(400, "BadRequest")
    bad = gate(r, d["Mode"] == "create", u); x = json.loads(S["sessions"][base64.b64decode(d["Data"]).decode()]); mail = "raw" in x; f = d["FolderId"].removeprefix("XC")
    if f not in (b.folders if mail else b.cals): return err(404, "ErrorItemNotFound")
    i = d["ItemId"][2:] if d["Mode"] == "update" else ("M" if mail else "E") + nid(); x.update(id=i, props={})
    if mail: x.update(raw=base64.b64decode(x["raw"]), folder=f, atts=[]); b.msgs[i] = x; b.note("set", i, f=f)
    else: x["cal"] = f; b.events[i] = x
    return err(500, "x") if bad else {"itemId": "R-" + i, "changeKey": nid()}

"""Microsoft 365 adapter on Microsoft Graph v1.0 with application permissions.

Two ways to write mail and events:
* native  - Mailbox Import/Export API, Microsoft 365 to Microsoft 365, item stays complete (needs MailboxItem.* permissions)
* graph   - items are created from their parts; this is used when the source is not Microsoft 365"""
import base64, csv, hashlib, io, json, threading, time, uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
import httpx, jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from ..config import settings
from . import calendar as C, contacts as K, mime
from .base import CAL, CON, MAIL, Container, Created, Item, Page, Provider, Ref
from .errors import ProviderError
from .http import Api, signing_key

ROLES = {  # permission: (why, needed for reading, needed for writing, also satisfied by)
    "User.Read.All": ("List users and mailbox settings", True, True, ("User.ReadWrite.All", "Directory.Read.All")),
    "Organization.Read.All": ("Show the tenant name", False, False, ("Directory.Read.All",)),
    "Group.Read.All": ("List distribution lists and groups", False, False, ("Group.ReadWrite.All", "Directory.Read.All")),
    "Reports.Read.All": ("Read mailbox sizes and quotas", False, False, ()),
    "MailboxSettings.Read": ("Recognise shared mailboxes and rooms", False, False, ("MailboxSettings.ReadWrite",)),
    "Mail.Read": ("Read mail", True, False, ("Mail.ReadWrite",)), "Mail.ReadWrite": ("Write mail", False, True, ()),
    "Calendars.Read": ("Read calendars", True, False, ("Calendars.ReadWrite",)), "Calendars.ReadWrite": ("Write calendars", False, True, ()),
    "Contacts.Read": ("Read contacts", True, False, ("Contacts.ReadWrite",)), "Contacts.ReadWrite": ("Write contacts", False, True, ()),
    "MailboxItem.Export.All": ("Complete copies between Microsoft 365 tenants (source)", False, False, ("MailboxItem.ImportExport.All",)),
    "MailboxItem.ImportExport.All": ("Complete copies between Microsoft 365 tenants (destination)", False, False, ())}
WELL = {"inbox": "inbox", "sentitems": "sent", "drafts": "drafts", "archive": "archive", "deleteditems": "trash", "junkemail": "junk"}
WELL_OUT = {v: k for k, v in WELL.items()}
STAMP = "String {5d1b3f0e-6a0f-4f43-9d2b-6f0f6b1d9a71} Name PortageItem"
IMM = {"Prefer": 'IdType="ImmutableId"'}
MAX_MSG = 150 * 1024 * 1024
CHUNK = 320 * 1024 * 10


def classify(r) -> ProviderError:
    try:
        e = r.json().get("error", {})
        if isinstance(e, str): e = {"code": e, "message": r.json().get("error_description", "")}
    except ValueError:
        e = {}
    c, st = str(e.get("code", "")), r.status_code
    low, msg = (c + " " + str(e.get("message", ""))).lower(), f"Microsoft answered {st} {c}: {e.get('message', '')}"[:600]
    if st == 429 or "throttl" in low or "mailboxconcurrency" in low: code = "api_throttling"
    elif st == 410 or "syncstatenotfound" in low or "resyncrequired" in low: code = "checkpoint_expired"
    elif "quotaexceeded" in low or st == 507: code = "quota_exceeded"
    elif st == 413 or "messagesizeexceeded" in low or "toolarge" in low: code = "attachment_too_large"
    elif any(x in low for x in ("mailboxnotenabledforrestapi", "mailboxnothostedinexchangeonline", "errorinvaliduser", "errornonexistentmailbox", "mailboxnotfound", "request_resourcenotfound")): code = "source_unavailable"
    elif st == 401: code = "auth_failure"
    elif st == 403: code = "insufficient_permissions"
    elif st == 404: code = "item_gone"
    elif st in (408, 504): code = "api_timeout"
    elif st >= 500: code = "dest_write_failure"
    else: code = "invalid_metadata"
    return ProviderError(code, msg, st)


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Microsoft(Provider):
    platform, workloads, can_write = "microsoft", (MAIL, CAL, CON), True

    def __init__(self, conn_id, creds, details, limiter, byte_limiter):
        super().__init__(conn_id, creds, details)
        self._t, self._lock, self._lock2, self.bytes = ("", 0), threading.Lock(), threading.RLock(), byte_limiter
        self.api, self.g = Api("microsoft", self._token, limiter, classify), settings().graph_url
        self.write = details.get("access", "read") == "write"
        self._sess, self._mbx, self._nf, self._f = {}, {}, {}, {}

    def has(self, role):
        r = self.details.get("roles", [])
        return role in r or any(x in r for x in ROLES[role][3])

    def u(self, email): return f"{self.g}/users/{quote(email)}"

    # ----- authentication -----
    def _token(self, user="", force=False):
        with self._lock:
            if force or self._t[1] < time.time() + 120:
                url = f"{settings().ms_login_url}/{self.creds['tenant']}/oauth2/v2.0/token"
                d = {"client_id": self.creds["client_id"], "grant_type": "client_credentials", "scope": "https://graph.microsoft.com/.default"}
                if self.creds.get("certificate"):
                    cert, n = x509.load_pem_x509_certificate(self.creds["certificate"].encode()), int(time.time())
                    x5t = base64.urlsafe_b64encode(cert.fingerprint(hashes.SHA256())).decode().rstrip("=")
                    d["client_assertion_type"] = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
                    d["client_assertion"] = jwt.encode({"aud": f"https://login.microsoftonline.com/{self.creds['tenant']}/oauth2/v2.0/token", "iss": d["client_id"], "sub": d["client_id"], "jti": str(uuid.uuid4()), "nbf": n, "exp": n + 600},
                                                       signing_key(self.creds["private_key"]), "PS256", headers={"x5t#S256": x5t})
                else:
                    d["client_secret"] = self.creds["client_secret"]
                try:
                    r = httpx.post(url, data=d, timeout=30)
                except httpx.TransportError as e:
                    raise ProviderError("network_failure", f"Microsoft sign-in: {type(e).__name__}")
                if r.status_code != 200:
                    err = classify(r)
                    raise ProviderError("network_failure" if r.status_code >= 500 else "auth_failure", err.message, r.status_code)
                j = r.json()
                self._t = (j["access_token"], time.time() + j.get("expires_in", 3599))
            return self._t[0]

    def validate_connection(self):
        tok = self._token(force=True)
        try: roles = jwt.decode(tok, options={"verify_signature": False}).get("roles", [])
        except jwt.PyJWTError: roles = []
        self.details["roles"] = roles
        granted, missing = [], []
        for r, (why, rd, wr, _) in ROLES.items():
            (granted if self.has(r) else missing).append({"name": r, "why": why, "required": wr if self.write else rd})
        name = ""
        if self.has("Organization.Read.All"):
            o = self.api.request("GET", self.g + "/organization")["value"][0]
            name = next((d["name"] for d in o.get("verifiedDomains", []) if d.get("isDefault")), o.get("displayName", ""))
        if self.has("User.Read.All"): self.api.request("GET", self.g + "/users", params={"$top": 1, "$select": "id"})
        return {"granted": granted, "missing": missing, "account": "application " + self.creds["client_id"], "tenant": name or self.creds["tenant"],
                "token_expires_at": self._t[1], "roles": roles}

    # ----- discovery -----
    def _all(self, url, params=None, user="", headers=None):
        while url:
            j = self.api.request("GET", url, params=params, user=user, headers=headers)
            yield from j.get("value", [])
            url, params = self._own(j.get("@odata.nextLink")), None

    def _own(self, link):
        """Follow links only on the provider itself, so that a token can never go elsewhere."""
        if link and not link.startswith(self.g.rsplit("/", 1)[0] + "/"): raise ProviderError("internal_error", "Unexpected link to another host.")
        return link

    def _usage(self):
        if not self.has("Reports.Read.All"): return {}
        try:
            r = self.api.request("GET", self.g + "/reports/getMailboxUsageDetail(period='D7')", raw=True)
            text = httpx.get(r.headers["location"], timeout=120).text if r.status_code in (301, 302) else r.text
        except (ProviderError, httpx.TransportError, KeyError):
            return {}
        out, i = {}, lambda v: int(v) if (v or "").isdigit() else None
        for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
            out[row.get("User Principal Name", "").lower()] = {"size_bytes": i(row.get("Storage Used (Byte)")), "quota_bytes": i(row.get("Prohibit Send/Receive Quota (Byte)")),
                "items": i(row.get("Item Count")), "has_archive": row.get("Has Archive", "").lower() == "true", "recipient": row.get("Recipient Type", "")}
        return out

    def discover_users(self):
        out, usage = [], self._usage()
        sel = "id,displayName,mail,userPrincipalName,proxyAddresses,accountEnabled,assignedPlans,userType"
        for x in self._all(self.g + "/users", {"$select": sel, "$top": 999}):
            if x.get("userType") == "Guest" or not (x.get("mail") or x.get("userPrincipalName")): continue
            mail = (x.get("mail") or x["userPrincipalName"]).lower()
            us = usage.get(x.get("userPrincipalName", "").lower(), {})
            shared = us.get("recipient", "").lower() == "shared"
            lic = any(p.get("service") == "exchange" and p.get("capabilityStatus") == "Enabled" for p in x.get("assignedPlans", []))
            out.append({"external_id": x["id"], "email": mail, "name": x.get("displayName") or "", "kind": "shared" if shared else "user",
                        "status": "active" if x.get("accountEnabled", True) or shared else "suspended",
                        "aliases": sorted({a[5:].lower() for a in x.get("proxyAddresses", []) if a.lower().startswith("smtp:")} - {mail}),
                        "details": {"mailbox": bool(us or lic or shared), "upn": x.get("userPrincipalName", ""), **{k: v for k, v in us.items() if k != "recipient"}}})
        if self.has("Group.Read.All"):
            for x in self._all(self.g + "/groups", {"$select": "id,displayName,mail,mailEnabled,groupTypes,proxyAddresses", "$top": 999}):
                if x.get("mailEnabled") and x.get("mail"):
                    out.append({"external_id": x["id"], "email": x["mail"].lower(), "name": x.get("displayName") or "", "kind": "group", "status": "active",
                                "aliases": [], "details": {"type": "Microsoft 365 group" if "Unified" in x.get("groupTypes", []) else "distribution list"}})
        return out

    def discover_mailboxes(self, email, deep=False):
        fs = self.containers(email, MAIL)
        warn, det = [], {}
        if self.has("MailboxSettings.Read"):
            p = self.api.request("GET", self.u(email) + "/mailboxSettings", user=email).get("userPurpose")
            det["purpose"] = p
        rules = 0
        if self.has("MailboxSettings.Read"):
            rules = len(self.api.request("GET", self.u(email) + "/mailFolders/inbox/messageRules", user=email).get("value", []))
            if rules: warn.append(f"{rules} inbox rule(s) are not copied, create them again")
        det["rules"] = rules
        att = self.api.request("GET", self.u(email) + "/messages", user=email, params={"$filter": "hasAttachments eq true", "$count": "true", "$top": 1, "$select": "id"}).get("@odata.count")
        cals = self.containers(email, CAL)
        contacts = self.api.request("GET", self.u(email) + "/contacts", user=email, params={"$count": "true", "$top": 1, "$select": "id"}).get("@odata.count")
        out = {"message_count": sum(f.count or 0 for f in fs), "folder_count": len(fs), "folders": [{"path": "/".join(f.path), "known": f.known, "count": f.count} for f in fs],
               "attachment_messages": att, "calendar_count": len(cals), "contact_count": contacts, "warnings": warn, "details": det}
        if deep:
            seen, dup = set(), 0
            for m in self._all(self.u(email) + "/messages", {"$select": "internetMessageId", "$top": 500}, email):
                k = m.get("internetMessageId"); dup += bool(k) and k in seen; seen.add(k)
            out["duplicate_messages"] = dup
        return out

    # ----- containers -----
    def containers(self, email, workload):
        b = self.u(email)
        if workload == MAIL:
            known, skip = {}, set()
            for w in [*WELL, "outbox"]:
                f = self.api.request("GET", f"{b}/mailFolders/{w}", user=email, params={"$select": "id"}, ok404=True) if w not in ("inbox",) else self.api.request("GET", f"{b}/mailFolders/inbox", user=email, params={"$select": "id"})
                if f: skip.add(f["id"]) if w == "outbox" else known.update({f["id"]: WELL[w]})
            out, stack = [], [(f"{b}/mailFolders", [])]
            while stack:
                url, path = stack.pop()
                for f in self._all(url, {"$top": 250, "$select": "id,displayName,childFolderCount,totalItemCount"}, email):
                    if f["id"] in skip: continue
                    p = path + [f["displayName"]]
                    out.append(Container(f["id"], p, known.get(f["id"], ""), f.get("totalItemCount")))
                    if f.get("childFolderCount"): stack.append((f"{b}/mailFolders/{f['id']}/childFolders", p))
            self._f[email] = {c.id: c for c in out}
            return out
        if workload == CAL:
            out = []
            for c in self._all(b + "/calendars", {"$top": 100}, email):
                if not c.get("canEdit", True) or (c.get("owner") or {}).get("address", email).lower() != email.lower() and not c.get("isDefaultCalendar"): continue
                perms = []
                for p in self.api.request("GET", f"{b}/calendars/{c['id']}/calendarPermissions", user=email, ok404=True) .get("value", []) if c.get("isDefaultCalendar") else []:
                    a = (p.get("emailAddress") or {}).get("address")
                    if a and p.get("role") in ("read", "write", "limitedRead", "freeBusyRead"):
                        perms.append({"type": "user", "email": a, "role": {"read": "reader", "limitedRead": "reader", "write": "writer", "freeBusyRead": "freeBusyReader"}[p["role"]]})
                out.append(Container(c["id"], [c["name"]], "primary" if c.get("isDefaultCalendar") else "", details={"acl": perms}))
            return out
        return [Container("contacts", ["Contacts"], "primary")] + [Container(f["id"], [f["displayName"]]) for f in self._all(b + "/contactFolders", {"$top": 100}, email)]

    def ensure_container(self, email, workload, path, known="", details=None):
        b = self.u(email)
        with self._lock2:
            if workload == MAIL:
                if email not in self._f: self.containers(email, MAIL)
                cache = self._f[email]
                if known:
                    hit = next((c.id for c in cache.values() if c.known == known), None)
                    if hit: return hit
                    return self.api.request("GET", f"{b}/mailFolders/{WELL_OUT[known]}", user=email)["id"]
                parent, done = None, []
                for name in path:
                    done = done + [name.strip()[:250] or "_"]
                    hit = next((c for c in cache.values() if [x.lower() for x in c.path] == [x.lower() for x in done]), None)
                    if not hit:
                        url = f"{b}/mailFolders" + (f"/{parent}/childFolders" if parent else "")
                        try:
                            f = self.api.request("POST", url, user=email, json={"displayName": done[-1]})
                        except ProviderError as e:
                            if e.status != 409: raise
                            self.containers(email, MAIL); cache = self._f[email]
                            hit = next((c for c in cache.values() if [x.lower() for x in c.path] == [x.lower() for x in done]), None)
                            if not hit: raise
                        else:
                            hit = cache[f["id"]] = Container(f["id"], done)
                    parent = hit.id
                return parent
            if workload == CAL:
                cals = self.containers(email, CAL)
                hit = next((c.id for c in cals if (c.known == "primary" if known == "primary" else c.path == path and not c.known)), None)
                return hit or self.api.request("POST", b + "/calendars", user=email, json={"name": path[-1]}, creates=True)["id"]
            if known == "primary": return "contacts"
            hit = next((c.id for c in self.containers(email, CON) if c.path == path and not c.known), None)
            return hit or self.api.request("POST", b + "/contactFolders", user=email, json={"displayName": path[-1]}, creates=True)["id"]

    def set_acl(self, email, cal_id, rules):
        cur = {(p.get("emailAddress") or {}).get("address", "").lower() for p in self.api.request("GET", f"{self.u(email)}/calendars/{cal_id}/calendarPermissions", user=email).get("value", [])}
        for r in rules:
            if r["type"] == "user" and r["email"].lower() not in cur:
                self.api.request("POST", f"{self.u(email)}/calendars/{cal_id}/calendarPermissions", user=email,
                                 json={"emailAddress": {"address": r["email"], "name": r["email"]}, "role": {"reader": "read", "writer": "write", "freeBusyReader": "freeBusyRead"}[r["role"]]})

    # ----- items -----
    def create_checkpoint(self, email, workload): return {} if workload == MAIL else {"full": True}

    _MSEL = "id,parentFolderId,receivedDateTime,isRead,isDraft,importance,categories,flag,internetMessageId,changeKey"

    def _mref(self, m, folder):
        return Ref(m["id"], folder, 0, m.get("changeKey", ""), meta={"r": m.get("isRead", True), "d": m.get("isDraft", False), "i": m.get("importance", "normal"),
                   "c": m.get("categories") or [], "f": (m.get("flag") or {}).get("flagStatus") == "flagged", "t": m.get("receivedDateTime", ""), "m": m.get("internetMessageId", "")})

    def discover_items(self, email, workload, cursor, filters):
        cursor = json.loads(json.dumps(cursor))
        cursor.pop("full", None)
        if workload == MAIL:
            if "todo" not in cursor:
                cursor.update(todo=[c.id for c in self.containers(email, MAIL) if not c.known.startswith("?")], deltas={}, link=None)
            return self._delta_step(email, cursor, {})
        if "todo" not in cursor: cursor["todo"] = [c.id for c in self.containers(email, workload)]
        if not cursor["todo"]: return Page([], cursor, True)
        cid = cursor["todo"].pop(0)
        if workload == CAL:
            refs = [Ref(e["id"], cid, change_key=e.get("changeKey", "") + e.get("lastModifiedDateTime", "")) for e in
                    self._all(f"{self.u(email)}/calendars/{cid}/events", {"$select": "id,changeKey,lastModifiedDateTime,type", "$top": 500}, email, IMM)]
        else:
            url = self.u(email) + ("/contacts" if cid == "contacts" else f"/contactFolders/{cid}/contacts")
            refs = [Ref(e["id"], cid, change_key=e.get("changeKey", "")) for e in self._all(url, {"$select": "id,changeKey", "$top": 500}, email, IMM)]
        return Page(refs, cursor, not cursor["todo"])

    def _delta_step(self, email, cursor, old):
        if not cursor["todo"]: return Page([], {"deltas": cursor["deltas"]}, True)
        fid, params, headers = cursor["todo"][0], None, {"Prefer": 'IdType="ImmutableId", odata.maxpagesize=200'}
        url = cursor.get("link") or old.get(fid)
        if not url:
            url, params = f"{self.u(email)}/mailFolders/{fid}/messages/delta", {"$select": self._MSEL}
        try:
            j = self.api.request("GET", self._own(url), user=email, params=params, headers=headers)
        except ProviderError as e:
            if e.code == "item_gone":        # the folder itself was deleted
                cursor["todo"].pop(0); cursor["link"] = None
                return Page([], cursor if cursor["todo"] else {"deltas": cursor["deltas"]}, not cursor["todo"])
            raise
        refs = [Ref(m["id"], fid, deleted=True) if "@removed" in m else self._mref(m, fid) for m in j.get("value", [])]
        cursor["link"] = j.get("@odata.nextLink")
        if not cursor["link"]:
            cursor["deltas"][fid] = j["@odata.deltaLink"]; cursor["todo"].pop(0)
        done = not cursor["todo"]
        return Page(refs, {"deltas": cursor["deltas"]} if done else cursor, done)

    def list_changes(self, email, workload, cursor):
        if workload != MAIL: return self.discover_items(email, workload, cursor, None)
        cursor = json.loads(json.dumps(cursor))
        if "todo" not in cursor:
            cursor = {"old": cursor["deltas"], "todo": [c.id for c in self.containers(email, MAIL)], "deltas": {}, "link": None}
        old = cursor["old"]
        page = self._delta_step(email, cursor, old)
        for r in page.refs:                  # a move shows as removed in one folder: check before calling it deleted
            if r.deleted:
                m = self.api.request("GET", f"{self.u(email)}/messages/{r.id}", user=email, params={"$select": self._MSEL}, headers=IMM, ok404=True)
                if m:
                    n = self._mref(m, m["parentFolderId"]); r.deleted, r.container, r.change_key, r.meta = False, n.container, n.change_key, n.meta
        return page

    def read_item(self, email, workload, ref, target):
        b = self.u(email)
        if workload == MAIL:
            m = ref.meta
            if "t" not in m:
                j = self.api.request("GET", f"{b}/messages/{ref.id}", user=email, params={"$select": self._MSEL}, headers=IMM)
                ref.container, m = j["parentFolderId"], self._mref(j, "").meta
            if email not in self._f or ref.container not in self._f[email]: self.containers(email, MAIL)
            c = self._f[email].get(ref.container) or Container("", ["Recovered items"])
            it = Item("mail", known=c.known, folder=[] if c.known else c.path, tags=list(m["c"]), read=m["r"], flagged=m["f"], draft=m["d"], importance=m["i"], message_id=m["m"] or "",
                      received=datetime.fromisoformat(m["t"].replace("Z", "+00:00")).timestamp() if m["t"] else 0)
            if target == "native" and not it.message_id: it.notes.append("copied part by part, because the message has no Message-ID")   # a complete copy could not be found again after an interruption
            elif target == "native":
                it.kind, it.native = "native", self._export(email, ref.id); it.size = len(it.native) * 3 // 4
                return it
            it.raw = self.api.request("GET", f"{b}/messages/{ref.id}/$value", user=email, headers=IMM, raw=True).content
            it.size, it.message_id = len(it.raw), mime.message_id(it.raw) or it.message_id
            if c.known in ("sent", "drafts") and target != "neutral":   # the MIME form leaves out the Bcc line
                bcc = self.api.request("GET", f"{b}/messages/{ref.id}", user=email, params={"$select": "bccRecipients"}, headers=IMM).get("bccRecipients") or []
                if bcc and "\nbcc:" not in ("\n" + mime.headers_block(it.raw)).lower():
                    it.raw = b"Bcc: " + ", ".join(x["emailAddress"]["address"] for x in bcc).encode() + b"\r\n" + it.raw
            return it
        if workload == CAL:
            e = self.api.request("GET", f"{b}/events/{ref.id}", user=email, headers=IMM)
            if e.get("type") == "seriesMaster":
                x = self.api.request("GET", f"{b}/events/{ref.id}", user=email, headers=IMM, params={"$select": "id,cancelledOccurrences,exceptionOccurrences", "$expand": "exceptionOccurrences"})
                e.update(cancelledOccurrences=x.get("cancelledOccurrences"), exceptionOccurrences=x.get("exceptionOccurrences"))
            it = Item("event", data=C.from_graph(e), message_id=e.get("iCalUId", ""), size=len(json.dumps(e)))
            if target == "native" and it.message_id: it.kind, it.native = "native", self._export(email, ref.id)
            return it
        base = b + ("/contacts" if ref.container in ("", "contacts") else f"/contactFolders/{ref.container}/contacts")
        j = self.api.request("GET", f"{base}/{ref.id}", user=email, headers=IMM)
        c = K.from_graph(j)
        if target != "neutral":
            ph = self.api.request("GET", f"{base}/{ref.id}/photo/$value", user=email, headers=IMM, raw=True, ok404=True)
            if ph is not None: c["photo"] = ph.content
        return Item("contact", data=c, size=len(json.dumps(j)))

    # ----- native transfer -----
    def _mailbox(self, email):
        if email not in self._mbx:
            self._mbx[email] = self.api.request("GET", self.u(email) + "/settings/exchange", user=email)["primaryMailboxId"]
        return f"{self.g}/admin/exchange/mailboxes/{quote(self._mbx[email], safe=':@')}"

    def _translate(self, email, item_id, frm, to):
        j = self.api.request("POST", self.u(email) + "/translateExchangeIds", user=email, json={"inputIds": [item_id], "sourceIdType": frm, "targetIdType": to})
        return j["value"][0].get("targetId") or item_id

    def _export(self, email, item_id):
        rid = self._translate(email, item_id, "restImmutableEntryId", "restId")
        v = self.api.request("POST", self._mailbox(email) + "/exportItems", user=email, json={"itemIds": [rid]})["value"][0]
        if not v.get("data"):
            raise ProviderError("item_gone" if "NotFound" in str(v.get("error")) else "unsupported_message", f"The export gave no data: {str(v.get('error', ''))[:300]}")
        return v["data"]

    def _native_folder(self, email, workload, cid):
        with self._lock2:
            fs = self._nf.get(email)
            if fs is None or cid not in fs["map"]:
                fs = self._nf[email] = {"map": {}, "all": []}
                stack = [(self._mailbox(email) + "/folders", [])]
                while stack:
                    url, p = stack.pop()
                    for f in self._all(url, {"$top": 250}, email):
                        fs["all"].append((f["id"], f.get("type") or "", p + [f["displayName"]])); fs["map"][f["id"]] = f["id"]
                        if f.get("childFolderCount"): stack.append((f"{self._mailbox(email)}/folders/{f['id']}/childFolders", p + [f["displayName"]]))
                if cid not in fs["map"]:      # calendars can carry another id here, so match by type and name
                    typ = "IPF.Appointment" if workload == CAL else "IPF.Note"
                    path = next((c.path for c in self.containers(email, workload) if c.id == cid), None)
                    hit = [i for i, t, p in fs["all"] if t.startswith(typ) and p == path] or [i for i, t, p in fs["all"] if t.startswith(typ) and path and p[-1] == path[-1]]
                    if len(hit) != 1: raise ProviderError("dest_write_failure", "The destination folder was not found for the complete copy.", retryable=False)
                    fs["map"][cid] = hit[0]
            return fs["map"][cid]

    def _import(self, email, workload, item, container_id, update=None):
        with self._lock2:
            s = self._sess.get(email)
            if not s or s[1] < time.time() + 120:
                j = self.api.request("POST", self._mailbox(email) + "/createImportSession", user=email)
                exp = datetime.fromisoformat(j["expirationDateTime"][:19] + "+00:00").timestamp()
                s = self._sess[email] = (j["importUrl"], exp)
        self.bytes.acquire(email, len(item.native))
        body = {"FolderId": self._native_folder(email, workload, container_id), "Mode": "create", "Data": item.native}
        if update: body.update(Mode="update", ItemId=update[0], ChangeKey=update[1])
        j = self.api.request("POST", s[0], user=email, json=body, auth=False, creates=not update)
        return self._translate(email, j["itemId"], "restId", "restImmutableEntryId")

    # ----- create, find, update -----
    def _props(self, stamp, extra=()):
        return [{"id": STAMP, "value": stamp}, *extra]

    def create_destination_item(self, email, workload, item, container_id, tag_ids, stamp):
        b = self.u(email)
        if item.kind == "native":
            return Created(self._import(email, workload, item, container_id), item.notes)
        if workload == MAIL:
            if len(item.raw) > MAX_MSG: raise ProviderError("attachment_too_large", f"The message has {len(item.raw)} bytes, Microsoft 365 accepts at most {MAX_MSG}.")
            body, small, large, notes = mime.to_graph(item)
            budget, inline = mime.INLINE_LIMIT, []
            for a in sorted(small, key=lambda a: len(a["data"])):
                if len(a["data"]) <= budget: inline.append(a); budget -= len(a["data"])
            later = [a for a in small if a not in inline] + large
            head = mime.headers_block(item.raw)
            if len(head) > 60000: head = head[:60000]; notes.append("very long internet headers were shortened")
            sent = mime.date_epoch(mime.parse(item.raw)) or item.received
            body["attachments"] = [self._att(a) for a in inline]
            body["singleValueExtendedProperties"] = self._props(stamp + ("|partial" if later else ""), [
                {"id": "Integer 0x0E07", "value": str((1 if item.read else 0) | (8 if item.draft else 0))},
                {"id": "SystemTime 0x0E06", "value": iso(item.received or sent or time.time())}, *([{"id": "SystemTime 0x0039", "value": iso(sent)}] if sent else []),
                {"id": "String 0x007D", "value": head}])
            self.bytes.acquire(email, len(item.raw))
            m = self.api.request("POST", f"{b}/mailFolders/{container_id}/messages", user=email, json=body, headers=IMM, creates=True)
            for a in later:
                url = f"{b}/messages/{m['id']}/attachments"
                if len(a["data"]) < mime.INLINE_LIMIT: self.api.request("POST", url, user=email, json=self._att(a), headers=IMM, creates=True)
                else: self._upload(email, url, a)
            if later: self.api.request("PATCH", f"{b}/messages/{m['id']}", user=email, json={"singleValueExtendedProperties": self._props(stamp)}, headers=IMM)
            return Created(m["id"], notes)
        if workload == CAL:
            body, notes = C.to_graph_event(item.data)
            body["singleValueExtendedProperties"] = self._props(stamp)
            exc = item.data["exceptions"]
            if exc: body["singleValueExtendedProperties"][0]["value"] += "|partial"
            e = self.api.request("POST", f"{b}/calendars/{container_id}/events", user=email, json=body, headers=IMM, creates=True)
            for x in exc: self._exception(email, e["id"], x)
            if exc: self.api.request("PATCH", f"{b}/events/{e['id']}", user=email, json={"singleValueExtendedProperties": self._props(stamp)}, headers=IMM)
            return Created(e["id"], notes + item.data["notes"])
        body, notes = K.to_graph(item.data)
        body["singleValueExtendedProperties"] = self._props(stamp)
        base = b + ("/contacts" if container_id == "contacts" else f"/contactFolders/{container_id}/contacts")
        c = self.api.request("POST", base, user=email, json=body, headers=IMM, creates=True)
        if item.data["photo"]:
            self.api.request("PUT", f"{base}/{c['id']}/photo/$value", user=email, content=item.data["photo"], headers={"Content-Type": "image/jpeg", **IMM})
        return Created(c["id"], notes + item.data["notes_lost"])

    def _exception(self, email, master, x):
        o = x["original"]
        day = datetime.fromisoformat(o.get("date") or o["dt"])
        want = o["date"] if "date" in o else datetime.fromisoformat(o["dt"]).replace(tzinfo=C.ZoneInfo(o["tz"])).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        for i in self._all(f"{self.u(email)}/events/{master}/instances", {"startDateTime": (day - timedelta(days=1)).isoformat(), "endDateTime": (day + timedelta(days=2)).isoformat(), "$select": "id,start,originalStart"}, email, IMM):
            if (i.get("originalStart") or i["start"]["dateTime"])[:len(want)] == want:
                if x["cancelled"]: self.api.request("DELETE", f"{self.u(email)}/events/{i['id']}", user=email, headers=IMM, ok404=True)
                else: self.api.request("PATCH", f"{self.u(email)}/events/{i['id']}", user=email, json={k: v for k, v in C.to_graph_event(x["event"])[0].items() if k != "isAllDay"}, headers=IMM)
                return
        if not x["cancelled"]: raise ProviderError("calendar_conflict", f"The changed occurrence of {want[:10]} was not found in the new series.")

    @staticmethod
    def _att(a):
        return {"@odata.type": "#microsoft.graph.fileAttachment", "name": a["name"], "contentType": a["type"], "contentBytes": mime.b64(a["data"]), "isInline": a["inline"], **({"contentId": a["cid"]} if a["cid"] else {})}

    def _upload(self, email, url, a):
        n = len(a["data"])
        s = self.api.request("POST", url + "/createUploadSession", user=email, headers=IMM, json={"AttachmentItem": {"attachmentType": "file", "name": a["name"], "size": n, "contentType": a["type"], "isInline": a["inline"], **({"contentId": a["cid"]} if a["cid"] else {})}})
        for i in range(0, n, CHUNK):
            part = a["data"][i:i + CHUNK]
            self.api.request("PUT", s["uploadUrl"], user=email, content=part, auth=False, raw=True, headers={"Content-Type": "application/octet-stream", "Content-Range": f"bytes {i}-{i + len(part) - 1}/{n}"})

    def _find_prop(self, email, coll, value):
        q = f"singleValueExtendedProperties/Any(ep: ep/id eq '{STAMP}' and ep/value eq '{value}')"
        return [x["id"] for x in self.api.request("GET", f"{self.u(email)}/{coll}", user=email, params={"$filter": q, "$select": "id"}, headers=IMM).get("value", [])]

    def find_existing(self, email, workload, item, stamp):
        coll = {MAIL: "messages", CAL: "events", CON: "contacts"}[workload]
        if item.kind == "native":
            if not item.message_id: return []
            f = f"internetMessageId eq '{item.message_id.replace(chr(39), chr(39) * 2)}'" if workload == MAIL else f"iCalUId eq '{item.message_id}'"
            v = self.api.request("GET", f"{self.u(email)}/{coll}", user=email, params={"$filter": f, "$select": "id"}, headers=IMM).get("value", [])
            return [x["id"] for x in v]
        for i in self._find_prop(email, coll, stamp + "|partial"):       # our own unfinished copy
            self.api.request("DELETE", f"{self.u(email)}/{coll}/{i}", user=email, headers=IMM, ok404=True)
        return self._find_prop(email, coll, stamp)

    def update_destination_item(self, email, workload, dest_id, item, container_id, tag_ids, stamp):
        b = self.u(email)
        if workload == MAIL:
            cur = self.api.request("GET", f"{b}/messages/{dest_id}", user=email, params={"$select": "id,parentFolderId"}, headers=IMM)
            self.api.request("PATCH", f"{b}/messages/{dest_id}", user=email, headers=IMM, json={"isRead": item.read, "categories": item.tags, "importance": item.importance,
                             **({} if item.draft else {"flag": {"flagStatus": "flagged" if item.flagged else "notFlagged"}})})
            if cur["parentFolderId"] != container_id:
                dest_id = self.api.request("POST", f"{b}/messages/{dest_id}/move", user=email, json={"destinationId": container_id}, headers=IMM)["id"]
            return Created(dest_id)
        if workload == CAL and item.kind == "native":
            e = self.api.request("GET", f"{b}/events/{dest_id}", user=email, params={"$select": "id,changeKey"}, headers=IMM)
            return Created(self._import(email, workload, item, container_id, (self._translate(email, dest_id, "restImmutableEntryId", "restId"), e["changeKey"])))
        # The copy has no attendees, so replacing it sends no mail to anybody
        coll = "events" if workload == CAL else "contacts"
        self.api.request("DELETE", f"{b}/{coll}/{dest_id}", user=email, headers=IMM, ok404=True)
        return self.create_destination_item(email, workload, item, container_id, tag_ids, stamp)

    def validate_item(self, email, workload, dest_id):
        try:
            it = self.read_item(email, workload, Ref(dest_id), "neutral")
        except ProviderError as e:
            if e.code == "item_gone": return None
            raise
        if workload == MAIL: return {**mime.fingerprint(it.raw), "read": it.read, "flagged": it.flagged}
        return C.event_fingerprint(it.data) if workload == CAL else K.fingerprint(it.data)

    def disconnect(self): self.api.close()

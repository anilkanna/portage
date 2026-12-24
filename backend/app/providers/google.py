"""Google Workspace adapter: Gmail, Calendar, People, Admin SDK Directory and Reports APIs.

Access: service account with domain-wide delegation (whole domain) or OAuth 2.0 with a refresh token (one account)."""
import base64, json, threading, time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
import httpx, jwt
from ..config import settings
from . import calendar as C, contacts as K, mime
from .base import CAL, CON, MAIL, Container, Created, Item, Page, Provider, Ref
from .errors import ProviderError
from .http import Api, signing_key

S = "https://www.googleapis.com/auth/"
SCOPES = {  # scope: (why, needed for reading, needed for writing)
    S + "admin.directory.user.readonly": ("List users", True, True),
    S + "admin.directory.group.readonly": ("List groups", False, False),
    S + "admin.directory.resource.calendar.readonly": ("List rooms and resources", False, False),
    S + "admin.reports.usage.readonly": ("Read mailbox sizes", False, False),
    S + "gmail.readonly": ("Read mail", True, True),
    S + "gmail.modify": ("Write mail, drafts and labels", False, True),
    S + "calendar.readonly": ("Read calendars", True, False),
    S + "calendar": ("Write calendars", False, True),
    S + "contacts.readonly": ("Read contacts", True, False),
    S + "contacts": ("Write contacts", False, True)}
SYS_IN = {"INBOX": "inbox", "SENT": "sent", "DRAFT": "drafts", "TRASH": "trash", "SPAM": "junk"}
SYS_OUT = {v: k for k, v in SYS_IN.items()}
PERSON = "names,nicknames,emailAddresses,phoneNumbers,addresses,organizations,biographies,birthdays,urls,userDefined,memberships,photos,metadata,clientData"
MAX_IMPORT = 150 * 1024 * 1024


def classify(r) -> ProviderError:
    try:
        e = r.json().get("error", {})
        if isinstance(e, str):
            e = {"message": f"{e}: {r.json().get('error_description', '')}", "status": e}
    except ValueError:
        e = {}
    reason = (e.get("errors") or [{}])[0].get("reason", "") or e.get("status", "")
    msg, st = f"Google answered {r.status_code} {reason}: {e.get('message', '')}"[:600], r.status_code
    low = (reason + " " + e.get("message", "")).lower()
    if st == 429 or st == 403 and any(x in low for x in ("ratelimit", "rate limit", "quotaexceeded", "quota exceeded", "resource_exhausted")) and "storage" not in low:
        code = "api_throttling"
    elif st == 401 or reason in ("invalid_grant", "unauthorized_client", "invalid_client"):
        code = "source_unavailable" if "invalid email" in low else "auth_failure"
    elif st == 403 or st == 400 and "mail service not enabled" in low:
        code = "dest_unavailable" if "mail service not enabled" in low else "quota_exceeded" if "storage" in low else "insufficient_permissions"
    elif st == 413 or "too large" in low: code = "attachment_too_large"
    elif st == 404: code = "item_gone"
    elif st in (409,): code = "duplicate_message"
    elif st in (408, 504): code = "api_timeout"
    elif st >= 500: code = "dest_write_failure"
    else: code = "invalid_metadata"
    return ProviderError(code, msg, st)


class Google(Provider):
    platform, workloads, can_write = "google", (MAIL, CAL, CON), True

    def __init__(self, conn_id, creds, details, limiter):
        super().__init__(conn_id, creds, details)
        self._tok, self._lock, self._labels, self._groups = {}, threading.Lock(), {}, {}
        self.api = Api("google", self._token, limiter, classify)
        s = settings()
        self.gm, self.gu = s.gmail_api_url + "/gmail/v1/users/me", s.gmail_api_url + "/upload/gmail/v1/users/me"
        self.cal, self.ppl, self.adm = s.google_api_url + "/calendar/v3", s.people_api_url + "/v1", s.admin_api_url + "/admin"
        self.write = details.get("access", "read") == "write"

    # ----- authentication -----
    def _scopes(self, user):
        granted = self.details.get("granted_scopes")
        return [x for x in SCOPES if (granted is None or x in granted)]

    def _exchange(self, data) -> tuple[str, float]:
        try:
            r = httpx.post(settings().google_token_url, data=data, timeout=30)
        except httpx.TransportError as e:
            raise ProviderError("network_failure", f"Google sign-in: {type(e).__name__}")
        if r.status_code != 200:
            if r.status_code >= 500: raise ProviderError("network_failure", f"Google sign-in answered {r.status_code}")
            err = classify(r)
            raise ProviderError(err.code if err.code == "source_unavailable" else "auth_failure", err.message, r.status_code)
        j = r.json()
        return j["access_token"], time.time() + j.get("expires_in", 3600)

    def token_for(self, user, scopes):
        if self.creds["mode"] == "service_account":
            key, t = self.creds["key"], int(time.time())
            a = jwt.encode({"iss": key["client_email"], "sub": user, "scope": " ".join(scopes), "aud": "https://oauth2.googleapis.com/token", "iat": t, "exp": t + 3600},
                           signing_key(key["private_key"]), "RS256", headers={"kid": key.get("private_key_id", "")})
            return self._exchange({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": a})
        return self._exchange({"grant_type": "refresh_token", "refresh_token": self.creds["refresh_token"], "client_id": self.creds["client_id"], "client_secret": self.creds["client_secret"]})

    def _token(self, user, force=False):
        user = user or self.creds["admin"]
        with self._lock:
            tok, exp = self._tok.get(user, ("", 0))
            if force or exp < time.time() + 120:
                tok, exp = self._tok[user] = self.token_for(user, self._scopes(user))
            return tok

    def validate_connection(self):
        granted, missing, last = [], [], None
        for sc, (why, rd, wr) in SCOPES.items():
            need = wr if self.write else rd
            if self.creds["mode"] == "oauth":
                (granted if sc in self.creds.get("scopes", []) else missing).append({"name": sc, "why": why, "required": need}); continue
            try:
                self.token_for(self.creds["admin"], [sc]); granted.append({"name": sc, "why": why, "required": need})
            except ProviderError as e:
                if e.code == "network_failure": raise
                last = e; missing.append({"name": sc, "why": why, "required": need})
        if not granted and last: raise last
        self.details["granted_scopes"] = [g["name"] for g in granted]
        prof = self.api.request("GET", self.gm + "/profile", user=self.creds["admin"]) if S + "gmail.readonly" in self.details["granted_scopes"] else {}
        if self.creds["mode"] == "service_account":
            self.api.request("GET", self.adm + "/directory/v1/users", params={"customer": "my_customer", "maxResults": 1})
        return {"granted": granted, "missing": missing, "account": prof.get("emailAddress") or self.creds["admin"],
                "tenant": (prof.get("emailAddress") or self.creds["admin"]).split("@")[-1], "token_expires_at": None, "granted_scopes": self.details["granted_scopes"]}

    # ----- discovery -----
    def _all(self, url, key, params=None, user="", cost=1):
        params = dict(params or {})
        while True:
            j = self.api.request("GET", url, params=params, user=user, cost=cost)
            yield from j.get(key, [])
            if not j.get("nextPageToken"): return
            params["pageToken"] = j["nextPageToken"]

    def discover_users(self):
        if self.creds["mode"] == "oauth":
            return [{"external_id": "", "email": self.creds["admin"].lower(), "name": self.creds["admin"], "kind": "user", "status": "active", "aliases": [], "details": {}}]
        out, d = [], self.adm + "/directory/v1"
        for deleted in (False, True):
            for u in self._all(d + "/users", "users", {"customer": "my_customer", "maxResults": 500, **({"showDeleted": "true"} if deleted else {})}):
                out.append({"external_id": u.get("id", ""), "email": u["primaryEmail"].lower(), "name": (u.get("name") or {}).get("fullName", ""), "kind": "user",
                            "status": "deleted" if deleted else "suspended" if u.get("suspended") else "active",
                            "aliases": sorted({a.lower() for a in u.get("aliases", []) + u.get("nonEditableAliases", [])}),
                            "details": {"mailbox": u.get("isMailboxSetup", True), "unit": u.get("orgUnitPath", ""), "admin": u.get("isAdmin", False)}})
        for scope, path, key, kind in (("admin.directory.group.readonly", "/groups", "groups", "group"),
                                       ("admin.directory.resource.calendar.readonly", "/customer/my_customer/resources/calendars", "items", "resource")):
            if S + scope not in self._scopes(""): continue
            for g in self._all(d + path, key, {"customer": "my_customer", "maxResults": 200} if kind == "group" else {"maxResults": 200}):
                mail = (g.get("email") or g.get("resourceEmail", "")).lower()
                if mail:
                    out.append({"external_id": str(g.get("id") or g.get("resourceId", "")), "email": mail, "name": g.get("name") or g.get("resourceName", ""), "kind": kind,
                                "status": "active", "aliases": g.get("aliases", []), "details": {"members": g.get("directMembersCount")} if kind == "group" else {}})
        usage = self._usage()
        for u in out:
            if u["kind"] == "user": u["details"].update(usage.get(u["email"], {}))
        return out

    def _usage(self) -> dict:
        """Mailbox sizes of the whole domain from the usage report, which is some days behind."""
        if S + "admin.reports.usage.readonly" not in self._scopes(""): return {}
        for back in range(2, 7):
            day = (datetime.now(timezone.utc) - timedelta(days=back)).date().isoformat()
            try:
                rows = list(self._all(f"{self.adm}/reports/v1/usage/users/all/dates/{day}", "usageReports", {"parameters": "accounts:gmail_used_quota_in_mb,accounts:total_quota_in_mb", "maxResults": 1000}))
            except ProviderError as e:
                if e.status in (400, 403, 404): continue
                raise
            out = {}
            for r in rows:
                v = {x["name"]: int(x.get("intValue", 0)) for x in r.get("parameters", [])}
                out[r["entity"]["userEmail"].lower()] = {"size_bytes": v.get("accounts:gmail_used_quota_in_mb", 0) * 1048576, "quota_bytes": (v.get("accounts:total_quota_in_mb", 0) * 1048576) or None}
            if out: return out
        return {}

    def _count(self, email, q):
        j = self.api.request("GET", self.gm + "/messages", user=email, cost=5, params={"q": q, "maxResults": 500, "includeSpamTrash": "true"})
        n = len(j.get("messages", []))
        return n if not j.get("nextPageToken") else j.get("resultSizeEstimate", n)

    def discover_mailboxes(self, email, deep=False):
        p = self.api.request("GET", self.gm + "/profile", user=email)
        labels = self.containers(email, MAIL)
        out = {"message_count": p.get("messagesTotal", 0), "folder_count": len(labels), "folders": [{"path": "/".join(c.path), "known": c.known, "count": c.count} for c in labels],
               "attachment_messages": self._count(email, "has:attachment"), "large_messages": self._count(email, "larger:25M"), "warnings": [], "details": {}}
        cals = self.containers(email, CAL)
        out["calendar_count"] = len(cals)
        out["contact_count"] = self.api.request("GET", self.ppl + "/people/me/connections", user=email, params={"personFields": "metadata", "pageSize": 1}).get("totalItems", 0)
        if self.creds["mode"] == "service_account":
            try:
                dl = self.api.request("GET", self.gm + "/settings/delegates", user=email).get("delegates", [])
                out["details"]["delegates"] = [x["delegateEmail"] for x in dl]
                if dl: out["warnings"].append(f"{len(dl)} delegate(s): give them access again in the destination")
                fl = self.api.request("GET", self.gm + "/settings/filters", user=email).get("filter", [])
                out["details"]["filters"] = len(fl)
                if fl: out["warnings"].append(f"{len(fl)} mail filter(s) are not copied, create them again as rules")
            except ProviderError as e:
                if e.code == "auth_failure": raise
        if deep:
            n = 0; seen = set(); dup = 0
            for m in self._all(self.gm + "/messages", "messages", {"maxResults": 500, "includeSpamTrash": "true"}, email, 5):
                j = self.api.request("GET", f"{self.gm}/messages/{m['id']}", user=email, cost=20, params={"format": "metadata", "metadataHeaders": "Message-ID"})
                mid = next((h["value"] for h in (j.get("payload") or {}).get("headers", []) if h["name"].lower() == "message-id"), "")
                dup += bool(mid) and mid in seen; seen.add(mid); n += 1
                if n >= 20000: out["warnings"].append("duplicate scan stopped after 20000 messages"); break
            out["duplicate_messages"] = dup
        return out

    # ----- containers -----
    def _label_map(self, email, refresh=False):
        if refresh or email not in self._labels:
            self._labels[email] = {l["id"]: l for l in self.api.request("GET", self.gm + "/labels", user=email).get("labels", [])}
        return self._labels[email]

    def containers(self, email, workload):
        if workload == MAIL:
            out = []
            for i, l in self._label_map(email, True).items():
                if l.get("type") == "system" and i not in SYS_IN: continue
                out.append(Container(i, l["name"].split("/") if l.get("type") != "system" else [SYS_IN[i].capitalize()], SYS_IN.get(i, "")))
            return out
        if workload == CAL:
            out = []
            for c in self._all(self.cal + "/users/me/calendarList", "items", {"maxResults": 250, "showHidden": "true"}, email):
                if c.get("accessRole") != "owner": continue      # calendars of other people stay with their owners
                det = {"tz": c.get("timeZone", "UTC"), "description": c.get("description", "")}
                try:
                    det["acl"] = [{"type": a["scope"]["type"], "email": a["scope"].get("value", ""), "role": a["role"]} for a in self._all(f"{self.cal}/calendars/{quote(c['id'], safe='')}/acl", "items", {}, email)
                                  if a["role"] not in ("owner", "none")]
                except ProviderError as e:
                    if e.account_level and e.code == "auth_failure": raise
                    det["acl"] = []
                out.append(Container(c["id"], [c.get("summaryOverride") or c.get("summary", "")], "primary" if c.get("primary") else "", details=det))
            return out
        return [Container("contacts", ["Contacts"], "primary")]

    def ensure_container(self, email, workload, path, known="", details=None):
        if workload == MAIL:
            if known in SYS_OUT: return SYS_OUT[known]
            if known == "archive" and not path: return ""       # Gmail archive means: no label
            name = "/".join(p.replace("/", "-").strip() or "_" for p in path)[:225]
            with self._lock_for("label"):
                hit = next((i for i, l in self._label_map(email).items() if l["name"].lower() == name.lower()), None)
                if hit: return hit
                if name.lower() in ("inbox", "sent", "drafts", "draft", "trash", "spam", "unread", "starred", "important", "chats"): name += " (migrated)"
                try:
                    l = self.api.request("POST", self.gm + "/labels", user=email, cost=5, json={"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"})
                except ProviderError as e:
                    if e.status != 409: raise
                    return next(i for i, l in self._label_map(email, True).items() if l["name"].lower() == name.lower())
                self._labels[email][l["id"]] = l
                return l["id"]
        if workload == CAL:
            if known == "primary": return "primary"
            for c in self.containers(email, CAL):
                if c.path == path and c.known != "primary": return c.id
            d = details or {}
            cid = self.api.request("POST", self.cal + "/calendars", user=email, json={"summary": path[-1], "timeZone": d.get("tz", "UTC"), "description": d.get("description", "")}, creates=True)["id"]
            return cid
        return "contacts"

    def set_acl(self, email, cal_id, rules):
        have = {(a["scope"].get("value"), a["role"]) for a in self._all(f"{self.cal}/calendars/{quote(cal_id, safe='')}/acl", "items", {}, email)}
        for r in rules:
            if (r["email"], r["role"]) not in have:
                self.api.request("POST", f"{self.cal}/calendars/{quote(cal_id, safe='')}/acl", user=email, params={"sendNotifications": "false"},
                                 json={"role": r["role"], "scope": {"type": r["type"], "value": r["email"]}})

    def _lock_for(self, _): return self._lock2
    _lock2 = threading.RLock()

    # ----- items -----
    def create_checkpoint(self, email, workload):
        if workload == MAIL:
            return {"history": str(self.api.request("GET", self.gm + "/profile", user=email)["historyId"])}
        return {"full": True}

    def discover_items(self, email, workload, cursor, filters):
        cursor = dict(cursor)
        if workload == MAIL:
            p = {"maxResults": 500, "includeSpamTrash": "true"}
            if cursor.get("page"): p["pageToken"] = cursor["page"]
            if q := filters.gmail_query(): p["q"] = q
            j = self.api.request("GET", self.gm + "/messages", user=email, cost=5, params=p)
            cursor["page"] = j.get("nextPageToken")
            return Page([Ref(m["id"]) for m in j.get("messages", [])], cursor, not cursor["page"])
        if workload == CAL:
            if "todo" not in cursor: cursor["todo"] = [c.id for c in self.containers(email, CAL)]
            if not cursor["todo"]: return Page([], cursor, True)
            cal, refs = cursor["todo"][0], {}
            for e in self._all(f"{self.cal}/calendars/{quote(cal, safe='')}/events", "items", {"maxResults": 2500, "showDeleted": "true", "singleEvents": "false"}, email):
                master = e.get("recurringEventId") or e["id"]
                r = refs.setdefault(master, Ref(f"{cal}|{master}", cal, meta={"live": False}))
                r.change_key = max(r.change_key, e.get("updated", ""))
                if e["id"] == master and e.get("status") != "cancelled": r.meta["live"] = True
                if e["id"] == master and e.get("eventType") == "birthday": r.meta["birthday"] = True
            cursor["todo"] = cursor["todo"][1:]
            live = [r for r in refs.values() if r.meta.pop("live") and not r.meta.get("birthday")]
            return Page(live, cursor, not cursor["todo"])
        p = {"personFields": "metadata", "pageSize": 1000, **({"pageToken": cursor["page"]} if cursor.get("page") else {})}
        j = self.api.request("GET", self.ppl + "/people/me/connections", user=email, params=p)
        cursor["page"] = j.get("nextPageToken")
        return Page([Ref(x["resourceName"], "contacts", change_key=x.get("etag", "")) for x in j.get("connections", [])], cursor, not cursor["page"])

    def list_changes(self, email, workload, cursor):
        if workload != MAIL:
            from ..engine.filters import Filters
            return self.discover_items(email, workload, {k: v for k, v in cursor.items() if k != "full"}, Filters({}))
        cursor = dict(cursor)
        p = {"startHistoryId": cursor["history"], "maxResults": 500, **({"pageToken": cursor["page"]} if cursor.get("page") else {})}
        try:
            j = self.api.request("GET", self.gm + "/history", user=email, cost=2, params=p)
        except ProviderError as e:
            if e.status == 404: raise ProviderError("checkpoint_expired", "Gmail no longer keeps the change history since the last run.")
            raise
        refs = {}
        for h in j.get("history", []):
            for k in ("messagesAdded", "labelsAdded", "labelsRemoved"):
                for m in h.get(k, []): refs[m["message"]["id"]] = Ref(m["message"]["id"], change_key="h" + str(h["id"]))
            for m in h.get("messagesDeleted", []): refs[m["message"]["id"]] = Ref(m["message"]["id"], deleted=True)
        cursor["latest"] = str(j.get("historyId", cursor.get("latest", cursor["history"])))
        cursor["page"] = j.get("nextPageToken")
        if not cursor["page"]: cursor = {"history": cursor["latest"]}
        return Page(list(refs.values()), cursor, "page" not in cursor)

    def read_item(self, email, workload, ref, target):
        if workload == MAIL:
            j = self.api.request("GET", f"{self.gm}/messages/{ref.id}", user=email, cost=60, params={"format": "raw"})
            labels, lm = set(j.get("labelIds", [])), self._label_map(email)
            if any(i not in lm and not i.isupper() for i in labels): lm = self._label_map(email, True)
            if "CHAT" in labels: raise ProviderError("unsupported_message", "This is a chat message, not mail.")
            raw = base64.urlsafe_b64decode(j["raw"] + "===")
            known = next((SYS_IN[x] for x in ("TRASH", "SPAM", "DRAFT", "SENT", "INBOX") if x in labels), "")
            user = sorted((lm[i]["name"] for i in labels if i in lm and lm[i].get("type") != "system"), key=lambda n: (-n.count("/"), n))
            it = Item("mail", raw=raw, known=known or "archive", read="UNREAD" not in labels, flagged="STARRED" in labels, draft="DRAFT" in labels,
                      importance="normal", received=int(j.get("internalDate", 0)) / 1000, size=len(raw), message_id=mime.message_id(raw))
            it.data = {"system": sorted(labels & {"INBOX", "SENT", "IMPORTANT"})}
            it.tags = user
            return it
        if workload == CAL:
            cal, eid = ref.id.rsplit("|", 1)
            base = f"{self.cal}/calendars/{quote(cal, safe='')}/events"
            e = self.api.request("GET", f"{base}/{quote(eid, safe='')}", user=email)
            if e.get("status") == "cancelled": raise ProviderError("item_gone", "The event was cancelled in the source.")
            exc = [x for x in self._all(base, "items", {"iCalUID": e["iCalUID"], "showDeleted": "true", "singleEvents": "false", "maxResults": 2500}, email) if x.get("recurringEventId") == eid] if e.get("recurrence") else []
            return Item("event", data=C.from_google(e, exc), message_id=e.get("iCalUID", ""), size=len(json.dumps(e)))
        if email not in self._groups:
            self._groups[email] = {g["resourceName"]: g["name"] for g in self._all(self.ppl + "/contactGroups", "contactGroups", {"pageSize": 1000}, email) if g.get("groupType") == "USER_CONTACT_GROUP"}
        p = self.api.request("GET", f"{self.ppl}/{ref.id}", user=email, params={"personFields": PERSON})
        c = K.from_google(p, self._groups[email])
        ph = next((x for x in p.get("photos", []) if not x.get("default") and x.get("url")), None)
        if ph:
            try:
                r = httpx.get(ph["url"], timeout=30)
                if r.status_code == 200 and len(r.content) < 4_000_000: c["photo"] = r.content
            except httpx.TransportError: pass
            if not c["photo"]: c["notes_lost"].append("photo could not be read")
        return Item("contact", data=c, size=len(json.dumps(p)))

    def _label_ids(self, item, container_id, tag_ids):
        ids = {x for x in [container_id, *tag_ids] if x}
        ids |= set(item.data.get("system", []))
        if not item.read: ids.add("UNREAD")
        if item.flagged: ids.add("STARRED")
        if item.importance == "high": ids.add("IMPORTANT")
        if ids & {"TRASH", "SPAM"}: ids -= {"INBOX", "SENT"}
        return ids

    def create_destination_item(self, email, workload, item, container_id, tag_ids, stamp):
        if workload == MAIL:
            raw, notes = mime.ensure_identity(item.raw, stamp, item.received)
            if len(raw) > MAX_IMPORT: raise ProviderError("attachment_too_large", f"The message has {len(raw)} bytes, Gmail accepts {MAX_IMPORT}.")
            ids = self._label_ids(item, container_id, tag_ids)
            if item.draft or "DRAFT" in ids:
                j = self._upload(self.gu + "/drafts", email, {}, raw, "drafts")
                mid, rest = j["message"]["id"], ids - {"DRAFT", "INBOX", "SENT", "UNREAD"}
                if rest: self.api.request("POST", f"{self.gm}/messages/{mid}/modify", user=email, cost=5, json={"addLabelIds": sorted(rest)})
                return Created(mid, notes)
            j = self._upload(self.gu + "/messages/import", email, {"labelIds": sorted(ids)}, raw, "import")
            return Created(j["id"], notes)
        if workload == CAL:
            ev = item.data
            body = C.to_google(ev)
            body["iCalUID"] = ev["uid"] or f"{stamp}@portage.invalid"
            body["extendedProperties"] = {"private": {"portage": stamp}}
            base = f"{self.cal}/calendars/{quote(container_id, safe='')}/events"
            e = self.api.request("POST", base + "/import", user=email, json=body)     # import never mails invitations and is keyed by iCalUID, so repeating it is safe
            for x in ev["exceptions"]:
                o = x["original"]
                iso = o["date"] if "date" in o else datetime.fromisoformat(o["dt"]).replace(tzinfo=C.ZoneInfo(o["tz"])).isoformat()
                inst = self.api.request("GET", f"{base}/{e['id']}/instances", user=email, params={"originalStart": iso, "showDeleted": "true"}).get("items", [])
                if not inst:
                    if x["cancelled"]: continue
                    raise ProviderError("calendar_conflict", f"The changed occurrence of {iso[:10]} was not found in the new series.")
                patch = {"status": "cancelled"} if x["cancelled"] else {k: v for k, v in C.to_google(x["event"]).items() if k not in ("organizer", "recurrence")}
                self.api.request("PATCH", f"{base}/{inst[0]['id']}", user=email, params={"sendUpdates": "none"}, json=patch)
            return Created(f"{container_id}|{e['id']}", ev["notes"])
        c = item.data
        j = self.api.request("POST", self.ppl + "/people:createContact", user=email, params={"personFields": "metadata"}, json=K.to_google(c, stamp), creates=True)
        for g in c["groups"]:
            self.api.request("POST", f"{self.ppl}/{self._group(email, g)}/members:modify", user=email, json={"resourceNamesToAdd": [j["resourceName"]]})
        if c["photo"]:
            self.api.request("PATCH", f"{self.ppl}/{j['resourceName']}:updateContactPhoto", user=email, json={"photoBytes": mime.b64(c["photo"])})
        return Created(j["resourceName"], c["notes_lost"])

    def _group(self, email, name):
        with self._lock2:
            cache = self._groups.setdefault("w:" + email, {})
            if not cache: cache.update({g["name"].lower(): g["resourceName"] for g in self._all(self.ppl + "/contactGroups", "contactGroups", {"pageSize": 1000}, email)})
            if name.lower() not in cache:
                cache[name.lower()] = self.api.request("POST", self.ppl + "/contactGroups", user=email, json={"contactGroup": {"name": name}})["resourceName"]
            return cache[name.lower()]

    def _upload(self, url, email, meta, raw, kind):
        b = "portage" + base64.b16encode(raw[:0] + str(time.time_ns()).encode()).decode()
        metadata = meta if kind == "import" else {"message": {}}
        body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(metadata)}\r\n--{b}\r\nContent-Type: message/rfc822\r\n\r\n").encode() + raw + f"\r\n--{b}--".encode()
        p = {"uploadType": "multipart", **({"internalDateSource": "dateHeader", "neverMarkSpam": "true", "processForCalendar": "false"} if kind == "import" else {})}
        return self.api.request("POST", url, user=email, cost=25, params=p, content=body, headers={"Content-Type": f"multipart/related; boundary={b}"}, creates=True)

    def find_existing(self, email, workload, item, stamp):
        if workload == MAIL:
            mid = item.message_id.strip("<>") or f"{stamp}@portage.invalid"
            j = self.api.request("GET", self.gm + "/messages", user=email, cost=5, params={"q": f"rfc822msgid:{mid}", "includeSpamTrash": "true", "maxResults": 100})
            return [x["id"] for x in j.get("messages", [])]
        if workload == CAL: return []                     # import is idempotent
        for x in self._all(self.ppl + "/people/me/connections", "connections", {"personFields": "clientData", "pageSize": 1000}, email):
            if any(d.get("key") == "portage" and d.get("value") == stamp for d in x.get("clientData", [])): return [x["resourceName"]]
        return []

    def update_destination_item(self, email, workload, dest_id, item, container_id, tag_ids, stamp):
        if workload == MAIL:
            cur = set(self.api.request("GET", f"{self.gm}/messages/{dest_id}", user=email, cost=20, params={"format": "minimal"}).get("labelIds", []))
            want = self._label_ids(item, container_id, tag_ids) - {"DRAFT", "SENT"}
            cur = {x for x in cur if x in ("INBOX", "UNREAD", "STARRED", "TRASH", "SPAM", "IMPORTANT") or not x.isupper()}
            if want != cur:
                self.api.request("POST", f"{self.gm}/messages/{dest_id}/modify", user=email, cost=5, json={"addLabelIds": sorted(want - cur), "removeLabelIds": sorted(cur - want)})
            return Created(dest_id)
        if workload == CAL:
            return self.create_destination_item(email, workload, item, container_id, tag_ids, stamp)
        cur = self.api.request("GET", f"{self.ppl}/{dest_id}", user=email, params={"personFields": "metadata"})
        body = K.to_google(item.data, stamp)
        fields = "names,nicknames,organizations,biographies,birthdays,emailAddresses,phoneNumbers,addresses,urls,userDefined"
        self.api.request("PATCH", f"{self.ppl}/{dest_id}:updateContact", user=email, params={"updatePersonFields": fields}, json={**body, "etag": cur["etag"]})
        return Created(dest_id, item.data["notes_lost"])

    def validate_item(self, email, workload, dest_id):
        try:
            it = self.read_item(email, workload, Ref(dest_id), "neutral")
        except ProviderError as e:
            if e.code == "item_gone": return None
            raise
        if workload == MAIL: return {**mime.fingerprint(it.raw), "read": it.read, "flagged": it.flagged}
        return C.event_fingerprint(it.data) if workload == CAL else K.fingerprint(it.data)

    def disconnect(self):
        if self.creds["mode"] == "oauth":
            try: httpx.post(settings().google_token_url.replace("/token", "/revoke"), data={"token": self.creds["refresh_token"]}, timeout=15)
            except httpx.TransportError: pass
        self.api.close()

"""Further sources, mail only: any IMAP server, and MBOX / EML / ZIP files that were uploaded."""
import email.utils, hashlib, imaplib, io, mailbox, re, ssl, tempfile, threading, zipfile
from .. import storage
from . import mime
from .base import MAIL, Container, Item, Page, Provider, Ref
from .errors import ProviderError

HINT = {"\\sent": "sent", "\\drafts": "drafts", "\\trash": "trash", "\\junk": "junk", "\\archive": "archive"}


def utf7(s: str) -> str:
    return re.sub(r"&([^-]*)-", lambda m: "&" if not m.group(1) else __import__("base64").b64decode(m.group(1).replace(",", "/") + "===").decode("utf-16-be"), s)


class Imap(Provider):
    platform, workloads = "imap", (MAIL,)

    def __init__(self, conn_id, creds, details):
        super().__init__(conn_id, creds, details); self._local, self._f = threading.local(), {}

    def _login(self, user):
        cur = getattr(self._local, "c", None)
        if cur and cur[0] == user:
            try: cur[1].noop(); return cur[1]
            except (imaplib.IMAP4.error, OSError): pass
        acc = next((a for a in self.creds["accounts"] if a["email"].lower() == user.lower()), None)
        if not acc: raise ProviderError("source_unavailable", "No sign-in is stored for this mailbox.")
        from .. import netguard
        netguard.public_ip(self.creds["host"], int(self.creds["port"]))
        if not self.creds.get("tls", True) and not netguard.ALLOW_PRIVATE: raise ProviderError("invalid_metadata", "Unencrypted IMAP is not allowed.")
        try:
            c = imaplib.IMAP4_SSL(self.creds["host"], int(self.creds["port"]), ssl_context=ssl.create_default_context(cafile=None), timeout=60) if self.creds.get("tls", True) else imaplib.IMAP4(self.creds["host"], int(self.creds["port"]), timeout=60)
            c.login(acc["email"], acc["app_password"])
        except imaplib.IMAP4.error: raise ProviderError("auth_failure", "The IMAP server refused the sign-in.")
        except OSError as e: raise ProviderError("network_failure", f"IMAP: {type(e).__name__}")
        self._local.c = (user, c)
        return c

    def _do(self, fn):
        try: return fn()
        except imaplib.IMAP4.abort: self._local.c = None; raise ProviderError("network_failure", "The IMAP connection broke.")
        except imaplib.IMAP4.error as e: raise ProviderError("internal_error", f"IMAP: {str(e)[:200]}")
        except OSError as e: self._local.c = None; raise ProviderError("network_failure", f"IMAP: {type(e).__name__}")

    def validate_connection(self):
        self._login(self.creds["accounts"][0]["email"])
        return {"granted": [{"name": "IMAP sign-in", "why": "Read mail", "required": True}], "missing": [], "account": self.creds["accounts"][0]["email"], "tenant": self.creds["host"], "token_expires_at": None}

    def discover_users(self):
        return [{"external_id": "", "email": a["email"].lower(), "name": a["email"], "kind": "user", "status": "active", "aliases": [], "details": {}} for a in self.creds["accounts"]]

    def containers(self, email, workload):
        c, out = self._login(email), []
        for line in self._do(lambda: c.list())[1]:
            m = re.match(rb'\((.*?)\) (?:"(.)"|NIL) (.+)', line or b"")
            if not m or b"\\noselect" in m.group(1).lower(): continue
            name, fl = m.group(3).decode().strip('"'), m.group(1).decode().lower().split()
            typ, d = self._do(lambda: c.status(f'"{name}"', "(MESSAGES UIDVALIDITY)"))
            n = int(re.search(rb"MESSAGES (\d+)", d[0]).group(1)) if typ == "OK" else 0
            path = utf7(name).split((m.group(2) or b"/").decode())
            if len(path) > 1 and path[0].upper() == "INBOX": path = path[1:]
            out.append(Container(name, path, "inbox" if name.upper() == "INBOX" else next((HINT[f] for f in fl if f in HINT), ""), n))
        self._f[email] = {x.id: x for x in out}
        return out

    def discover_mailboxes(self, email, deep=False):
        fs = self.containers(email, MAIL)
        return {"message_count": sum(f.count for f in fs), "folder_count": len(fs), "folders": [{"path": "/".join(f.path), "known": f.known, "count": f.count} for f in fs], "warnings": ["IMAP has no calendars and contacts"], "details": {}}

    def discover_items(self, email, workload, cursor, filters):
        cursor = dict(cursor); cursor.pop("full", None)
        if "todo" not in cursor: cursor["todo"] = [c.id for c in self.containers(email, MAIL)]
        if not cursor["todo"]: return Page([], cursor, True)
        f, c = cursor["todo"][0], self._login(email)
        self._do(lambda: c.select(f'"{f}"', readonly=True))
        val = c.response("UIDVALIDITY")[1][0].decode()
        refs = []
        for l in self._do(lambda: c.uid("FETCH", "1:*", "(UID FLAGS RFC822.SIZE)"))[1] or []:
            s = l.decode("ascii", "replace") if isinstance(l, bytes) else ""
            u, z, fl = re.search(r"UID (\d+)", s), re.search(r"SIZE (\d+)", s), re.search(r"FLAGS \((.*?)\)", s)
            if u and (not fl or "\\Deleted" not in fl.group(1)):
                keep = sorted(x for x in (fl.group(1).split() if fl else []) if x != "\\Recent")
                refs.append(Ref(f"{val}:{u.group(1)}:{f}", f, int(z.group(1)) if z else 0, " ".join(keep), meta={"fl": keep}))
        cursor["todo"] = cursor["todo"][1:]
        return Page(refs, cursor, not cursor["todo"])

    def create_checkpoint(self, email, workload): return {"full": True}
    def list_changes(self, email, workload, cursor): return self.discover_items(email, workload, cursor, None)

    def read_item(self, email, workload, ref, target):
        _, uid, f = ref.id.split(":", 2)
        c = self._login(email)
        self._do(lambda: c.select(f'"{f}"', readonly=True))
        d = self._do(lambda: c.uid("FETCH", uid, "(FLAGS INTERNALDATE BODY.PEEK[])"))[1]
        part = next((x for x in d or [] if isinstance(x, tuple)), None)
        if not part: raise ProviderError("item_gone", "The message no longer exists in the source.")
        meta, raw = b" ".join(x if isinstance(x, bytes) else x[0] for x in d if x), part[1]
        fl = re.search(rb"FLAGS \((.*?)\)", meta); fl = fl.group(1).decode() if fl else ""
        t = imaplib.Internaldate2tuple(meta)
        if email not in self._f: self.containers(email, MAIL)
        k = self._f[email][f]
        import time
        return Item("mail", raw=raw, known=k.known, folder=[] if k.known else k.path, read="\\Seen" in fl, flagged="\\Flagged" in fl, draft="\\Draft" in fl or k.known == "drafts",
                    received=time.mktime(t) if t else 0, size=len(raw), message_id=mime.message_id(raw))

    def disconnect(self):
        c = getattr(self._local, "c", None)
        if c:
            try: c[1].logout()
            except (imaplib.IMAP4.error, OSError): pass


MAX_UNPACKED = 4 * 1024 ** 3


class Archive(Provider):
    """Uploaded files. One file is one mailbox. ZIP folders become mail folders."""
    platform, workloads = "archive", (MAIL,)

    def __init__(self, conn_id, creds, details):
        super().__init__(conn_id, creds, details); self._cache, self._lock = {}, threading.Lock()

    def validate_connection(self):
        return {"granted": [{"name": "Uploaded files", "why": "Read mail", "required": True}], "missing": [], "account": f"{len(self.creds['files'])} file(s)", "tenant": "upload", "token_expires_at": None}

    def discover_users(self):
        return [{"external_id": f["key"], "email": f["email"].lower(), "name": f["name"], "kind": "user", "status": "active", "aliases": [], "details": {"size_bytes": f["size"]}} for f in self.creds["files"]]

    def _load(self, email):
        with self._lock:
            if email in self._cache: return self._cache[email]
            f = next((x for x in self.creds["files"] if x["email"].lower() == email.lower()), None)
            if not f: raise ProviderError("source_unavailable", "No file was uploaded for this mailbox.")
            data, out, total = storage.get(f["key"]), {}, 0

            def add(path, raw):
                folder = "/".join(path) or "Imported"
                i = hashlib.sha256(raw).hexdigest()[:40]
                n = 0
                while f"{i}-{n}" in out: n += 1
                out[f"{i}-{n}"] = (folder, raw)

            def mbox(path, blob):
                with tempfile.NamedTemporaryFile() as t:
                    t.write(blob); t.flush()
                    for m in mailbox.mbox(t.name, create=False):
                        x = str(m.get("X-Gmail-Labels") or "")
                        add([x.split(",")[0].strip()] if x else path, m.as_bytes())
            if data[:4] == b"PK\x03\x04":
                z = zipfile.ZipFile(io.BytesIO(data))
                for n in z.infolist():
                    total += n.file_size
                    if total > MAX_UNPACKED: raise ProviderError("unsupported_message", "The unpacked file is too large.")
                    path = [p for p in n.filename.split("/")[:-1] if p not in ("", ".", "..")]
                    low = n.filename.lower()
                    if low.endswith(".eml"): add(path, z.read(n))
                    elif low.endswith(".mbox"): mbox(path + [n.filename.split("/")[-1][:-5]], z.read(n))
            elif data[:5] == b"From ": mbox([], data)
            else: add([], data)
            self._cache = {email: out}
            return out

    def containers(self, email, workload):
        n = {}
        for f, _ in self._load(email).values(): n[f] = n.get(f, 0) + 1
        return [Container(f, f.split("/"), f.lower() if f.lower() in ("inbox", "sent", "drafts", "archive", "trash", "junk") else "", c) for f, c in n.items()]

    def discover_mailboxes(self, email, deep=False):
        fs, d = self.containers(email, MAIL), self._load(email)
        return {"size_bytes": sum(len(r) for _, r in d.values()), "message_count": len(d), "folder_count": len(fs), "folders": [{"path": "/".join(f.path), "known": f.known, "count": f.count} for f in fs], "warnings": [], "details": {}}

    def discover_items(self, email, workload, cursor, filters):
        return Page([Ref(k, f, len(r)) for k, (f, r) in self._load(email).items()], {}, True)
    def create_checkpoint(self, email, workload): return {"full": True}
    def list_changes(self, email, workload, cursor): return self.discover_items(email, workload, {}, None)

    def read_item(self, email, workload, ref, target):
        d = self._load(email)
        if ref.id not in d: raise ProviderError("item_gone", "The message is not in the file.")
        f, raw = d[ref.id]
        k = f.lower() if f.lower() in ("inbox", "sent", "drafts", "archive", "trash", "junk") else ""
        msg = mime.parse(raw)
        return Item("mail", raw=raw, known=k, folder=[] if k else f.split("/"), received=mime.date_epoch(msg), size=len(raw), message_id=mime.message_id(raw), draft=k == "drafts")

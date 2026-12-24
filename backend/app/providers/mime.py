"""Message helpers: fingerprints for integrity checks and MIME to Graph conversion."""
from collections import Counter
import base64, email, email.policy, email.utils, hashlib, html, re
from email.message import EmailMessage
from html.parser import HTMLParser

POLICY = email.policy.default.clone(raise_on_defect=False)


def parse(raw: bytes) -> EmailMessage:
    return email.message_from_bytes(raw, policy=POLICY)


def header(msg, name) -> str:
    try:
        return str(msg.get(name) or "").strip()
    except Exception:       # damaged headers must not stop a migration
        for k, v in msg.raw_items():
            if k.lower() == name.lower():
                return str(v).encode("utf-8", "replace").decode("utf-8", "replace").strip()
        return ""


def message_id(raw: bytes) -> str:
    head = raw[:262144].split(b"\r\n\r\n", 1)[0].split(b"\n\n", 1)[0]
    m = re.search(rb"(?im)^message-id:[ \t]*(?:\r?\n[ \t]+)?(\S+)", head)
    return m.group(1).decode("ascii", "replace") if m else ""


def addresses(msg, name) -> list[tuple[str, str]]:
    return [(n.strip(), a.strip()) for n, a in email.utils.getaddresses([header(msg, name)]) if "@" in a]


def date_epoch(msg) -> int:
    try:
        return int(email.utils.parsedate_to_datetime(header(msg, "Date")).timestamp())
    except Exception:
        return 0


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.out, self.skip = [], 0
    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head", "title"): self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("style", "script", "head", "title"): self.skip = max(0, self.skip - 1)
    def handle_data(self, d):
        if not self.skip: self.out.append(d)


def html_text(s: str) -> str:
    p = _Text(); p.feed(s); p.close()
    return "".join(p.out)


def norm(s: str) -> str:
    return re.sub(r"[\s\u200b\ufeff\u00a0]+", "", s)


def part_text(part) -> str:
    try:
        return part.get_content()
    except Exception:
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def payload(part) -> bytes:
    if part.get_content_type() == "message/rfc822":
        inner = part.get_payload()
        inner = inner[0] if isinstance(inner, list) else inner
        return inner.as_bytes() if hasattr(inner, "as_bytes") else str(inner).encode()
    return part.get_payload(decode=True) or b""


def split(msg):
    """Return (html, text, attachment parts)."""
    h, t, atts = None, None, []

    def walk(part, top=True):
        nonlocal h, t
        ctype, disp = part.get_content_type(), part.get_content_disposition()
        if ctype == "message/rfc822":
            atts.append(part)
        elif part.is_multipart():
            for p in part.iter_parts() if hasattr(part, "iter_parts") else part.get_payload():
                walk(p, False)
        elif disp != "attachment" and ctype == "text/html" and h is None and not part.get_filename():
            h = part_text(part)
        elif disp != "attachment" and ctype == "text/plain" and t is None and h is None and not part.get_filename():
            t = part_text(part)
        elif disp != "attachment" and ctype in ("text/plain", "text/html") and not part.get_filename():
            if ctype == "text/html": h = (h or "") + part_text(part)
            else: t = (t or "") + "\n" + part_text(part)
        else:
            atts.append(part)
    walk(msg)
    return h, t, atts


def h16(b) -> str:
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode("utf-8", "replace")).hexdigest()[:24]


def fingerprint(raw: bytes) -> dict:
    """Hashes only. Survives rebuilding of the MIME structure by a provider, detects lost or changed content."""
    msg = parse(raw)
    h, t, atts = split(msg)
    rcpt = sorted({a.lower() for f in ("To", "Cc") for _, a in addresses(msg, f)})
    return {"mid": h16(message_id(raw)) if message_id(raw) else "", "subject": h16(norm(header(msg, "Subject")[:255])), "signed": msg.get_content_type() in SIGNED,
            "from": h16("".join(a.lower() for _, a in addresses(msg, "From")[:1])), "rcpt": h16("|".join(rcpt)), "date": date_epoch(msg),
            "body": h16(norm(html_text(h) if h else (t or ""))),
            "atts": sorted(h16(payload(a).replace(b"\r\n", b"\n") if a.get_content_type() == "message/rfc822" else payload(a)) for a in atts)}


def compare(a: dict, b: dict) -> list[str]:
    """Names of the parts that differ."""
    bad = [k for k in ("mid", "subject", "from", "rcpt", "body") if k in a and k in b and a[k] != b[k] and not (k == "mid" and not a[k])]
    if "atts" in a and "atts" in b:
        x, y = Counter(a["atts"]), Counter(b["atts"])
        if x - y or (y - x and not a.get("signed")): bad.append("atts")      # signed mail gets the untouched original as an extra attachment
    if a.get("date") and b.get("date") and abs(a["date"] - b["date"]) > 1:
        bad.append("date")
    return bad


INLINE_LIMIT = 2_900_000
SIGNED = ("multipart/signed", "multipart/encrypted", "application/pkcs7-mime", "application/x-pkcs7-mime")


def to_graph(item) -> tuple[dict, list[dict], list[dict], list[str]]:
    """Convert a raw message. Returns (json, small attachments, large attachments, notes on what could not be kept)."""
    msg = parse(item.raw)
    h, t, atts = split(msg)
    notes = []

    def people(name):
        return [{"emailAddress": {"name": n or a, "address": a}} for n, a in addresses(msg, name)]
    frm = people("From")[:1]
    body = {"subject": header(msg, "Subject")[:255], "isRead": item.read, "importance": item.importance,
            "body": {"contentType": "html" if h is not None else "text", "content": h if h is not None else (t or "")},
            "toRecipients": people("To"), "ccRecipients": people("Cc"), "bccRecipients": people("Bcc"), "replyTo": people("Reply-To")}
    if len(header(msg, "Subject")) > 255:
        notes.append("subject shortened to 255 characters")
    if frm:
        body["from"] = frm[0]
        body["sender"] = (people("Sender")[:1] or frm)[0]
    if item.message_id:
        body["internetMessageId"] = item.message_id
    if item.flagged:
        body["flag"] = {"flagStatus": "flagged"}
    if item.tags:
        body["categories"] = item.tags
    small, large = [], []
    ctype = msg.get_content_type()
    if ctype in SIGNED:
        # A signature does not survive rebuilding, so the untouched original goes along
        notes.append("signed or encrypted message: the original is attached as original.eml")
        (small if len(item.raw) < INLINE_LIMIT else large).append({"name": "original.eml", "type": "message/rfc822", "data": item.raw, "inline": False, "cid": ""})
    for i, a in enumerate(atts):
        data, is_msg = payload(a), a.get_content_type() == "message/rfc822"
        name = a.get_filename() or (f"message-{i+1}.eml" if is_msg else f"attachment-{i+1}")
        cid = str(a.get("Content-ID") or "").strip("<> \t")
        rec = {"name": name[:255], "type": a.get_content_type(), "data": data, "cid": cid,
               "inline": bool(cid) and h is not None and ("cid:" + cid) in h}
        (small if len(data) < INLINE_LIMIT else large).append(rec)
    return body, small, large, notes


def headers_block(raw: bytes) -> str:
    return re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0].decode("utf-8", "replace")


def ensure_identity(raw: bytes, stamp: str, received: float) -> tuple[bytes, list[str]]:
    """Add only headers that are missing and needed, everything else stays byte for byte."""
    add, notes = b"", []
    head = headers_block(raw)
    if not message_id(raw):
        add += f"Message-ID: <{stamp}@portage.invalid>\r\n".encode(); notes.append("message had no Message-ID, one was added")
    if not re.search(r"(?im)^date:", head) and received:
        add += f"Date: {email.utils.formatdate(received)}\r\n".encode(); notes.append("message had no Date, the received time was added")
    return add + raw, notes


def b64(b: bytes) -> str: return base64.b64encode(b).decode()
def esc(s) -> str: return html.escape(str(s or ""))

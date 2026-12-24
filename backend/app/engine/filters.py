import hashlib, json
from datetime import datetime, timezone


def _ts(v):
    if not v: return None
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


class Filters:
    """after, before (ISO date), min_size, max_size (bytes), include/exclude (folder or label paths),
    exclude_junk, exclude_trash, exclude_duplicates"""

    def __init__(self, d: dict):
        self.d = d or {}
        self.after, self.before = _ts(self.d.get("after")), _ts(self.d.get("before"))
        self.min, self.max = self.d.get("min_size") or 0, self.d.get("max_size") or 0
        low = lambda k: [x.strip().strip("/").lower() for x in self.d.get(k) or [] if x.strip()]
        self.inc, self.exc = low("include"), low("exclude")

    def gmail_query(self) -> str:
        q = []
        if self.after: q.append(f"after:{int(self.after) - 1}")
        if self.before: q.append(f"before:{int(self.before)}")
        return " ".join(q)

    def key(self) -> str:
        return hashlib.sha256(self.gmail_query().encode()).hexdigest()[:12] if self.gmail_query() else "all"

    def early(self, meta: dict) -> str:
        """Decide from listing data, without reading the item."""
        return self._date(_ts(meta["t"])) if meta.get("t") else ""

    def _date(self, t):
        if t and self.after and t < self.after: return "filter: older than the start date"
        if t and self.before and t >= self.before: return "filter: newer than the end date"
        return ""

    def check(self, item) -> str:
        if r := self._date(item.received): return r
        if self.min and item.size < self.min: return "filter: smaller than the minimum size"
        if self.max and item.size > self.max: return "filter: larger than the maximum size"
        if self.d.get("exclude_junk") and item.known == "junk": return "filter: junk mail"
        if self.d.get("exclude_trash") and item.known == "trash": return "filter: deleted mail"
        names = {n.lower() for n in ["/".join(item.folder), item.known, *item.tags] if n}
        hit = lambda pats: any(n == p or n.startswith(p + "/") for n in names for p in pats)
        if self.exc and hit(self.exc): return "filter: excluded folder or label"
        if self.inc and not hit(self.inc): return "filter: not in an included folder or label"
        return ""


def describe(d: dict) -> str:
    return json.dumps({k: v for k, v in (d or {}).items() if v}) or "none"

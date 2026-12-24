"""Neutral contact: given middle family prefix suffix display nickname company title department notes birthday(YYYY-MM-DD)
emails[{value,type}] phones[{value,type}] addresses[{street,city,region,postal,country,type}] urls[] custom{} groups[] photo(bytes)"""
import base64, hashlib, re
from .mime import norm

FIELDS = ("given", "middle", "family", "prefix", "suffix", "display", "nickname", "company", "title", "department", "notes", "birthday")


def blank() -> dict:
    return {**{f: "" for f in FIELDS}, "emails": [], "phones": [], "addresses": [], "urls": [], "custom": {}, "groups": [], "photo": b"", "notes_lost": []}


def from_google(p: dict, groups: dict) -> dict:
    c, first = blank(), lambda k: (p.get(k) or [{}])[0]
    n, o, b = first("names"), first("organizations"), first("birthdays").get("date") or {}
    c.update(given=n.get("givenName", ""), middle=n.get("middleName", ""), family=n.get("familyName", ""), prefix=n.get("honorificPrefix", ""),
             suffix=n.get("honorificSuffix", ""), display=n.get("displayName", ""), nickname=first("nicknames").get("value", ""),
             company=o.get("name", ""), title=o.get("title", ""), department=o.get("department", ""), notes=first("biographies").get("value", ""),
             birthday=f"{b.get('year', 1604):04d}-{b['month']:02d}-{b['day']:02d}" if b.get("month") and b.get("day") else "",
             emails=[{"value": e["value"], "type": e.get("type", "")} for e in p.get("emailAddresses", []) if e.get("value")],
             phones=[{"value": e["value"], "type": e.get("type", "")} for e in p.get("phoneNumbers", []) if e.get("value")],
             addresses=[{"street": a.get("streetAddress", ""), "city": a.get("city", ""), "region": a.get("region", ""), "postal": a.get("postalCode", ""),
                         "country": a.get("country", ""), "type": a.get("type", "")} for a in p.get("addresses", [])],
             urls=[u["value"] for u in p.get("urls", []) if u.get("value")], custom={u["key"]: u.get("value", "") for u in p.get("userDefined", []) if u.get("key")},
             groups=[groups[g] for m in p.get("memberships", []) if (g := (m.get("contactGroupMembership") or {}).get("contactGroupResourceName")) in groups])
    return c


def to_google(c: dict, stamp: str) -> dict:
    out = {"clientData": [{"key": "portage", "value": stamp}]}
    name = {k: c[v] for k, v in (("givenName", "given"), ("middleName", "middle"), ("familyName", "family"), ("honorificPrefix", "prefix"), ("honorificSuffix", "suffix")) if c[v]}
    if not name and c["display"]:
        name = {"unstructuredName": c["display"]}
    if name: out["names"] = [name]
    if c["nickname"]: out["nicknames"] = [{"value": c["nickname"]}]
    if c["company"] or c["title"] or c["department"]: out["organizations"] = [{"name": c["company"], "title": c["title"], "department": c["department"]}]
    if c["notes"]: out["biographies"] = [{"value": c["notes"], "contentType": "TEXT_PLAIN"}]
    if c["birthday"]:
        y, m, d = map(int, c["birthday"].split("-"))
        out["birthdays"] = [{"date": {**({"year": y} if y != 1604 else {}), "month": m, "day": d}}]
    if c["emails"]: out["emailAddresses"] = [{k: v for k, v in e.items() if v} for e in c["emails"]]
    if c["phones"]: out["phoneNumbers"] = [{k: v for k, v in e.items() if v} for e in c["phones"]]
    if c["addresses"]: out["addresses"] = [{"streetAddress": a["street"], "city": a["city"], "region": a["region"], "postalCode": a["postal"], "country": a["country"], "type": a["type"] or "other"} for a in c["addresses"]]
    if c["urls"]: out["urls"] = [{"value": u} for u in c["urls"]]
    if c["custom"]: out["userDefined"] = [{"key": k, "value": v} for k, v in c["custom"].items()]
    return out


def _addr(a, kind):
    a = a or {}
    r = {"street": a.get("street") or "", "city": a.get("city") or "", "region": a.get("state") or "", "postal": a.get("postalCode") or "", "country": a.get("countryOrRegion") or "", "type": kind}
    return [r] if any(v for k, v in r.items() if k != "type") else []


def from_graph(m: dict) -> dict:
    c, g = blank(), lambda k: m.get(k) or ""
    c.update(given=g("givenName"), middle=g("middleName"), family=g("surname"), prefix=g("title"), suffix=g("generation"), display=g("displayName"),
             nickname=g("nickName"), company=g("companyName"), title=g("jobTitle"), department=g("department"), notes=g("personalNotes"),
             birthday=g("birthday")[:10], emails=[{"value": e["address"], "type": ""} for e in m.get("emailAddresses") or [] if e and e.get("address")],
             phones=[{"value": v, "type": "work"} for v in m.get("businessPhones") or []] + [{"value": v, "type": "home"} for v in m.get("homePhones") or []]
             + ([{"value": m["mobilePhone"], "type": "mobile"}] if m.get("mobilePhone") else []),
             addresses=_addr(m.get("businessAddress"), "work") + _addr(m.get("homeAddress"), "home") + _addr(m.get("otherAddress"), "other"),
             urls=[m["businessHomePage"]] if m.get("businessHomePage") else [], groups=list(m.get("categories") or []))
    return c


def to_graph(c: dict) -> tuple[dict, list[str]]:
    notes, extra = [], []
    out = {k: c[v] for k, v in (("givenName", "given"), ("middleName", "middle"), ("surname", "family"), ("title", "prefix"), ("generation", "suffix"),
           ("nickName", "nickname"), ("companyName", "company"), ("jobTitle", "title"), ("department", "department")) if c[v]}
    out["displayName"] = c["display"] or " ".join(x for x in (c["given"], c["family"]) if x) or (c["emails"][0]["value"] if c["emails"] else c["company"])
    if c["birthday"]: out["birthday"] = c["birthday"] + "T11:59:00Z"
    out["emailAddresses"] = [{"address": e["value"], "name": out["displayName"]} for e in c["emails"][:3]]
    extra += [f"Email: {e['value']}" for e in c["emails"][3:]]
    biz, home, mob = [], [], None
    for p in c["phones"]:
        if p["type"].lower() == "mobile" and not mob: mob = p["value"]
        elif p["type"].lower() == "home" and len(home) < 2: home.append(p["value"])
        elif len(biz) < 2 and p["type"].lower() != "home": biz.append(p["value"])
        else: extra.append(f"Phone ({p['type'] or 'other'}): {p['value']}")
    out.update(businessPhones=biz, homePhones=home)
    if mob: out["mobilePhone"] = mob
    for a in c["addresses"]:
        slot = {"work": "businessAddress", "home": "homeAddress"}.get(a["type"].lower(), "otherAddress")
        if slot in out:
            extra.append("Address: " + ", ".join(a[k] for k in ("street", "postal", "city", "region", "country") if a[k])); continue
        out[slot] = {"street": a["street"], "city": a["city"], "state": a["region"], "postalCode": a["postal"], "countryOrRegion": a["country"]}
    if c["urls"]: out["businessHomePage"] = c["urls"][0]
    extra += [f"Web: {u}" for u in c["urls"][1:]] + [f"{k}: {v}" for k, v in c["custom"].items()]
    if extra: notes.append("fields without an equivalent were added to the notes")
    if c["notes"] or extra: out["personalNotes"] = "\n".join([c["notes"]] * bool(c["notes"]) + extra)
    if c["groups"]: out["categories"] = c["groups"]
    return out, notes


def fingerprint(c: dict) -> dict:
    """Hashes only. Values that had to move to the notes count as present."""
    h = lambda s: hashlib.sha256(s.encode()).hexdigest()[:24]
    name = " ".join(x for x in (c["given"], c["middle"], c["family"]) if x) or c["display"] or (c["emails"][0]["value"] if c["emails"] else c["company"])
    mails = [e["value"] for e in c["emails"]] + re.findall(r"^Email: (.+)$", c["notes"], re.M)
    phones = [p["value"] for p in c["phones"]] + re.findall(r"^Phone \([^)]*\): (.+)$", c["notes"], re.M)
    return {"name": h(norm(name).lower()), "emails": sorted({h(m.strip().lower()) for m in mails}), "phones": sorted({h(re.sub(r"\D", "", p)) for p in phones}), "company": h(norm(c["company"] + c["title"]))}


def compare(a, b):
    """a: source, b: destination. Every address and number of the source has to exist in the destination."""
    return [k for k in ("name", "company") if a.get(k) != b.get(k)] + [k for k in ("emails", "phones") if not set(a.get(k) or []) <= set(b.get(k) or [])]

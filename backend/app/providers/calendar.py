"""Neutral event form and the transformations for Google Calendar and Microsoft Graph.

Neutral event: uid, title, html, location, start, end ({"dt": "2026-01-31T09:00:00", "tz": IANA} or {"date": "2026-01-31"}),
rrule (RFC 5545 lines), attendees, organizer, reminder, show_as, private, exceptions, attachments, link"""
import hashlib, json, re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from tzlocal.windows_tz import tz_win, win_tz
from .errors import ProviderError
from .mime import esc, html_text, norm

DAYS = {"MO": "monday", "TU": "tuesday", "WE": "wednesday", "TH": "thursday", "FR": "friday", "SA": "saturday", "SU": "sunday"}
RDAYS = {v: k for k, v in DAYS.items()}
INDEX = {1: "first", 2: "second", 3: "third", 4: "fourth", -1: "last"}
RINDEX = {v: k for k, v in INDEX.items()}


def iana(name: str) -> str:
    name = win_tz.get(name or "", name or "UTC")
    try:
        ZoneInfo(name)
        return name
    except Exception:
        return "UTC"


def windows(name: str) -> str:
    return tz_win.get(name, name)


def unsupported(msg): return ProviderError("unsupported_message", msg)


def parse_rrule(lines) -> dict:
    rules = [l for l in lines if l.upper().startswith("RRULE:")]
    if len(rules) != 1:
        raise unsupported("The event has no single recurrence rule.")
    return dict(p.split("=", 1) for p in rules[0][6:].upper().split(";") if "=" in p)


def _start_local(ev) -> datetime:
    s = ev["start"]
    return datetime.fromisoformat(s["date"] if "date" in s else s["dt"])


def rrule_to_graph(ev: dict) -> dict:
    r, start = parse_rrule(ev["rrule"]), _start_local(ev)
    if any(l.upper().startswith("RDATE") for l in ev["rrule"]):
        raise unsupported("Extra dates (RDATE) in a series have no equivalent in Microsoft 365.")
    known = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS", "WKST"}
    if set(r) - known:
        raise unsupported("The recurrence rule uses " + ", ".join(sorted(set(r) - known)) + ", which Microsoft 365 does not support.")
    byday = [d for d in r.get("BYDAY", "").split(",") if d]
    ords = {int(m.group(1)) for d in byday if (m := re.match(r"([+-]?\d+)", d))}
    names = [DAYS[d[-2:]] for d in byday]
    pos = int(r["BYSETPOS"]) if r.get("BYSETPOS", "").lstrip("+-").isdigit() else None
    if r.get("BYSETPOS") and pos is None or len(ords) > 1 or (ords and any(not re.match(r"[+-]?\d", d) for d in byday)):
        raise unsupported("The recurrence rule combines several positions, which Microsoft 365 does not support.")
    index = next(iter(ords), pos)
    if index is not None and index not in INDEX:
        raise unsupported("The recurrence position is not supported by Microsoft 365.")
    p = {"interval": int(r.get("INTERVAL", 1))}
    freq = r["FREQ"]
    mdays, months = r.get("BYMONTHDAY", str(start.day)), r.get("BYMONTH", str(start.month))
    if freq in ("MONTHLY", "YEARLY") and not byday and (not mdays.isdigit()):
        raise unsupported("The recurrence uses several or negative month days, which Microsoft 365 does not support.")
    if freq == "YEARLY" and not months.isdigit() or freq in ("DAILY", "WEEKLY", "MONTHLY") and "BYMONTH" in r:
        raise unsupported("The recurrence is limited to several months, which Microsoft 365 does not support.")
    if freq == "DAILY" and not byday:
        p["type"] = "daily"
    elif freq == "WEEKLY" or freq == "DAILY" and byday and p["interval"] == 1:
        p.update(type="weekly", daysOfWeek=names or [list(DAYS.values())[start.weekday()]], firstDayOfWeek=DAYS[r.get("WKST", "MO")])
    elif freq in ("MONTHLY", "YEARLY"):
        kind = freq.capitalize()
        if byday:
            if index is None:
                raise unsupported("The recurrence repeats on every such weekday of a month, which Microsoft 365 does not support.")
            p.update(type="relative" + kind, daysOfWeek=names, index=INDEX[index])
        else:
            p.update(type="absolute" + kind, dayOfMonth=int(mdays))
        if freq == "YEARLY":
            p["month"] = int(months)
    else:
        raise unsupported(f"Microsoft 365 has no {freq.lower()} recurrence.")
    rng = {"startDate": start.date().isoformat()}
    if "date" not in ev["start"]:
        rng["recurrenceTimeZone"] = windows(ev["start"]["tz"])
    if "COUNT" in r:
        rng.update(type="numbered", numberOfOccurrences=int(r["COUNT"]))
    elif "UNTIL" in r:
        u = r["UNTIL"]
        d = datetime.strptime(u[:8], "%Y%m%d")
        if "T" in u:
            d = datetime.strptime(u.rstrip("Z"), "%Y%m%dT%H%M%S")
            if u.endswith("Z") and "tz" in ev["start"]:
                d = d.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(ev["start"]["tz"])).replace(tzinfo=None)
            if d.time() < start.time():
                d -= timedelta(days=1)
        rng.update(type="endDate", endDate=d.date().isoformat())
    else:
        rng["type"] = "noEnd"
    return {"pattern": p, "range": rng}


def graph_to_rrule(rec: dict, start: dict) -> list[str]:
    p, rng = rec["pattern"], rec["range"]
    out = {"INTERVAL": p.get("interval") or 1}
    t, days = p["type"], [RDAYS[d.lower()] for d in p.get("daysOfWeek") or []]
    if t == "daily":
        out["FREQ"] = "DAILY"
    elif t == "weekly":
        out.update(FREQ="WEEKLY", BYDAY=",".join(days), WKST=RDAYS[(p.get("firstDayOfWeek") or "sunday").lower()])
    else:
        out["FREQ"] = "MONTHLY" if t.endswith("Monthly") else "YEARLY"
        if t.startswith("absolute"):
            out["BYMONTHDAY"] = p["dayOfMonth"]
        elif len(days) == 1:
            out["BYDAY"] = f"{RINDEX[p.get('index') or 'first']}{days[0]}"
        else:
            out.update(BYDAY=",".join(days), BYSETPOS=RINDEX[p.get("index") or "first"])
        if out["FREQ"] == "YEARLY":
            out["BYMONTH"] = p["month"]
    if rng["type"] == "numbered":
        out["COUNT"] = rng["numberOfOccurrences"]
    elif rng["type"] == "endDate":
        end = date.fromisoformat(rng["endDate"])
        if "date" in start:
            out["UNTIL"] = end.strftime("%Y%m%d")
        else:
            local = datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=ZoneInfo(start["tz"]))
            out["UNTIL"] = local.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    order = ("FREQ", "INTERVAL", "COUNT", "UNTIL", "WKST", "BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS")
    return ["RRULE:" + ";".join(f"{k}={out[k]}" for k in order if k in out)]


# ---------- Google ----------
def _g_time(t: dict, tz="UTC") -> dict:
    if "date" in t:
        return {"date": t["date"]}
    d, zone = datetime.fromisoformat(t["dateTime"].replace("Z", "+00:00")), iana(t.get("timeZone") or tz)
    if d.tzinfo:
        d = d.astimezone(ZoneInfo(zone)).replace(tzinfo=None)
    return {"dt": d.isoformat(timespec="seconds"), "tz": zone}


def _to_g(t: dict) -> dict:
    return {"date": t["date"]} if "date" in t else {"dateTime": t["dt"], "timeZone": t["tz"]}


def _exdates(lines, start):
    for l in lines:
        if not l.upper().startswith("EXDATE"):
            continue
        head, vals = l.split(":", 1)
        m = re.search(r"TZID=([^;:]+)", head)
        for v in vals.split(","):
            if len(v) == 8:
                yield {"date": f"{v[:4]}-{v[4:6]}-{v[6:]}"}
            else:
                d = datetime.strptime(v.rstrip("Z"), "%Y%m%dT%H%M%S")
                zone = start.get("tz", "UTC")
                src = ZoneInfo("UTC") if v.endswith("Z") else ZoneInfo(iana(m.group(1)) if m else zone)
                yield {"dt": d.replace(tzinfo=src).astimezone(ZoneInfo(zone)).replace(tzinfo=None).isoformat(timespec="seconds"), "tz": zone}


def from_google(e: dict, exceptions=(), tz="UTC") -> dict:
    ov = [o["minutes"] for o in (e.get("reminders") or {}).get("overrides", []) if o.get("method") == "popup"]
    lines = e.get("recurrence") or []
    start = _g_time(e["start"], tz)
    ev = {"uid": e.get("iCalUID", ""), "title": e.get("summary", ""), "html": e.get("description", ""), "location": e.get("location", ""),
          "start": start, "end": _g_time(e["end"], tz), "rrule": [l for l in lines if not l.upper().startswith("EXDATE")],
          "attendees": [{"email": a["email"], "name": a.get("displayName", ""), "status": a.get("responseStatus", "needsAction"),
                         "optional": bool(a.get("optional")), "resource": bool(a.get("resource"))} for a in e.get("attendees", []) if a.get("email")],
          "organizer": {"email": (e.get("organizer") or {}).get("email", ""), "name": (e.get("organizer") or {}).get("displayName", "")},
          "reminder": min(ov) if ov else None, "show_as": "free" if e.get("transparency") == "transparent" else "busy",
          "private": e.get("visibility") in ("private", "confidential"), "link": e.get("hangoutLink", ""),
          "attachments": [{"title": a.get("title", ""), "url": a.get("fileUrl", "")} for a in e.get("attachments", [])],
          "exceptions": [{"original": x, "cancelled": True} for x in _exdates(lines, start)], "notes": []}
    if e.get("eventType", "default") != "default":
        ev["notes"].append(f"special event type {e['eventType']} becomes a normal event")
    for x in exceptions:
        o = _g_time(x["originalStartTime"], start.get("tz", tz))
        if "dt" in o and "tz" in start and o["tz"] != start["tz"]:
            o = _g_time({"dateTime": datetime.fromisoformat(o["dt"]).replace(tzinfo=ZoneInfo(o["tz"])).isoformat(), "timeZone": start["tz"]})
        rec = {"original": o, "cancelled": x.get("status") == "cancelled"}
        if not rec["cancelled"]:
            rec["event"] = {**from_google(x, tz=tz), "rrule": []}
        ev["exceptions"].append(rec)
    return ev


def to_google(ev: dict) -> dict:
    out = {"summary": ev["title"], "description": ev["html"], "location": ev["location"], "start": _to_g(ev["start"]), "end": _to_g(ev["end"]),
           "transparency": "transparent" if ev["show_as"] == "free" else "opaque", "visibility": "private" if ev["private"] else "default",
           "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": min(40320, ev["reminder"])}] if ev["reminder"] is not None else []}}
    if ev["attendees"]:
        out["attendees"] = [{"email": a["email"], "displayName": a["name"], "responseStatus": a["status"], "optional": a["optional"]} for a in ev["attendees"]]
    if ev["organizer"]["email"]:
        out["organizer"] = {"email": ev["organizer"]["email"], "displayName": ev["organizer"]["name"]}
    if ev["rrule"]:
        out["recurrence"] = ev["rrule"]
    if ev["link"] and ev["link"] not in (ev["html"] or ""):
        out["description"] = (out["description"] or "") + f"\n\nOnline meeting: {esc(ev['link'])}"
    if ev["attachments"]:
        out["description"] = (out["description"] or "") + "\n\nAttachments: " + ", ".join(f"{esc(a['title'])} {esc(a['url'])}".strip() for a in ev["attachments"])
    return out


# ---------- Microsoft ----------
STATUS_G = {"accepted": "accepted", "declined": "declined", "tentativelyAccepted": "tentative"}


def _m_time(t: dict, tz: str, all_day: bool) -> dict:
    d = datetime.fromisoformat(t["dateTime"][:19])
    if all_day:
        return {"date": d.date().isoformat()}
    return {"dt": d.replace(tzinfo=ZoneInfo(iana(t.get("timeZone")))).astimezone(ZoneInfo(tz)).replace(tzinfo=None).isoformat(timespec="seconds"), "tz": tz}


def from_graph(e: dict) -> dict:
    tz = iana(e.get("originalStartTimeZone"))
    all_day = bool(e.get("isAllDay"))
    body, org = e.get("body") or {}, (e.get("organizer") or {}).get("emailAddress", {})
    start = _m_time(e["start"], tz, all_day)
    content = body.get("content", "")
    ev = {"uid": e.get("iCalUId", ""), "title": e.get("subject") or "", "html": content if norm(html_text(content)) or "<img" in content else "",
          "location": (e.get("location") or {}).get("displayName", ""), "start": start, "end": _m_time(e["end"], tz, all_day),
          "rrule": graph_to_rrule(e["recurrence"], start) if e.get("recurrence") else [],
          "attendees": [{"email": a["emailAddress"]["address"], "name": a["emailAddress"].get("name", ""), "optional": a.get("type") == "optional",
                         "resource": a.get("type") == "resource", "status": STATUS_G.get((a.get("status") or {}).get("response"), "needsAction")}
                        for a in e.get("attendees") or [] if (a.get("emailAddress") or {}).get("address")],
          "organizer": {"email": org.get("address", ""), "name": org.get("name", "")},
          "reminder": e.get("reminderMinutesBeforeStart") if e.get("isReminderOn") else None,
          "show_as": "free" if e.get("showAs") == "free" else "busy", "private": e.get("sensitivity") in ("private", "confidential"),
          "link": (e.get("onlineMeeting") or {}).get("joinUrl", "") or "", "attachments": [], "exceptions": [], "notes": []}
    if e.get("showAs") in ("oof", "tentative", "workingElsewhere"):
        ev["notes"].append(f"status {e['showAs']} becomes busy")
    if e.get("categories"):
        ev["notes"].append("event categories have no equivalent")
    if e.get("hasAttachments"):
        ev["notes"].append("files attached to the event stay in the source")
    for c in e.get("cancelledOccurrences") or []:
        d = c.rsplit(".", 1)[-1]                       # "OID.<id>.2026-01-05"
        o = {"date": d} if "date" in start else {"dt": d + start["dt"][10:], "tz": tz}
        ev["exceptions"].append({"original": o, "cancelled": True})
    for x in e.get("exceptionOccurrences") or []:
        o = datetime.fromisoformat(x["originalStart"].replace("Z", "+00:00")[:19]).replace(tzinfo=timezone.utc)
        orig = {"date": o.date().isoformat()} if "date" in start else {"dt": o.astimezone(ZoneInfo(tz)).replace(tzinfo=None).isoformat(timespec="seconds"), "tz": tz}
        ev["exceptions"].append({"original": orig, "cancelled": False, "event": {**from_graph(x), "rrule": []}})
    return ev


def _to_m(t: dict) -> dict:
    return {"dateTime": t["date"] + "T00:00:00", "timeZone": "UTC"} if "date" in t else {"dateTime": t["dt"], "timeZone": windows(t["tz"])}


def to_graph_event(ev: dict) -> tuple[dict, list[str]]:
    """Attendees go into the text: Graph always mails invitations to attendees and this cannot be switched off."""
    notes, extra = [], ""
    if ev["attendees"]:
        rows = "".join(f"<li>{esc(a['name'] or a['email'])} &lt;{esc(a['email'])}&gt; ({esc(a['status'])})</li>" for a in ev["attendees"])
        extra += f"<hr><p>Organizer: {esc(ev['organizer']['email'])}</p><p>Attendees:</p><ul>{rows}</ul>"
        notes.append("attendees are kept as text, because Microsoft 365 would send new invitations")
    if ev["link"] and ev["link"] not in ev["html"]:
        extra += f"<p>Online meeting: {esc(ev['link'])}</p>"
    if ev["attachments"]:
        extra += "<p>Attachments: " + ", ".join(f"<a href=\"{esc(a['url'])}\">{esc(a['title'] or a['url'])}</a>" for a in ev["attachments"]) + "</p>"
        notes.append("Drive attachments are kept as links")
    text = ev["html"] or ""
    if text and "<" not in text:
        text = esc(text).replace("\n", "<br>")
    out = {"subject": ev["title"], "body": {"contentType": "html", "content": text + extra}, "location": {"displayName": ev["location"]},
           "start": _to_m(ev["start"]), "end": _to_m(ev["end"]), "isAllDay": "date" in ev["start"], "showAs": ev["show_as"],
           "sensitivity": "private" if ev["private"] else "normal", "isReminderOn": ev["reminder"] is not None,
           "reminderMinutesBeforeStart": ev["reminder"] or 0}
    if ev["rrule"]:
        out["recurrence"] = rrule_to_graph(ev)
    return out, notes


def map_people(ev: dict, table: dict) -> dict:
    """Rewrite migrated people to their new address."""
    for a in ev["attendees"] + [ev["organizer"]]:
        a["email"] = table.get(a["email"].lower(), a["email"])
    for x in ev["exceptions"]:
        if x.get("event"):
            map_people(x["event"], table)
    return ev


def _utc(t: dict) -> str:
    if "date" in t:
        return t["date"]
    return datetime.fromisoformat(t["dt"]).replace(tzinfo=ZoneInfo(t["tz"])).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def event_fingerprint(ev: dict) -> dict:
    h = lambda s: hashlib.sha256(s.encode()).hexdigest()[:24]
    rule = {}
    if ev["rrule"]:
        rule = {k: v for k, v in parse_rrule(ev["rrule"]).items() if k not in ("WKST", "UNTIL")}
        rule.setdefault("INTERVAL", "1")
        s = _start_local(ev)
        if rule["FREQ"] == "DAILY" and "BYDAY" in rule and rule["INTERVAL"] == "1": rule["FREQ"] = "WEEKLY"
        if "BYSETPOS" in rule and "," not in rule.get("BYDAY", ","): rule["BYDAY"] = rule.pop("BYSETPOS") + rule["BYDAY"]
        if rule["FREQ"] == "WEEKLY": rule.setdefault("BYDAY", list(DAYS)[s.weekday()])
        if rule["FREQ"] in ("MONTHLY", "YEARLY") and "BYDAY" not in rule: rule.setdefault("BYMONTHDAY", str(s.day))
        if rule["FREQ"] == "YEARLY": rule.setdefault("BYMONTH", str(s.month))
        if "BYDAY" in rule: rule["BYDAY"] = ",".join(sorted(rule["BYDAY"].split(",")))
    return {"title": h(norm(ev["title"])), "start": _utc(ev["start"]), "end": _utc(ev["end"]), "location": h(norm(ev["location"])),
            "rule": h(json.dumps(rule, sort_keys=True)), "exceptions": len({_utc(x["original"]) for x in ev["exceptions"]})}


def compare_events(a, b):
    return [k for k in ("title", "start", "end", "location", "rule", "exceptions") if a.get(k) != b.get(k)]

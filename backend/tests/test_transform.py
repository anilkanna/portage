import pytest
from datetime import datetime
from app.engine.filters import Filters
from app.engine.transform import place
from app.providers import calendar as C, contacts as K, mime
from app.providers.base import Item
from app.providers.errors import CATALOG, ProviderError
from simulators.app import raw_msg

T = lambda s, z="Europe/Berlin": {"dt": s, "tz": z}
def ev(rule, start=T("2026-01-13T15:00:00")): return {"uid": "u", "title": "t", "html": "", "location": "", "start": start, "end": start, "rrule": ["RRULE:" + rule], "attendees": [], "organizer": {"email": "", "name": ""}, "reminder": None, "show_as": "busy", "private": False, "exceptions": [], "attachments": [], "link": "", "notes": []}


@pytest.mark.parametrize("rule", ["FREQ=DAILY;INTERVAL=2;COUNT=5", "FREQ=WEEKLY;BYDAY=MO,WE,FR", "FREQ=WEEKLY", "FREQ=WEEKLY;INTERVAL=2;WKST=SU;BYDAY=SU", "FREQ=MONTHLY;BYMONTHDAY=13", "FREQ=MONTHLY", "FREQ=MONTHLY;BYDAY=2TU;COUNT=6", "FREQ=MONTHLY;BYDAY=-1FR", "FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=1",
                                  "FREQ=YEARLY", "FREQ=YEARLY;BYMONTH=11;BYDAY=4TH", "FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR"])
def test_recurrence_round_trip(rule):
    a = ev(rule); b = {**a, "rrule": C.graph_to_rrule(C.rrule_to_graph(a), a["start"])}
    assert C.compare_events(C.event_fingerprint(a), C.event_fingerprint(b)) == []


@pytest.mark.parametrize("rule", ["FREQ=MONTHLY;BYMONTHDAY=10,20", "FREQ=HOURLY", "FREQ=MONTHLY;BYDAY=1MO,3MO", "FREQ=YEARLY;BYWEEKNO=20", "FREQ=MONTHLY;BYMONTHDAY=-1", "FREQ=MONTHLY;BYDAY=MO", "FREQ=DAILY;BYMONTH=1"])
def test_unsupported_recurrence_is_reported(rule):
    with pytest.raises(ProviderError) as e: C.rrule_to_graph(ev(rule))
    assert e.value.code == "unsupported_message" and not e.value.retryable


def test_until_uses_the_local_day():
    g = C.rrule_to_graph(ev("FREQ=WEEKLY;UNTIL=20260430T215959Z", T("2026-03-23T09:00:00")))
    assert g["range"]["endDate"] == "2026-04-30" and g["range"]["recurrenceTimeZone"] == "W. Europe Standard Time"
    assert C.rrule_to_graph(ev("FREQ=DAILY;UNTIL=20260430T060000Z", T("2026-03-23T09:00:00")))["range"]["endDate"] == "2026-04-29"
    assert "UNTIL=20260430T215959Z" in C.graph_to_rrule(g, T("2026-03-23T09:00:00"))[0]


def test_exdate_becomes_a_cancelled_occurrence():
    e = C.from_google({"start": {"dateTime": "2026-03-23T09:00:00+01:00", "timeZone": "Europe/Berlin"}, "end": {"dateTime": "2026-03-23T10:00:00+01:00"}, "recurrence": ["RRULE:FREQ=DAILY", "EXDATE;TZID=Europe/Berlin:20260325T090000,20260326T090000"]})
    assert [x["original"]["dt"] for x in e["exceptions"]] == ["2026-03-25T09:00:00", "2026-03-26T09:00:00"] and len(e["rrule"]) == 1


def test_attendees_are_never_sent_to_graph():
    e = ev("FREQ=DAILY"); e["attendees"] = [{"email": "<b>@x", "name": "<script>", "status": "accepted", "optional": False, "resource": False}]
    j, notes = C.to_graph_event(e); assert "attendees" not in j and "&lt;script&gt;" in j["body"]["content"] and notes


def test_graph_message_keeps_content():
    raw = raw_msg(1, "Ünï 😀", att=[("a.pdf", "application/pdf", b"%PDF")], extra={"Cc": "c@x.example", "Bcc": "h@x.example"})
    j, small, large, _ = mime.to_graph(Item("mail", raw=raw, message_id=mime.message_id(raw), flagged=True, tags=["Red"]))
    assert j["subject"] == "Ünï 😀" and j["internetMessageId"].startswith("<m1-") and small[0]["data"] == b"%PDF" and not large and j["bccRecipients"] and j["flag"]["flagStatus"] == "flagged" and j["categories"] == ["Red"]


def test_fingerprint_finds_changes():
    a = raw_msg(1, mid="<a@b>"); f = mime.fingerprint(a)
    assert mime.compare(f, mime.fingerprint(a.replace(b"\r\n", b"\n"))) == [] and mime.compare(f, mime.fingerprint(a.replace(b"this is", b"that is"))) == ["body"]
    assert mime.compare(mime.fingerprint(raw_msg(1, mid="<a@b>", att=[("x", "application/pdf", b"1")])), mime.fingerprint(raw_msg(1, mid="<a@b>", att=[("x", "application/pdf", b"2")]))) == ["atts"]


@pytest.mark.parametrize("raw", [b"", b"no header at all", b"Subject: =?broken?=\r\nDate: nonsense\r\nFrom: x\r\n\r\nbody", b"From: a@b\r\nContent-Type: multipart/mixed; boundary=x\r\n\r\n--x\r\nbroken", "From: ü@x\r\nSubject: rohes ü\r\n\r\nü".encode("latin1")])
def test_damaged_messages_do_not_crash(raw):
    r, n = mime.ensure_identity(raw, "stamp", 1767225600); mime.fingerprint(r); mime.to_graph(Item("mail", raw=r)); assert mime.message_id(r) == "<stamp@portage.invalid>" and n


def test_labels_and_folders():
    g = Item("mail", known="inbox", tags=["A/B", "C"], data={"system": ["INBOX"]}); assert place(g, "microsoft", {}, {})[:3] == ([], "inbox", ["A/B", "C"])
    g = Item("mail", known="archive", tags=["A/B", "C"], data={"system": []}); assert place(g, "microsoft", {}, {})[:3] == (["A", "B"], "", ["C"])
    assert place(g, "microsoft", {}, {"a/b": "New/Place"})[0] == ["New", "Place"]
    m = Item("mail", folder=["X", "Y"], tags=["Red"]); assert place(m, "google", {"category_prefix": "Cat"}, {})[:3] == (["X", "Y"], "", ["Cat/Red"])


def test_filters():
    f = Filters({"after": "2026-01-01", "before": "2026-02-01", "max_size": 100, "exclude": ["Private"], "exclude_junk": True}); t = datetime(2026, 1, 15).timestamp()
    I = lambda **k: Item("mail", **{"received": t, "size": 50, **k})
    assert f.check(I()) == "" and "older" in f.check(I(received=1)) and "larger" in f.check(I(size=101)) and "junk" in f.check(I(known="junk")) and "excluded" in f.check(I(folder=["Private", "Sub"])) and f.check(I(folder=["Privates"])) == ""
    assert "not in" in Filters({"include": ["Work"]}).check(I()) and Filters({"include": ["Work"]}).check(I(tags=["Work/2024"])) == ""


def test_contact_overflow_goes_to_notes():
    c = K.blank(); c.update(given="A", emails=[{"value": f"{i}@x", "type": ""} for i in range(5)], custom={"No": "7"}); j, n = K.to_graph(c)
    assert len(j["emailAddresses"]) == 3 and "4@x" in j["personalNotes"] and "No: 7" in j["personalNotes"] and n


def test_catalogue_is_complete():
    need = "auth_failure insufficient_permissions api_throttling network_failure source_unavailable dest_unavailable quota_exceeded attachment_too_large unsupported_message invalid_metadata duplicate_message calendar_conflict contact_conflict api_timeout dest_write_failure".split()
    assert all(k in CATALOG and all(CATALOG[k][i] for i in (0, 2, 3)) for k in need)

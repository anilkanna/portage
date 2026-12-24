"""Guided cutover. This module only reads DNS and gives instructions, it has no way to change a record."""
import re
import dns.exception, dns.resolver

RESOLVERS = {"Google": "8.8.8.8", "Cloudflare": "1.1.1.1", "Quad9": "9.9.9.9"}
DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def query(name, typ, server=None):
    r = dns.resolver.Resolver(configure=not server)
    if server: r.nameservers = [server]
    r.lifetime = 5
    try: a = r.resolve(name, typ)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer): return []
    except dns.exception.DNSException: return None
    return sorted((" ".join([str(x.preference), str(x.exchange).rstrip(".").lower()]) if typ == "MX" else b"".join(x.strings).decode("utf-8", "replace") if typ == "TXT" else str(x).rstrip(".").lower()) for x in a)


def target(platform, domain):
    if platform == "google":
        return [{"type": "MX", "name": domain, "value": "1 smtp.google.com", "why": "Mail delivery to Gmail. Remove all other MX records."},
                {"type": "TXT", "name": domain, "value": "v=spf1 include:_spf.google.com ~all", "why": "SPF. Keep other senders that you still use in the same record."},
                {"type": "TXT", "name": f"google._domainkey.{domain}", "value": "Copy it from Admin console, Apps, Google Workspace, Gmail, Authenticate email", "why": "DKIM signature"},
                {"type": "TXT", "name": f"_dmarc.{domain}", "value": f"v=DMARC1; p=none; rua=mailto:dmarc@{domain}", "why": "DMARC. Start with p=none, raise it when the reports are clean."},
                {"type": "CNAME", "name": f"autodiscover.{domain}", "value": "(remove)", "why": "An old Exchange record makes Outlook connect to the old mailbox"}]
    return [{"type": "MX", "name": domain, "value": f"0 {domain.replace('.', '-')}.mail.protection.outlook.com", "why": "Mail delivery to Exchange Online. Compare it with the value in the Microsoft 365 admin center, Settings, Domains. New domains can have another one."},
            {"type": "TXT", "name": domain, "value": "v=spf1 include:spf.protection.outlook.com -all", "why": "SPF. Keep other senders that you still use in the same record."},
            {"type": "CNAME", "name": f"autodiscover.{domain}", "value": "autodiscover.outlook.com", "why": "Outlook finds the new mailbox"},
            {"type": "CNAME", "name": f"selector1._domainkey.{domain}", "value": "Copy it from the Defender portal, Email authentication, DKIM", "why": "DKIM signature 1"},
            {"type": "CNAME", "name": f"selector2._domainkey.{domain}", "value": "Copy it from the Defender portal, Email authentication, DKIM", "why": "DKIM signature 2"},
            {"type": "TXT", "name": f"_dmarc.{domain}", "value": f"v=DMARC1; p=none; rua=mailto:dmarc@{domain}", "why": "DMARC. Start with p=none, raise it when the reports are clean."}]


def snapshot(domain):
    """All mail records as they are now. Kept for a rollback."""
    out = {"MX": query(domain, "MX"), "TXT": query(domain, "TXT"), "DMARC": query("_dmarc." + domain, "TXT"), "AUTODISCOVER": query("autodiscover." + domain, "CNAME")}
    for s in ("google", "selector1", "selector2"): out["DKIM " + s] = (query(f"{s}._domainkey.{domain}", "TXT") or []) + (query(f"{s}._domainkey.{domain}", "CNAME") or [])
    return out


def check(domain, platform):
    d = snapshot(domain)
    mx, spf, ac = d["MX"] or [], [t for t in d["TXT"] or [] if t.lower().startswith("v=spf1")], d["AUTODISCOVER"] or []
    dm = [t for t in d["DMARC"] or [] if t.lower().startswith("v=dmarc1")]
    is_g = lambda h: h.endswith(("smtp.google.com", "aspmx.l.google.com", "googlemail.com", "aspmx.google.com"))
    is_m = lambda h: h.endswith((".mail.protection.outlook.com", ".mx.microsoft"))
    ours, inc = (is_g, "_spf.google.com") if platform == "google" else (is_m, "spf.protection.outlook.com")
    hosts = [m.split()[1] for m in mx]
    res = [("MX", "unknown" if d["MX"] is None else "ok" if hosts and all(map(ours, hosts)) else "mixed" if any(map(ours, hosts)) else "old", ", ".join(mx) or "no record"),
           ("SPF", "unknown" if d["TXT"] is None else "error" if len(spf) > 1 else "ok" if spf and inc in spf[0] else "old", " | ".join(spf) or "no record"),
           ("DKIM", "ok" if (d["DKIM google"] if platform == "google" else d["DKIM selector1"]) else "old", "record found" if (d["DKIM google"] if platform == "google" else d["DKIM selector1"]) else "no record for the new platform"),
           ("DMARC", "ok" if dm else "old", " | ".join(dm) or "no record"),
           ("Autodiscover", ("ok" if not ac else "old") if platform == "google" else ("ok" if any(a.endswith("outlook.com") for a in ac) else "old"), ", ".join(ac) or "no record")]
    prop = {n: query(domain, "MX", ip) for n, ip in RESOLVERS.items()}
    return {"records": [{"name": a, "status": b, "value": c} for a, b, c in res], "propagation": [{"resolver": n, "mx": v, "done": v is not None and bool(v) and all(ours(x.split()[1]) for x in v)} for n, v in prop.items()], "raw": d}


CHECKLIST = [("verify_domain", "Domain is verified in the destination"), ("licences", "All destination users have a licence and a mailbox"), ("pilot", "Pilot migration is validated"), ("prestage", "Pre-stage run is finished"),
             ("ttl", "TTL of the MX record is lowered to 300 seconds, one day before"), ("users_told", "Users are informed about date, sign-in and phone setup"), ("backup_dns", "The present DNS records are saved for a rollback"),
             ("approval", "Cutover is approved by the administrator"), ("mx", "MX records are changed by the DNS administrator"), ("spf_dkim", "SPF, DKIM and DMARC are set"), ("mailflow", "Mail flow to the destination is tested"),
             ("final_sync", "Final synchronisation is finished"), ("validation", "Final validation shows no mismatch"), ("old_off", "Mail delivery on the old platform is switched off, data is kept until the project is closed")]


def fresh_list(): return [{"key": k, "text": t, "done": False, "by": "", "at": ""} for k, t in CHECKLIST]


def user_mail(project, domain, platform):
    app, url = ("Gmail", "https://mail.google.com") if platform == "google" else ("Outlook", "https://outlook.office.com")
    return f"""Subject: Your mailbox moves to {app}

Hello,

Your mailbox at {domain} moves to {app} on [DATE].

What you do:
1. From [DATE, TIME] sign in at {url} with your usual address and the password you got from IT.
2. Remove the old mail account on your phone and add the new one.
3. Your mail, calendar and contacts are already there. Mail that arrived in the last hours can come a little later.

Please do not delete mail in the old mailbox. If something is missing, tell the IT helpdesk.
"""


def rollback(d, domain):
    lines = [f"Rollback plan for {domain}", "", "1. Set these records back at your DNS provider:"]
    lines += [f"   {k}: {x}" for k, v in (d or {}).items() for x in (v or [])]
    return "\n".join(lines + ["", "2. Wait until the MX check shows the old servers on all resolvers.", "3. The source mailboxes are unchanged, because the migration only reads them.",
                              "4. Mail that arrived in the new mailboxes after the cutover is not copied back by this step. Start a project in the other direction for this time range."])

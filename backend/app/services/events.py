"""Notifications in the app, by mail and to webhooks."""
import hashlib, hmac, json, smtplib, time
from email.message import EmailMessage
import httpx
from .. import models as M, netguard
from ..config import settings
from ..providers.errors import ProviderError
from ..security import decrypt


def audit(db, user, action, target="", ip="", tenant=None, **details):
    db.add(M.AuditLog(tenant_id=tenant if tenant is not None else db.info.get("actor_tenant"), user_email=user.email if hasattr(user, "email") else user or "", action=action, target=str(target)[:300], ip=ip, details=details))


def notify(db, tenant, project, level, title, body, event, data):
    db.add(M.Notification(tenant_id=tenant, project_id=project, level=level, title=title, body=body))
    db.flush()
    from ..worker import deliver
    try: deliver.apply_async(args=[str(tenant), event, {"title": title, "text": body, "project": str(project), **data}], countdown=2)
    except Exception: pass          # the in-app notification stays, delivery is an extra


def smtp_send(msg: EmailMessage):
    s = settings()
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as c:
        if s.smtp_starttls:
            import ssl
            c.starttls(context=ssl.create_default_context())
        if s.smtp_user: c.login(s.smtp_user, s.smtp_password)
        c.send_message(msg)


def deliver_all(db, tenant, event, data):
    body = json.dumps({"event": event, "sent_at": int(time.time()), **data}).encode()
    for w in db.query(M.Webhook).filter_by(tenant_id=tenant, enabled=True):
        try:
            u = httpx.URL(w.url)
            netguard.public_ip(u.host, u.port or 443)
            sig = hmac.new(decrypt(w.secret), body, hashlib.sha256).hexdigest()
            r = httpx.post(w.url, content=body, headers={"Content-Type": "application/json", "X-Portage-Signature": "sha256=" + sig}, timeout=10, follow_redirects=False)
            w.last_status = f"{r.status_code} at {M.now():%Y-%m-%d %H:%M} UTC"
        except (httpx.HTTPError, ProviderError) as e: w.last_status = f"failed: {type(e).__name__}"
    if settings().smtp_host:
        from sqlalchemy import select
        for u in db.scalars(select(M.User).where(M.User.tenant_id == tenant, M.User.is_active)):
            if any(p.code == "migration.run" for r in u.roles for p in r.permissions):
                m = EmailMessage(); m["Subject"], m["From"], m["To"] = data["title"], settings().smtp_from, u.email
                m.set_content(data["text"])
                try: smtp_send(m)
                except (OSError, smtplib.SMTPException): pass

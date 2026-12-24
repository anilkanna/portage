"""python -m app.setup : permissions, first tenant and first administrator. Safe to run again."""
import os, sys
from . import models as M
from .api.admin import seed_roles
from .api.deps import PERMS
from .db import session_for
from .security import hash_password

with session_for() as db:
    for k, v in PERMS.items(): db.merge(M.Permission(code=k, description=v))
    db.flush()
    mail, pw = os.environ.get("PORTAGE_ADMIN_EMAIL", ""), os.environ.get("PORTAGE_ADMIN_PASSWORD", "")
    if not db.query(M.User).filter_by(is_superadmin=True).count():
        if not mail or not pw: sys.exit("PORTAGE_ADMIN_EMAIL and PORTAGE_ADMIN_PASSWORD are needed for the first start")
        t = M.Tenant(name=os.environ.get("PORTAGE_FIRST_TENANT", "My company")); db.add(t); db.flush(); seed_roles(db, t.id); db.add(M.Subscription(tenant_id=t.id, plan="unlimited", mailbox_limit=1_000_000))
        db.add(M.User(email=mail.lower(), name="Administrator", password_hash=hash_password(pw), is_superadmin=True, must_change_password=True)); print("first administrator created")

"""python -m app.setup : permissions, first tenant and first administrator. Safe to run again."""
import os, sys
from . import models as M
from .api.admin import seed_roles
from .api.deps import PERMS
from .db import session_for
from .security import hash_password


def run(mail, pw, own_password=False):
    # Also on every later start: a restored database on a new server, or a changed password in .env
    if (own := os.environ.get("PORTAGE_OWNER_DATABASE_URL")) and (apw := os.environ.get("PORTAGE_APP_DB_PASSWORD")):
        import sqlalchemy as sa
        from sqlalchemy.pool import NullPool
        with sa.create_engine(own, poolclass=NullPool, hide_parameters=True).begin() as c:
            c.exec_driver_sql("alter role portage_app login nosuperuser nobypassrls password '" + apw.replace("'", "''").replace("%", "%%") + "'")

    with session_for() as db:
        for k, v in PERMS.items(): db.merge(M.Permission(code=k, description=v))
        db.flush()
        if not db.query(M.User).filter_by(is_superadmin=True).count():
            if not mail or not pw: sys.exit("PORTAGE_ADMIN_EMAIL and PORTAGE_ADMIN_PASSWORD are needed for the first start")
            t = M.Tenant(name=os.environ.get("PORTAGE_FIRST_TENANT", "My company")); db.add(t); db.flush(); seed_roles(db, t.id); db.add(M.Subscription(tenant_id=t.id, plan="unlimited", mailbox_limit=1_000_000))
            db.add(M.User(email=mail.lower(), name="Administrator", password_hash=hash_password(pw), is_superadmin=True, must_change_password=not own_password)); print("first administrator created")


if __name__ == "__main__": run(os.environ.get("PORTAGE_ADMIN_EMAIL", ""), os.environ.get("PORTAGE_ADMIN_PASSWORD", ""))

"""python -m app.unlock mail < password : new start password, second step off. For people with access to the server."""
import sys
from sqlalchemy import func
from . import models as M
from .db import session_for
from .security import hash_password, password_problem
from .services.events import audit

mail, pw = sys.argv[1].strip().lower(), sys.stdin.readline().rstrip("\n")
if p := password_problem(pw): sys.exit(p)
with session_for() as db:
    u = db.query(M.User).filter(func.lower(M.User.email) == mail).one_or_none()
    if not u: sys.exit("There is no user with this address.")
    u.password_hash, u.must_change_password, u.mfa_enabled, u.mfa_secret, u.failed_logins, u.locked_until, u.is_active = hash_password(pw), True, False, None, 0, None, True
    db.query(M.UserSession).filter_by(user_id=u.id).delete(); audit(db, "server command", "user.unlocked", u.id, tenant=u.tenant_id)
print("Done. The start password must be changed at the first sign-in.")

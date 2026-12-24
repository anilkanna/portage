"""tenant isolation, application role, unchangeable audit log"""
import os
from alembic import op
import sqlalchemy as sa
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None
OWN = ["tenants"]
NULLABLE = ["roles", "users", "audit_logs"]


def tables():
    return [r[0] for r in op.get_bind().execute(sa.text("select table_name from information_schema.columns where table_schema='public' and column_name='tenant_id'"))]


def upgrade():
    c = op.get_bind(); pw = os.environ.get("PORTAGE_APP_DB_PASSWORD") or ""
    if not pw.isalnum(): raise RuntimeError("PORTAGE_APP_DB_PASSWORD must be set, letters and digits only")
    if not c.execute(sa.text("select 1 from pg_roles where rolname='portage_app'")).scalar(): op.execute("create role portage_app login nosuperuser nobypassrls")
    op.execute(f"alter role portage_app password '{pw}'")
    op.execute("grant usage on schema public to portage_app")
    op.execute("grant select, insert, update, delete on all tables in schema public to portage_app")
    op.execute("alter default privileges in schema public grant select, insert, update, delete on tables to portage_app")
    cur = "current_setting('app.tenant', true)"
    for t in tables() + OWN:
        col = "id" if t in OWN else "tenant_id"
        op.execute(f"alter table {t} enable row level security")
        op.execute(f"create policy tenant_isolation on {t} using ({cur} = '*' or {col}::text = {cur}) with check ({cur} = '*' or {col}::text = {cur})")
    # Links without a tenant column follow the visible parent
    op.execute("alter table user_roles enable row level security")
    op.execute("create policy tenant_isolation on user_roles using (exists (select 1 from users u where u.id = user_id)) with check (exists (select 1 from users u where u.id = user_id) and exists (select 1 from roles r where r.id = role_id))")
    op.execute("alter table role_permissions enable row level security")
    op.execute("create policy tenant_isolation on role_permissions using (exists (select 1 from roles r where r.id = role_id)) with check (exists (select 1 from roles r where r.id = role_id))")
    op.execute("revoke update, delete, truncate on audit_logs from portage_app")
    # Tables with constant change: clean earlier
    for t in ("migration_items", "migration_jobs", "synchronization_checkpoints"): op.execute(f"alter table {t} set (autovacuum_vacuum_scale_factor=0.02, autovacuum_analyze_scale_factor=0.02)")


def downgrade():
    for t in tables() + OWN + ["user_roles", "role_permissions"]:
        op.execute(f"drop policy if exists tenant_isolation on {t}"); op.execute(f"alter table {t} disable row level security")

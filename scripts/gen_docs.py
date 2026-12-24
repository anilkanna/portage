"""Writes docs/10-API.md and docs/11-Database-Schema.md from the code. Run by scripts/docs.sh."""
import collections, sys
from app import models as M
from app.main import app
out = sys.argv[1]
WHAT = {"auth": "Sign-in and own account", "platform": "Platform operator", "projects": "Projects", "connections": "Connections", "runs": "Runs", "schedules": "Schedules", "reports": "Reports", "organizations": "Organizations", "users": "Users", "roles": "Roles", "webhooks": "Webhooks", "settings": "Settings", "oauth": "Consent answers from Google and Microsoft"}
g = collections.OrderedDict()
for p, ms in app.openapi()["paths"].items():
    k = (p.split("/") + ["", ""])[2]
    for m, o in ms.items():
        q = ", ".join(x["name"] for x in o.get("parameters", []) if x["in"] == "query"); body = o.get("requestBody", {}).get("content", {})
        b = next((c.get("schema", {}).get("$ref", "").split("/")[-1] or "file" for c in body.values()), "")
        g.setdefault(k, []).append((m.upper(), p, (o.get("description") or o["summary"]).split("\n")[0], q, b))
L = ["# API", "", "This list is made from the code (`scripts/docs.sh`). On a running system, `/api/docs` shows every field and `/api/openapi.json` gives the machine-readable form.", "",
     "## Rules", "", "- All addresses begin with the address of your installation, for example `http://localhost:8095`.",
     "- `POST /api/auth/login` with `email`, `password` and `code` (empty without two-step sign-in) sets the cookie `portage_session` and returns a value `csrf`.",
     "- Send that value in the header `X-CSRF-Token` with every `POST`, `PUT`, `PATCH` and `DELETE`.",
     "- Lists take `offset` and `limit` and return `total` and `items`.", "- Errors return a fitting status and `{\"detail\": \"text for people\"}`: 400 wrong input, 401 not signed in, 403 no right, 404 not found (also for data of other tenants), 409 not possible now, 422 wrong field, 429 too many requests, 502 the provider refused.",
     "- Every call works inside the tenant of the signed-in user. The database enforces this too.", "- `WebSocket /api/ws/projects/{id}` sends `{progress, runs}` every two seconds when something changed. It needs the session cookie and the right `Origin`.", "",
     "## Example", "", "```bash", "curl -c jar -H 'Content-Type: application/json' -d '{\"email\":\"you@example.com\",\"password\":\"...\",\"code\":\"\"}' http://localhost:8095/api/auth/login", "curl -b jar http://localhost:8095/api/projects", "```", "",
     "## Webhooks", "", "When a run ends, Portage sends a `POST` with JSON to your address. The header `X-Portage-Signature` holds the HMAC-SHA256 of the body with the secret shown when the webhook was created.", ""]
for k, rows in g.items():
    L += [f"## {WHAT.get(k, k.replace('-', ' ').capitalize() or 'Other')}", "", "| Call | Purpose | Query | Body |", "|---|---|---|---|"] + [f"| `{m} {p}` | {d} | {q} | {b} |" for m, p, d, q, b in rows] + [""]
open(out + "/10-API.md", "w").write("\n".join(L))

T = [t for t in M.Base.metadata.sorted_tables]
L = ["# Database schema", "", f"PostgreSQL 17, {len(T)} tables. This page is made from the code (`scripts/docs.sh`). Changes to the schema are files in `backend/migrations/versions` and run by themselves at every start.", "",
     "## Protection between tenants", "", "Every table with a `tenant_id` has row level security. The application signs in as `portage_app`, which does not own the tables and cannot switch this off. Each transaction names its tenant. Without a name, no row is visible. `portage_app` cannot change or delete rows of `audit_logs`.", "",
     "## Relationships", "", "```mermaid", "erDiagram"]
short = {"tenants", "organizations", "users", "roles", "provider_connections", "encrypted_credentials", "migration_projects", "migration_workloads", "source_users", "mailbox_inventory", "destination_users", "user_mappings", "migration_batches", "migration_jobs", "migration_items", "item_mappings", "synchronization_checkpoints", "migration_errors", "validation_results", "cutover_plans", "schedules", "migration_reports"}
for t in T:
    for f in sorted({fk.column.table.name for c in t.columns for fk in c.foreign_keys}):
        if t.name in short and f in short and t.name != f: L.append(f"  {f} ||--o{{ {t.name} : has")
L += ["```", ""]
for t in T:
    L += [f"### {t.name}", "", "| Column | Type | Notes |", "|---|---|---|"]
    for c in t.columns:
        n = (["primary key"] if c.primary_key else []) + [f"to {fk.column.table.name}" for fk in c.foreign_keys] + (["may be empty"] if c.nullable else [])
        L.append(f"| {c.name} | {str(c.type).lower()} | {', '.join(n)} |")
    u = [", ".join(c.name for c in x.columns) for x in t.constraints if type(x).__name__ == "UniqueConstraint"]
    if u: L += ["", "Unique: " + "; ".join(u)]
    L.append("")
open(out + "/11-Database-Schema.md", "w").write("\n".join(L)); print(len(T), "tables,", sum(map(len, g.values())), "calls")

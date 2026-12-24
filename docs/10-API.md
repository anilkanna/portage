# API

This list is made from the code (`scripts/docs.sh`). On a running system, `/api/docs` shows every field and `/api/openapi.json` gives the machine-readable form.

## Rules

- All addresses begin with the address of your installation, for example `http://localhost:8095`.
- `POST /api/auth/login` with `email`, `password` and `code` (empty without two-step sign-in) sets the cookie `portage_session` and returns a value `csrf`.
- Send that value in the header `X-CSRF-Token` with every `POST`, `PUT`, `PATCH` and `DELETE`.
- Lists take `offset` and `limit` and return `total` and `items`.
- Errors return a fitting status and `{"detail": "text for people"}`: 400 wrong input, 401 not signed in, 403 no right, 404 not found (also for data of other tenants), 409 not possible now, 422 wrong field, 429 too many requests, 502 the provider refused.
- Every call works inside the tenant of the signed-in user. The database enforces this too.
- `WebSocket /api/ws/projects/{id}` sends `{progress, runs}` every two seconds when something changed. It needs the session cookie and the right `Origin`.

## Example

```bash
curl -c jar -H 'Content-Type: application/json' -d '{"email":"you@example.com","password":"...","code":""}' http://localhost:8095/api/auth/login
curl -b jar http://localhost:8095/api/projects
```

## Webhooks

When a run ends, Portage sends a `POST` with JSON to your address. The header `X-Portage-Signature` holds the HMAC-SHA256 of the body with the secret shown when the webhook was created.

## Sign-in and own account

| Call | Purpose | Query | Body |
|---|---|---|---|
| `POST /api/auth/login` | Login |  | Login |
| `GET /api/auth/me` | Whoami |  |  |
| `POST /api/auth/logout` | Logout |  |  |
| `POST /api/auth/password` | Password |  | Password |
| `POST /api/auth/mfa/setup` | Mfa Setup |  |  |
| `POST /api/auth/mfa/enable` | Mfa Enable |  | Code |
| `POST /api/auth/mfa/disable` | Mfa Disable |  | Code |
| `GET /api/auth/sessions` | Sessions |  |  |
| `POST /api/auth/sessions/revoke-others` | Revoke |  |  |

## Platform operator

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/platform/tenants` | Tenants |  |  |
| `POST /api/platform/tenants` | Tenant Add |  | TenantIn |
| `PUT /api/platform/tenants/{tid}` | Tenant Edit |  | TenantIn |
| `POST /api/platform/switch/{tid}` | Switch |  |  |
| `GET /api/platform/settings` | P Settings |  |  |
| `PUT /api/platform/branding` | P Brand |  | Branding |

## Plans

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/plans` | Plans |  |  |

## Settings

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/settings` | Get Settings |  |  |
| `PUT /api/settings` | Put Settings |  | SettingsIn |
| `POST /api/settings/image/{kind}` | Image |  | Body_image_api_settings_image__kind__post |

## Branding

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/branding/{tid}/{kind}` | Image Get |  |  |

## Organizations

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/organizations` | Orgs | q, offset, limit |  |
| `POST /api/organizations` | Org Add |  | OrgIn |
| `PUT /api/organizations/{oid}` | Org Edit |  | OrgIn |
| `DELETE /api/organizations/{oid}` | Org Del |  |  |

## Users

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/users` | Users |  |  |
| `POST /api/users` | User Add |  | UserIn |
| `PUT /api/users/{uid}` | User Edit |  | UserIn |

## Roles

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/roles` | Roles |  |  |
| `POST /api/roles` | Role Add |  | RoleIn |
| `PUT /api/roles/{rid}` | Role Edit |  | RoleIn |
| `DELETE /api/roles/{rid}` | Role Del |  |  |

## Audit

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/audit` | Audit List | q, offset, limit |  |

## Notifications

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/notifications` | Notes |  |  |
| `POST /api/notifications/read` | Notes Read |  |  |

## Webhooks

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/webhooks` | Hooks |  |  |
| `POST /api/webhooks` | Hook Add |  | HookIn |
| `DELETE /api/webhooks/{wid}` | Hook Del |  |  |

## Connections

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/connections` | Listing |  |  |
| `POST /api/connections` | Add |  | Conn |
| `GET /api/connections/guide` | Guide |  |  |
| `PUT /api/connections/{cid}/credential` | Renew |  | Conn |
| `POST /api/connections/{cid}/test` | Retest |  |  |
| `DELETE /api/connections/{cid}` | Remove |  |  |
| `POST /api/connections/upload` | MBOX, EML or ZIP file as a source mailbox. It is stored encrypted and removed with the connection. |  | Body_upload_api_connections_upload_post |
| `GET /api/connections/{cid}/authorise` | Authorise |  |  |

## Consent answers from Google and Microsoft

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/oauth/google/callback` | G Back | state, code, error |  |
| `GET /api/oauth/microsoft/callback` | M Back | state, admin_consent, error, error_description |  |

## Projects

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/projects` | Projects | q, status, organization, archived, templates, offset, limit |  |
| `POST /api/projects` | Add |  | ProjectIn |
| `GET /api/projects/{pid}` | One |  |  |
| `PUT /api/projects/{pid}` | Edit |  | ProjectIn |
| `DELETE /api/projects/{pid}` | Delete |  | Confirm |
| `POST /api/projects/{pid}/clone` | Clone |  |  |
| `POST /api/projects/{pid}/state` | State |  | Act |
| `GET /api/projects/{pid}/timeline` | Timeline |  |  |
| `POST /api/projects/{pid}/notes` | Note |  | Note |
| `POST /api/projects/{pid}/discover` | Discover |  |  |
| `GET /api/projects/{pid}/inventory` | Inventory | q, kind, status, selected, sort, offset, limit |  |
| `GET /api/projects/{pid}/inventory/{uid}` | Inv One |  |  |
| `POST /api/projects/{pid}/inventory/select` | Select |  | Select |
| `POST /api/projects/{pid}/inventory/rescan` | Rescan |  | Rescan |
| `GET /api/projects/{pid}/mapping` | Mapping | q, status, group, offset, limit |  |
| `POST /api/projects/{pid}/mapping` | Map Add |  | MapIn |
| `PATCH /api/projects/{pid}/mapping` | Map Bulk |  | MapBulk |
| `POST /api/projects/{pid}/mapping/auto` | Auto |  | Auto |
| `POST /api/projects/{pid}/mapping/import` | Map Import |  | Body_map_import_api_projects__pid__mapping_import_post |
| `GET /api/projects/{pid}/runs` | Runs |  |  |
| `POST /api/projects/{pid}/runs` | Run Add |  | RunIn |
| `GET /api/projects/{pid}/jobs` | Jobs | batch, status, workload, q, offset, limit |  |
| `GET /api/projects/{pid}/logs` | Logs | job |  |
| `GET /api/projects/{pid}/progress` | Progress |  |  |
| `GET /api/projects/{pid}/errors` | Errors | code, q, resolved, offset, limit |  |
| `POST /api/projects/{pid}/retry` | Retry |  | Retry |
| `POST /api/projects/{pid}/validate` | Validate |  | ValIn |
| `GET /api/projects/{pid}/validation` | Validation | result, offset, limit |  |
| `GET /api/projects/{pid}/reports` | Reports |  |  |
| `POST /api/projects/{pid}/reports` | Report Add |  | RepIn |
| `GET /api/projects/{pid}/insight` | Insight |  |  |
| `GET /api/projects/{pid}/assistant` | Chat |  |  |
| `POST /api/projects/{pid}/assistant` | Ask |  | Ask |
| `POST /api/projects/{pid}/waves` | Waves |  |  |
| `GET /api/projects/{pid}/cutover` | Co Get |  |  |
| `PUT /api/projects/{pid}/cutover` | Co Put |  | CoIn |
| `POST /api/projects/{pid}/cutover/check` | Co Check |  |  |
| `POST /api/projects/{pid}/cutover/approve` | Co Ok |  | Approve |
| `POST /api/projects/{pid}/cutover/mailflow` | Send one test mail to a destination mailbox of this project. The arrival is checked with the next call. |  | FlowIn |
| `POST /api/projects/{pid}/cutover/mailflow/check` | Flow Check |  | FlowCheck |
| `GET /api/projects/{pid}/schedules` | Scheds |  |  |
| `POST /api/projects/{pid}/schedules` | Sched Add |  | SchedIn |

## Mapping template.{fmt}

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/mapping-template.{fmt}` | Template |  |  |

## Runs

| Call | Purpose | Query | Body |
|---|---|---|---|
| `POST /api/runs/{bid}/state` | Run State |  | RunAct |

## Dashboard

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/dashboard` | Dashboard |  |  |

## Reports

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/reports/{rid}/download` | Report Get |  |  |

## Schedules

| Call | Purpose | Query | Body |
|---|---|---|---|
| `PATCH /api/schedules/{sid}` | Sched Set |  | SchedPatch |
| `DELETE /api/schedules/{sid}` | Sched Del |  |  |

## Health

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /api/health` | Health |  |  |

## Other

| Call | Purpose | Query | Body |
|---|---|---|---|
| `GET /metrics` | Metrics |  |  |

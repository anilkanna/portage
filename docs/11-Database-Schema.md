# Database schema

PostgreSQL 17, 36 tables. This page is made from the code (`scripts/docs.sh`). Changes to the schema are files in `backend/migrations/versions` and run by themselves at every start.

## Protection between tenants

Every table with a `tenant_id` has row level security. The application signs in as `portage_app`, which does not own the tables and cannot switch this off. Each transaction names its tenant. Without a name, no row is visible. `portage_app` cannot change or delete rows of `audit_logs`.

## Relationships

```mermaid
erDiagram
  tenants ||--o{ organizations : has
  tenants ||--o{ roles : has
  organizations ||--o{ provider_connections : has
  tenants ||--o{ provider_connections : has
  organizations ||--o{ users : has
  tenants ||--o{ users : has
  provider_connections ||--o{ encrypted_credentials : has
  tenants ||--o{ encrypted_credentials : has
  organizations ||--o{ migration_projects : has
  provider_connections ||--o{ migration_projects : has
  tenants ||--o{ migration_projects : has
  users ||--o{ migration_projects : has
  migration_projects ||--o{ cutover_plans : has
  tenants ||--o{ cutover_plans : has
  migration_projects ||--o{ destination_users : has
  tenants ||--o{ destination_users : has
  migration_projects ||--o{ migration_batches : has
  tenants ||--o{ migration_batches : has
  migration_projects ||--o{ migration_reports : has
  tenants ||--o{ migration_reports : has
  migration_projects ||--o{ migration_workloads : has
  tenants ||--o{ migration_workloads : has
  migration_projects ||--o{ schedules : has
  tenants ||--o{ schedules : has
  migration_projects ||--o{ source_users : has
  tenants ||--o{ source_users : has
  migration_projects ||--o{ user_mappings : has
  tenants ||--o{ user_mappings : has
  migration_projects ||--o{ item_mappings : has
  tenants ||--o{ item_mappings : has
  user_mappings ||--o{ item_mappings : has
  migration_projects ||--o{ mailbox_inventory : has
  source_users ||--o{ mailbox_inventory : has
  tenants ||--o{ mailbox_inventory : has
  migration_projects ||--o{ migration_items : has
  tenants ||--o{ migration_items : has
  user_mappings ||--o{ migration_items : has
  migration_batches ||--o{ migration_jobs : has
  migration_projects ||--o{ migration_jobs : has
  tenants ||--o{ migration_jobs : has
  user_mappings ||--o{ migration_jobs : has
  tenants ||--o{ synchronization_checkpoints : has
  user_mappings ||--o{ synchronization_checkpoints : has
  migration_projects ||--o{ validation_results : has
  tenants ||--o{ validation_results : has
  user_mappings ||--o{ validation_results : has
  migration_batches ||--o{ migration_errors : has
  migration_items ||--o{ migration_errors : has
  migration_projects ||--o{ migration_errors : has
  tenants ||--o{ migration_errors : has
  user_mappings ||--o{ migration_errors : has
```

### permissions

| Column | Type | Notes |
|---|---|---|
| code | varchar(60) | primary key |
| description | varchar(200) |  |

### system_settings

| Column | Type | Notes |
|---|---|---|
| key | varchar(80) | primary key |
| value | jsonb |  |

### tenants

| Column | Type | Notes |
|---|---|---|
| name | varchar(200) |  |
| status | varchar(20) |  |
| branding | jsonb |  |
| ai_external | boolean |  |
| require_mfa | boolean |  |
| retention_days | integer |  |
| id | uuid | primary key |
| created_at | datetime |  |

### audit_logs

| Column | Type | Notes |
|---|---|---|
| tenant_id | uuid | to tenants, may be empty |
| user_email | varchar(320) |  |
| action | varchar(80) |  |
| target | varchar(300) |  |
| ip | varchar(64) |  |
| details | jsonb |  |
| id | uuid | primary key |
| created_at | datetime |  |

### organizations

| Column | Type | Notes |
|---|---|---|
| name | varchar(200) |  |
| domain | varchar(253) |  |
| contact_email | varchar(320) |  |
| notes | text |  |
| archived | boolean |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### roles

| Column | Type | Notes |
|---|---|---|
| tenant_id | uuid | to tenants, may be empty |
| name | varchar(80) |  |
| description | varchar(300) |  |
| is_system | boolean |  |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: tenant_id, name

### subscriptions

| Column | Type | Notes |
|---|---|---|
| plan | varchar(40) |  |
| mailbox_limit | integer |  |
| status | varchar(20) |  |
| valid_until | datetime | may be empty |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### usage_metrics

| Column | Type | Notes |
|---|---|---|
| day | date |  |
| metric | varchar(60) |  |
| value | bigint |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: tenant_id, day, metric

### webhooks

| Column | Type | Notes |
|---|---|---|
| url | varchar(1000) |  |
| secret | blob |  |
| enabled | boolean |  |
| last_status | varchar(200) |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### provider_connections

| Column | Type | Notes |
|---|---|---|
| organization_id | uuid | to organizations |
| name | varchar(200) |  |
| platform | varchar(20) |  |
| auth_mode | varchar(30) |  |
| status | varchar(20) |  |
| account | varchar(320) |  |
| external_tenant | varchar(320) |  |
| granted | jsonb |  |
| missing | jsonb |  |
| details | jsonb |  |
| last_ok_at | datetime | may be empty |
| last_error | text |  |
| token_expires_at | datetime | may be empty |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### role_permissions

| Column | Type | Notes |
|---|---|---|
| role_id | uuid | primary key, to roles |
| permission_code | varchar(60) | primary key, to permissions |

### users

| Column | Type | Notes |
|---|---|---|
| tenant_id | uuid | to tenants, may be empty |
| organization_id | uuid | to organizations, may be empty |
| email | varchar(320) |  |
| name | varchar(200) |  |
| password_hash | varchar(300) |  |
| must_change_password | boolean |  |
| is_active | boolean |  |
| is_superadmin | boolean |  |
| mfa_enabled | boolean |  |
| mfa_secret | blob | may be empty |
| mfa_last_step | bigint |  |
| failed_logins | integer |  |
| locked_until | datetime | may be empty |
| last_login_at | datetime | may be empty |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: email

### encrypted_credentials

| Column | Type | Notes |
|---|---|---|
| connection_id | uuid | to provider_connections |
| ciphertext | blob |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: connection_id

### migration_projects

| Column | Type | Notes |
|---|---|---|
| organization_id | uuid | to organizations |
| name | varchar(200) |  |
| source_platform | varchar(20) |  |
| dest_platform | varchar(20) |  |
| source_connection_id | uuid | to provider_connections, may be empty |
| dest_connection_id | uuid | to provider_connections, may be empty |
| status | varchar(20) |  |
| owner_id | uuid | to users, may be empty |
| config | jsonb |  |
| is_template | boolean |  |
| scheduled_start | datetime | may be empty |
| archived_at | datetime | may be empty |
| closed_at | datetime | may be empty |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### user_roles

| Column | Type | Notes |
|---|---|---|
| user_id | uuid | primary key, to users |
| role_id | uuid | primary key, to roles |

### user_sessions

| Column | Type | Notes |
|---|---|---|
| user_id | uuid | to users |
| active_tenant_id | uuid | may be empty |
| token_hash | varchar(64) |  |
| csrf | varchar(64) |  |
| expires_at | datetime |  |
| last_seen_at | datetime |  |
| ip | varchar(64) |  |
| user_agent | varchar(300) |  |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: token_hash

### assistant_messages

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| user_id | uuid | to users |
| role | varchar(12) |  |
| text | text |  |
| engine | varchar(20) |  |
| evidence | jsonb |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### cutover_plans

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| domain | varchar(253) |  |
| checklist | jsonb |  |
| checks | jsonb |  |
| original_dns | jsonb |  |
| approved_by | varchar(320) |  |
| approved_at | datetime | may be empty |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: project_id

### destination_users

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| external_id | varchar(300) |  |
| email | varchar(320) |  |
| name | varchar(300) |  |
| kind | varchar(20) |  |
| status | varchar(20) |  |
| aliases | jsonb |  |
| details | jsonb |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: project_id, email

### migration_batches

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| name | varchar(200) |  |
| run_type | varchar(20) |  |
| status | varchar(24) |  |
| filters | jsonb |  |
| options | jsonb |  |
| scheduled_at | datetime | may be empty |
| started_at | datetime | may be empty |
| finished_at | datetime | may be empty |
| created_by | varchar(320) |  |
| approved_by | varchar(320) |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### migration_reports

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| kind | varchar(30) |  |
| format | varchar(8) |  |
| object_key | varchar(300) |  |
| size | integer |  |
| created_by | varchar(320) |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### migration_workloads

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| kind | varchar(20) |  |
| enabled | boolean |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: project_id, kind

### notifications

| Column | Type | Notes |
|---|---|---|
| user_id | uuid | to users, may be empty |
| level | varchar(10) |  |
| title | varchar(200) |  |
| body | text |  |
| project_id | uuid | to migration_projects, may be empty |
| read_at | datetime | may be empty |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### project_events

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| kind | varchar(20) |  |
| author | varchar(320) |  |
| text | text |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### project_members

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| user_id | uuid | to users |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: project_id, user_id

### schedules

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| kind | varchar(20) |  |
| every_minutes | integer |  |
| params | jsonb |  |
| enabled | boolean |  |
| next_run_at | datetime |  |
| last_run_at | datetime | may be empty |
| last_result | varchar(300) |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### source_users

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| selected | boolean |  |
| external_id | varchar(300) |  |
| email | varchar(320) |  |
| name | varchar(300) |  |
| kind | varchar(20) |  |
| status | varchar(20) |  |
| aliases | jsonb |  |
| details | jsonb |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: project_id, email

### user_mappings

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| source_email | varchar(320) |  |
| dest_email | varchar(320) |  |
| kind | varchar(20) |  |
| method | varchar(20) |  |
| status | varchar(20) |  |
| issues | jsonb |  |
| priority | integer |  |
| excluded | boolean |  |
| group_name | varchar(80) |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: project_id, source_email

### item_mappings

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| mapping_id | uuid | to user_mappings |
| workload | varchar(20) |  |
| source_id | varchar(600) |  |
| dest_id | varchar(600) |  |
| message_id_hash | varchar(64) |  |
| fingerprint | jsonb |  |
| notes | jsonb |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: mapping_id, workload, source_id

### mailbox_inventory

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| source_user_id | uuid | to source_users |
| status | varchar(20) |  |
| size_bytes | bigint | may be empty |
| quota_bytes | bigint | may be empty |
| message_count | bigint | may be empty |
| folder_count | integer | may be empty |
| calendar_count | integer | may be empty |
| event_count | integer | may be empty |
| contact_count | integer | may be empty |
| attachment_messages | integer | may be empty |
| large_messages | integer | may be empty |
| duplicate_messages | integer | may be empty |
| has_archive | boolean | may be empty |
| folders | jsonb |  |
| details | jsonb |  |
| warnings | jsonb |  |
| scanned_at | datetime | may be empty |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: source_user_id

### migration_items

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| mapping_id | uuid | to user_mappings |
| workload | varchar(20) |  |
| source_id | varchar(600) |  |
| container | varchar(600) |  |
| state | varchar(12) |  |
| attempts | integer |  |
| next_try_at | datetime | may be empty |
| size | bigint |  |
| reason | varchar(200) |  |
| meta | jsonb |  |
| source_deleted | boolean |  |
| updated_at | datetime |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: mapping_id, workload, source_id

### migration_jobs

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| batch_id | uuid | to migration_batches |
| mapping_id | uuid | to user_mappings |
| workload | varchar(20) |  |
| status | varchar(24) |  |
| phase | varchar(30) |  |
| priority | integer |  |
| attempts | integer |  |
| worker | varchar(120) |  |
| lease_token | uuid | may be empty |
| heartbeat_at | datetime | may be empty |
| not_before | datetime | may be empty |
| started_at | datetime | may be empty |
| finished_at | datetime | may be empty |
| discovered | bigint |  |
| migrated | bigint |  |
| updated | bigint |  |
| skipped | bigint |  |
| failed | bigint |  |
| attachments | bigint |  |
| bytes | bigint |  |
| last_error | text |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: batch_id, mapping_id, workload

### synchronization_checkpoints

| Column | Type | Notes |
|---|---|---|
| mapping_id | uuid | to user_mappings |
| workload | varchar(20) |  |
| scope | varchar(80) |  |
| value | jsonb |  |
| updated_at | datetime |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

Unique: mapping_id, workload, scope

### validation_results

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| mapping_id | uuid | to user_mappings |
| workload | varchar(20) |  |
| status | varchar(20) |  |
| integrity | varchar(24) |  |
| source_count | integer | may be empty |
| dest_count | integer | may be empty |
| success_count | integer |  |
| missing_count | integer |  |
| failed_count | integer |  |
| skipped_count | integer |  |
| duplicate_count | integer |  |
| checked_count | integer |  |
| mismatch_count | integer |  |
| details | jsonb |  |
| finished_at | datetime | may be empty |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### migration_errors

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| batch_id | uuid | to migration_batches, may be empty |
| mapping_id | uuid | to user_mappings, may be empty |
| item_id | uuid | to migration_items, may be empty |
| workload | varchar(20) |  |
| code | varchar(50) |  |
| user_email | varchar(320) |  |
| source_item | varchar(600) |  |
| dest_item | varchar(600) |  |
| description | text |  |
| retryable | boolean |  |
| retry_count | integer |  |
| resolved | boolean |  |
| updated_at | datetime |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

### migration_logs

| Column | Type | Notes |
|---|---|---|
| project_id | uuid | to migration_projects |
| batch_id | uuid | to migration_batches, may be empty |
| job_id | uuid | to migration_jobs, may be empty |
| level | varchar(10) |  |
| message | text |  |
| tenant_id | uuid | to tenants |
| id | uuid | primary key |
| created_at | datetime |  |

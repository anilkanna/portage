import uuid
from datetime import datetime, timezone
from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Column, Date, DateTime, Float, ForeignKey, Index, Integer,
                        LargeBinary, String, Table, Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSONB, list: JSONB, datetime: DateTime(timezone=True), uuid.UUID: UUID(as_uuid=True)}


def fk(target, nullable=False, ondelete="CASCADE", index=True):
    return mapped_column(ForeignKey(target, ondelete=ondelete), nullable=nullable, index=index)


class Pk:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(default=now, server_default=func.now())


class Tenanted(Pk):
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)


# ---------- platform ----------
class Tenant(Pk, Base):
    __tablename__ = "tenants"
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active")
    branding: Mapped[dict] = mapped_column(default=dict)
    ai_external: Mapped[bool] = mapped_column(default=False)
    require_mfa: Mapped[bool] = mapped_column(default=False)
    retention_days: Mapped[int] = mapped_column(default=90)


class Organization(Tenanted, Base):
    __tablename__ = "organizations"
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(253), default="")
    contact_email: Mapped[str] = mapped_column(String(320), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(default=False)


role_permissions = Table("role_permissions", Base.metadata,
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_code", ForeignKey("permissions.code", ondelete="CASCADE"), primary_key=True))
user_roles = Table("user_roles", Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True))


class Permission(Base):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(60), primary_key=True)
    description: Mapped[str] = mapped_column(String(200))


class Role(Pk, Base):
    __tablename__ = "roles"
    tenant_id: Mapped[uuid.UUID | None] = fk("tenants.id", True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(300), default="")
    is_system: Mapped[bool] = mapped_column(default=False)
    permissions: Mapped[list[Permission]] = relationship(secondary=role_permissions, lazy="selectin")
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)


class User(Pk, Base):
    __tablename__ = "users"
    tenant_id: Mapped[uuid.UUID | None] = fk("tenants.id", True)
    organization_id: Mapped[uuid.UUID | None] = fk("organizations.id", True, "SET NULL")
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    must_change_password: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True)
    is_superadmin: Mapped[bool] = mapped_column(default=False)
    mfa_enabled: Mapped[bool] = mapped_column(default=False)
    mfa_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    mfa_last_step: Mapped[int] = mapped_column(BigInteger, default=0)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]
    roles: Mapped[list[Role]] = relationship(secondary=user_roles, lazy="selectin")


class UserSession(Pk, Base):
    __tablename__ = "user_sessions"
    user_id: Mapped[uuid.UUID] = fk("users.id")
    active_tenant_id: Mapped[uuid.UUID | None]
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    last_seen_at: Mapped[datetime] = mapped_column(default=now)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(300), default="")


class Subscription(Tenanted, Base):
    __tablename__ = "subscriptions"
    plan: Mapped[str] = mapped_column(String(40), default="trial")
    mailbox_limit: Mapped[int] = mapped_column(default=10)
    status: Mapped[str] = mapped_column(String(20), default="active")
    valid_until: Mapped[datetime | None]


class UsageMetric(Tenanted, Base):
    __tablename__ = "usage_metrics"
    day: Mapped[datetime] = mapped_column(Date)
    metric: Mapped[str] = mapped_column(String(60))
    value: Mapped[int] = mapped_column(BigInteger, default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "day", "metric"),)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(default=dict)


class AuditLog(Pk, Base):
    __tablename__ = "audit_logs"
    tenant_id: Mapped[uuid.UUID | None] = fk("tenants.id", True)
    user_email: Mapped[str] = mapped_column(String(320), default="")
    action: Mapped[str] = mapped_column(String(80), index=True)
    target: Mapped[str] = mapped_column(String(300), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    details: Mapped[dict] = mapped_column(default=dict)


# ---------- connections and projects ----------
class ProviderConnection(Tenanted, Base):
    __tablename__ = "provider_connections"
    organization_id: Mapped[uuid.UUID] = fk("organizations.id")
    name: Mapped[str] = mapped_column(String(200))
    platform: Mapped[str] = mapped_column(String(20))       # google | microsoft | imap | archive
    auth_mode: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="new")
    account: Mapped[str] = mapped_column(String(320), default="")   # authorised administrator or application id
    external_tenant: Mapped[str] = mapped_column(String(320), default="")
    granted: Mapped[list] = mapped_column(default=list)
    missing: Mapped[list] = mapped_column(default=list)
    details: Mapped[dict] = mapped_column(default=dict)
    last_ok_at: Mapped[datetime | None]
    last_error: Mapped[str] = mapped_column(Text, default="")
    token_expires_at: Mapped[datetime | None]


class EncryptedCredential(Tenanted, Base):
    __tablename__ = "encrypted_credentials"
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("provider_connections.id", ondelete="CASCADE"), unique=True)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)


class MigrationProject(Tenanted, Base):
    __tablename__ = "migration_projects"
    organization_id: Mapped[uuid.UUID] = fk("organizations.id")
    name: Mapped[str] = mapped_column(String(200))
    source_platform: Mapped[str] = mapped_column(String(20))
    dest_platform: Mapped[str] = mapped_column(String(20))
    source_connection_id: Mapped[uuid.UUID | None] = fk("provider_connections.id", True, "SET NULL")
    dest_connection_id: Mapped[uuid.UUID | None] = fk("provider_connections.id", True, "SET NULL")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    owner_id: Mapped[uuid.UUID | None] = fk("users.id", True, "SET NULL")
    config: Mapped[dict] = mapped_column(default=dict)
    is_template: Mapped[bool] = mapped_column(default=False)
    scheduled_start: Mapped[datetime | None]
    archived_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    workloads: Mapped[list["MigrationWorkload"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class MigrationWorkload(Tenanted, Base):
    __tablename__ = "migration_workloads"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    kind: Mapped[str] = mapped_column(String(20))
    enabled: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint("project_id", "kind"),)


class ProjectMember(Tenanted, Base):
    __tablename__ = "project_members"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)


class ProjectEvent(Tenanted, Base):
    __tablename__ = "project_events"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    kind: Mapped[str] = mapped_column(String(20), default="activity")   # activity | note
    author: Mapped[str] = mapped_column(String(320), default="system")
    text: Mapped[str] = mapped_column(Text)


# ---------- discovery and mapping ----------
class DirectoryUser(Tenanted):
    external_id: Mapped[str] = mapped_column(String(300), default="")
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(300), default="")
    kind: Mapped[str] = mapped_column(String(20), default="user")     # user | shared | group | resource
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | suspended | deleted
    aliases: Mapped[list] = mapped_column(default=list)
    details: Mapped[dict] = mapped_column(default=dict)


class SourceUser(DirectoryUser, Base):
    __tablename__ = "source_users"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    selected: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint("project_id", "email"),)


class DestinationUser(DirectoryUser, Base):
    __tablename__ = "destination_users"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    __table_args__ = (UniqueConstraint("project_id", "email"),)


class MailboxInventory(Tenanted, Base):
    __tablename__ = "mailbox_inventory"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    source_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_users.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    quota_bytes: Mapped[int | None] = mapped_column(BigInteger)
    message_count: Mapped[int | None] = mapped_column(BigInteger)
    folder_count: Mapped[int | None]
    calendar_count: Mapped[int | None]
    event_count: Mapped[int | None]
    contact_count: Mapped[int | None]
    attachment_messages: Mapped[int | None]
    large_messages: Mapped[int | None]
    duplicate_messages: Mapped[int | None]
    has_archive: Mapped[bool | None]
    folders: Mapped[list] = mapped_column(default=list)
    details: Mapped[dict] = mapped_column(default=dict)
    warnings: Mapped[list] = mapped_column(default=list)
    scanned_at: Mapped[datetime | None]


class UserMapping(Tenanted, Base):
    __tablename__ = "user_mappings"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    source_email: Mapped[str] = mapped_column(String(320))
    dest_email: Mapped[str] = mapped_column(String(320), default="")
    kind: Mapped[str] = mapped_column(String(20), default="user")
    method: Mapped[str] = mapped_column(String(20), default="manual")
    status: Mapped[str] = mapped_column(String(20), default="unchecked")   # valid | invalid | unchecked
    issues: Mapped[list] = mapped_column(default=list)
    priority: Mapped[int] = mapped_column(default=100)
    excluded: Mapped[bool] = mapped_column(default=False)
    group_name: Mapped[str] = mapped_column(String(80), default="")
    __table_args__ = (UniqueConstraint("project_id", "source_email"),)


# ---------- execution ----------
class MigrationBatch(Tenanted, Base):
    __tablename__ = "migration_batches"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    name: Mapped[str] = mapped_column(String(200))
    run_type: Mapped[str] = mapped_column(String(20))   # pilot | prestage | full | incremental | final
    status: Mapped[str] = mapped_column(String(24), default="scheduled", index=True)
    filters: Mapped[dict] = mapped_column(default=dict)
    options: Mapped[dict] = mapped_column(default=dict)
    scheduled_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_by: Mapped[str] = mapped_column(String(320), default="")
    approved_by: Mapped[str] = mapped_column(String(320), default="")


class MigrationJob(Tenanted, Base):
    __tablename__ = "migration_jobs"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    batch_id: Mapped[uuid.UUID] = fk("migration_batches.id")
    mapping_id: Mapped[uuid.UUID] = fk("user_mappings.id")
    workload: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(24), default="pending")
    phase: Mapped[str] = mapped_column(String(30), default="")
    priority: Mapped[int] = mapped_column(default=100)
    attempts: Mapped[int] = mapped_column(default=0)
    worker: Mapped[str] = mapped_column(String(120), default="")
    lease_token: Mapped[uuid.UUID | None]
    heartbeat_at: Mapped[datetime | None]
    not_before: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    discovered: Mapped[int] = mapped_column(BigInteger, default=0)
    migrated: Mapped[int] = mapped_column(BigInteger, default=0)
    updated: Mapped[int] = mapped_column(BigInteger, default=0)
    skipped: Mapped[int] = mapped_column(BigInteger, default=0)
    failed: Mapped[int] = mapped_column(BigInteger, default=0)
    attachments: Mapped[int] = mapped_column(BigInteger, default=0)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("batch_id", "mapping_id", "workload"), Index("ix_jobs_dispatch", "status", "priority"))


class MigrationItem(Tenanted, Base):
    """Work ledger. Holds no message content, only identifiers, state and technical flags."""
    __tablename__ = "migration_items"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_projects.id", ondelete="CASCADE"))
    mapping_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_mappings.id", ondelete="CASCADE"))
    workload: Mapped[str] = mapped_column(String(20))
    source_id: Mapped[str] = mapped_column(String(600))
    container: Mapped[str] = mapped_column(String(600), default="")
    state: Mapped[str] = mapped_column(String(12), default="pending")  # pending writing update done skipped failed dead
    attempts: Mapped[int] = mapped_column(default=0)
    next_try_at: Mapped[datetime | None]
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    reason: Mapped[str] = mapped_column(String(200), default="")
    meta: Mapped[dict] = mapped_column(default=dict)
    source_deleted: Mapped[bool] = mapped_column(default=False)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    __table_args__ = (UniqueConstraint("mapping_id", "workload", "source_id"),
                      Index("ix_items_work", "mapping_id", "workload", "state"), Index("ix_items_project_state", "project_id", "state"))


class ItemMapping(Tenanted, Base):
    """Permanent source to destination identity of everything that was created."""
    __tablename__ = "item_mappings"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    mapping_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_mappings.id", ondelete="CASCADE"))
    workload: Mapped[str] = mapped_column(String(20))   # mail, calendar, contacts, or <workload>:container
    source_id: Mapped[str] = mapped_column(String(600))
    dest_id: Mapped[str] = mapped_column(String(600))
    message_id_hash: Mapped[str] = mapped_column(String(64), default="")
    fingerprint: Mapped[dict] = mapped_column(default=dict)
    notes: Mapped[list] = mapped_column(default=list)    # properties that could not be carried over
    __table_args__ = (UniqueConstraint("mapping_id", "workload", "source_id"), Index("ix_itemmap_mid", "mapping_id", "message_id_hash"))


class SyncCheckpoint(Tenanted, Base):
    __tablename__ = "synchronization_checkpoints"
    mapping_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_mappings.id", ondelete="CASCADE"))
    workload: Mapped[str] = mapped_column(String(20))
    scope: Mapped[str] = mapped_column(String(80))
    value: Mapped[dict] = mapped_column(default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    __table_args__ = (UniqueConstraint("mapping_id", "workload", "scope"),)


class MigrationError(Tenanted, Base):
    __tablename__ = "migration_errors"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    batch_id: Mapped[uuid.UUID | None] = fk("migration_batches.id", True, "SET NULL")
    mapping_id: Mapped[uuid.UUID | None] = fk("user_mappings.id", True)
    item_id: Mapped[uuid.UUID | None] = fk("migration_items.id", True)
    workload: Mapped[str] = mapped_column(String(20), default="")
    code: Mapped[str] = mapped_column(String(50), index=True)
    user_email: Mapped[str] = mapped_column(String(320), default="")
    source_item: Mapped[str] = mapped_column(String(600), default="")
    dest_item: Mapped[str] = mapped_column(String(600), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    retryable: Mapped[bool] = mapped_column(default=False)
    retry_count: Mapped[int] = mapped_column(default=0)
    resolved: Mapped[bool] = mapped_column(default=False)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class MigrationLog(Tenanted, Base):
    __tablename__ = "migration_logs"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    batch_id: Mapped[uuid.UUID | None] = fk("migration_batches.id", True)
    job_id: Mapped[uuid.UUID | None] = fk("migration_jobs.id", True)
    level: Mapped[str] = mapped_column(String(10), default="info")
    message: Mapped[str] = mapped_column(Text)


class ValidationResult(Tenanted, Base):
    __tablename__ = "validation_results"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    mapping_id: Mapped[uuid.UUID] = fk("user_mappings.id")
    workload: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    integrity: Mapped[str] = mapped_column(String(24), default="")   # verified | sample_verified | mismatch | incomplete
    source_count: Mapped[int | None]
    dest_count: Mapped[int | None]
    success_count: Mapped[int] = mapped_column(default=0)
    missing_count: Mapped[int] = mapped_column(default=0)
    failed_count: Mapped[int] = mapped_column(default=0)
    skipped_count: Mapped[int] = mapped_column(default=0)
    duplicate_count: Mapped[int] = mapped_column(default=0)
    checked_count: Mapped[int] = mapped_column(default=0)
    mismatch_count: Mapped[int] = mapped_column(default=0)
    details: Mapped[dict] = mapped_column(default=dict)
    finished_at: Mapped[datetime | None]


class MigrationReport(Tenanted, Base):
    __tablename__ = "migration_reports"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    kind: Mapped[str] = mapped_column(String(30))
    format: Mapped[str] = mapped_column(String(8))
    object_key: Mapped[str] = mapped_column(String(300))
    size: Mapped[int] = mapped_column(default=0)
    created_by: Mapped[str] = mapped_column(String(320), default="")


class CutoverPlan(Tenanted, Base):
    __tablename__ = "cutover_plans"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_projects.id", ondelete="CASCADE"), unique=True)
    domain: Mapped[str] = mapped_column(String(253), default="")
    checklist: Mapped[list] = mapped_column(default=list)
    checks: Mapped[dict] = mapped_column(default=dict)
    original_dns: Mapped[dict] = mapped_column(default=dict)
    approved_by: Mapped[str] = mapped_column(String(320), default="")
    approved_at: Mapped[datetime | None]


class Schedule(Tenanted, Base):
    __tablename__ = "schedules"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    kind: Mapped[str] = mapped_column(String(20))    # discovery | incremental | report | retry | validation
    every_minutes: Mapped[int]
    params: Mapped[dict] = mapped_column(default=dict)
    enabled: Mapped[bool] = mapped_column(default=True)
    next_run_at: Mapped[datetime]
    last_run_at: Mapped[datetime | None]
    last_result: Mapped[str] = mapped_column(String(300), default="")


class Webhook(Tenanted, Base):
    __tablename__ = "webhooks"
    url: Mapped[str] = mapped_column(String(1000))
    secret: Mapped[bytes] = mapped_column(LargeBinary)
    enabled: Mapped[bool] = mapped_column(default=True)
    last_status: Mapped[str] = mapped_column(String(200), default="")


class Notification(Tenanted, Base):
    __tablename__ = "notifications"
    user_id: Mapped[uuid.UUID | None] = fk("users.id", True)
    level: Mapped[str] = mapped_column(String(10), default="info")
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    project_id: Mapped[uuid.UUID | None] = fk("migration_projects.id", True)
    read_at: Mapped[datetime | None]


class AssistantMessage(Tenanted, Base):
    __tablename__ = "assistant_messages"
    project_id: Mapped[uuid.UUID] = fk("migration_projects.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    role: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Text)
    engine: Mapped[str] = mapped_column(String(20), default="rules")
    evidence: Mapped[list] = mapped_column(default=list)

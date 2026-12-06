"""Settings domain models — hierarchical tenant configuration with audit.

Two tables:

* ``tenant_settings`` stores overrides: a row means "at this scope, this
  key has been explicitly set to this value". The absence of a row means
  "inherit from the parent scope". The resolver walks up the chain at
  read time; this table never stores inherited values.

* ``tenant_settings_history`` is append-only: every write (create, update,
  delete/reset) records who changed what, the before and after, and when.
  It is the audit trail that the operations team reads when a shop says
  "who changed my discount cap yesterday?".

Plus the workspace pair (settings-system Phase 2, G1):

* ``workspace_settings`` stores the workspace's own overrides for the
  workspace-general keys (``organization.*`` + ``business.vertical``):
  same overrides-only JSONB shape, keyed by workspace instead of tenant.
  A store inherits its workspace's value when it holds no tenant override
  of its own — see ``workspace_service`` and ``core.organization_settings``.
  The table carries NO ``tenant_id``: a workspace setting belongs to the
  organisation, and every store in that workspace reads the same row. Its
  RLS policy (migration fe2026120523, mirrored in scripts/provision.py)
  keys on ``workspace_id IN (SELECT workspace_id FROM tenants WHERE
  id = app.tenant_id)`` instead of a tenant column.

* ``workspace_settings_history`` is the same append-only audit for it.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    AppendOnlyCreatedAtMixin,
    IdMixin,
    TenantMixin,
    TimestampMixin,
)


# Change request lifecycle states (§28).
# DRAFT → SUBMITTED → VALIDATING → PENDING_APPROVAL → APPROVED → APPLYING → APPLIED
# Alternative terminal states: REJECTED, CANCELLED, FAILED, EXPIRED
class SettingMigrationLog(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """Idempotent log of applied config migrations per tenant.

    Each row records that a named migration (rename a key, transform a value,
    etc.) has been applied to this tenant's settings. The runner checks this
    log before applying, so migrations are idempotent: re-running is a no-op.

    The highest ``migration_id`` applied is the tenant's effective settings
    ``schema_version`` — analogous to Alembic's ``alembic_version`` table,
    but scoped per tenant because each tenant's settings evolve independently.
    """

    __tablename__ = "setting_migration_log"

    migration_id: Mapped[str] = mapped_column(String(127), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    applied_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "migration_id",
            name="uq_setting_migration_log_tenant_migration",
        ),
        Index(
            "ix_setting_migration_log_tenant",
            "tenant_id",
            "created_at",
        ),
    )


CHANGE_REQUEST_STATES: tuple[str, ...] = (
    "draft",
    "submitted",
    "validating",
    "pending_approval",
    "approved",
    "applying",
    "applied",
    "rejected",
    "cancelled",
    "failed",
    "expired",
    "stale",
)


class TenantSetting(TenantMixin, TimestampMixin, IdMixin, Base):
    """One explicitly-set configuration value at a specific scope.

    A row here means "someone deliberately set this key at this scope to
    this value". There is at most ONE row per (tenant, key, scope, scope_id).
    scope_id is NULL for tenant-level settings.

    ``value`` is JSONB wrapping the actual value as ``{"v": <value>}`` so
    every Python type (bool, int, str, list, dict) round-trips losslessly
    through one column.
    """

    __tablename__ = "tenant_settings"

    key: Mapped[str] = mapped_column(String(127), nullable=False)
    # allowed: tenant | branch | warehouse | pos_profile | register |
    #         channel | user
    scope: Mapped[str] = mapped_column(String(31), server_default="tenant")
    # The id of the scope entity (workspace_id for branch, warehouse_id for
    # warehouse, etc.). NULL = tenant-level.
    scope_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # {"v": <actual_value>} — always a dict with one key.
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Who last set this value.
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        # At most one override per (tenant, key, scope, scope_id), NULL included.
        UniqueConstraint(
            "tenant_id",
            "key",
            "scope",
            "scope_id",
            name="uq_tenant_settings_key_scope",
            # NULL scope_id (tenant level) must collide with itself.
            postgresql_nulls_not_distinct=True,
        ),
        # Tenant level has no scope id; every other scope must name its entity.
        CheckConstraint(
            "(scope = 'tenant') = (scope_id IS NULL)",
            name="ck_tenant_settings_scope_id",
        ),
        Index("ix_tenant_settings_tenant_key", "tenant_id", "key"),
        Index("ix_tenant_settings_tenant_scope", "tenant_id", "scope", "scope_id"),
    )


class TenantSettingHistory(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """Append-only audit of every settings change.

    Every time a setting is created, updated, or reset (deleted), one row
    is appended here. The row records the before/after, who did it, when,
    and optionally why. The settings table itself only knows the current
    value; this table knows the full timeline.
    """

    __tablename__ = "tenant_settings_history"

    setting_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenant_settings.id", ondelete="SET NULL"),
        nullable=True,
    )
    key: Mapped[str] = mapped_column(String(127), nullable=False)
    scope: Mapped[str] = mapped_column(String(31), nullable=False)
    scope_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    old_value: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # allowed: set | reset | bulk_set | restore
    action: Mapped[str] = mapped_column(String(15), server_default="set")
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    change_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Where the change came from: api | preset | restore | migration | rollback | change_request
    source: Mapped[str] = mapped_column(String(31), server_default="api", nullable=False)

    __table_args__ = (
        Index(
            "ix_tenant_settings_history_tenant_key",
            "tenant_id",
            "key",
            "created_at",
        ),
        Index(
            "ix_tenant_settings_history_tenant_time",
            "tenant_id",
            "created_at",
        ),
    )


class SettingChangeRequest(TenantMixin, TimestampMixin, IdMixin, Base):
    """A proposed batch of setting changes that may need approval (§28).

    For settings whose ``apply_mode`` is ``APPROVAL_REQUIRED``, the change goes
    through a lifecycle: draft → submitted → validating → pending_approval →
    approved → applying → applied. The ``changes`` JSONB holds the proposed
    ``{key: value}`` pairs; ``applied_changes`` records what was actually
    written when the request is applied, so the audit trail is complete even
    if the registry default shifted between submission and approval.

    For ``VALIDATED`` settings, the request is created and immediately
    validated+applied in one step (the lifecycle collapses). For
    ``IMMEDIATE`` settings, no request is created at all.
    """

    __tablename__ = "setting_change_requests"

    # The proposed changes: {key: value}
    changes: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # The proposed clears: [key, ...]. A clear is an operation, not a value, so it
    # cannot be expressed as ``{key: None}``: the per-type validator rejects None for
    # boolean/number/enum settings, which made an approval-gated reset impossible.
    resets: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # What was actually written when applied (filled at apply time)
    applied_changes: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The history revision each key stood at when the request was submitted:
    # {key: history_id | None}. Approval re-reads these and refuses to apply a
    # proposal over a value that moved in the meantime.
    base_history_ids: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Lifecycle state (see CHANGE_REQUEST_STATES)
    status: Mapped[str] = mapped_column(String(31), nullable=False, default="draft")
    # The scope the changes apply to
    scope: Mapped[str] = mapped_column(String(31), nullable=False, default="tenant")
    scope_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Who submitted the request
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Who approved or rejected it
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Free-text reason from the submitter
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Reviewer's note on approval or rejection
    review_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # When the review happened (approval or rejection timestamp)
    reviewed_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        Index(
            "ix_setting_change_requests_tenant_status",
            "tenant_id",
            "status",
        ),
        Index(
            "ix_setting_change_requests_tenant_submitted",
            "tenant_id",
            "submitted_by",
        ),
    )


class WorkspaceSetting(TimestampMixin, IdMixin, Base):
    """One explicitly-set workspace-level configuration value.

    Same overrides-only shape as ``TenantSetting`` (``value`` is JSONB
    ``{"v": <actual>}``), keyed by workspace instead of tenant. A row means
    "this workspace deliberately set this key"; absence means "inherit from
    the tenant override, then the registry default".

    No ``tenant_id`` column by design: the setting belongs to the
    organisation, and every store in the workspace reads the same row (see
    the module docstring for the RLS shape). ``updated_by`` is the member
    who last set it.
    """

    __tablename__ = "workspace_settings"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    key: Mapped[str] = mapped_column(String(127), nullable=False)
    # {"v": <actual_value>} — always a dict with one key, like tenant_settings.
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Who last set this value.
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        # At most one override per (workspace, key).
        UniqueConstraint(
            "workspace_id",
            "key",
            name="uq_workspace_settings_workspace_key",
        ),
        Index("ix_workspace_settings_workspace_key", "workspace_id", "key"),
    )


class WorkspaceSettingHistory(AppendOnlyCreatedAtMixin, IdMixin, Base):
    """Append-only audit of every workspace settings change.

    Mirrors ``TenantSettingHistory`` minus the tenant column: the workspace
    is the audit scope. ``setting_id`` is the workspace_settings row the
    change belongs to (NULL once that row is deleted — the history survives).
    """

    __tablename__ = "workspace_settings_history"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    setting_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspace_settings.id", ondelete="SET NULL"),
        nullable=True,
    )
    key: Mapped[str] = mapped_column(String(127), nullable=False)
    old_value: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # allowed: set | reset
    action: Mapped[str] = mapped_column(String(15), server_default="set")
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    change_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Where the change came from: api | preset | restore | migration | rollback
    source: Mapped[str] = mapped_column(String(31), server_default="api", nullable=False)

    __table_args__ = (
        Index(
            "ix_workspace_settings_history_workspace_key",
            "workspace_id",
            "key",
            "created_at",
        ),
        Index(
            "ix_workspace_settings_history_workspace_time",
            "workspace_id",
            "created_at",
        ),
    )

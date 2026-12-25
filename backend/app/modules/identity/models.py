"""IDENTITY domain models — the only global (non-tenant-scoped) tables.

Users are platform-global; access to a tenant is granted through tenant_users
with a role. Every other module's tenant-scoped table FKs tenants.id.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import uuid7
from app.core.model_kit import AppendOnlyCreatedAtMixin, IdMixin, TimestampMixin


class Tenant(TimestampMixin, Base):
    """A tenant (customer account).

    Lifecycle (§48): ``lifecycle_state`` is the detailed state machine
    (provisioning | trial | active | past_due | grace | suspended |
    offboarding | deleted) and ``is_active`` is the coarse operational flag the
    existing queries already rely on. The two MUST never disagree:
    ``is_active`` is True only for the operational states (provisioning, trial,
    active, past_due, grace) and False for suspended / offboarding / deleted.
    TenantLifecycleService.transition is the single writer of both, so a state
    change can never leave the flag stale. Callers that need to ask "is this
    tenant allowed to X" use policy_for(state), not is_active — suspension is
    deliberately NOT "disable everything" (a suspended admin must still export
    their data, which is what makes offboarding possible).
    """

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # Detailed §48 lifecycle state — see the class docstring for the invariant
    # that ties it to is_active.
    lifecycle_state: Mapped[str] = mapped_column(String(31), server_default="active")
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    grace_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deletion_scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Pre-delete data export (§5, platform-validation): the §49 export
    # (orders, customers, products — everything tenant-scoped) written to
    # disk before the `deleted` transition, and when it was written. The
    # `deleted` gate refuses the purge until one of these is set — or the
    # export is explicitly waived (below), which is audited, never silent.
    # The path is a local file path (Supabase Storage is a flagged
    # follow-up); it is deliberately NOT exposed through the tenant API.
    data_export_path: Mapped[str | None] = mapped_column(Text)
    data_exported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_export_waived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    data_export_waived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the tenant is in its current (usually restrictive) state — without it
    # a suspended tenant is indistinguishable from a billing mistake.
    status_reason: Mapped[str | None] = mapped_column(String(255))
    # Which anonymous website visitor (visitor_events.visitor_id) became this
    # tenant. Lives here, not on visitor_events, because that table is
    # platform-level telemetry with no tenant column and no RLS. NULL for API
    # signups, invitations and accounts that predate the link.
    signup_visitor_id: Mapped[str | None] = mapped_column(String(64))
    # §47: the ONE currency this tenant trades in. Every money column in the
    # system is NUMERIC(14,2), so this is restricted to a two-decimal currency
    # (see TenantService.set_currency) — an amount stored here is always the
    # amount the customer paid, never a converted one.
    currency: Mapped[str] = mapped_column(String(3), default="EGP", server_default="EGP")
    # §47/M10 remainder: the ONE zone this tenant counts its DAYS in, the same
    # move `currency` made for money. Analytics buckets a calendar day (gap
    # M10), and until now the zone could only come from one deployment-wide
    # setting — a Cairo shop and a Dubai shop shared a "day". NULL is not a
    # missing value, it is an answer: "no opinion, use the deployment zone",
    # which is what every row written before this column existed means. The
    # value is validated against the IANA database at the write boundary
    # (TenantSettingsService.set_timezone); the DB check bounds the SHAPE only,
    # because resolvability needs tzdata, which lives in Python, not here.
    timezone: Mapped[str | None] = mapped_column(String(64))
    # The Arabic dialect the owner's assistant answers in. NULL is an answer, not a gap: the owner
    # never chose, so the assistant derives one from `currency` at read time. A closed list,
    # enforced by the database (tenants_dialect_listed) and mirrored by
    # identity.dialects.CHOICES.
    dialect: Mapped[str | None] = mapped_column(String(16))
    # Market / country ISO code (EG, SA, AE, QA). Server default 'EG' ensures 100% backward
    # compatibility with zero downtime for all existing tenants.
    country_code: Mapped[str] = mapped_column(String(2), default="EG", server_default="EG")
    # The workspace this store belongs to (migration fe2026120313 — the
    # workspace-model inversion; made non-nullable by fe2026120315). A
    # workspace owns many stores; a store is a child of exactly one
    # workspace. Registration creates the workspace before the tenant row
    # (as a standalone workspace, back-linked right after) because the two
    # rows reference each other and the tenant row may never be flushed
    # workspace-less.
    # fe2026120315 — RESTRICT, not SET NULL: workspace_id is NOT NULL, so a
    # SET NULL action could never succeed; deleting a workspace a live store
    # points at must be refused outright. The offboarding delete removes the
    # tenant row first (its workspaces cascade), so it never hits this.
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # The vertical this tenant was born as (production has carried this
    # column, NOT NULL DEFAULT 'apparel', since before business.vertical
    # existed as a setting; the model/migrations never declared it, so
    # legacy tenants with no setting resolved to 'general' and lost
    # apparel-only surfaces). Registration and choose_vertical keep it
    # in step with the setting; core.verticals reads it only as the
    # fallback when no setting/sector row exists.
    application_key: Mapped[str] = mapped_column(
        String(64), default="apparel", server_default="apparel"
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    # Case-folded uniqueness: identity writes lower(email) everywhere, and
    # the schema enforces it so two case-variant accounts can never exist.
    __table_args__ = (sa.Index("ix_users_email_lower", sa.func.lower(email), unique=True),)

    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # Account pre-hijack guard (external audit): an account whose email was
    # never proven is a landmine — an attacker can register a victim's address
    # BEFORE the victim signs up, and an invitation to that address would then
    # bind the victim's future role to the attacker's account. Verified email
    # is what makes an existing account bindable (accept_invitation refuses
    # unverified ones) — proving inbox control is the only thing that
    # distinguishes the legitimate owner from the pre-hijacker. Login is
    # deliberately NOT gated on this: the column is backfilled true for
    # accounts that predate it (migration fd2026100411), and password reset
    # sets it (a completed reset proves inbox control the same way).
    email_verified: Mapped[bool] = mapped_column(Boolean, server_default="false")
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Bumped by password-reset and other account-wide credential changes.
    # Access JWTs carry this value, so a password reset immediately invalidates
    # already-issued access tokens as well as the refresh-token family.
    auth_version: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    # The account's own picture as an object key ("s3://avatars/<id>/<file>"),
    # never a signed URL: those expire. Read paths sign it per response.
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional contact/display facts the person owns. Neither is an identity
    # key: the email stays the login and the address invitations bind to, so
    # filling these in can never move an account or reach another one.
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # The person's own presentation choices (migration fe2026112610). They used to
    # live in localStorage, which meant they followed the BROWSER rather than the
    # account: the same person on the till and on a phone could disagree, and
    # clearing site data reset them. NULL means "follow the default", so a fresh
    # account behaves exactly as it did before these columns existed.
    #   locale       'ar' | 'en'
    #   theme        'system' | 'light' | 'dark'
    #   timezone     an IANA name — the PERSON's clock, distinct from the tenant's
    #   date_format  'dmy' | 'mdy' | 'ymd'
    #   default_page a route the API whitelists, because "/" redirects to it
    locale: Mapped[str | None] = mapped_column(String(8), nullable=True)
    theme: Mapped[str | None] = mapped_column(String(16), nullable=True)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    date_format: Mapped[str | None] = mapped_column(String(8), nullable=True)
    default_page: Mapped[str | None] = mapped_column(String(64), nullable=True)


class PasswordResetToken(TimestampMixin, Base):
    """Single-use reset token plus its encrypted, retryable delivery payload.

    The hash is used for validation. The raw token is only retained encrypted
    while delivery is pending; successful/terminal delivery clears it.
    """

    __tablename__ = "password_reset_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    encrypted_token: Mapped[str] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (
        Index("ix_password_reset_user_requested", "user_id", "requested_at"),
        Index(
            "ix_password_reset_delivery_due",
            "next_attempt_at",
            "lease_expires_at",
            postgresql_where=text(
                "sent_at IS NULL AND consumed_at IS NULL AND delivery_failed_at IS NULL"
            ),
        ),
    )


class EmailVerificationToken(TimestampMixin, Base):
    """Single-use email-verification token, shaped like PasswordResetToken.

    Same economics as the reset flow (external audit, account pre-hijack): the
    hash validates the attempt, the raw token is retained encrypted only while
    delivery is pending, and the leased delivery worker (email_delivery.py)
    owns retries. It is a GLOBAL pre-GUC possession table exactly like
    password_reset_tokens — verification runs before any tenant context exists
    — so migration fd2026100411 gives it the same RLS posture: permissive
    SELECT/INSERT/UPDATE (the queue cannot work otherwise), no DELETE policy.
    """

    __tablename__ = "email_verification_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    encrypted_token: Mapped[str] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (
        Index("ix_email_verification_user_requested", "user_id", "requested_at"),
        Index(
            "ix_email_verification_delivery_due",
            "next_attempt_at",
            "lease_expires_at",
            postgresql_where=text(
                "sent_at IS NULL AND consumed_at IS NULL AND delivery_failed_at IS NULL"
            ),
        ),
    )


class UserMfaSecret(TimestampMixin, Base):
    """§146: one TOTP secret per user — the durable half of MFA.

    Global table like `users` (no tenant_id, no RLS): the secret belongs to
    the user, not to one of their memberships, and the login-time MFA check
    runs before any tenant GUC exists. `enabled_at` NULL means enrollment was
    started but never confirmed — only an ENABLED row challenges logins.
    Backup codes persist as sha256 hashes only; the plaintext is shown once
    at confirm time.
    """

    __tablename__ = "user_mfa_secrets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    # Envelope-encrypted base32 TOTP seed (§68); legacy base64 rows are
    # re-encrypted on first successful verify (core/mfa.py).
    totp_secret_encrypted: Mapped[str] = mapped_column(String(255))
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    backup_codes_hashes: Mapped[list] = mapped_column(JSONB, server_default="[]")


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # owner | admin | manager | cashier | staff | billing_manager
    code: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(String(1024))


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(127), unique=True)  # e.g. orders:read
    resource: Mapped[str] = mapped_column(String(63))
    action: Mapped[str] = mapped_column(String(63))


role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column(
        "role_id",
        UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "permission_id",
        UUID(as_uuid=True),
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class TenantUser(TimestampMixin, Base):
    """A person's role in one tenant (store).

    LEGACY MIRROR, not a source of truth. Whether a person may work in a
    workspace — and with which role — is decided by
    ``workspace_memberships`` alone (``build_tenant_context`` reads the
    workspace grant first and this row only as a fallback for grants the
    fe2026120315 backfill could not see). This table is kept in sync by the
    same writes that maintain the workspace grants (invite acceptance,
    ``set_member_role``, member removal, registration) so the older readers
    that still join it — billing seat counts, team listings, the AI
    handover notifiers — keep seeing the same membership. Do NOT read it
    for permissions: the two can diverge, and when they do the workspace
    grant wins. Dropping the table entirely is a later slice, once those
    readers move over.
    """

    __tablename__ = "tenant_users"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="SET NULL")
    )
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkspaceMembership(TimestampMixin, Base):
    """Which businesses inside an account a user may work in.

    THE one membership table — for workspace access AND for RBAC
    (fe2026120315): ``build_tenant_context`` derives the request's role and
    permission codes from the grant on the store's workspace (or on the
    workspace in scope), and ``tenant_users`` is only a legacy mirror kept
    in sync by the same writes. A row is the grant — belonging to the tenant
    used to be enough, and a staff member of the Cairo shop could name the
    distribution company's id and read it. The row is the grant, and its
    absence is a 403 rather than a silent widening.

    Rows are granted explicitly. The owner and the account administrator may be
    given access to everything, but that is a grant like any other — nothing here
    infers it from the tenant role.

    ``tenant_id`` is NULL for a grant on a standalone workspace (one that
    belongs to no tenant yet — migration fe2026120313); the workspace id is
    the grant's home either way.
    """

    __tablename__ = "workspace_memberships"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    #: Denormalised so RLS can scope a row without joining workspaces.
    #: NULL for a grant on a standalone workspace (fe2026120313).
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=True
    )
    role_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="SET NULL")
    )
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")


class RefreshToken(TimestampMixin, Base):
    """Server-side refresh token (hashed) enabling rotation + revocation."""

    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True)  # sha256 hex
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    ip: Mapped[str | None] = mapped_column(String(64))


class Invitation(TimestampMixin, Base):
    __tablename__ = "invitations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(320))
    role_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="SET NULL")
    )
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    token: Mapped[str] = mapped_column(String(64), unique=True)
    # allowed: pending | accepted | revoked | expired
    status: Mapped[str] = mapped_column(String(15), server_default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The message this invitation owes the invited person. The raw token is kept
    # encrypted only while delivery is pending, exactly like the reset and
    # verification queues: the row that proves the invite must never also hold a
    # usable link, and a retry needs the token back without storing it in clear.
    # ``next_attempt_at`` null means "not queued" (rows written before this
    # column), so the sweep never picks up history it cannot address.
    encrypted_token: Mapped[str] = mapped_column(Text, server_default="", nullable=False)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(255))


class EmailChangeToken(TimestampMixin, Base):
    """One half of a two-inbox email change.

    A change is proven twice before it applies: the OLD address receives a link
    that says "confirm you are moving", the NEW address receives a link that
    says "confirm this mailbox is yours". Two rows, one per side, and the swap
    happens only when BOTH are confirmed. That shape is what stops the two
    failures a single-link flow allows: a stolen session silently moving the
    account to an attacker's mailbox, and a typo moving it to a stranger's.

    Shaped like EmailVerificationToken (hash validates, encrypted raw token only
    while delivery is pending, leased retry state for the delivery worker) and a
    GLOBAL pre-GUC possession table for the same reason: the confirmation runs
    before any tenant context exists.
    """

    __tablename__ = "email_change_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # "old" | "new" — which inbox this row was sent to.
    side: Mapped[str] = mapped_column(String(3))
    new_email: Mapped[str] = mapped_column(String(320))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    encrypted_token: Mapped[str] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(255))


class Workspace(TimestampMixin, IdMixin, Base):
    """Workspace — the top-level org/billing boundary (spec §151, inverted by
    migration fe2026120313).

    A workspace CONTAINS accounts (members, via ``workspace_memberships``),
    stores (``tenants.workspace_id`` — a workspace may own many), branches and
    channels. One user can belong to several workspaces.

    ``tenant_id`` is the LEGACY link: the tenant this workspace was born
    inside, kept so existing tenant-scoped reads keep working. It is NULL
    for a standalone workspace (created without a tenant; stores attach
    later), and it must never be read as "the workspace belongs to this
    tenant and no other" — ``resolve_scope`` accepts a workspace whose
    tenant link is NULL, or whose store is this tenant.
    """

    __tablename__ = "workspaces"

    # uuid7 PK default — spec §142: ALL new tables use time-sortable ids
    # (overrides IdMixin's uuid4 default, which only predates that decision).
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    #: The account that owns this workspace (fe2026120313). NULL on rows
    #: written before the backfill, and on workspaces owned by no one person.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255))
    slug: Mapped[str] = mapped_column(String(63))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    __table_args__ = (UniqueConstraint("tenant_id", "slug", name="uq_workspaces_tenant_slug"),)


class Location(TimestampMixin, IdMixin, Base):
    """Location — a branch/outlet within a workspace (spec §151).

    code is unique per (tenant, workspace); NULL code rows are unconstrained
    (PG unique ignores NULLs) — they are locations without a business code.
    """

    __tablename__ = "locations"

    # uuid7 PK default — spec §142 (see Workspace).
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        index=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255))
    code: Mapped[str | None] = mapped_column(String(31))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # The branch's own week: {"mon": {"open": "09:00", "close": "22:00"}, ...} with
    # "closed": true for a day it does not trade. NULL means the branch follows the
    # store's published hours, which is what a single-branch shop should keep.
    hours: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "workspace_id",
            "code",
            name="uq_locations_tenant_workspace_code",
        ),
    )


class UserLocationAccess(AppendOnlyCreatedAtMixin, Base):
    """Grants a user access to a location, with optional role override (§151).

    Global table like tenant_users (no tenant_id of its own): tenancy resolves
    through the location row and RLS keys on app.user_id (location_access
    policy), so a member only reaches locations they were granted.
    """

    __tablename__ = "user_location_access"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("locations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role_override: Mapped[str | None] = mapped_column(String(63))
    granted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class AccountClosureRequest(TimestampMixin, Base):
    """A person's request to close their account, or to erase their data.

    A request, never a deletion: other people's shops reference this account, so
    the platform decides (rejected / completed) after the person has handed over
    what they own. ``mode`` says which they asked for — ``close`` stops the
    account while keeping the rows the shops still need, ``delete`` erases the
    personal data as well.

    Global table (no ``tenant_id``), self-scoped by RLS on ``app.user_id``.
    """

    __tablename__ = "account_closure_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(12), server_default="pending", nullable=False)
    # When the grace period runs out. Until then the request can be cancelled;
    # after it, the scheduled sweep executes it. Null on rows written before the
    # grace period existed, which the sweep treats as due.
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    __table_args__ = (Index("ix_account_closure_requests_user", "user_id", "created_at"),)


class Team(TimestampMixin, Base):
    """A named grouping of teammates inside one tenant.

    A team groups, it never grants: permissions still come from the role and the
    location grants, so joining "فريق المخزن" changes nothing a person can do.
    ``uq_teams_tenant_name`` keeps one name per tenant so a picker stays usable.
    """

    __tablename__ = "teams"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(512))


class TeamMember(Base):
    """Membership of a person in a team. Carries no role: a team grants nothing."""

    __tablename__ = "team_members"

    team_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Denormalised so the RLS policy is a plain tenant comparison rather than a
    # reach-through to teams on every row.
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

"""Brand Marketing workspace persistence (migrations fe2026121207,
fe2026121402 chat threads).

Brand profile (what activation learned about the shop/page), week plans
and their items, the assistant Control API event log, and marketing chat
threads/messages. Tenant-scoped, FORCE RLS. Writers sit behind
MARKETING_BRAND_WORKSPACE (default off).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    AppendOnlyCreatedAtMixin,
    IdMixin,
    TenantMixin,
    TimestampMixin,
    WorkspaceScopeMixin,
)

_JSON = JSONB().with_variant(JSON(), "sqlite")


class MarketingBrandProfile(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "marketing_brand_profiles"

    # inactive | activating | active | paused
    status: Mapped[str] = mapped_column(String(15), server_default="inactive", nullable=False)
    store_name: Mapped[str | None] = mapped_column(String(255))
    # What activation collected: catalog summary, readiness counts, page
    # accounts seen, tone notes from the brain. Facts, not instructions.
    profile: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)
    autonomy_level: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("tenant_id", "workspace_id", name="uq_marketing_brand_profiles_tenant_ws"),
        CheckConstraint(
            "status IN ('inactive', 'activating', 'active', 'paused')",
            name="ck_marketing_brand_profiles_status",
        ),
    )


class MarketingWeekPlan(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "marketing_week_plans"

    week_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # draft | in_review | approved | rejected | superseded
    status: Mapped[str] = mapped_column(String(15), server_default="in_review", nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(200))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_marketing_week_plans_tenant_week", "tenant_id", "week_start"),
        CheckConstraint(
            "status IN ('draft', 'in_review', 'approved', 'rejected', 'superseded')",
            name="ck_marketing_week_plans_status",
        ),
    )


class MarketingPlanItem(TenantMixin, TimestampMixin, IdMixin, Base):
    __tablename__ = "marketing_plan_items"

    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketing_week_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Studio spec this item will publish (author-facing spec_id), if drafted.
    spec_id: Mapped[str | None] = mapped_column(String(127), index=True)
    product_id: Mapped[str | None] = mapped_column(String(127))
    channel: Mapped[str] = mapped_column(String(31), nullable=False)
    account_id: Mapped[str | None] = mapped_column(String(127))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # planned | approved | rejected | scheduled | published | cancelled | blocked
    status: Mapped[str] = mapped_column(String(15), server_default="planned", nullable=False)
    publish_record_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_marketing_plan_items_tenant_when", "tenant_id", "scheduled_at"),
        CheckConstraint(
            "status IN ('planned', 'approved', 'rejected', 'scheduled', "
            "'published', 'cancelled', 'blocked')",
            name="ck_marketing_plan_items_status",
        ),
    )


class MarketingControlEvent(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """Append-only log of Control API + workspace decisions.

    The assistant may see/request/pause/cancel/postpone; it may never
    approve, publish, or raise autonomy — refused attempts are logged too.
    """

    __tablename__ = "marketing_control_events"

    actor_kind: Mapped[str] = mapped_column(String(15), nullable=False)  # merchant|assistant|system
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    action: Mapped[str] = mapped_column(String(63), nullable=False)
    target_ref: Mapped[str | None] = mapped_column(String(200))
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)


class MarketingChatThread(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One merchant conversation with the Brand Marketing agent.

    Deliberately NOT ``ai_chat_threads``: the marketing chat has its own
    brain, tools and capability boundary (it can never approve, publish,
    schedule, raise autonomy or link accounts), so its threads never mix
    with the sales assistant's. Private to its creator inside the tenant,
    mirroring the sales-chat pattern. ``client_key`` makes a retried
    "new conversation" return the same thread instead of a duplicate.
    """

    __tablename__ = "marketing_chat_threads"

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(200), server_default="", nullable=False)
    # auto = derived from the first merchant message; manual = renamed.
    title_source: Mapped[str] = mapped_column(String(15), server_default="auto", nullable=False)
    # active | archived
    status: Mapped[str] = mapped_column(String(15), server_default="active", nullable=False)
    # Last structured screen context the merchant attached (screen/selected
    # as resolved server-side at send time); display state, never authority.
    context: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)
    client_key: Mapped[str | None] = mapped_column(String(128))
    message_count: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_message_preview: Mapped[str | None] = mapped_column(String(280))

    __table_args__ = (
        Index(
            "ix_marketing_chat_threads_tenant_user_recent",
            "tenant_id",
            "created_by_user_id",
            "status",
            "last_message_at",
        ),
        Index(
            "uq_marketing_chat_threads_client_key",
            "tenant_id",
            "created_by_user_id",
            "client_key",
            unique=True,
            postgresql_where=text("client_key IS NOT NULL"),
            sqlite_where=text("client_key IS NOT NULL"),
        ),
        CheckConstraint(
            "status IN ('active', 'archived')",
            name="ck_marketing_chat_threads_status",
        ),
        CheckConstraint(
            "title_source IN ('auto', 'manual')",
            name="ck_marketing_chat_threads_title_source",
        ),
    )


class MarketingChatMessage(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    __tablename__ = "marketing_chat_messages"

    # NULL only for pre-thread legacy rows (one-shot chat before
    # fe2026121402); every new turn belongs to a thread.
    thread_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketing_chat_threads.id", ondelete="CASCADE"),
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Per-thread order, allocated under the thread row lock at send time.
    sequence_no: Mapped[int | None] = mapped_column(Integer)
    # Merchant turn retry key: a replay returns the stored pair, it never
    # re-runs the brain. The assistant row carries the same key + role.
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(15), nullable=False)  # merchant|assistant|system
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # completed | failed (brain error; body is the honest failure notice,
    # never a fabricated reply)
    status: Mapped[str] = mapped_column(String(15), server_default="completed", nullable=False)
    # Structured cards exactly as returned to the merchant (decision /
    # clarification / status / refusal ...), persisted so reopening the
    # thread re-renders the same gate, not a reconstructed guess.
    cards: Mapped[list[Any]] = mapped_column(_JSON, server_default="[]", nullable=False)
    # Resolved screen context for this turn (screen/selected), if any.
    context: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)
    # Model provenance for assistant replies (role/model/request id), no prompts.
    provenance: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)

    __table_args__ = (
        Index(
            "uq_marketing_chat_messages_thread_seq",
            "tenant_id",
            "thread_id",
            "sequence_no",
            unique=True,
            postgresql_where=text("thread_id IS NOT NULL AND sequence_no IS NOT NULL"),
            sqlite_where=text("thread_id IS NOT NULL AND sequence_no IS NOT NULL"),
        ),
        Index(
            "uq_marketing_chat_messages_thread_key",
            "tenant_id",
            "thread_id",
            "idempotency_key",
            "role",
            unique=True,
            postgresql_where=text("thread_id IS NOT NULL AND idempotency_key IS NOT NULL"),
            sqlite_where=text("thread_id IS NOT NULL AND idempotency_key IS NOT NULL"),
        ),
        Index(
            "ix_marketing_chat_messages_thread_seq",
            "thread_id",
            "sequence_no",
        ),
        CheckConstraint(
            "status IN ('completed', 'failed')",
            name="ck_marketing_chat_messages_status",
        ),
    )

"""FIHRIST v2 Phase 11A: L2 draft-review audit vocabulary + L2 guard.

The draft-review surface (kernel/draft_review.py) records review-mark
and dismiss as append-only ``ai_kernel_audit_events`` rows
(``draft_reviewed`` / ``draft_dismissed``) -- the audit row is both
the trail and the review state, so no new table is needed and the
existing offboarding-manifest entry already covers it. That needs
the ``event`` CHECK constraint widened with the two values; the ORM
vocabulary in kernel/models.py and the store vocabulary in
kernel/db_request_stores.py carry the same list (migrations never
import app code).

Dismiss moves the plan to the new terminal ``dismissed`` status
(distinct from ``rejected``: no approval was requested or refused).
``ai_plans.status`` has no CHECK today, so this migration adds one
pinning the PlanStatus vocabulary, plus the S1 guard the service
layer already enforces, now at the DB layer too: an L2 plan can
never be ``approved`` -- review is not approval and no later path
may mint retroactive consent for a draft.

No new table, no data change, nothing executes behind this: every v2
flag still defaults off. Downgrade restores the Phase-8 audit
vocabulary and drops the plan checks (rows carrying draft_* events
or dismissed status would then violate/be orphaned -- downgrade is
only safe before the draft-review flag is ever turned on, the honest
constraint of an append-only audit trail).

Revision ID: fe2026121202
Revises: fe2026121201
Create Date: 2026-12-12
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026121202"
down_revision: str | None = "fe2026121201"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PHASE8_EVENTS = (
    "parked",
    "approved",
    "rejected",
    "expired",
    "superseded",
    "reapproval_required",
    "shadow_recorded",
    "shadow_compared",
    "unknown",
    "probe",
    "execution_queued",
    "execution_refused",
    "execution_submitted",
    "execution_confirmed",
    "execution_failed",
    "execution_unknown",
    "execution_probe",
)
_DRAFT_EVENTS = ("draft_reviewed", "draft_dismissed")
_PLAN_STATUSES = (
    "prepared",
    "approved",
    "rejected",
    "expired",
    "superseded",
    "dismissed",
)


def _set_event_check(events: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{event}'" for event in events)
    op.execute(
        "ALTER TABLE public.ai_kernel_audit_events "
        "DROP CONSTRAINT IF EXISTS ck_ai_kernel_audit_events_event"
    )
    op.execute(
        "ALTER TABLE public.ai_kernel_audit_events "
        f"ADD CONSTRAINT ck_ai_kernel_audit_events_event CHECK (event IN ({allowed}))"
    )


def upgrade() -> None:
    _set_event_check(_PHASE8_EVENTS + _DRAFT_EVENTS)
    allowed = ", ".join(f"'{status}'" for status in _PLAN_STATUSES)
    op.execute("ALTER TABLE public.ai_plans DROP CONSTRAINT IF EXISTS ck_ai_plans_status")
    op.execute(
        "ALTER TABLE public.ai_plans "
        f"ADD CONSTRAINT ck_ai_plans_status CHECK (status IN ({allowed}))"
    )
    op.execute(
        "ALTER TABLE public.ai_plans DROP CONSTRAINT IF EXISTS ck_ai_plans_l2_never_approved"
    )
    op.execute(
        "ALTER TABLE public.ai_plans "
        "ADD CONSTRAINT ck_ai_plans_l2_never_approved "
        "CHECK (NOT (risk = 'L2_DRAFT' AND status = 'approved'))"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE public.ai_plans DROP CONSTRAINT IF EXISTS ck_ai_plans_l2_never_approved"
    )
    op.execute("ALTER TABLE public.ai_plans DROP CONSTRAINT IF EXISTS ck_ai_plans_status")
    _set_event_check(_PHASE8_EVENTS)

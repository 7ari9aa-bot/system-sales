"""FIHRIST v2 Phase 8: execution events in the kernel audit vocabulary.

The L3 settings executor core (kernel/executor_core.py) audits its
lifecycle -- queued / refused / submitted / confirmed / failed /
unknown / probe -- into the existing append-only
``ai_kernel_audit_events`` table, in the same transaction as the
effect. That needs the ``event`` CHECK constraint widened with the
seven ``execution_*`` values; the ORM vocabulary in kernel/models.py
and the store vocabulary in kernel/db_request_stores.py carry the
same list (migrations never import app code).

No new table, no data change, nothing executes behind this: every v2
flag still defaults off. Downgrade restores the Phase-6 vocabulary
(rows carrying execution_* events would then violate the check --
downgrade is only safe before the executor flag is ever turned on,
which is the honest constraint of an append-only audit trail).

Revision ID: fe2026121201
Revises: fe2026121105
Create Date: 2026-12-12
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026121201"
down_revision: str | None = "fe2026121105"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PHASE6_EVENTS = (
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
)
_EXECUTION_EVENTS = (
    "execution_queued",
    "execution_refused",
    "execution_submitted",
    "execution_confirmed",
    "execution_failed",
    "execution_unknown",
    "execution_probe",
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
    _set_event_check(_PHASE6_EVENTS + _EXECUTION_EVENTS)


def downgrade() -> None:
    _set_event_check(_PHASE6_EVENTS)

"""The security-notice queue gets the canonical tenant policy.

``fe2026120308`` gave ``security_notices`` a hand-named SELECT policy, and the boot reconciler
(invariant 13) refuses to start a pod whose tenant table lacks the canonical ``tenant_isolation``
policy — so every new pod exited with code 3 while the old one kept serving. The queue does not
need a bespoke name: writes go through the SECURITY DEFINER function, and the app role only ever
reads under a bound tenant. The policy is replaced with the canonical one (USING + WITH CHECK),
which also closes the write side the old SELECT-only policy left open.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120309"
down_revision: str | None = "fe2026120308"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("DROP POLICY IF EXISTS security_notice_tenant_read ON public.security_notices")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.security_notices
            USING (tenant_id = {_GUARD})
            WITH CHECK (tenant_id = {_GUARD})"""
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.security_notices")
    op.execute(
        f"""CREATE POLICY security_notice_tenant_read ON public.security_notices
            FOR SELECT USING (tenant_id IS NOT NULL AND tenant_id = {_GUARD})"""
    )

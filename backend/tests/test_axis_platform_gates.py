"""Axis-platform audit: gates and seat reservation that were missing.

- GET /platform/diagnostics + POST /platform/diagnostics/remediate ran on
  tenancy alone; the report carries global outbox/DLQ counts and the
  migration head, and remediation writes the GLOBAL outbox table.
- Authority grant/lease/budget reads and the DR restore-job read ran on
  tenancy alone while their writes needed settings:write.
- Diagnostics referenced OutboxEvent.updated_at, a column the table does
  not have: the stuck check always degraded and remediation always 500'd.
- Seat usage counted members only, so pending invitations never reserved
  a seat and acceptance could land past the plan limit unchecked.
- Impersonation redeem did not re-check the platform-admin refusal mint
  applies (F9), despite claiming every guard re-runs.

Route-gate cases are DB-free (dependency-tree walk, same pattern as
test_billing_gates.py); the seat case drives the real query.
"""

from __future__ import annotations

import inspect
import uuid
from datetime import UTC, datetime, timedelta

from app.modules.authority.router import router as authority_router
from app.modules.billing.services.subscriptions import BillingService
from app.modules.platform import diagnostics as diag
from app.modules.platform import impersonation
from app.modules.platform.router import router as platform_router


def _permission_codes(routes, path: str, method: str) -> set[str]:
    for route in routes:
        if route.path == path and method in route.methods:
            codes: set[str] = set()
            stack = list(route.dependant.dependencies)
            while stack:
                dependant = stack.pop()
                code = getattr(dependant.call, "code", None)
                if code:
                    codes.add(code)
                stack.extend(dependant.dependencies)
            return codes
    raise AssertionError(f"{method} {path} is not routed")


def test_diagnostics_is_platform_admin_plane_not_tenant_rbac() -> None:
    # Global report/remediation: tenant settings:* must not open it.
    from app.modules.platform.routers import health

    assert "_require_platform_admin(ctx)" in inspect.getsource(health.system_diagnostics)
    assert "_require_platform_admin(ctx)" in inspect.getsource(health.remediate_system_issues)
    assert _permission_codes(platform_router.routes, "/platform/diagnostics", "GET") == set()


def test_restore_job_read_needs_settings_read() -> None:
    assert _permission_codes(
        platform_router.routes, "/platform/tenant-restores/{job_id}", "GET"
    ) == {"settings:read"}


def test_authority_reads_need_settings_read() -> None:
    for path in (
        "/authority/grants",
        "/authority/grants/{grant_id}",
        "/authority/leases",
        "/authority/budgets",
        "/authority/budgets/{budget_id}",
    ):
        assert _permission_codes(authority_router.routes, path, "GET") == {"settings:read"}, path


def test_diagnostics_never_references_a_column_outbox_does_not_have() -> None:
    source = inspect.getsource(diag)
    assert "OutboxEvent.updated_at" not in source
    from app.modules.platform.routers import health, owner

    assert "OutboxEvent.updated_at" not in inspect.getsource(health)
    assert "POOL_DLQ_STREAMS" in inspect.getsource(owner)
    # The reclaim must walk past rows a live relay holds claimed.
    assert "skip_locked=True" in inspect.getsource(diag.SystemDiagnosticsService.auto_remediate)


def test_impersonation_redeem_rechecks_platform_admin() -> None:
    source = inspect.getsource(impersonation.confirm_impersonation_ticket)
    assert "is_platform_admin" in source


async def test_pending_invitation_reserves_a_seat(db, tenant_ctx) -> None:
    """used max_users = members + pending unexpired invitations."""
    from sqlalchemy import text

    before = await BillingService.used_this_period(db, tenant_ctx.tenant_id, "max_users")
    await db.execute(
        text(
            "INSERT INTO invitations (id, tenant_id, email, token, status, expires_at) "
            "VALUES (:id, :tenant_id, :email, :token, 'pending', :expires_at)"
        ),
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_ctx.tenant_id,
            "email": "seat-reserve@example.com",
            "token": uuid.uuid4().hex,
            "expires_at": datetime.now(UTC) + timedelta(days=1),
        },
    )
    await db.flush()
    after = await BillingService.used_this_period(db, tenant_ctx.tenant_id, "max_users")
    assert after == before + 1

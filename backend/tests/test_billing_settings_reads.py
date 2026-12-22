"""Section 19's read models: the plan, the metering and the invoices.

The Settings Center's plan pages must not compute a number the billing module would
compute differently. Two of these reads exist because the page had no honest way to answer
its own question:

* ``GET /billing/subscription`` carried only a status and a date, so "which plan am I on and
  what does it cost" had no answer even though ``subscriptions.plan_id`` was right there.
* ``GET /billing/usage/summary`` reports usage through ``used_this_period`` — the same call
  the entitlement gate refuses on — instead of summing the table in the page. A seat count
  is a live row count, not a period accumulator, and only that method knows the difference.

The invoice list is bounded and validated on the server: ``?limit=-1`` used to be the kind of
parameter SQL happily accepts as "every row".
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.main import create_app
from app.modules.billing.models import Invoice
from app.modules.billing.router import billing_router
from app.modules.billing.services.subscriptions import BillingService
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from tests.test_billing_gates import _permission_codes


def _app_for(db: AsyncSession, tenant_id: uuid.UUID):
    ctx = TenantContext(
        session=db,
        user=AuthedUser(id=uuid.uuid4(), tenant_id=tenant_id, role_code="staff"),
        tenant_id=tenant_id,
        role_code="staff",
        permission_codes=set(),
    )
    app = create_app()

    async def _ctx() -> TenantContext:
        return ctx

    app.dependency_overrides[get_tenant_ctx] = _ctx
    return app


async def _get(app, path: str):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path)


# ------------------------------------------------------- the auto-renew rule --


def test_auto_renew_definition_says_what_the_toggle_does_on_a_trial() -> None:
    """The ``billing.auto_renew`` toggle is the trial's fate, not just a renewal
    switch: off (the default — explicit opt-in only) the trial ends and the
    account locks, on it converts and stays open. The definition's own copy
    must say that, because the Settings Center renders the toggle from this
    definition — a generic \"renews automatically\" next to a panel that says
    \"trial ends, no charge\" is the contradiction the UX pass found."""
    from app.modules.settings.registry import get_definition

    defn = get_definition("billing.auto_renew")
    assert defn.default is False
    for description in (defn.description_en, defn.description_ar):
        lowered = description.lower()
        assert "trial" in lowered or "تجربة" in description
        assert "lock" in lowered or "قفل" in description


# ------------------------------------------------------------------ routing --


def test_the_new_reads_are_open_to_every_member_like_the_old_ones() -> None:
    """A member must be able to see their own bill and their own limits; the gate
    belongs on writes (``billing:write``), not on reading what you already owe."""
    for path in ("/billing/usage/summary", "/billing/invoices"):
        assert _permission_codes(billing_router.routes, path, "GET") == set()


# ------------------------------------------------------------- the plan row --


async def test_the_subscription_carries_its_plan(db: AsyncSession, tenant_ctx) -> None:
    await BillingService.start_trial(db, tenant_ctx.tenant_id, plan_code="starter", days=14)
    await db.flush()

    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/subscription")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "trialing"
    assert body["plan"] is not None
    assert body["plan"]["code"] == "starter"
    # The plan name is the single source of truth: the billing panel and the
    # settings account menu both render this name, never a hardcoded string
    # (the menu used to say "Growth" for this very subscription).
    assert body["plan"]["name"] == "Starter"
    # Money leaves the API as a string: a float would round a Numeric column on the way out.
    assert isinstance(body["plan"]["price"], str)
    # cancel_at_period_end returned with the Polar payment path
    # (2026-12-22): the provider webhook writes it when a shop schedules
    # cancellation, and the plans page renders it. A trial never has one.
    assert body["cancel_at_period_end"] is False
    # No provider configured in tests: nothing is sellable online and the
    # plans page must keep its contact-sales request.
    assert body["payment"]["sellable_plan_codes"] == []
    # The renewal the plan panel renders: the tenant's billing.auto_renew
    # preference, and only an EXPLICIT choice counts. A tenant that never
    # touched the toggle has no stored row, and a trial with no stored
    # choice must not read as auto-renewing — the trial-expiry sweep locks
    # exactly that tenant, so the API saying True here was the lie the
    # billing page's "trial ends — no auto-charge" row was papering over.
    assert body["auto_renew"] is False
    # Plan-gated navigation reads the same entitlement set as the backend
    # gate: starter does not include Brand Marketing, and the lowest plan
    # that opens it is named for the lock badge.
    assert "growth.marketing" not in body["entitled_applications"]
    assert body["application_plans"]["growth.marketing"]["code"] == "business"


async def test_an_explicit_auto_renew_choice_is_what_the_subscription_reports(
    db: AsyncSession, tenant_ctx
) -> None:
    """A stored billing.auto_renew row is the preference; the registry
    default must never stand in for it (see the test above)."""
    from app.modules.settings.models import TenantSetting

    await BillingService.start_trial(db, tenant_ctx.tenant_id, plan_code="starter", days=14)
    await db.flush()

    for stored, expected in ((True, True), (False, False)):
        await db.execute(
            TenantSetting.__table__.delete().where(
                TenantSetting.tenant_id == tenant_ctx.tenant_id,
                TenantSetting.key == "billing.auto_renew",
            )
        )
        db.add(
            TenantSetting(
                tenant_id=tenant_ctx.tenant_id,
                key="billing.auto_renew",
                scope="tenant",
                scope_id=None,
                value={"v": stored},
            )
        )
        await db.flush()

        response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/subscription")

        assert response.status_code == 200, response.text
        assert response.json()["auto_renew"] is expected


async def test_no_subscription_is_still_an_answer_not_an_error(
    db: AsyncSession, tenant_ctx
) -> None:
    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/subscription")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "none"
    assert body["entitled_applications"] == []
    assert body["application_plans"]["growth.marketing"]["code"] == "business"


# --------------------------------------------------------------- the meters --


async def test_usage_summary_reports_the_gates_own_numbers(db: AsyncSession, tenant_ctx) -> None:
    await BillingService.start_trial(db, tenant_ctx.tenant_id, plan_code="starter", days=14)
    await BillingService.record_usage(
        db, tenant_ctx.tenant_id, feature="ai_tokens", quantity=Decimal("12.00")
    )
    await db.flush()

    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/usage/summary")

    assert response.status_code == 200, response.text
    rows = {row["feature"]: row for row in response.json()["items"]}
    assert "ai_tokens" in rows, "a metered feature with usage must be listed"
    expected = await BillingService.used_this_period(db, tenant_ctx.tenant_id, "ai_tokens")
    assert rows["ai_tokens"]["used"] == expected


async def test_a_seat_limit_is_counted_from_live_rows(db: AsyncSession, tenant_ctx) -> None:
    """``max_users`` is a live count of ``tenant_users``, never a period accumulator.

    The tenant fixture creates exactly one owner, so a summary that summed usage rows
    instead of counting seats would report 0 here — the bug this pins.
    """
    await BillingService.start_trial(db, tenant_ctx.tenant_id, plan_code="starter", days=14)
    await db.flush()

    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/usage/summary")

    rows = {row["feature"]: row for row in response.json()["items"]}
    assert "max_users" in rows, "a seat limit must be listed, not silently absent"
    assert rows["max_users"]["used"] == 1


async def test_no_subscription_means_no_limits_rather_than_zero_limits(
    db: AsyncSession, tenant_ctx
) -> None:
    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/usage/summary")

    assert response.status_code == 200
    assert response.json() == {"items": []}


# -------------------------------------------------------------- the invoices --


async def _invoice(db: AsyncSession, tenant_id: uuid.UUID, number: str, **kwargs) -> Invoice:
    row = Invoice(
        tenant_id=tenant_id,
        number=number,
        status=kwargs.pop("status", "open"),
        total=kwargs.pop("total", 100),
        currency="EGP",
        issued_at=datetime.now(UTC),
        **kwargs,
    )
    db.add(row)
    await db.flush()
    return row


async def test_invoices_are_listed_newest_first_with_their_money_as_strings(
    db: AsyncSession, tenant_ctx
) -> None:
    await _invoice(db, tenant_ctx.tenant_id, "INV-OLD")
    await _invoice(db, tenant_ctx.tenant_id, "INV-NEW")

    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/invoices")

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [row["number"] for row in items][:2] == ["INV-NEW", "INV-OLD"]
    assert isinstance(items[0]["total"], str)


async def test_another_tenants_invoice_is_not_listed(
    db: AsyncSession, make_tenant, tenant_ctx
) -> None:
    # A real tenant row, not a random uuid: `invoices.tenant_id` is a foreign key, so a made-up
    # id fails the insert before RLS is ever consulted and the test proves nothing.
    other = await make_tenant(slug=f"t-{uuid.uuid4().hex[:10]}", name="Other Tenant")
    # invoices are tenant-isolated, so the other tenant's row must be written while bound
    # to that tenant; writing it under our own GUC is refused by RLS, not by the endpoint.
    await bind_tenant(db, other.id)
    await db.execute(
        Invoice.__table__.insert().values(
            id=uuid.uuid4(),
            tenant_id=other.id,
            number="INV-THEIRS",
            status="open",
            subtotal=0,
            tax=0,
            total=50,
            currency="EGP",
            extra={},
        )
    )
    await bind_tenant(db, tenant_ctx.tenant_id)
    await _invoice(db, tenant_ctx.tenant_id, "INV-OURS")

    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/invoices")

    numbers = [row["number"] for row in response.json()["items"]]
    assert "INV-OURS" in numbers
    assert "INV-THEIRS" not in numbers


async def test_a_nonsense_page_is_refused_instead_of_silently_ignored(
    db: AsyncSession, tenant_ctx
) -> None:
    app = _app_for(db, tenant_ctx.tenant_id)
    for query in ("limit=0", "limit=1000", "offset=-1"):
        response = await _get(app, f"/api/v1/billing/invoices?{query}")
        assert response.status_code == 400, query
        assert response.json()["error"]["code"] == "validation_error"


async def test_a_closed_period_snapshot_appears_as_an_invoice(db: AsyncSession, tenant_ctx) -> None:
    await _invoice(
        db,
        tenant_ctx.tenant_id,
        "INV-SNAPSHOT",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 11, 1),
    )

    response = await _get(_app_for(db, tenant_ctx.tenant_id), "/api/v1/billing/invoices")

    row = next(r for r in response.json()["items"] if r["number"] == "INV-SNAPSHOT")
    assert row["period_start"] == "2026-10-01"
    assert row["period_end"] == "2026-11-01"

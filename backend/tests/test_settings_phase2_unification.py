"""Phase 2 editor unification (settings map §5.1 Phase 1).

D5 — ONE dialect: the customer agent's text replies used the registry key
``customer_agent.dialect`` (tenant_settings) while voice, the sales-intelligence
agent and the workspace screen used the ``tenants.dialect`` column — two
controls, two storages, two choice sets, and an owner who set the dialect in
one place changed only half the assistant. The registry key is gone; the hook
reads the tenant column (resolved the same way every other reader does).

D23 — ONE currency: the workspace PUT wrote ``tenants.currency`` (the trading
currency every money reader uses) while the registry key ``billing.currency``
wrote a tenant_settings row read only by the trial-expiry sweep — two
"currency" values that could drift, with different change rules. The registry
key is gone; the sweep reads the tenant column.

D2 — ``reports.managers_see_profit`` finally has a registry-driven editor: its
home moves from ``team/matrix`` (a hand-built read-only page that never renders
registry fields) to ``analytics/reports``.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.settings.models import TenantSetting
from app.modules.settings.registry import get_definition


class TestDuplicateKeysAreGone:
    """The registry no longer carries the two duplicate keys."""

    def test_customer_agent_dialect_key_is_gone(self) -> None:
        with pytest.raises(KeyError):
            get_definition("customer_agent.dialect")

    def test_billing_currency_key_is_gone(self) -> None:
        with pytest.raises(KeyError):
            get_definition("billing.currency")

    def test_the_sibling_keys_survive(self) -> None:
        # Seven customer-agent keys remain (the dialect was the eighth); the
        # billing domain keeps auto_renew and notify_before_renewal_days.
        assert get_definition("customer_agent.enabled").key == "customer_agent.enabled"
        assert get_definition("customer_agent.formality").key == "customer_agent.formality"
        assert get_definition("billing.auto_renew").key == "billing.auto_renew"
        assert (
            get_definition("billing.notify_before_renewal_days").key
            == "billing.notify_before_renewal_days"
        )


class TestReportsKeyHasACentralEditor:
    def test_home_is_the_registry_driven_reports_page(self) -> None:
        assert get_definition("reports.managers_see_profit").home == (
            "analytics",
            "reports",
        )


@pytest.mark.asyncio
class TestCustomerAgentReadsTheTenantDialect:
    """The hook resolves the dialect from the tenant row, not the registry."""

    async def test_stored_choice_wins(self, db: AsyncSession, tenant_ctx) -> None:
        from app.modules.ai.hooks import resolve_tenant_dialect
        from app.modules.identity.models import Tenant

        tenant = (
            await db.execute(sa.select(Tenant).where(Tenant.id == tenant_ctx.tenant_id))
        ).scalar_one()
        tenant.dialect = "gulf"
        tenant.currency = "EGP"
        await db.flush()
        assert await resolve_tenant_dialect(db, tenant_ctx.tenant_id) == "gulf"

    async def test_unset_falls_back_to_the_currency(
        self, db: AsyncSession, tenant_ctx
    ) -> None:
        from app.modules.ai.hooks import resolve_tenant_dialect
        from app.modules.identity.models import Tenant

        tenant = (
            await db.execute(sa.select(Tenant).where(Tenant.id == tenant_ctx.tenant_id))
        ).scalar_one()
        tenant.dialect = None
        tenant.currency = "SAR"
        await db.flush()
        assert await resolve_tenant_dialect(db, tenant_ctx.tenant_id) == "gulf"

    async def test_unset_and_unmapped_currency_is_neutral(
        self, db: AsyncSession, tenant_ctx
    ) -> None:
        from app.modules.ai.hooks import resolve_tenant_dialect
        from app.modules.identity.models import Tenant

        tenant = (
            await db.execute(sa.select(Tenant).where(Tenant.id == tenant_ctx.tenant_id))
        ).scalar_one()
        tenant.dialect = None
        tenant.currency = "USD"
        await db.flush()
        assert await resolve_tenant_dialect(db, tenant_ctx.tenant_id) == "msa"

    async def test_maghrebi_is_a_real_answer_now(
        self, db: AsyncSession, tenant_ctx
    ) -> None:
        # The registry key never offered maghrebi; the tenant column does, and
        # the customer agent must honour it like every other reader.
        from app.modules.ai.hooks import resolve_tenant_dialect
        from app.modules.identity.models import Tenant

        tenant = (
            await db.execute(sa.select(Tenant).where(Tenant.id == tenant_ctx.tenant_id))
        ).scalar_one()
        tenant.dialect = "maghrebi"
        tenant.currency = "EGP"
        await db.flush()
        assert await resolve_tenant_dialect(db, tenant_ctx.tenant_id) == "maghrebi"


@pytest.mark.asyncio
class TestTrialExpiryReadsTheTenantCurrency:
    """The sweep's currency is the tenant's trading currency, not a stale row."""

    async def _set_currency(
        self, db: AsyncSession, tenant_id, currency: str
    ) -> None:
        from app.modules.identity.models import Tenant

        tenant = (
            await db.execute(sa.select(Tenant).where(Tenant.id == tenant_id))
        ).scalar_one()
        tenant.currency = currency
        await db.flush()

    async def test_tenant_currency_wins_over_a_stale_registry_row(
        self, db: AsyncSession, tenant_ctx
    ) -> None:
        from app.modules.billing.services.trial_expiry import _tenant_billing_config

        await self._set_currency(db, tenant_ctx.tenant_id, "SAR")
        # A leftover billing.currency row from before the unification must not
        # steer the sweep any more.
        db.add(
            TenantSetting(
                tenant_id=tenant_ctx.tenant_id,
                key="billing.currency",
                scope="tenant",
                scope_id=None,
                value={"v": "EGP"},
            )
        )
        await db.flush()
        config = await _tenant_billing_config(db, tenant_ctx.tenant_id)
        assert config["currency"] == "SAR"

    async def test_notify_days_still_come_from_the_registry(
        self, db: AsyncSession, tenant_ctx
    ) -> None:
        from app.modules.billing.services.trial_expiry import _tenant_billing_config

        db.add(
            TenantSetting(
                tenant_id=tenant_ctx.tenant_id,
                key="billing.notify_before_renewal_days",
                scope="tenant",
                scope_id=None,
                value={"v": 3},
            )
        )
        await db.flush()
        config = await _tenant_billing_config(db, tenant_ctx.tenant_id)
        assert config["notify_before_renewal_days"] == 3
        assert config["currency"] == "EGP"

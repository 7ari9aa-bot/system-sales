"""§172 erasure reaches the subject it was asked about (M2 fallout).

``CustomerService.get`` refuses dead rows since M2 — correct for every caller
that trades with a customer, wrong for the eraser: a merged-away or already
tombstoned row is precisely the row a data-subject request is about.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.customers.models import Customer
from app.modules.customers.service import CustomerService, IdentityMergeService
from app.modules.identity.deps import TenantContext
from app.modules.privacy.service import DeletionService


async def _two_customers(db: AsyncSession, tenant_id: uuid.UUID):
    a = await CustomerService.get_or_create_by_identity(
        db, tenant_id, channel="whatsapp", external_id="e-1", name="Subject A"
    )
    b = await CustomerService.get_or_create_by_identity(
        db, tenant_id, channel="whatsapp", external_id="e-2", name="Subject B"
    )
    return a, b


async def test_a_merged_away_subject_is_still_erased(
    db: AsyncSession, tenant_ctx: TenantContext
) -> None:
    """The merge redirect must not park an erasure request open forever."""
    a, b = await _two_customers(db, tenant_ctx.tenant_id)
    await IdentityMergeService.merge(
        db,
        tenant_ctx.tenant_id,
        canonical_customer_id=a.id,
        merged_away_customer_id=b.id,
        performed_by_user_id=tenant_ctx.user.id,
    )

    report = await DeletionService.propagate_customer_deletion(
        db, tenant_ctx.tenant_id, b.id, reason="data_subject_request"
    )

    steps = {step["step"] for step in report["steps"]}
    assert "domain_tombstone" in steps
    # Reading the column directly: the row is dead on purpose, so no accessor
    # in this test may be the thing that decides whether the erase happened.
    tombstoned = await db.scalar(select(Customer.deleted_at).where(Customer.id == b.id))
    assert tombstoned is not None


async def test_erasing_a_live_subject_still_works(
    db: AsyncSession, tenant_ctx: TenantContext
) -> None:
    _a, b = await _two_customers(db, tenant_ctx.tenant_id)
    report = await DeletionService.propagate_customer_deletion(
        db, tenant_ctx.tenant_id, b.id, reason="data_subject_request"
    )
    assert {"domain_tombstone", "memories_deleted"} <= {step["step"] for step in report["steps"]}


async def test_erasure_destroys_the_identifying_columns(
    db: AsyncSession, tenant_ctx: TenantContext
) -> None:
    """F-M-301: a "delete my data" answer must actually destroy the data.

    The tombstone hides the row from the app, but the columns that identify a
    person — name, phone, email, the channel handle — and the addresses and
    notes written about them stay readable to every `customers:read` holder and
    keep feeding search and segments. The report returned to the merchant is
    the audit proof, so it must name each step it took.
    """
    from sqlalchemy import text

    from app.modules.customers.models import Address, Note

    tid = tenant_ctx.tenant_id
    c = await CustomerService.get_or_create_by_identity(
        db, tid, channel="whatsapp", external_id="wa-447700900123", name="Nour Hassan"
    )
    c.phone = "447700900123"
    c.email = "nour@example.com"
    c.extra = {"nickname": "Nour"}
    db.add(
        Address(
            tenant_id=tid,
            customer_id=c.id,
            label="home",
            line1="12 Nile Street",
            city="Cairo",
        )
    )
    db.add(Note(tenant_id=tid, customer_id=c.id, body="Deliver to 12 Nile Street, ask for Nour"))
    await db.flush()

    report = await DeletionService.propagate_customer_deletion(
        db, tid, c.id, reason="data_subject_request"
    )

    row = (
        await db.execute(
            text("SELECT name, phone, email, extra FROM customers WHERE id = :c"),
            {"c": c.id},
        )
    ).one()
    assert row.name == "[deleted]"
    assert row.phone is None
    assert row.email is None
    assert row.extra == {}

    async def _count(sql: str) -> int:
        return await db.scalar(text(sql), {"c": c.id})

    assert await _count("SELECT count(*) FROM customer_identities WHERE customer_id = :c") == 0
    assert await _count("SELECT count(*) FROM addresses WHERE customer_id = :c") == 0
    assert await _count("SELECT count(*) FROM notes WHERE customer_id = :c") == 0

    steps = {step["step"]: step for step in report["steps"]}
    assert steps["primary_pii_cleared"]["rows"] == 1
    assert steps["identities_deleted"]["rows"] >= 1
    assert steps["addresses_deleted"]["rows"] == 1
    assert steps["notes_deleted"]["rows"] == 1

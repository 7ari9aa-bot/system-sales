"""S-01/S-02 — a merchant can register a customer, and a phone resolves to ONE row.

Two measured findings from ``docs/shop-sim-selling.md``:

* **S-01 (P1)** — ``POST /customers`` answered **405**. The only way a customer
  row came into being was implicitly, from a till sale carrying
  ``customer_phone``; an owner who wanted a regular in the book (and a credit
  account for them) had no route at all.
* **S-02 (P1)** — after a sale created the customer holding ``01098765432``,
  ``GET /customers?search=01098765432`` returned a DIFFERENT row, and the credit
  account opened next was attached to that one. The search is a substring match
  ordered by ``created_at``: any row whose name happens to carry the digits (or a
  legacy row holding them in another spelling) can outrank the row that actually
  holds the number, and the client takes the first item.

The fix has three halves, each pinned here against PostgreSQL: creation goes
through the same intake as every other write (canonical handles, 409 on a
collision, 400 on an unparseable number), a phone lookup answers exactly one
customer or nothing, and the list ranks the exact phone holder first so a client
that takes ``items[0]`` lands on the right person.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError, ValidationError

CANONICAL = "+201098765432"


async def test_the_merchant_can_register_a_customer(db: AsyncSession, tenant_ctx):
    """S-01: the row exists afterwards, stored canonical like every other intake."""
    tenant_id = tenant_ctx.tenant_id
    customer = await CustomerService.create_customer(
        db, tenant_id, name="  سارة إبراهيم  ", phone="01098765432", locale="ar"
    )
    assert customer.id is not None
    assert customer.name == "سارة إبراهيم"  # trimmed, never blank-padded
    assert customer.phone == CANONICAL  # M12: one canonical value per human
    assert customer.locale == "ar"


async def test_a_second_customer_cannot_take_the_same_number(db: AsyncSession, tenant_ctx):
    """The 409, not a clone: the CSV intake's rule applies to a human write too."""
    tenant_id = tenant_ctx.tenant_id
    await CustomerService.create_customer(db, tenant_id, name="سارة", phone="01098765432")
    with pytest.raises(ConflictError):
        await CustomerService.create_customer(
            db, tenant_id, name="سارة تانية", phone="+20 109 876 5432"
        )


async def test_an_unusable_number_is_refused_not_stored(db: AsyncSession, tenant_ctx):
    """A 400, never a fabricated ``+…`` that would poison the uniqueness key."""
    from app.core.contact_norm import ContactNormalizationError

    with pytest.raises(ContactNormalizationError):
        await CustomerService.create_customer(db, tenant_ctx.tenant_id, name="x", phone="12")


async def test_a_blank_name_is_refused(db: AsyncSession, tenant_ctx):
    with pytest.raises(ValidationError):
        await CustomerService.create_customer(db, tenant_ctx.tenant_id, name="   ")


@pytest.mark.parametrize(
    "typed",
    ["01098765432", "201098765432", "+201098765432", "00201098765432", "0109 876 5432"],
)
async def test_a_phone_resolves_to_the_one_row_that_holds_it(
    db: AsyncSession, tenant_ctx, typed: str
):
    """S-02: every Egyptian spelling of the same number finds the same customer."""
    tenant_id = tenant_ctx.tenant_id
    created = await CustomerService.create_customer(db, tenant_id, name="سارة", phone=CANONICAL)
    found = await CustomerService.find_by_phone(db, tenant_id, typed)
    assert found is not None
    assert found.id == created.id


async def test_an_unknown_phone_is_nothing_not_a_neighbour(db: AsyncSession, tenant_ctx):
    """The lookup answers one row or none — never "close enough"."""
    tenant_id = tenant_ctx.tenant_id
    await CustomerService.create_customer(db, tenant_id, name="سارة", phone=CANONICAL)
    assert await CustomerService.find_by_phone(db, tenant_id, "01000000000") is None
    assert await CustomerService.find_by_phone(db, tenant_id, "") is None


async def test_the_exact_phone_holder_outranks_a_newer_name_match(
    db: AsyncSession, tenant_ctx
):
    """S-02 measured: the right row must be ``items[0]``, not the newest match.

    The decoy's NAME is the digits, and it is created last, so the pre-fix
    ``ORDER BY created_at DESC`` puts it first and a client that opens the credit
    account from ``items[0]`` books the debt on the wrong person. The ranking is
    the whole difference between those two answers.
    """
    tenant_id = tenant_ctx.tenant_id
    holder = await CustomerService.create_customer(
        db, tenant_id, name="سارة إبراهيم", phone="01098765432"
    )
    decoy = await CustomerService.create_customer(db, tenant_id, name="01098765432")
    # The decoy is the NEWER row, so "newest first" alone puts it on top: only
    # the exact-phone ranking can bring the real holder to items[0].
    holder.created_at = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    decoy.created_at = datetime(2026, 12, 3, 10, 5, tzinfo=UTC)
    await db.flush()
    rows = await CustomerService.list_customers(db, tenant_id, search="01098765432")
    ids = [c.id for c in rows]
    assert holder.id in ids and decoy.id in ids  # the fuzzy match is not dropped
    assert ids[0] == holder.id
    # And the lookup the UI should be using cannot pick the decoy at all.
    assert (await CustomerService.find_by_phone(db, tenant_id, "01098765432")).id == holder.id


async def test_a_name_search_keeps_its_old_order(db: AsyncSession, tenant_ctx):
    """The ranking only reorders PHONE-shaped terms; names stay newest-first."""
    tenant_id = tenant_ctx.tenant_id
    first = await CustomerService.create_customer(db, tenant_id, name="أحمد محمود")
    second = await CustomerService.create_customer(db, tenant_id, name="أحمد سيد")
    # Two writes in one transaction share ``now()``, so "newest first" needs the
    # two rows to be created at different instants like real shop entries are.
    first.created_at = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    second.created_at = datetime(2026, 12, 3, 10, 5, tzinfo=UTC)
    await db.flush()
    rows = await CustomerService.list_customers(db, tenant_id, search="أحمد")
    ids = [c.id for c in rows]
    assert ids == [second.id, first.id]


async def test_the_route_exists_and_is_gated(db: AsyncSession):
    """S-01 at the HTTP contract: the two routes are registered, create is 201."""
    from app.modules.customers.router import router as customers_router

    routes = {
        (method, route.path): route
        for route in customers_router.routes
        for method in getattr(route, "methods", set())
    }
    create = routes[("POST", "/customers")]
    lookup = routes[("GET", "/customers/lookup")]
    assert create.status_code == 201
    # FastAPI leaves status_code unset when the route takes the 200 default.
    assert lookup.status_code in (None, 200)
    # /customers/lookup must be declared BEFORE /customers/{customer_id}, or the
    # UUID parameter swallows it and the literal path answers 422.
    order = [getattr(r, "path", "") for r in customers_router.routes]
    assert order.index("/customers/lookup") < order.index("/customers/{customer_id}")
    assert uuid.UUID("00000000-0000-0000-0000-000000000000")  # sanity: uuid import used

"""The ledger can be walked a page at a time, and the route says so.

`InventoryService.list_movements` has always taken `offset`, but `GET
/inventory/movements` never exposed it. Every caller therefore saw exactly one
window — the newest `limit` rows — and the movements screen, which searches and
date-filters what it has already loaded, told a shop past that count that an
older month held no movements at all, while its totals and its CSV export were
computed over the window only.

Two things are pinned here: the service pages without losing or repeating a row,
and the route keeps forwarding `offset` (a page that silently falls back to page
one is the same bug wearing a different hat).
"""

from __future__ import annotations

import inspect
import uuid
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.service import CatalogService
from app.modules.inventory.models import InventoryMovement, Warehouse
from app.modules.inventory.router import list_movements as list_movements_route
from app.modules.inventory.service import InventoryService


async def _variant_with_movements(db: AsyncSession, tenant_id: uuid.UUID, count: int):
    warehouse = Warehouse(
        tenant_id=tenant_id, name="Paging WH", code=f"PG-{uuid.uuid4().hex[:6].upper()}"
    )
    db.add(warehouse)
    await db.flush()
    product = await CatalogService.create_product(
        db, tenant_id, title="Paging Product", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    variant = await CatalogService.add_variant(db, tenant_id, product.id, price="10.00")
    for _ in range(count):
        await InventoryService.move(
            db,
            tenant_id,
            variant.id,
            warehouse.id,
            direction="in",
            quantity=1,
            reason="purchase",
        )
    return variant


async def test_every_page_is_disjoint_and_the_pages_cover_the_ledger(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    variant = await _variant_with_movements(db, tenant_id, count=5)

    first = await InventoryService.list_movements(db, tenant_id, variant.id, limit=2, offset=0)
    second = await InventoryService.list_movements(db, tenant_id, variant.id, limit=2, offset=2)
    third = await InventoryService.list_movements(db, tenant_id, variant.id, limit=2, offset=4)

    assert [len(page) for page in (first, second, third)] == [2, 2, 1]
    seen = [m.id for page in (first, second, third) for m in page]
    assert len(seen) == 5 and len(set(seen)) == 5

    everything = await InventoryService.list_movements(db, tenant_id, variant.id, limit=50)
    assert set(seen) == {m.id for m in everything}


async def test_the_last_page_is_the_first_short_one(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    variant = await _variant_with_movements(db, tenant_id, count=3)

    assert len(await InventoryService.list_movements(db, tenant_id, variant.id, limit=2)) == 2
    tail = await InventoryService.list_movements(db, tenant_id, variant.id, limit=2, offset=2)
    assert len(tail) == 1
    assert await InventoryService.list_movements(db, tenant_id, variant.id, limit=2, offset=3) == []


async def test_an_offset_past_the_end_is_an_empty_page_not_an_error(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    variant = await _variant_with_movements(db, tenant_id, count=2)
    assert await InventoryService.list_movements(db, tenant_id, variant.id, offset=99) == []


async def test_the_route_hands_offset_and_the_page_ceiling_to_the_service(monkeypatch) -> None:
    """The route is a thin forward, so the guard is on what it forwards.

    A page parameter the route accepts and then drops is the same bug as not having it: the caller
    asks for page three and is handed page one again.
    """
    captured: dict = {}

    async def _fake_list(session, tenant_id, variant_id=None, **kw):
        captured.update({"tenant_id": tenant_id, "variant_id": variant_id, **kw})
        return []

    async def _no_names(session, ids):
        return {}

    monkeypatch.setattr(InventoryService, "list_movements", _fake_list)
    from app.modules.identity.service import UserService

    monkeypatch.setattr(UserService, "names", _no_names)

    ctx = SimpleNamespace(session=None, tenant_id=uuid.uuid4())
    rows = await list_movements_route(ctx=ctx, limit=20, offset=40)

    assert rows == []
    assert captured["offset"] == 40
    assert captured["limit"] == 20
    assert captured["tenant_id"] == ctx.tenant_id


def test_movement_rows_are_ordered_newest_first_so_pages_are_stable() -> None:
    source = inspect.getsource(InventoryService.list_movements)
    assert "order_by(" in source
    assert "created_at.desc()" in source
    assert InventoryMovement.__tablename__ == "inventory_movements"


# --------------------------------------------------------------------------- one branch's ledger


async def test_a_branch_ledger_holds_that_branch_only(db, tenant_ctx):
    """The grid can read one branch, so the ledger behind a row must too.

    A row read under a branch filter says 5 while a whole-shop ledger adds to 8: the owner cannot
    reconcile the number with the history, and the history is what he opens the dialog to check.
    """
    tenant_id = tenant_ctx.tenant_id
    variant = await _variant_with_movements(db, tenant_id, count=2)
    other = Warehouse(
        tenant_id=tenant_id, name="Second WH", code=f"PG-{uuid.uuid4().hex[:6].upper()}"
    )
    db.add(other)
    await db.flush()
    await InventoryService.move(
        db, tenant_id, variant.id, other.id, direction="in", quantity=3, reason="purchase"
    )

    whole = await InventoryService.list_movements(db, tenant_id, variant.id, limit=50)
    assert len(whole) == 3

    # The two 1-piece purchases are the first branch; the 3-piece one is the second.
    original = {m.warehouse_id for m in whole if m.quantity == 1}
    assert len(original) == 1
    original = original.pop()

    first_branch = await InventoryService.list_movements(
        db, tenant_id, variant.id, warehouse_id=original, limit=50
    )
    assert {m.warehouse_id for m in first_branch} == {original}
    assert len(first_branch) == 2

    second_branch = await InventoryService.list_movements(
        db, tenant_id, variant.id, warehouse_id=other.id, limit=50
    )
    assert [m.warehouse_id for m in second_branch] == [other.id]
    assert sum(m.quantity for m in second_branch) == 3


async def test_a_foreign_warehouse_is_not_found_not_an_empty_ledger(db, tenant_ctx):
    """Another shop's id must not read as "this branch never moved anything"."""
    tenant_id = tenant_ctx.tenant_id
    variant = await _variant_with_movements(db, tenant_id, count=1)
    from app.modules.errors import NotFoundError

    try:
        await InventoryService.list_movements(
            db, tenant_id, variant.id, warehouse_id=uuid.uuid4(), limit=50
        )
    except NotFoundError:
        return
    raise AssertionError("a warehouse that is not this shop's must be not-found")


async def test_the_route_hands_warehouse_id_to_the_service(monkeypatch) -> None:
    captured: dict = {}

    async def _fake_list(session, tenant_id, variant_id=None, **kw):
        captured.update(kw)
        return []

    async def _no_names(session, ids):
        return {}

    monkeypatch.setattr(InventoryService, "list_movements", _fake_list)
    from app.modules.identity.service import UserService

    monkeypatch.setattr(UserService, "names", _no_names)

    warehouse_id = uuid.uuid4()
    ctx = SimpleNamespace(session=None, tenant_id=uuid.uuid4())
    assert await list_movements_route(ctx=ctx, warehouse_id=warehouse_id) == []
    assert captured["warehouse_id"] == warehouse_id


async def test_a_ledger_row_carries_the_sequence_the_chain_is_verified_by(monkeypatch):
    """A replay needs the ledger's own order, not the timestamp.

    Every line of one sale is written inside one transaction, so `created_at` is identical
    across them and a client replaying by time cannot say which came first — which is exactly
    what the movements screen needs to rebuild the chain. `ledger_seq` is the database's own
    sequence and used to be absent from the response entirely.
    """
    import datetime as dt

    movement = SimpleNamespace(
        id=uuid.uuid4(),
        variant_id=uuid.uuid4(),
        warehouse_id=uuid.uuid4(),
        direction="in",
        quantity=2,
        reason="purchase",
        reference_type=None,
        reference_id=None,
        balance_after=12,
        ledger_seq=417,
        created_at=dt.datetime(2026, 12, 3, 10, 0, tzinfo=dt.UTC),
        actor_user_id=None,
    )

    async def _fake_list(session, tenant_id, variant_id=None, **kw):
        return [movement]

    async def _no_names(session, ids):
        return {}

    monkeypatch.setattr(InventoryService, "list_movements", _fake_list)
    from app.modules.identity.service import UserService

    monkeypatch.setattr(UserService, "names", _no_names)

    ctx = SimpleNamespace(session=None, tenant_id=uuid.uuid4())
    rows = await list_movements_route(ctx=ctx)

    assert rows[0]["ledger_seq"] == 417

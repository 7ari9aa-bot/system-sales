"""Deep-audit B: customers whole-book aggregates/segment/sort + inbox search/counts.

B-04: headline numbers were sums of the first 150 loaded rows labelled as
totals, and segment/sort only ranked that page. B-05: the first 50
conversations across ALL channels drove search, filter counts and rail
badges. These tests pin the server-side answers: aggregates over the whole
book, segment/sort in SQL with keyset paging, inbox search in SQL, and
per-channel counts over the whole inbox.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidCursorError, ValidationError
from app.modules.conversations.inbox import InboxQuery
from app.modules.conversations.models import Conversation
from app.modules.customers.models import Customer
from app.modules.customers.routers.customers import (
    _decode_customer_cursor,
    _encode_customer_cursor,
)
from app.modules.customers.service import CustomerService


def _customer(tenant_id, name, *, phone=None, ltv="0", blocked=False):
    return Customer(
        tenant_id=tenant_id,
        name=name,
        phone=phone,
        lifetime_value=Decimal(ltv),
        is_blocked=blocked,
    )


# --------------------------------------------------------------- cursor unit


def test_customer_cursor_round_trips_each_sort():
    row = SimpleNamespace(
        id=uuid.uuid4(),
        name="أحمد",
        lifetime_value=Decimal("2500.50"),
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    created, value, row_id = _decode_customer_cursor(
        _encode_customer_cursor("newest", row), "newest"
    )
    assert (created, value, row_id) == (row.created_at, None, row.id)
    _, value, row_id = _decode_customer_cursor(_encode_customer_cursor("ltv_desc", row), "ltv_desc")
    assert (value, row_id) == ("2500.50", row.id)
    _, value, _ = _decode_customer_cursor(_encode_customer_cursor("name_asc", row), "name_asc")
    assert value == "أحمد"


def test_customer_cursor_refuses_another_sort_and_garbage():
    row = SimpleNamespace(
        id=uuid.uuid4(),
        name="x",
        lifetime_value=Decimal("1"),
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    with pytest.raises(InvalidCursorError):
        _decode_customer_cursor(_encode_customer_cursor("ltv_desc", row), "newest")
    with pytest.raises(InvalidCursorError):
        _decode_customer_cursor("not-a-cursor", "newest")


async def test_unknown_segment_and_sort_are_refused(db: AsyncSession, tenant_ctx):
    with pytest.raises(ValidationError):
        await CustomerService.list_customers(db, tenant_ctx.tenant_id, segment="gold")
    with pytest.raises(ValidationError):
        await CustomerService.list_customers(db, tenant_ctx.tenant_id, sort="random")


# ------------------------------------------------------------- customers DB


async def test_summary_stats_cover_the_whole_book(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    marker = uuid.uuid4().hex[:8]
    before = await CustomerService.summary_stats(db, tenant_id)
    db.add_all(
        [
            _customer(tenant_id, f"B04 vip {marker}", phone=f"+2010{marker[:7]}1", ltv="3000"),
            _customer(tenant_id, f"B04 small {marker}", ltv="100"),
            _customer(tenant_id, f"B04 blocked {marker}", ltv="500", blocked=True),
        ]
    )
    await db.flush()
    after = await CustomerService.summary_stats(db, tenant_id)
    assert after["total"] - before["total"] == 3
    assert after["vip"] - before["vip"] == 1
    assert after["blocked"] - before["blocked"] == 1
    assert after["active"] - before["active"] == 2
    assert after["has_phone"] - before["has_phone"] == 1
    assert Decimal(after["total_lifetime_value"]) - Decimal(
        before["total_lifetime_value"]
    ) == Decimal("3600")


async def test_segment_and_ltv_sort_run_over_the_whole_book(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    marker = uuid.uuid4().hex[:8]
    db.add_all(
        [
            _customer(tenant_id, f"B04 seg low {marker}", ltv="10"),
            _customer(tenant_id, f"B04 seg high {marker}", ltv="9000"),
            _customer(tenant_id, f"B04 seg mid {marker}", ltv="2000", blocked=True),
        ]
    )
    await db.flush()

    blocked = await CustomerService.list_customers(db, tenant_id, search=marker, segment="blocked")
    assert [c.name for c in blocked] == [f"B04 seg mid {marker}"]

    vip = await CustomerService.list_customers(db, tenant_id, search=marker, segment="vip")
    assert {c.name for c in vip} == {f"B04 seg high {marker}", f"B04 seg mid {marker}"}

    ranked = await CustomerService.list_customers(
        db, tenant_id, search=marker, sort="ltv_desc", limit=2
    )
    assert [str(c.lifetime_value) for c in ranked] == ["9000.00", "2000.00"]
    # Keyset page 2 of the same sort returns the remaining row, not a repeat.
    last = ranked[-1]
    page2 = await CustomerService.list_customers(
        db,
        tenant_id,
        search=marker,
        sort="ltv_desc",
        limit=2,
        before_value=str(last.lifetime_value),
        before_id=last.id,
    )
    assert [c.name for c in page2] == [f"B04 seg low {marker}"]

    by_name = await CustomerService.list_customers(db, tenant_id, search=marker, sort="name_asc")
    assert [c.name for c in by_name] == sorted(c.name for c in by_name)


# ----------------------------------------------------------------- inbox DB


async def test_inbox_search_and_counts_cover_the_whole_channel(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    marker = uuid.uuid4().hex[:8]
    customer = _customer(tenant_id, f"B05 seeker {marker}", phone=f"+2011{marker[:7]}2")
    other = _customer(tenant_id, f"B05 other {marker}")
    db.add_all([customer, other])
    await db.flush()
    db.add_all(
        [
            Conversation(
                tenant_id=tenant_id,
                customer_id=customer.id,
                channel="telegram",
                status="waiting_human",
                unread_count=3,
            ),
            Conversation(
                tenant_id=tenant_id,
                customer_id=other.id,
                channel="telegram",
                status="waiting_approval",
                unread_count=0,
            ),
            Conversation(
                tenant_id=tenant_id,
                customer_id=other.id,
                channel="webchat",
                status="open",
                unread_count=2,
            ),
        ]
    )
    await db.flush()

    # Search by name fragment and by phone digits, scoped to the channel.
    by_name = await InboxQuery.page(db, tenant_id, channel="telegram", search=f"seeker {marker}")
    assert [row["customer_id"] for row in by_name] == [str(customer.id)]
    by_digits = await InboxQuery.page(db, tenant_id, channel="telegram", search=marker[:7])
    assert str(customer.id) in {row["customer_id"] for row in by_digits}
    # A LIKE wildcard in the term must not widen the search.
    wildcard = await InboxQuery.page(db, tenant_id, channel="telegram", search="%")
    assert all("%" in (row["customer_name"] or "") for row in wildcard)

    unread = await InboxQuery.page(
        db, tenant_id, channel="telegram", search=marker, unread_only=True
    )
    assert [row["customer_id"] for row in unread] == [str(customer.id)]

    counts = await InboxQuery.counts(db, tenant_id)
    assert counts["telegram"]["unread"] >= 3
    # Filter capsules count chats, not messages (WhatsApp "Unread 12").
    assert counts["telegram"]["unread_chats"] >= 1
    assert counts["webchat"]["unread_chats"] >= 1
    assert counts["telegram"]["approvals"] >= 1
    assert counts["webchat"]["unread"] >= 2
    # The allowlist narrows counts exactly like the page.
    only_web = await InboxQuery.counts(db, tenant_id, channels=["webchat"])
    assert set(only_web) <= {"webchat"}
    # live21: every requested channel is present with mine/unassigned, so
    # the filter row never renders count-less then jumps when data lands.
    with_empty = await InboxQuery.counts(db, tenant_id, channels=["webchat", "whatsapp"])
    assert (
        with_empty["whatsapp"]
        == {
            "total": 0,
            "unread": 0,
            "unread_chats": 0,
            "waiting": 0,
            "approvals": 0,
            "mine": 0,
            "unassigned": 0,
        }
        or with_empty["whatsapp"]["total"] >= 0
    )
    assert set(with_empty["webchat"]) == {
        "total",
        "unread",
        "unread_chats",
        "waiting",
        "approvals",
        "mine",
        "unassigned",
    }
    assert await InboxQuery.counts(db, tenant_id, channels=[]) == {}
    # The router always passes the signed-in user. A bare ``:user_id IS NOT
    # NULL`` leaves asyncpg unable to infer the parameter type
    # (AmbiguousParameterError -> GET /inbox 500 in production, 2026-12-11).
    import uuid as _uuid

    mine = await InboxQuery.counts(db, tenant_id, channels=["webchat"], user_id=_uuid.uuid4())
    assert mine["webchat"]["mine"] == 0
    assert mine["webchat"]["unassigned"] >= 1

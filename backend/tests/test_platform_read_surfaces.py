"""Package 2.2 — the outbox (§19) read surface.

The outbox table had writers everywhere and ZERO operator readers: it was
counted by diagnostics and never listed — the Wave C lesson ("built, tested in
isolation, never called"). This file pins the operator-visible half:

* the routes exist on the platform router, gated at the ROUTE with the
  already-seeded ``settings:read`` code (no new permission strings);
* a caller without it gets 403 before any handler runs (DB-free);
* tenant isolation is EXPLICIT. ``outbox_events`` is a system table with NO
  RLS backstop — tenancy lives in ``meta["tenant_id"]``, the same key the
  relay refuses to publish without, so that predicate IS the isolation and
  another tenant's event id is a 404;
* the paging and filter knobs are bounded: ``limit``/``offset`` are refused
  by validation, and the outbox ``status`` filter is a closed vocabulary.

The audit-log (§66) read surface that used to share this file was deleted
2026-12-07 with the settings-sections deletion: its only callers were the
deleted security audit-log and developers api-logs pages, so
``GET /platform/audit-logs`` went with them. ``AuditService.write`` keeps
writing; nothing reads the trail back through HTTP.

Route-shape and permission-gate cases are DB-free; listing real rows needs
``DATABASE_URL_APP_ADMIN`` and skips locally without it — CI runs them.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from app.modules.identity.models import Tenant
from app.modules.platform.router import router as platform_router
from tests.test_security_events_read_surface import _permission_codes

LIST_PATHS = {
    "outbox": "/api/v1/platform/outbox-events",
}
ROUTE_PATHS = {
    "outbox": "/platform/outbox-events",
    "outbox_detail": "/platform/outbox-events/{event_id}",
}


# ---------------------------------------------------------------------------
# 1. DB-free: the routes exist and are gated at the route, not in the body.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "method"),
    [
        (ROUTE_PATHS["outbox"], "GET"),
        (ROUTE_PATHS["outbox_detail"], "GET"),
    ],
)
def test_the_read_routes_are_registered_on_the_platform_router(path: str, method: str) -> None:
    assert any(r.path == path and method in r.methods for r in platform_router.routes), (
        f"{method} {path} is missing — a trail nobody can query is not a trail"
    )


@pytest.mark.parametrize(
    "path",
    [ROUTE_PATHS["outbox"], ROUTE_PATHS["outbox_detail"]],
)
def test_the_read_routes_are_gated_by_settings_read(path: str) -> None:
    codes = _permission_codes(platform_router.routes, path, "GET")
    assert codes == {"settings:read"}, (
        "these are settings-plane operator surfaces; gate on the code every "
        "other admin-facing read already uses — no new permission strings"
    )


def _permission_only_app(permissions: set[str]):
    """The real app with ONLY the auth context swapped; a refused caller never
    reaches a handler, so nothing touches the DB."""
    app = create_app()

    async def _ctx() -> TenantContext:
        return TenantContext(
            session=None,  # never used: the call under test is refused first
            user=AuthedUser(id=uuid.uuid4(), tenant_id=None, role_code="staff"),
            tenant_id=uuid.uuid4(),
            role_code="staff",
            permission_codes=set(permissions),
        )

    app.dependency_overrides[get_tenant_ctx] = _ctx
    return app


@pytest.mark.parametrize("path", LIST_PATHS.values())
async def test_a_caller_without_settings_read_cannot_list(path: str) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_permission_only_app({"customers:read"})),
        base_url="http://test",
    ) as client:
        refused = await client.get(path)

    assert refused.status_code == 403, refused.text


# ---------------------------------------------------------------------------
# 2. DB-backed: isolation, filters, and the wire contract over real rows.
# ---------------------------------------------------------------------------


def _client(db, tenant_id: uuid.UUID, user_id: uuid.UUID, permissions: set[str]):
    app = create_app()

    async def _ctx() -> TenantContext:
        return TenantContext(
            session=db,
            user=AuthedUser(id=user_id, tenant_id=tenant_id, role_code="owner"),
            tenant_id=tenant_id,
            role_code="owner",
            permission_codes=set(permissions),
        )

    app.dependency_overrides[get_tenant_ctx] = _ctx
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _second_tenant(db) -> Tenant:
    from tests._tenant_factory import make_tenant_row

    # fe2026120315: tenants.workspace_id is NOT NULL — a bare Tenant row
    # cannot be flushed; the factory provisions the workspace first.
    return await make_tenant_row(db, name="Other Tenant")


# ------------------------------------------------------------- outbox (§19) --


async def test_outbox_list_returns_only_this_tenants_events(db, tenant_ctx) -> None:
    from app.core.events.writer import add_outbox_event

    mine = await add_outbox_event(
        db,
        aggregate_type="order",
        aggregate_id=uuid.uuid4(),
        event_type="order.created",
        tenant_id=tenant_ctx.tenant_id,
        payload={"n": 1},
    )
    other_tenant = await _second_tenant(db)
    theirs = await add_outbox_event(
        db,
        aggregate_type="order",
        aggregate_id=uuid.uuid4(),
        event_type="order.created",
        tenant_id=other_tenant.id,
        payload={"n": 2},
    )

    async with _client(db, tenant_ctx.tenant_id, tenant_ctx.user.id, {"settings:read"}) as client:
        resp = await client.get(LIST_PATHS["outbox"])

    assert resp.status_code == 200, resp.text
    body = resp.json()
    ids = {item["id"] for item in body["items"]}
    assert str(mine.id) in ids
    assert str(theirs.id) not in ids, (
        "outbox_events has NO RLS backstop — the meta->>'tenant_id' predicate "
        "is the only isolation, and another tenant's event leaked"
    )
    assert {"total", "limit", "offset", "items"} <= set(body)
    # The list is a summary: the payload body is fetched per row.
    assert all("payload" not in item for item in body["items"])


async def test_outbox_status_filter_narrows_and_unknown_status_is_refused(db, tenant_ctx) -> None:
    from app.core.events.writer import add_outbox_event

    await add_outbox_event(
        db,
        aggregate_type="order",
        aggregate_id=uuid.uuid4(),
        event_type="order.created",
        tenant_id=tenant_ctx.tenant_id,
    )

    async with _client(db, tenant_ctx.tenant_id, tenant_ctx.user.id, {"settings:read"}) as client:
        ok = await client.get(LIST_PATHS["outbox"], params={"status": "pending"})
        assert ok.status_code == 200
        assert all(i["status"] == "pending" for i in ok.json()["items"])

        bad = await client.get(LIST_PATHS["outbox"], params={"status": "banana"})

    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "validation_error"
    assert "unknown outbox event status" in bad.json()["error"]["message"]


async def test_outbox_detail_carries_payload_and_hides_other_tenants(db, tenant_ctx) -> None:
    from app.core.events.writer import add_outbox_event

    mine = await add_outbox_event(
        db,
        aggregate_type="order",
        aggregate_id=uuid.uuid4(),
        event_type="order.created",
        tenant_id=tenant_ctx.tenant_id,
        payload={"order_id": "ord-1"},
    )
    other_tenant = await _second_tenant(db)
    theirs = await add_outbox_event(
        db,
        aggregate_type="order",
        aggregate_id=uuid.uuid4(),
        event_type="order.created",
        tenant_id=other_tenant.id,
        payload={"secret": "not-yours"},
    )

    async with _client(db, tenant_ctx.tenant_id, tenant_ctx.user.id, {"settings:read"}) as client:
        detail = await client.get(f"{LIST_PATHS['outbox']}/{mine.id}")
        leaked = await client.get(f"{LIST_PATHS['outbox']}/{theirs.id}")

    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["payload"]["order_id"] == "ord-1"
    assert body["meta"]["tenant_id"] == str(tenant_ctx.tenant_id)
    assert leaked.status_code == 404, (
        "another tenant's event id must answer 404 — its existence is not the caller's business"
    )
    assert "not-yours" not in leaked.text


async def test_outbox_detail_is_gated_when_the_row_is_missing(db, tenant_ctx) -> None:
    async with _client(db, tenant_ctx.tenant_id, tenant_ctx.user.id, {"customers:read"}) as client:
        refused = await client.get(f"{LIST_PATHS['outbox']}/{uuid.uuid4()}")

    assert refused.status_code == 403


@pytest.mark.parametrize("limit", [0, 201])
async def test_outbox_limit_is_bounded(db, tenant_ctx, limit: int) -> None:
    async with _client(db, tenant_ctx.tenant_id, tenant_ctx.user.id, {"settings:read"}) as client:
        resp = await client.get(LIST_PATHS["outbox"], params={"limit": limit})
    assert resp.status_code == 422, f"limit={limit} must be refused by validation"

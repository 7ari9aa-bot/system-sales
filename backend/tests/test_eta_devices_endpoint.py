"""The merchant's own view of their ETA tills: GET /einvoice/devices.

The ETA section's connection page must show which tills exist, whether each one has
credentials and a callback key, and which environment it talks to — without ever showing
a secret. There is no endpoint for this today: the only readers of ``einvoice_devices``
are the cashier hook (which needs a device to already exist) and the sender worker.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import app.core.model_registry  # noqa: F401
from app.core.db import bind_tenant
from app.main import create_app
from app.modules.einvoice.models import EInvoiceDevice
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from tests.test_eta_db_layer import _device, _other_tenant

pytestmark = pytest.mark.usefixtures("db")

DEVICES = "/api/v1/einvoice/devices"


def _app(db, tenant_id, perms=("orders:read",)) -> FastAPI:
    app = create_app()

    async def _as_shop() -> TenantContext:
        return TenantContext(
            session=db,
            user=AuthedUser(id=uuid.uuid4(), tenant_id=tenant_id, role_code="owner"),
            tenant_id=tenant_id,
            role_code="owner",
            permission_codes=set(perms),
        )

    app.dependency_overrides[get_tenant_ctx] = _as_shop
    return app


def _http(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _device_with_creds(db, tid, *, serial, env="preprod", key=True):
    dev = await _device(db, tid, serial=serial, key="k-" + serial if key else None)
    dev.credentials = {
        "eta": {
            "client_id": "cid-" + serial,
            "client_secret": "SECRET-" + serial,
            "preshared_key": "PSK-" + serial,
        }
    }
    meta = dict(dev.metadata_info or {})
    eta = dict(meta.get("eta") or {})
    eta["environment"] = env
    meta["eta"] = eta
    dev.metadata_info = meta
    await db.flush()
    return dev


async def test_an_anonymous_caller_is_refused(db, tenant_ctx):
    async with _http(create_app()) as c:
        assert (await c.get(DEVICES)).status_code == 401


async def test_a_user_without_the_read_permission_is_refused(db, tenant_ctx):
    async with _http(_app(db, tenant_ctx.tenant_id, perms=())) as c:
        assert (await c.get(DEVICES)).status_code == 403


async def test_an_empty_shop_lists_no_tills(db, tenant_ctx):
    async with _http(_app(db, tenant_ctx.tenant_id)) as c:
        r = await c.get(DEVICES)
    assert r.status_code == 200, r.text
    assert r.json() == {"items": [], "total": 0}


async def test_a_till_is_listed_with_its_connection_facts_but_no_secrets(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _device_with_creds(db, t, serial="POS-1", env="preprod", key=True)
    await _device(db, t, serial="POS-2")  # no credentials, no callback key

    async with _http(_app(db, t)) as c:
        r = await c.get(DEVICES)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    by_serial = {d["device_serial"]: d for d in body["items"]}
    configured = by_serial["POS-1"]
    assert configured["device_name"] == "Cairo POS"
    assert configured["status"] == "active"
    assert configured["environment"] == "preprod"
    assert configured["credentials_configured"] is True
    assert configured["notification_key_configured"] is True
    bare = by_serial["POS-2"]
    assert bare["environment"] == "preprod"  # the provider's own default, never invented
    assert bare["credentials_configured"] is False
    assert bare["notification_key_configured"] is False
    assert "SECRET-POS-1" not in r.text and "PSK-POS-1" not in r.text
    assert "cid-POS-1" not in r.text


async def test_a_prod_till_reports_its_environment(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _device_with_creds(db, t, serial="POS-PROD", env="prod", key=False)

    async with _http(_app(db, t)) as c:
        body = (await c.get(DEVICES)).json()
    assert body["items"][0]["environment"] == "prod"


async def test_only_this_shops_eta_tills_are_listed(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    other = await _other_tenant(db)
    await bind_tenant(db, other)
    await _device_with_creds(db, other, serial="THEIRS-1")
    await bind_tenant(db, t)
    await _device_with_creds(db, t, serial="MINE-1")
    # A non-ETA device of this shop is not an ETA till and must not appear here.
    db.add(
        EInvoiceDevice(
            tenant_id=t,
            device_name="ZATCA till",
            device_serial="ZATCA-1",
            country_code="SA",
            provider_type="zatca",
            status="active",
        )
    )
    await db.flush()

    async with _http(_app(db, t)) as c:
        body = (await c.get(DEVICES)).json()
    assert [d["device_serial"] for d in body["items"]] == ["MINE-1"]


async def test_no_route_here_can_change_a_till():
    # Modern FastAPI keeps included routers as ``_IncludedRouter`` proxies inside
    # ``app.routes`` (only the probes and the three proxies are flat), so walking
    # ``app.routes`` sees no /api/v1 route at all. The repo's own route reader
    # (``app.core.route_map.scan``) unwraps those proxies the way the OpenAPI lock
    # is built — use it, not the flat list.
    from app.core.route_map.scan import scan
    from app.main import create_app as _create

    ops = [s for s in scan(_create()) if s.path.startswith("/api/v1/einvoice/devices")]
    assert ops, "GET /api/v1/einvoice/devices is not in the route map"
    assert {s.path for s in ops} == {"/api/v1/einvoice/devices"}
    # GET (and Starlette's automatic HEAD for it) only: nothing here may change a till.
    assert {s.method for s in ops} <= {"GET", "HEAD"}
    assert "GET" in {s.method for s in ops}

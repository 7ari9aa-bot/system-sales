"""§146 on the profile surfaces (P0): GET /customers/{id}, its notes
list and the 360 route must redact like list/export/merge already do.

Staff hold customers:read/write WITHOUT pii:read (scripts/provision.py),
so a profile that ships phone/email/handles/addresses/internal notes
raw is a working bypass, not a theoretical one. DB-free harness in the
shape of tests/test_customer_phone_on_the_wire.py: real app and route,
service seams monkeypatched, assertions on the response body.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.idempotency import IdempotencyMiddleware
from app.core.middleware import RateLimitMiddleware
from app.main import create_app
from app.modules.customers.models import Customer
from app.modules.customers.routers.customers import _customers_gate
from app.modules.customers.service import CustomerService
from app.modules.customers.timeline import Customer360Service
from app.modules.identity.deps import AuthedUser, TenantContext, get_db, get_tenant_ctx

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
USER = uuid.UUID("22222222-2222-2222-2222-222222222222")
CUSTOMER_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")

OWNER = {"customers:read", "customers:write", "pii:read"}
STAFF = {"customers:read", "customers:write"}


def _customer() -> Customer:
    return Customer(
        id=CUSTOMER_ID,
        tenant_id=TENANT,
        name="منى عبد الرحمن",
        phone="+201055016569",
        email="mona@example.test",
        locale="ar",
        lifetime_value=Decimal("0.00"),
        is_blocked=False,
        extra={"profile": {"birthday": "1990-05-01", "sizes": ["L"]}, "phone": "+201055016569"},
        version=1,
    )


async def _call(path: str, *, permissions: set[str], params: dict[str, Any] | None = None):
    ctx = TenantContext(
        session=SimpleNamespace(),
        user=AuthedUser(id=USER, tenant_id=TENANT, role_code="staff"),
        tenant_id=TENANT,
        role_code="staff",
        permission_codes=set(permissions),
    )
    app = create_app()
    app.dependency_overrides[_customers_gate] = lambda: None
    app.user_middleware = [
        m for m in app.user_middleware if m.cls not in {IdempotencyMiddleware, RateLimitMiddleware}
    ]
    app.middleware_stack = None

    async def _session() -> Any:
        yield SimpleNamespace()

    app.dependency_overrides[get_tenant_ctx] = lambda: ctx
    app.dependency_overrides[get_db] = _session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=10) as client:
        return await client.get(path, params=params)


def _patch_profile_seams(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)

    async def _get(_session: Any, _tenant_id: Any, _cid: Any) -> Customer:
        return _customer()

    async def _tags(_session: Any, _tenant_id: Any, _cid: Any) -> list:
        return []

    async def _identities(_session: Any, _tenant_id: Any, _cid: Any) -> list:
        return [
            SimpleNamespace(
                id=uuid.uuid4(),
                channel="instagram",
                external_id="ig-998877",
                extra={"username": "mona.shop", "verified": True},
            )
        ]

    async def _addresses(_session: Any, _tenant_id: Any, _cid: Any) -> list:
        return [
            SimpleNamespace(
                id=uuid.uuid4(),
                label="البيت",
                line1="12 شارع التحرير",
                line2=None,
                city="القاهرة",
                region=None,
                postal_code=None,
                country="EG",
                is_default=True,
            )
        ]

    async def _notes(_session: Any, _tenant_id: Any, _cid: Any) -> list:
        return [
            SimpleNamespace(
                id=uuid.uuid4(), body="ملاحظة داخلية", author_user_id=USER, created_at=now
            )
        ]

    monkeypatch.setattr(CustomerService, "get", _get)
    monkeypatch.setattr(CustomerService, "list_tags", _tags)
    monkeypatch.setattr(CustomerService, "list_identities", _identities)
    monkeypatch.setattr(CustomerService, "list_addresses", _addresses)
    monkeypatch.setattr(CustomerService, "list_notes", _notes)


async def test_profile_detail_redacts_pii_for_staff(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_profile_seams(monkeypatch)

    response = await _call(f"/api/v1/customers/{CUSTOMER_ID}", permissions=STAFF)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pii_redacted"] is True
    assert body["phone"] is None
    assert body["email"] is None
    assert body["identities"][0]["channel"] == "instagram"
    assert body["identities"][0]["external_id"] is None
    assert body["identities"][0].get("username") is None
    assert body["addresses"] == []
    assert body["notes"] == []
    assert body["extra"]["profile"] == {"sizes": ["L"]}
    assert "phone" not in body["extra"]
    assert "+201055016569" not in response.text
    assert "mona@example.test" not in response.text
    assert "ig-998877" not in response.text
    assert "شارع التحرير" not in response.text
    assert "ملاحظة داخلية" not in response.text


async def test_profile_detail_reveals_pii_with_the_grant(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_profile_seams(monkeypatch)

    response = await _call(f"/api/v1/customers/{CUSTOMER_ID}", permissions=OWNER)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pii_redacted"] is False
    assert body["phone"] == "+201055016569"
    assert body["email"] == "mona@example.test"
    assert body["identities"][0]["external_id"] == "ig-998877"
    assert body["identities"][0]["username"] == "mona.shop"
    assert body["addresses"][0]["line1"] == "12 شارع التحرير"
    assert body["notes"][0]["body"] == "ملاحظة داخلية"
    assert body["extra"]["profile"]["birthday"] == "1990-05-01"


async def test_notes_list_is_not_a_side_door(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_profile_seams(monkeypatch)

    staff = await _call(f"/api/v1/customers/{CUSTOMER_ID}/notes", permissions=STAFF)
    assert staff.status_code == 200, staff.text
    assert staff.json() == []

    owner = await _call(f"/api/v1/customers/{CUSTOMER_ID}/notes", permissions=OWNER)
    assert owner.status_code == 200, owner.text
    assert owner.json()[0]["body"] == "ملاحظة داخلية"


async def test_360_route_passes_the_grant_and_paging_offsets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    async def _build(_session: Any, _tenant_id: Any, _cid: Any, **kwargs: Any) -> dict:
        seen.update(kwargs)
        return {
            "customer": {
                "id": str(CUSTOMER_ID),
                "name": "منى",
                "phone": None,
                "email": None,
                "pii_redacted": not kwargs["reveal_pii"],
                "lifetime_value": "0",
                "is_blocked": False,
                "extra": {},
            },
            "tags": [],
            "identities": [],
            "addresses": [],
            "notes": [],
            "orders": [],
            "returns": [],
            "conversations": [],
            "tasks": [],
            "payments": {
                "currency": "EGP",
                "orders_total": "0",
                "paid_total": "0",
                "refunded_total": "0",
                "net_collected": "0",
                "outstanding": "0",
                "payment_count": 0,
            },
            "stats": {
                "orders_shown": 0,
                "orders_total": 0,
                "returns_shown": 0,
                "returns_total": 0,
                "conversations_shown": 0,
                "tasks_shown": 0,
                "open_tasks": 0,
                "unread_messages": 0,
                "event_count": 0,
                "net_collected": "0",
                "outstanding": "0",
            },
            "timeline": [],
        }

    monkeypatch.setattr(Customer360Service, "build", _build)

    response = await _call(
        f"/api/v1/customers/{CUSTOMER_ID}/360",
        permissions=STAFF,
        params={"limit": 50, "orders_offset": 100, "returns_offset": 50},
    )

    assert response.status_code == 200, response.text
    assert seen["reveal_pii"] is False
    assert seen["orders_offset"] == 100
    assert seen["returns_offset"] == 50
    assert response.json()["customer"]["pii_redacted"] is True

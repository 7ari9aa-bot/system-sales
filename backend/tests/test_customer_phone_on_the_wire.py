"""The customer responses carry the phone that is actually STORED (S-01/S-02, §146).

Live evidence this pins (fihrist.world, owner token, 2026-12-03)::

    POST /api/v1/customers  201  {"id":"53d1…","name":"عميل قياس هاتف","phone":null,…}
    GET  /api/v1/customers/lookup?phone=+201055016569   200  {…,"phone":null,…}
    GET  /api/v1/customers/lookup?phone=00201055016569  200  same id, "phone":null
    GET  /api/v1/customers/lookup?phone=0105 501 6569   200  same id, "phone":null

The row existed and all four spellings resolved to it — matching worked, the
DISPLAY did not. Two separate things keep that from coming back, and this file
is the second one:

1. ``scripts/provision.py`` + migration ``fe2026120312`` create and grant
   ``pii:read`` (owner-only). Without that grant §146 redacts ``phone``/``email``
   for every caller, the owner included — see
   ``tests/test_pii_read_permission.py`` for that half.
2. Every customer echo — create, lookup, list, PATCH — must ship the phone the
   row holds, taken from the SAME column the phone matching reads
   (``Customer.phone``), and must ship it VERBATIM: no second normalisation and
   no rewriting of a legacy row that still holds the spelling a human typed.

(2) is what is measured here, at the HTTP boundary, with the production route,
dependency chain and response model. A unit test on ``_customer_summary`` alone
would not catch a route that built its own dict — the defect was a response
body, so the assertion belongs on the response body.

Method: the harness of ``tests/test_customers_http_surface.py`` — real app,
fabricated ``TenantContext``, service seams monkeypatched. No database.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.contact_norm import normalize_phone, phone_candidates
from app.core.idempotency import IdempotencyMiddleware
from app.core.middleware import RateLimitMiddleware
from app.main import create_app
from app.modules.customers.models import Customer
from app.modules.customers.routers.customers import _customers_gate
from app.modules.customers.service import CustomerService
from app.modules.identity.deps import AuthedUser, TenantContext, get_db, get_tenant_ctx

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
USER = uuid.UUID("22222222-2222-2222-2222-222222222222")
CUSTOMER_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")

#: What the counter types, and what the column must hold afterwards: the shared
#: Egyptian normaliser, once, at the write.
TYPED = "0105 501 6569"
CANONICAL = "+201055016569"

#: A row written BEFORE M12: it still holds the national spelling a human typed,
#: separators stripped (``phone_candidates`` is what matches it — a row keeping
#: the spaces themselves is the contact-backfill queue's business, not this
#: route's). The echo must hand back exactly this string: normalising it on the
#: way out would rewrite a stored value behind the merchant's back.
LEGACY_STORED = "01055016569"

#: An owner: the customer book plus §146's PII grant. `staff` holds the two
#: customer codes WITHOUT `pii:read` (scripts/provision.py), which is why the
#: redaction cases below are not hypothetical.
OWNER = {"customers:read", "customers:write", "pii:read"}
STAFF = {"customers:read", "customers:write"}


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)

    def mappings(self) -> _Result:
        return self

    def scalars(self) -> _Result:
        return self

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        return self._rows[0]


class _Session:
    """Inert session: answers reads with the rows the test needs."""

    def __init__(self, rows: list[Any] | None = None) -> None:
        self._rows = list(rows or [])

    async def execute(self, _stmt: Any, *_a: Any, **_k: Any) -> _Result:
        # page_extras (list/lookup/patch row facts) reads mapping rows
        # keyed by customer id; answer one settled row per asked id.
        if "AS archived" in str(_stmt):
            # summary_stats' second aggregate: 8 counts.
            return _Result([(0, 0, 0, 0, 0, 0, 0, 0)])
        if "customer_ledger" in str(_stmt):
            ids = (_a[0] if _a else {}).get("ids") or [CUSTOMER_ID]
            return _Result(
                [
                    {
                        "id": cid,
                        "balance": Decimal("0"),
                        "has_account": False,
                        "nearest_due_date": None,
                        "nearest_due_remaining": None,
                        "overdue_days": None,
                        "last_purchase_at": None,
                        "orders_count": 0,
                        "tags": [],
                        "sizes": [],
                        "channels": [],
                    }
                    for cid in ids
                ]
            )
        # The list route also reads whole-book summary aggregates (one row
        # of counts); answer that shape from the same rows.
        if "customer_installments" in str(_stmt):
            # summary_stats' second aggregate: archived/debtors/overdue counts.
            return _Result([(0, 0, 0)])
        if "count(" in str(_stmt):
            n = len(self._rows)
            return _Result([(n, n, 0, 0, n, Decimal("0"))])
        return _Result(self._rows)

    def add(self, _instance: Any) -> None:
        return None

    async def flush(self) -> None:
        return None


def _customer(**overrides: Any) -> Customer:
    values: dict[str, Any] = {
        "id": CUSTOMER_ID,
        "tenant_id": TENANT,
        "name": "منى عبد الرحمن",
        "phone": CANONICAL,
        "email": "mona@example.test",
        "locale": "ar",
        "lifetime_value": Decimal("0.00"),
        "is_blocked": False,
        "extra": {},
        "version": 1,
    }
    values.update(overrides)
    return Customer(**values)


async def _call(
    method: str,
    path: str,
    *,
    rows: list[Any] | None = None,
    permissions: set[str],
    params: dict[str, Any] | None = None,
    body: Any = None,
    headers: dict[str, str] | None = None,
):
    session = _Session(rows)
    ctx = TenantContext(
        session=session,
        user=AuthedUser(id=USER, tenant_id=TENANT, role_code="owner"),
        tenant_id=TENANT,
        role_code="owner",
        permission_codes=set(permissions),
    )
    app = create_app()
    # هذه الاختبارات عن عقد الرد نفسه؛ رفض الترخيص له اختباره المستقل.
    app.dependency_overrides[_customers_gate] = lambda: None
    app.user_middleware = [
        m for m in app.user_middleware if m.cls not in {IdempotencyMiddleware, RateLimitMiddleware}
    ]
    app.middleware_stack = None

    async def _session() -> Any:
        yield session

    app.dependency_overrides[get_tenant_ctx] = lambda: ctx
    app.dependency_overrides[get_db] = _session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=10) as client:
        return await client.request(method, path, params=params, json=body, headers=headers or {})


def _patch(monkeypatch: pytest.MonkeyPatch, name: str, replacement: Any) -> None:
    monkeypatch.setattr(CustomerService, name, replacement)


# ------------------------------------------------------------------ 1. creation


async def test_post_customers_echoes_the_phone_the_row_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S-01: the number the counter typed comes back, canonicalised ONCE.

    The echo is read off the row the write produced, not off the request body —
    so a route that echoed its input could not pass by accident, and a route
    that normalised again on the way out (``+201055016569`` -> unchanged here,
    but a double pass on an already-canonical value is exactly how a stored
    number gets rewritten) would.
    """
    stored: dict[str, Any] = {}

    async def _create(_session: Any, _tenant_id: Any, **fields: Any) -> Customer:
        stored.update(fields)
        row = _customer(name=fields["name"], phone=normalize_phone(fields["phone"]))
        stored["stored_phone"] = row.phone
        return row

    _patch(monkeypatch, "create_customer", _create)

    response = await _call(
        "POST",
        "/api/v1/customers",
        permissions=OWNER,
        body={"name": "منى عبد الرحمن", "phone": TYPED},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert stored["stored_phone"] == CANONICAL, "the write canonicalises once, at the column"
    assert body["phone"] == stored["stored_phone"], (
        "POST /customers must echo the stored phone, not null and not the raw typing"
    )


# -------------------------------------------------------------------- 2. lookup


@pytest.mark.parametrize(
    "spelling",
    [
        "+201055016569",
        "00201055016569",
        "01055016569",
        "0105 501 6569",
        "0105-501-6569",
    ],
)
async def test_every_egyptian_spelling_answers_the_same_row_and_the_same_stored_phone(
    monkeypatch: pytest.MonkeyPatch, spelling: str
) -> None:
    """S-02: one row, one id, one phone — whichever way the number is typed.

    ``find_by_phone`` is answered through the production matcher
    (``phone_candidates``), so the test measures the same seam the route uses.
    """
    row = _customer(phone=CANONICAL)

    async def _find(_session: Any, _tenant_id: Any, typed: str | None) -> Customer | None:
        return row if row.phone in phone_candidates(typed) else None

    _patch(monkeypatch, "find_by_phone", _find)

    response = await _call(
        "GET",
        "/api/v1/customers/lookup",
        permissions=OWNER,
        params={"phone": spelling},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(CUSTOMER_ID)
    assert body["phone"] == CANONICAL


@pytest.mark.parametrize("spelling", ["01055016569", "0105 501 6569"])
async def test_a_legacy_row_is_echoed_verbatim_and_never_re_normalised(
    monkeypatch: pytest.MonkeyPatch, spelling: str
) -> None:
    """The echo is the COLUMN, not a normalised re-rendering of it.

    Rows written before M12 still hold the national spelling. Matching reaches
    them through ``phone_candidates``' fallback, and the answer must hand back
    exactly what the row holds — a serializer that called ``normalize_phone`` on
    the way out would rewrite a stored value (and the client's next PATCH would
    then write that rewritten value back).
    """
    row = _customer(phone=LEGACY_STORED)

    async def _find(_session: Any, _tenant_id: Any, typed: str | None) -> Customer | None:
        return row if row.phone in phone_candidates(typed) else None

    _patch(monkeypatch, "find_by_phone", _find)

    response = await _call(
        "GET",
        "/api/v1/customers/lookup",
        permissions=OWNER,
        params={"phone": spelling},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(CUSTOMER_ID)
    assert body["phone"] == LEGACY_STORED, (
        f"lookup for '{spelling}' must return the stored value verbatim "
        f"(no re-normalisation): got {body['phone']!r}"
    )


# ---------------------------------------------------------------------- 3. list


async def test_the_list_carries_each_rows_phone() -> None:
    """The list and the lookup cannot disagree about one customer's number."""
    rows = [_customer(), _customer(id=uuid.uuid4(), name="سارة", phone="+201001234567")]

    response = await _call("GET", "/api/v1/customers", rows=rows, permissions=OWNER)

    assert response.status_code == 200, response.text
    assert [item["phone"] for item in response.json()["items"]] == [CANONICAL, "+201001234567"]


# --------------------------------------------------------------------- 4. patch


async def test_patch_echoes_the_phone_it_just_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    """The edit drawer's echo: the new number, from the row, not the old value."""
    row = _customer()

    async def _update(_session: Any, _tenant_id: Any, _cid: Any, **fields: Any) -> Customer:
        row.phone = fields.get("phone", row.phone)
        return row

    _patch(monkeypatch, "update_customer", _update)

    response = await _call(
        "PATCH",
        f"/api/v1/customers/{CUSTOMER_ID}",
        permissions=OWNER,
        body={"phone": "+201001234567"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["phone"] == "+201001234567"


# ----------------------------------------------------------------- 5. §146 guard


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/api/v1/customers", {"name": "منى", "phone": TYPED}),
        ("GET", "/api/v1/customers/lookup", None),
        ("GET", "/api/v1/customers", None),
        ("PATCH", f"/api/v1/customers/{CUSTOMER_ID}", {"phone": "+201001234567"}),
    ],
)
async def test_a_caller_without_pii_read_gets_null_on_every_one_of_the_four(
    monkeypatch: pytest.MonkeyPatch, method: str, path: str, body: Any
) -> None:
    """§146 is not weakened by the fix: `staff` writes numbers, it does not browse them.

    Same four routes, same rows, the only difference is the grant. If the echo
    ever stops depending on ``pii:read``, this is the test that says so — the
    privacy rule and the display bug are two different decisions and the fix for
    one must not silently delete the other.
    """
    row = _customer()

    async def _create(*_a: Any, **_k: Any) -> Customer:
        return row

    async def _find(*_a: Any, **_k: Any) -> Customer:
        return row

    async def _update(*_a: Any, **_k: Any) -> Customer:
        return row

    for name, fake in (
        ("create_customer", _create),
        ("find_by_phone", _find),
        ("update_customer", _update),
    ):
        _patch(monkeypatch, name, fake)

    response = await _call(
        method,
        path,
        rows=[row],
        permissions=STAFF,
        params={"phone": CANONICAL} if path.endswith("/lookup") else None,
        body=body,
    )

    assert response.status_code in (200, 201), response.text
    payload = response.json()
    items = payload["items"] if "items" in payload else [payload]
    assert [item["phone"] for item in items] == [None]
    assert [item["email"] for item in items] == [None]

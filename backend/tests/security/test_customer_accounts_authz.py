"""Customer accounts: who may do what, proven on the real mounted routes.

The cashier takes payments and deposits. Opening credit, adjusting a balance and reversing an
entry change what the shop is owed, so they are the manager's and the owner's (pos:override).
"""

from __future__ import annotations

import uuid

import pytest

from app.main import create_app
from app.modules.customer_accounts.router import _accounts_gate
from tests.security.test_role_authz_matrix import _ctx_for, _status_for

# Fixed ids, never uuid4(): these feed the parametrized test ids, so a random value
# makes every process collect a different id list and pytest-xdist refuses to run
# the suite ("Different tests were collected between gw0 and gwN").
CUSTOMER = uuid.UUID("57f62bc3-9081-4b03-8d89-4f32ec6bc88c")
ENTRY = uuid.UUID("be031538-638e-4374-8c81-609a47f778f1")

# (method, path, body, who may reach it)
_ROUTES = [
    ("PUT", f"/api/v1/customer-accounts/{CUSTOMER}", {"credit_limit": "500"}, {"owner", "manager"}),
    (
        "POST",
        f"/api/v1/customer-accounts/{CUSTOMER}/adjustments",
        {"amount": "5", "reason": "x"},
        {"owner", "manager"},
    ),
    (
        "POST",
        f"/api/v1/customer-accounts/entries/{ENTRY}/reverse",
        {"reason": "x"},
        {"owner", "manager"},
    ),
    (
        "POST",
        f"/api/v1/customer-accounts/{CUSTOMER}/payments",
        {"amount": "5"},
        {"owner", "manager", "staff"},
    ),
    (
        "POST",
        f"/api/v1/customer-accounts/{CUSTOMER}/deposits",
        {"amount": "5"},
        {"owner", "manager", "staff"},
    ),
    ("GET", f"/api/v1/customer-accounts/{CUSTOMER}", None, {"owner", "manager", "staff"}),
    ("GET", f"/api/v1/customer-accounts/{CUSTOMER}/statement", None, {"owner", "manager", "staff"}),
]


@pytest.mark.parametrize(
    "role", ["owner", "admin", "manager", "cashier", "staff", "billing_manager"]
)
@pytest.mark.parametrize("method,path,body,allowed", _ROUTES)
async def test_each_role_gets_exactly_what_it_should(role, method, path, body, allowed) -> None:
    # The six seeded roles (settings-system Phase 3): cashier holds exactly the
    # staff grant and admin holds the manager grant, so each inherits the
    # other's cells; billing_manager holds only billing codes and is allowed
    # nowhere on these finance routes.
    expected = set(allowed)
    if "staff" in allowed:
        expected.add("cashier")
    if "manager" in allowed:
        expected.add("admin")
    app = create_app()
    # This matrix proves the role permissions on the routes, not product access. The stub session
    # cannot answer the application gate (it reads the account's lifecycle state), so the gate is
    # passed here and proven on its own in tests/test_customer_accounts_gate_wiring.py.
    app.dependency_overrides[_accounts_gate] = lambda: None
    try:
        status = await _status_for(app, _ctx_for(role), method, path, body)
    except Exception:  # noqa: BLE001 - the stub session blew up INSIDE the handler
        # an exception in the handler body means the permission gate already let the role in
        status = 500
    if role in expected:
        assert status not in (401, 403), (role, method, path, status)
    else:
        assert status == 403, (role, method, path, status)


async def test_the_cashier_cannot_open_credit_for_anyone() -> None:
    # the single most dangerous gap: a till operator granting unlimited credit
    app = create_app()
    status = await _status_for(
        app,
        _ctx_for("staff"),
        "PUT",
        f"/api/v1/customer-accounts/{CUSTOMER}",
        {"credit_limit": None},
    )
    assert status == 403

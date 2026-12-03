"""§146 — the pii:read grant that makes a customer's phone visible at all.

Live evidence this closes (fihrist.world, owner token, 2026-12-03):
``POST /customers`` and ``GET /customers/lookup`` both returned
``CustomerSummary.phone == null`` for a number that had been stored and matched.
Root cause was not the summary builder: no role ever held ``pii:read`` — the
permission did not exist in the seed or in any migration — so
``_customer_summary`` redacted ``phone``/``email`` for every caller, the owner
included.

No database is required: the role matrix is read from the provisioning seed, and
``_customer_summary`` is pure once it has a row-like object.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.field_auth import redact_customer
from app.modules.customers.routers._deps import _customer_summary

_provision_path = Path(__file__).resolve().parents[1] / "scripts" / "provision.py"
_spec = importlib.util.spec_from_file_location("_provision_seed_pii", _provision_path)
_provision = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_provision)  # type: ignore[union-attr]

ROLE_MATRIX: dict[str, list[str]] = _provision.ROLE_MATRIX  # type: ignore[assignment]
EXTRA_PERMISSIONS: list[tuple[str, str, str]] = _provision.EXTRA_PERMISSIONS  # type: ignore[assignment]

PHONE = "01012345678"


def _customer() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        name="منى عبد الرحمن",
        phone=PHONE,
        email="mona@example.com",
        lifetime_value="0.00",
        is_blocked=False,
    )


def test_the_permission_exists_in_the_seed() -> None:
    """A grant to a permission that was never created is a no-op — that was the bug."""
    codes = {code for _resource, _action, code in EXTRA_PERMISSIONS}
    assert "pii:read" in codes


def test_owner_holds_pii_read_and_the_lower_roles_do_not() -> None:
    assert "pii:read" in ROLE_MATRIX["owner"]
    assert "pii:read" not in ROLE_MATRIX["manager"]
    assert "pii:read" not in ROLE_MATRIX["staff"]


def test_the_owner_summary_carries_the_phone_the_counter_typed() -> None:
    summary = _customer_summary(_customer(), permission_codes=set(ROLE_MATRIX["owner"]))
    assert summary["phone"] == PHONE
    assert summary["email"] == "mona@example.com"


def test_a_staff_summary_still_redacts_the_phone() -> None:
    """§146 is not weakened: the counter's role writes a number, it does not browse them."""
    summary = _customer_summary(_customer(), permission_codes=set(ROLE_MATRIX["staff"]))
    assert summary["phone"] is None
    assert summary["email"] is None


@pytest.mark.parametrize("granted,expected", [(True, PHONE), (False, None)])
def test_redaction_turns_on_exactly_the_grant(granted: bool, expected: str | None) -> None:
    perms = {"customers:read"} | ({"pii:read"} if granted else set())
    assert redact_customer({"phone": PHONE}, permission_codes=perms)["phone"] == expected

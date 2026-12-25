"""Shared dependencies and helpers for customer routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.core.contact_norm import normalize_email, normalize_phone
from app.modules.identity.deps import TenantContext, require_permission

WriteCtx = Annotated[TenantContext, Depends(require_permission("customers:write"))]
# P4 — the seeded matrix (scripts/provision.py ROLE_MATRIX) grants
# ``customers:read`` and ``customers:write`` as separate codes, so a read that
# resolved tenancy only (``TenantCtxDep``) let any member of the tenant pull the
# whole customer book. The five customer reads are gated on the read code now;
# the settings-screen read below is gated on ``settings:read`` for the same
# reason — its three siblings in this file already required ``settings:write``.
ReadCtx = Annotated[TenantContext, Depends(require_permission("customers:read"))]
SettingsReadCtx = Annotated[TenantContext, Depends(require_permission("settings:read"))]


def _customer_summary(customer, *, permission_codes: set[str] | None = None) -> dict:
    """Serialize a customer — §146: PII fields redacted without pii:read permission."""
    from app.core.field_auth import redact_customer

    raw = {
        "id": str(customer.id),
        "name": customer.name,
        "phone": customer.phone,
        "email": customer.email,
        "lifetime_value": str(customer.lifetime_value),
        "is_blocked": bool(customer.is_blocked),
        "created_at": customer.created_at.isoformat()
        if getattr(customer, "created_at", None)
        else None,
        "is_archived": getattr(customer, "deleted_at", None) is not None,
    }
    # Money/row extras (balance, nearest due, tags...) ride on the row when
    # the caller fetched them (list page, lookup, update echo); the schema
    # defaults cover a brand-new customer who cannot owe anything yet.
    extras = getattr(customer, "_page_extras", None)
    if extras:
        raw.update(extras)
    if permission_codes is None:
        return raw
    redacted = redact_customer(raw, permission_codes=permission_codes)
    redacted["pii_redacted"] = "pii:read" not in permission_codes
    return redacted


def _canonicalize_contact_fields(fields: dict) -> dict:
    """M12: the ``If-Match`` branch must store canonical contacts too.

    That branch writes through ``apply_versioned_update`` — plain column values,
    straight into one UPDATE — so it skipped the normalization the service does,
    and a local spelling typed into a drawer still recreated the duplicate M12
    exists to remove. ``phone`` is a uniqueness key, so an unparseable value
    raises here exactly as it does in the service
    (``ContactNormalizationError`` is the project's own 400).

    Only this branch: the service re-reads the RAW typing to match legacy rows
    that still hold it, so canonicalizing before that call would blind it.
    """
    if fields.get("phone") is not None:
        fields["phone"] = normalize_phone(fields["phone"])
    if fields.get("email") is not None:
        fields["email"] = normalize_email(fields["email"])
    return fields

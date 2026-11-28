"""Common constants and validation helpers for catalog services."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from sqlalchemy import or_
from sqlalchemy.sql.elements import ColumnElement

from app.core.tenancy import current_scope

_PRODUCT_STATUSES = {"draft", "active", "archived"}

# §179 closed vocabulary — one importer cannot invent "EAN13" while another
# writes "ean-13" and split the same barcode across two rows.
IDENTIFIER_TYPES = {"gtin", "ean", "upc", "barcode", "qr_token", "external", "egs", "gs1"}


def _to_decimal(value: object, field: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{field} must be a valid number") from exc


def _positive_decimal(value: object, field: str) -> Decimal:
    amount = _to_decimal(value, field)
    if amount <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return amount


def workspace_scope_filter(model: type) -> ColumnElement[bool] | None:
    """The row filter a scoped request must apply, or None when unscoped.

    ``WorkspaceScopeMixin`` gives every commercial row a nullable ``workspace_id``
    and stamps it from the request scope on INSERT — but a nullable column does
    not isolate anything on its own: a read keyed on ``id + tenant_id`` returned
    another workspace's product inside the same tenant. The rule here is the one
    the column documents: a scoped request sees its own workspace's rows plus the
    tenant-wide ones (NULL), and never a sibling workspace's. An unscoped caller
    (worker, job, migration) keeps the tenant-wide view, which is why the
    predicate is returned rather than applied.
    """
    workspace_id, _location_id = current_scope()
    if workspace_id is None:
        return None
    column = model.workspace_id
    return or_(column.is_(None), column == workspace_id)

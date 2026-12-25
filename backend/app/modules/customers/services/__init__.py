"""Customer services package — re-exports every public symbol."""

from app.modules.customers.services._common import (
    _RESOLVE_ATTEMPTS,
    _canonical_or_raw,
    _now,
    redacted_customer_extra,
)
from app.modules.customers.services.customer import CustomerService
from app.modules.customers.services.merge import IdentityMergeService
from app.modules.customers.services.query_360 import Customer360Query

__all__ = [
    "CustomerService",
    "Customer360Query",
    "IdentityMergeService",
    # _common re-exports
    "_RESOLVE_ATTEMPTS",
    "_canonical_or_raw",
    "_now",
    "redacted_customer_extra",
]

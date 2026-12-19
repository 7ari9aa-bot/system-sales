"""Common constants, helpers, and validation for inventory services."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

# These four are pure re-exports: services/__init__.py pulls them from this
# module — removing them (a ruff F401 sweep read them as dead) broke the
# package import chain for every inventory consumer.
from app.modules.errors import (  # noqa: F401
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.modules.orders.errors import InsufficientStockError  # noqa: F401

_DIRECTIONS = {"in", "out", "adjust"}
# Availability directions: they change `reserved`, never `on_hand`, and are
# written only by reserve()/release() — hence their absence from
# _DIRECTIONS and from the route's direction pattern.
_AVAILABILITY_DIRECTIONS = {"hold", "release"}

# The ledger's reason vocabulary — a CLOSED set (M9).
PHYSICAL_MOVEMENT_REASONS: frozenset[str] = frozenset(
    {
        "purchase",
        "sale",
        "return",
        "return_reversal",
        "transfer_in",
        "transfer_out",
        "adjustment",
        "damage",
        # Goods LEAVING the shop back to a supplier (`return` is a CUSTOMER bringing goods in).
        # Written only by the purchasing service (reference_type='supplier_return'); it is
        # deliberately NOT in the hand-written API pattern below.
        "supplier_return",
        # The supplier REFUSED those goods and they went back on the shelf. Not `return_reversal`:
        # that one undoes a CUSTOMER return, and a report filtering on it must not mix the two.
        "supplier_return_reversal",
        # The quantity a merchant already had on the shelf the day they moved to Fihrist. Written
        # only by the data import (reference_type='import_session'), once per variant and
        # warehouse. Not `adjustment`: a report of corrections must not swallow the starting
        # position, and not `purchase`: nothing was bought, so it must never feed cost of goods.
        "opening_stock",
        # A CONFIRMED sale reversed because it should never have existed (wrong size, wrong price).
        # Not `return`: the customer did not bring anything back, and a return report that counted
        # these would show returns for sales that never happened. Written only by the POS void.
        "void",
    }
)
#: Reasons only a domain service may write. A person typing one into POST /inventory/movements
#: would fake goods leaving to a supplier that no document claims, or a starting position that
#: no import recorded.
SERVICE_ONLY_MOVEMENT_REASONS: frozenset[str] = frozenset(
    {
        "supplier_return",
        "supplier_return_reversal",
        "opening_stock",
        "void",
        # INV-04: a hand-written movement naming one of these fakes a document
        # that does not exist — stock indistinguishable from a real purchase
        # or sale, with no cost/FIFO/supplier-balance effect. Only the domain
        # services that own those documents may write them.
        "purchase",
        "sale",
        "return",
        "return_reversal",
        "transfer_in",
        "transfer_out",
    }
)
#: The only reasons a person may type into POST /inventory/movements.
MANUAL_MOVEMENT_REASONS: frozenset[str] = PHYSICAL_MOVEMENT_REASONS - SERVICE_ONLY_MOVEMENT_REASONS
AVAILABILITY_MOVEMENT_REASONS: frozenset[str] = frozenset({"reservation", "reservation_release"})
MOVEMENT_REASONS: frozenset[str] = PHYSICAL_MOVEMENT_REASONS | AVAILABILITY_MOVEMENT_REASONS
#: `reference_type` of a durable reservation, so a release names what it freed.
RESERVATION_REFERENCE = "inventory_reservation"

#: Patterns for the request models: a whitelist the API document can show.
MOVEMENT_DIRECTION_PATTERN = "^(?:" + "|".join(sorted(_DIRECTIONS)) + ")$"
MOVEMENT_REASON_PATTERN = (
    "^(?:" + "|".join(sorted(PHYSICAL_MOVEMENT_REASONS - SERVICE_ONLY_MOVEMENT_REASONS)) + ")$"
)
#: The read filter may name ANY reason — the hold rows are what an auditor
#: reconciling on_hand against available has to be able to ask for.
MOVEMENT_REASON_FILTER_PATTERN = "^(?:" + "|".join(sorted(MOVEMENT_REASONS)) + ")$"

_TRANSFER_STATUSES = {"draft", "in_transit"}


def _now() -> datetime:
    return datetime.now(UTC)


def _positive_int(quantity: object, field: str = "quantity") -> int:
    # Strict (INV-18): int(1.9) silently truncated to 1 and int(True) to 1 —
    # a typed quantity must be the quantity that moves.
    if isinstance(quantity, bool):
        raise ValueError(f"{field} must be an integer")
    if isinstance(quantity, float):
        if not quantity.is_integer():
            raise ValueError(f"{field} must be an integer")
        quantity = int(quantity)
    if isinstance(quantity, str):
        text = quantity.strip()
        if not text.lstrip("-").isdigit():
            raise ValueError(f"{field} must be an integer")
        quantity = int(text)
    try:
        value = int(quantity)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if str(value) != str(quantity).strip() and not isinstance(quantity, int):
        raise ValueError(f"{field} must be an integer")
    if value <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return value


def check_movement_shape(direction: str, reason: str) -> None:
    """Reject a reason/direction pair the ledger cannot be read back.

    Runs BEFORE any session access, so junk input is a 400 rather than a query
    that happens to fail later. A physical reason must ride a physical direction
    and an availability reason must ride `hold`/`release`: mixing them is how a
    hold would read as goods leaving the warehouse. An unknown direction stays a
    ValueError, which is what `move` has always raised for it.
    """
    if reason not in MOVEMENT_REASONS:
        raise ValidationError(
            f"reason must be one of {sorted(MOVEMENT_REASONS)}",
            details={"reason": reason},
        )
    if direction not in _DIRECTIONS | _AVAILABILITY_DIRECTIONS:
        raise ValueError(
            f"direction must be one of {sorted(_DIRECTIONS | _AVAILABILITY_DIRECTIONS)}"
        )
    physical = direction in _DIRECTIONS
    if physical == (reason in AVAILABILITY_MOVEMENT_REASONS):
        raise ValidationError(
            f"direction {direction!r} does not pair with reason {reason!r}: "
            f"'in|out|adjust' take {sorted(PHYSICAL_MOVEMENT_REASONS)}, "
            f"'hold|release' take {sorted(AVAILABILITY_MOVEMENT_REASONS)}",
            details={"direction": direction, "reason": reason},
        )


def check_physical_settlement(
    *,
    on_hand: int,
    quantity: int,
    variant_id: UUID,
    warehouse_id: UUID,
    context: str | None = None,
) -> int:
    """The `out` quantity a settling event may book, or a loud refusal."""
    if quantity > on_hand:
        raise InsufficientStockError(
            "insufficient stock to settle this sale",
            details={
                "variant_id": str(variant_id),
                "warehouse_id": str(warehouse_id),
                "on_hand": on_hand,
                "requested": quantity,
                "context": context,
            },
        )
    return quantity

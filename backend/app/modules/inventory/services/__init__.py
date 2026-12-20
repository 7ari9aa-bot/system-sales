"""Inventory services package — combines mixins into InventoryService."""

from __future__ import annotations

from ._common import (
    AVAILABILITY_MOVEMENT_REASONS,
    MOVEMENT_DIRECTION_PATTERN,
    MOVEMENT_REASON_FILTER_PATTERN,
    MOVEMENT_REASON_PATTERN,
    MOVEMENT_REASONS,
    PHYSICAL_MOVEMENT_REASONS,
    RESERVATION_REFERENCE,
    ConflictError,
    InsufficientStockError,
    NotFoundError,
    ValidationError,
    check_movement_shape,
    check_physical_settlement,
)
from .balances import BalanceServiceMixin
from .bundles import InventoryBundleService
from .channel_allocation import ChannelAllocationService
from .locations import WarehouseLocationService
from .movements import MovementServiceMixin
from .quality import QualityInspectionService
from .replenishment import ReplenishmentService
from .reporting import InventoryReportingService
from .reservations import InventoryReservationService
from .stockouts import note_stockout_baseline, sellable_of, sync_stockout
from .stocktakes import StocktakeService
from .traceability import TraceabilityService
from .transfers import TransferServiceMixin
from .valuation import ValuationService
from .warehouses import WarehouseService


class InventoryService(BalanceServiceMixin, MovementServiceMixin, TransferServiceMixin):
    """All stock business rules; static methods taking (session, tenant_id)."""

    # Stockout recording, for writers outside inventory that change
    # sellable stock (POS return condition, purchasing receipt
    # quarantine): they reach it through this public surface.
    sync_stockout = staticmethod(sync_stockout)
    sellable_of = staticmethod(sellable_of)
    note_stockout_baseline = staticmethod(note_stockout_baseline)


__all__ = [
    "InventoryService",
    "InventoryReservationService",
    "StocktakeService",
    "QualityInspectionService",
    "WarehouseLocationService",
    "ReplenishmentService",
    "ValuationService",
    "InventoryBundleService",
    "TraceabilityService",
    "InventoryReportingService",
    "ChannelAllocationService",
    "WarehouseService",
    "ConflictError",
    "NotFoundError",
    "ValidationError",
    "InsufficientStockError",
    "check_movement_shape",
    "check_physical_settlement",
    "PHYSICAL_MOVEMENT_REASONS",
    "AVAILABILITY_MOVEMENT_REASONS",
    "MOVEMENT_REASONS",
    "RESERVATION_REFERENCE",
    "MOVEMENT_DIRECTION_PATTERN",
    "MOVEMENT_REASON_PATTERN",
    "MOVEMENT_REASON_FILTER_PATTERN",
    "BalanceServiceMixin",
    "MovementServiceMixin",
    "TransferServiceMixin",
]

"""INVENTORY routes — balances, movement ledger, recording movements."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.modules.applications.dependencies import workspace_gate
from app.modules.errors import NotFoundError, ValidationError
from app.modules.identity.deps import (
    TenantContext,
    TenantCtxDep,
    get_tenant_ctx,
    require_permission,
)
from app.modules.inventory.reconciliation import InventoryReconciliationService
from app.modules.inventory.service import (
    MOVEMENT_DIRECTION_PATTERN,
    MOVEMENT_REASON_FILTER_PATTERN,
    MOVEMENT_REASON_PATTERN,
    ChannelAllocationService,
    InventoryReportingService,
    InventoryService,
    QualityInspectionService,
    ReplenishmentService,
    StocktakeService,
    TraceabilityService,
    ValuationService,
    WarehouseLocationService,
)
from app.modules.inventory.services.expiry import expiry_report
from app.modules.inventory.services.screens import visible_screens


async def _inventory_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """Balances and movements are part of the core product, not an add-on."""
    return await workspace_gate("retail.core", ctx)


router = APIRouter(
    prefix="/inventory",
    tags=["inventory"],
    dependencies=[Depends(_inventory_gate)],
)


def _purchasing_service():
    """The one inventory -> purchasing seam (cost reads/writes live there)."""
    from app.modules.purchasing import service

    return service


def _may_see_cost(ctx: TenantContext) -> bool:
    """Cost/valuation money gate (INV-06): owner money-read or the manager
    inventory-write grant. Frontline staff/cashier hold inventory:read for
    stock counts; that must not open purchase costs or stock valuation."""
    return bool({"purchasing:read", "finance:read", "inventory:write"} & set(ctx.permission_codes))


def _require_cost(ctx: TenantContext) -> None:
    if not _may_see_cost(ctx):
        from app.core.errors import PermissionDeniedError

        raise PermissionDeniedError("missing permission: purchasing:read")


class MovementRequest(BaseModel):
    variant_id: uuid.UUID
    warehouse_id: uuid.UUID
    # `hold`/`release` are deliberately absent: they pair with the reservation
    # machinery, and a hand-written one would fake a hold nothing can release.
    direction: str = Field(pattern=MOVEMENT_DIRECTION_PATTERN)
    # 0 only for adjust (counted zero); enforced in the route (INV-18).
    quantity: int = Field(ge=0)
    # Closed vocabulary (M9) — was free text, so the ledger could not be
    # grouped, filtered or reconciled. Default kept for existing callers.
    reason: str = Field(default="adjustment", pattern=MOVEMENT_REASON_PATTERN)


@router.get("/balances")
async def list_balances(
    ctx: TenantCtxDep,
    variant_id: uuid.UUID | None = None,
    warehouse_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Balances, optionally for one item or one warehouse.

    The filters are not decoration: a shop with thousands of items reads one item's balance with
    ``?variant_id=``, and a filter this route accepts but ignores answers with a wrong row.
    """
    rows = await InventoryService.list_balances(
        ctx.session,
        ctx.tenant_id,
        variant_id=variant_id,
        warehouse_id=warehouse_id,
        limit=limit,
        offset=offset,
    )
    return [
        {
            "variant_id": str(b.variant_id),
            "warehouse_id": str(b.warehouse_id),
            "on_hand": b.on_hand,
            "reserved": b.reserved,
        }
        for b in rows
    ]


@router.get("/movements")
async def list_movements(
    ctx: TenantCtxDep,
    variant_id: uuid.UUID | None = None,
    reason: Annotated[str | None, Query(pattern=MOVEMENT_REASON_FILTER_PATTERN)] = None,
    reservation_id: uuid.UUID | None = None,
    warehouse_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """The stock ledger, newest first.

    `reservation_id` answers "what reserved this, and was it released": it
    returns the hold row behind that reservation plus every release row that
    names it. `reason` is filtered against the closed vocabulary, so a typo is a
    422 rather than a silently empty 200.

    `offset` walks the ledger a page at a time. Without it the only window a
    caller could see was the newest `limit` rows, so the movements screen — which
    searched and date-filtered what it had already loaded — showed an empty month
    to any shop past that count and totalled only the window. The service always
    paged; the route simply never said so.

    `warehouse_id` scopes the ledger to one branch. The stock grid filters by branch, so a ledger
    that kept summing every branch would contradict the row it was opened from.
    """
    rows = await InventoryService.list_movements(
        ctx.session,
        ctx.tenant_id,
        variant_id=variant_id,
        reason=reason,
        reservation_id=reservation_id,
        warehouse_id=warehouse_id,
        limit=limit,
        offset=offset,
    )
    from app.modules.identity.service import UserService

    actor_names = await UserService.names(ctx.session, {m.actor_user_id for m in rows} - {None})
    return [
        {
            "id": str(m.id),
            "variant_id": str(m.variant_id),
            "warehouse_id": str(m.warehouse_id),
            "direction": m.direction,
            "quantity": m.quantity,
            "reason": m.reason,
            "reference_type": m.reference_type,
            "reference_id": str(m.reference_id) if m.reference_id else None,
            "balance_after": m.balance_after,
            # The ledger's own order. Two rows written inside one sale share a `created_at`
            # to the microsecond, so a client that replayed the log by time could not say
            # which came first; `ledger_seq` is the sequence the database assigned, and it is
            # the only order the chain can be verified against.
            "ledger_seq": m.ledger_seq,
            "created_at": m.created_at.isoformat(),
            "actor_user_id": str(m.actor_user_id) if m.actor_user_id else None,
            "actor_name": actor_names.get(m.actor_user_id),
        }
        for m in rows
    ]


@router.post("/movements", status_code=201)
async def record_movement(
    body: MovementRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """A stock movement is an accounting event: it moves `on_hand` for real, so
    it needs the write permission instead of merely being logged in. Reservations
    move `reserved` through `InventoryService.reserve`/`release` on the order
    path, never through this route."""
    if body.quantity == 0 and body.direction != "adjust":
        raise ValidationError("quantity must be greater than zero")
    movement = await InventoryService.move(
        ctx.session,
        ctx.tenant_id,
        body.variant_id,
        body.warehouse_id,
        direction=body.direction,
        quantity=body.quantity,
        reason=body.reason,
        actor_user_id=ctx.user.id,
    )
    return {
        "id": str(movement.id),
        "balance_after": movement.balance_after,
    }


class OpeningStockRequest(BaseModel):
    variant_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity: int = Field(gt=0, le=1_000_000)
    # What the shop says a piece cost, when it knows. NULL = unknown, never
    # zero: an unknown cost must not price the stock as free.
    unit_cost: Decimal | None = Field(default=None, ge=0)


@router.post("/opening-stock", status_code=201)
async def record_opening_stock(
    body: OpeningStockRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """The starting position, as its own recorded movement.

    Opening stock written through the manual movements route had to call
    itself `adjustment` (`opening_stock` is service-only, so nobody can fake
    a starting position), which polluted every correction report with the
    day the shop moved to FIHRIST. This route is the service writing it:
    reason `opening_stock`, the stated cost on the movement, and the
    moving average seeded only when none exists yet — never overwritten.
    """
    if body.unit_cost is not None:
        _require_cost(ctx)
        CostService = _purchasing_service().CostService

        await CostService.set_opening(
            ctx.session, ctx.tenant_id, body.variant_id, unit_cost=body.unit_cost
        )
    movement = await InventoryService.move(
        ctx.session,
        ctx.tenant_id,
        body.variant_id,
        body.warehouse_id,
        direction="in",
        quantity=body.quantity,
        reason="opening_stock",
        actor_user_id=ctx.user.id,
        cost_value=body.unit_cost,
    )
    return {
        "id": str(movement.id),
        "balance_after": movement.balance_after,
        "reason": movement.reason,
    }


class MovementBatchRequest(BaseModel):
    movements: list[MovementRequest] = Field(min_length=1, max_length=500)


@router.post("/movements/batch", status_code=201)
async def record_movement_batch(
    body: MovementBatchRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """A batch of movements in ONE transaction (warehouse distribution).

    The browser used to fan distribution out into one request per warehouse:
    a failure halfway left half the stock distributed and a retry doubled
    the legs that had landed. All-or-nothing here, lock-ordered in the
    service, and the path is idempotency-guarded so a lost response replays
    instead of distributing twice.
    """
    for move in body.movements:
        if move.quantity == 0 and move.direction != "adjust":
            raise ValidationError("quantity must be greater than zero")
    made = await InventoryService.move_many(
        ctx.session,
        ctx.tenant_id,
        [move.model_dump() for move in body.movements],
        actor_user_id=ctx.user.id,
    )
    return {"movements": [{"id": str(m.id), "balance_after": m.balance_after} for m in made]}


class OpeningStockBatchRequest(BaseModel):
    items: list[OpeningStockRequest] = Field(min_length=1, max_length=500)


@router.post("/opening-stock/batch", status_code=201)
async def record_opening_stock_batch(
    body: OpeningStockBatchRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """Opening balances for many warehouses in ONE transaction.

    Warehouse distribution of a new product's opening balance is both facts
    at once: each leg is an `opening_stock` movement (never an `adjustment`
    masquerade), and the legs land all-or-nothing — a failure halfway used
    to leave half the starting position distributed and a retry doubled the
    legs that had landed. The stated cost seeds the moving average once per
    variant (a typed zero is unknown, never a known-zero cost), and the
    opening-stock idempotency prefix replays a lost response instead of
    re-distributing.
    """
    if any(item.unit_cost is not None for item in body.items):
        _require_cost(ctx)
        CostService = _purchasing_service().CostService

        seeded: set[uuid.UUID] = set()
        for item in body.items:
            if item.unit_cost is not None and item.variant_id not in seeded:
                seeded.add(item.variant_id)
                await CostService.set_opening(
                    ctx.session, ctx.tenant_id, item.variant_id, unit_cost=item.unit_cost
                )
    made = await InventoryService.move_many(
        ctx.session,
        ctx.tenant_id,
        [
            {
                "variant_id": item.variant_id,
                "warehouse_id": item.warehouse_id,
                "direction": "in",
                "quantity": item.quantity,
                "reason": "opening_stock",
                "cost_value": item.unit_cost,
            }
            for item in body.items
        ],
        actor_user_id=ctx.user.id,
    )
    return {
        "movements": [
            {"id": str(m.id), "balance_after": m.balance_after, "reason": m.reason} for m in made
        ]
    }


def _finding_out(f) -> dict:
    return {
        "id": str(f.id),
        "check": f.check_kind,
        "warehouse_id": str(f.warehouse_id) if f.warehouse_id else None,
        "variant_id": str(f.variant_id) if f.variant_id else None,
        "movement_id": str(f.movement_id) if f.movement_id else None,
        "expected": f.expected,
        "actual": f.actual,
        "status": f.status,
        "note": f.note,
        "created_at": f.created_at.isoformat(),
    }


@router.get("/reconciliation/findings")
async def list_reconciliation_findings(ctx: TenantCtxDep, status: str = "OPEN"):
    """§188: discrepancies are records, not log lines. OPEN by default."""
    rows = await InventoryReconciliationService.list_findings(
        ctx.session, ctx.tenant_id, status=status
    )
    return [_finding_out(f) for f in rows]


@router.post("/reconciliation/run")
async def run_reconciliation(
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """Check the ledger against the projection now, and answer what it found.

    The check only ran as a scheduled job, so a shop had no way to ask "is my ledger clean
    right now?" and the findings on screen were whatever the last run left behind — measured
    live as 150 open findings with zero ever resolved while the same rows replayed clean.
    """
    return await InventoryReconciliationService.reconcile_tenant(ctx.session, ctx.tenant_id)


class ResolveFindingRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


@router.post("/reconciliation/findings/{finding_id}/resolve")
async def resolve_reconciliation_finding(
    finding_id: uuid.UUID,
    body: ResolveFindingRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """OPEN → RESOLVED, once. Resolving says "I looked and this is fine" —
    it never edits the ledger or the balance."""
    finding = await InventoryReconciliationService.resolve_finding(
        ctx.session,
        ctx.tenant_id,
        finding_id,
        resolved_by=ctx.user.id,
        note=body.note,
    )
    return _finding_out(finding)


# ------------------------------------------------ locations & relocation ----


class LocationCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code: str = Field(min_length=1, max_length=63)
    kind: str = Field(
        default="bin",
        pattern="^(receiving|qc|storage|picking|packing|returns|quarantine|damaged|zone|rack|shelf|bin)$",
    )
    parent_id: uuid.UUID | None = None
    capacity: int | None = None
    notes: str | None = Field(default=None, max_length=2000)


class LocationOut(BaseModel):
    id: str
    warehouse_id: str
    name: str
    code: str
    kind: str
    parent_id: str | None
    capacity: int | None
    is_active: bool
    notes: str | None


class RelocateRequest(BaseModel):
    variant_id: uuid.UUID
    warehouse_id: uuid.UUID
    from_location_id: uuid.UUID
    to_location_id: uuid.UUID
    quantity: int = Field(gt=0)


@router.get("/warehouses")
async def list_warehouses(ctx: TenantCtxDep, include_inactive: bool = False):
    """The shop's active warehouses, in creation order.

    ``include_inactive`` is for the settings page only: a retired warehouse
    stays listed there so the owner can reactivate it. Every other caller
    (pickers, stock screens) sees active rows only — a retired warehouse
    must never be offered as a place to put stock.
    """
    from sqlalchemy import select

    from app.modules.inventory.models import Warehouse

    conditions = [Warehouse.tenant_id == ctx.tenant_id]
    if not include_inactive:
        conditions.append(Warehouse.is_active.is_(True))
    q = select(Warehouse).where(*conditions).order_by(Warehouse.created_at.asc())
    rows = list((await ctx.session.execute(q)).scalars())
    return [_warehouse_out(w) for w in rows]


def _warehouse_out(w) -> dict:
    return {
        "id": str(w.id),
        "name": w.name,
        "code": w.code,
        "address": w.address,
        "is_active": w.is_active,
    }


class CreateWarehouseRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code: str | None = Field(default=None, max_length=31)
    address: str | None = Field(default=None, max_length=1000)


class UpdateWarehouseRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    address: str | None = Field(default=None, max_length=1000)
    is_active: bool | None = None


@router.post("/warehouses", status_code=201)
async def create_warehouse(
    body: CreateWarehouseRequest,
    ctx: Annotated[TenantContext, Depends(require_permission("settings:write"))],
):
    """A second warehouse (D26, round 2): the shop's stockrooms, at last
    creatable through the product. A code the caller spells out must be
    free; without one it is derived from the name."""
    from app.modules.inventory.services.warehouses import WarehouseService

    row = await WarehouseService.create(
        ctx.session, ctx.tenant_id, name=body.name, code=body.code, address=body.address
    )
    return _warehouse_out(row)


@router.get("/warehouses/{warehouse_id}")
async def get_warehouse(warehouse_id: uuid.UUID, ctx: TenantCtxDep):
    """One warehouse, active or retired — a retired row stays readable so
    the settings page can offer to reactivate it."""
    from app.modules.inventory.services.warehouses import WarehouseService

    row = await WarehouseService.get(ctx.session, ctx.tenant_id, warehouse_id)
    return _warehouse_out(row)


@router.patch("/warehouses/{warehouse_id}")
async def update_warehouse(
    warehouse_id: uuid.UUID,
    body: UpdateWarehouseRequest,
    ctx: Annotated[TenantContext, Depends(require_permission("settings:write"))],
):
    """Rename, or retire / reactivate. Retiring the last active warehouse,
    or one still holding stock, is refused — the service says why."""
    from app.modules.inventory.services.warehouses import WarehouseService

    row = await WarehouseService.update(
        ctx.session,
        ctx.tenant_id,
        warehouse_id,
        name=body.name,
        address=body.address,
        is_active=body.is_active,
    )
    return _warehouse_out(row)


@router.get("/warehouses/{warehouse_id}/locations", response_model=list[LocationOut])
async def list_warehouse_locations(warehouse_id: uuid.UUID, ctx: TenantCtxDep):
    rows = await WarehouseLocationService.list_locations(ctx.session, ctx.tenant_id, warehouse_id)
    return [
        LocationOut(
            id=str(r.id),
            warehouse_id=str(r.warehouse_id),
            name=r.name,
            code=r.code,
            kind=r.kind,
            parent_id=str(r.parent_id) if r.parent_id else None,
            capacity=r.capacity,
            is_active=r.is_active,
            notes=r.notes,
        )
        for r in rows
    ]


@router.post("/warehouses/{warehouse_id}/locations", status_code=201, response_model=LocationOut)
async def create_warehouse_location(
    warehouse_id: uuid.UUID,
    body: LocationCreateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    loc = await WarehouseLocationService.create_location(
        ctx.session,
        ctx.tenant_id,
        warehouse_id=warehouse_id,
        name=body.name,
        code=body.code,
        kind=body.kind,
        parent_id=body.parent_id,
        capacity=body.capacity,
        notes=body.notes,
    )
    return LocationOut(
        id=str(loc.id),
        warehouse_id=str(loc.warehouse_id),
        name=loc.name,
        code=loc.code,
        kind=loc.kind,
        parent_id=str(loc.parent_id) if loc.parent_id else None,
        capacity=loc.capacity,
        is_active=loc.is_active,
        notes=loc.notes,
    )


class PutawayRequest(BaseModel):
    variant_id: uuid.UUID
    warehouse_id: uuid.UUID
    to_location_id: uuid.UUID
    quantity: int = Field(gt=0)


@router.post("/relocate", status_code=201)
async def relocate_stock(
    body: RelocateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    mov = await WarehouseLocationService.relocate(
        ctx.session,
        ctx.tenant_id,
        variant_id=body.variant_id,
        warehouse_id=body.warehouse_id,
        from_location_id=body.from_location_id,
        to_location_id=body.to_location_id,
        quantity=body.quantity,
        user_id=ctx.user.id,
    )
    return {"id": str(mov.id), "quantity": mov.quantity}


@router.post("/putaway", status_code=201)
async def putaway_stock(
    body: PutawayRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    mov = await WarehouseLocationService.putaway(
        ctx.session,
        ctx.tenant_id,
        warehouse_id=body.warehouse_id,
        variant_id=body.variant_id,
        to_location_id=body.to_location_id,
        quantity=body.quantity,
        user_id=ctx.user.id,
    )
    return {"id": str(mov.id), "quantity": mov.quantity}


# ------------------------------------------------ quality inspections ----


class InspectionCreateRequest(BaseModel):
    source_type: str = Field(pattern="^(goods_receipt|return_receipt|transfer_receipt)$")
    warehouse_id: uuid.UUID
    source_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)


class InspectionResultRequest(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)
    verdict: str = Field(pattern="^(pass|quarantine|reject)$")
    note: str | None = Field(default=None, max_length=255)


class InspectionCompleteRequest(BaseModel):
    verdict: str | None = Field(default=None, pattern="^(passed|quarantined|rejected)$")
    note: str | None = Field(default=None, max_length=2000)


@router.post("/inspections", status_code=201)
async def create_inspection(
    body: InspectionCreateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    insp = await QualityInspectionService.create(
        ctx.session,
        ctx.tenant_id,
        source_type=body.source_type,
        warehouse_id=body.warehouse_id,
        source_id=body.source_id,
        note=body.note,
    )
    return {"id": str(insp.id), "status": insp.status}


@router.get("/inspections/{inspection_id}")
async def get_inspection(inspection_id: uuid.UUID, ctx: TenantCtxDep):
    insp = await QualityInspectionService.get(ctx.session, ctx.tenant_id, inspection_id)
    return {
        "id": str(insp.id),
        "source_type": insp.source_type,
        "source_id": str(insp.source_id) if insp.source_id else None,
        "warehouse_id": str(insp.warehouse_id),
        "status": insp.status,
        "note": insp.note,
    }


@router.post("/inspections/{inspection_id}/results", status_code=201)
async def record_inspection_result(
    inspection_id: uuid.UUID,
    body: InspectionResultRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    res = await QualityInspectionService.record_result(
        ctx.session,
        ctx.tenant_id,
        inspection_id=inspection_id,
        variant_id=body.variant_id,
        quantity=body.quantity,
        verdict=body.verdict,
        note=body.note,
        user_id=ctx.user.id,
    )
    return {"id": str(res.id), "inspection_id": str(res.inspection_id), "verdict": res.verdict}


@router.post("/inspections/{inspection_id}/complete")
async def complete_inspection(
    inspection_id: uuid.UUID,
    body: InspectionCompleteRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    insp = await QualityInspectionService.complete(
        ctx.session,
        ctx.tenant_id,
        inspection_id=inspection_id,
        user_id=ctx.user.id,
        note=body.note,
    )
    return {"id": str(insp.id), "status": insp.status}


# ------------------------------------------------ transfers lifecycle ----


class TransferLineIn(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)


class TransferCreateRequest(BaseModel):
    from_warehouse_id: uuid.UUID
    to_warehouse_id: uuid.UUID
    lines: list[TransferLineIn]
    note: str | None = Field(default=None, max_length=2000)


class TransferShipLineIn(BaseModel):
    transfer_line_id: uuid.UUID | None = None
    variant_id: uuid.UUID | None = None
    quantity: int = Field(gt=0)


class TransferShipRequest(BaseModel):
    lines: list[TransferShipLineIn] | None = None
    carrier: str | None = Field(default=None, max_length=255)
    tracking_number: str | None = Field(default=None, max_length=255)
    tracking_ref: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=2000)


class TransferReceiveLineIn(BaseModel):
    transfer_line_id: uuid.UUID | None = None
    variant_id: uuid.UUID | None = None
    quantity: int = Field(gt=0)
    condition: str = Field(default="good", pattern="^(good|damaged|short)$")


class TransferReceiveRequest(BaseModel):
    lines: list[TransferReceiveLineIn] | None = None
    shipment_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)


@router.get("/transfers")
async def list_transfers(
    ctx: TenantCtxDep,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
):
    """Transfer documents with branch names, lines and in-transit totals."""
    return await InventoryReportingService.transfer_views(
        ctx.session, ctx.tenant_id, status=status, limit=limit
    )


@router.get("/transfers/{transfer_id}")
async def get_transfer(transfer_id: uuid.UUID, ctx: TenantCtxDep):
    views = await InventoryReportingService.transfer_views(
        ctx.session, ctx.tenant_id, transfer_id=transfer_id, limit=1
    )
    if not views:
        raise NotFoundError(f"transfer {transfer_id} not found")
    return views[0]


@router.post("/transfers", status_code=201)
async def create_transfer(
    body: TransferCreateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    tr = await InventoryService.create_transfer(
        ctx.session,
        ctx.tenant_id,
        from_warehouse_id=body.from_warehouse_id,
        to_warehouse_id=body.to_warehouse_id,
        lines=[ln.model_dump(mode="json") for ln in body.lines],
        notes=body.note,
    )
    return {"id": str(tr.id), "status": tr.status}


@router.post("/transfers/{transfer_id}/ship")
async def ship_transfer(
    transfer_id: uuid.UUID,
    body: TransferShipRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    lines_payload = (
        [ln.model_dump(mode="json", exclude_none=True) for ln in body.lines] if body.lines else None
    )
    sh = await InventoryService.ship_transfer(
        ctx.session,
        ctx.tenant_id,
        transfer_id=transfer_id,
        lines=lines_payload,
        carrier=body.carrier,
        tracking_ref=body.tracking_ref or body.tracking_number,
        note=body.note,
        user_id=ctx.user.id,
    )
    return {"shipment_id": str(sh.id), "transfer_id": str(transfer_id)}


@router.post("/transfers/{transfer_id}/receive")
async def receive_transfer(
    transfer_id: uuid.UUID,
    body: TransferReceiveRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    lines_payload = (
        [ln.model_dump(mode="json", exclude_none=True) for ln in body.lines] if body.lines else None
    )
    rc = await InventoryService.receive_transfer(
        ctx.session,
        ctx.tenant_id,
        transfer_id=transfer_id,
        lines=lines_payload,
        shipment_id=body.shipment_id,
        note=body.note,
        user_id=ctx.user.id,
    )
    return {"receipt_id": str(rc.id), "transfer_id": str(transfer_id)}


@router.post("/transfers/{transfer_id}/approve")
async def approve_transfer(
    transfer_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """Approve a draft transfer so it can be shipped."""
    tr = await InventoryService.approve_transfer(
        ctx.session, ctx.tenant_id, transfer_id, user_id=ctx.user.id
    )
    return {"id": str(tr.id), "status": tr.status}


@router.post("/transfers/{transfer_id}/cancel")
async def cancel_transfer(
    transfer_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """Cancel a transfer that has not shipped yet."""
    tr = await InventoryService.cancel_transfer(
        ctx.session, ctx.tenant_id, transfer_id, user_id=ctx.user.id
    )
    return {"id": str(tr.id), "status": tr.status}


# ------------------------------------------------ stocktakes upgrade ----


class StocktakeCreateRequest(BaseModel):
    warehouse_id: uuid.UUID
    kind: str = Field(default="full", pattern="^(full|cycle|blind|spot)$")
    is_blind: bool = False
    variance_threshold_percent: Decimal = Decimal("5.0")
    note: str | None = Field(default=None, max_length=2000)


class StocktakeCountLineIn(BaseModel):
    variant_id: uuid.UUID
    # ``None`` is a real answer, not a missing one: it UN-COUNTS the line (the screen's cleared
    # box), and the service clears ``counted_at``/``counted_book_qty`` with it. Refusing it made
    # clearing a mistyped figure a 422 instead of a correction.
    counted_quantity: int | None = Field(default=None, ge=0)


class StocktakeCountRequest(BaseModel):
    variant_id: uuid.UUID | None = None
    counted_quantity: int | None = Field(default=None, ge=0)
    counts: list[StocktakeCountLineIn] | None = None


@router.get("/stocktakes")
async def list_stocktakes(
    ctx: TenantCtxDep,
    warehouse_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
):
    return await StocktakeService.list_recent(ctx.session, ctx.tenant_id, limit=limit)


@router.get("/stocktakes/{stocktake_id}")
async def get_stocktake(stocktake_id: uuid.UUID, ctx: TenantCtxDep):
    return await StocktakeService.detail(ctx.session, ctx.tenant_id, stocktake_id=stocktake_id)


@router.post("/stocktakes", status_code=201)
async def create_stocktake(
    body: StocktakeCreateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    pct = int(body.variance_threshold_percent) if body.variance_threshold_percent else 10
    st = await StocktakeService.open(
        ctx.session,
        ctx.tenant_id,
        warehouse_id=body.warehouse_id,
        kind=body.kind,
        blind=body.is_blind,
        recount_threshold_pct=pct,
        user_id=ctx.user.id,
        note=body.note,
    )
    return {"id": str(st.id), "status": st.status, "warehouse_id": str(st.warehouse_id)}


@router.post("/stocktakes/{stocktake_id}/count")
async def record_stocktake_count(
    stocktake_id: uuid.UUID,
    body: StocktakeCountRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    counts: list[dict] = []
    if body.counts:
        counts = [
            {"variant_id": str(c.variant_id), "counted_qty": c.counted_quantity}
            for c in body.counts
        ]
    elif body.variant_id is not None and body.counted_quantity is not None:
        counts = [{"variant_id": str(body.variant_id), "counted_qty": body.counted_quantity}]
    else:
        raise ValidationError("must provide counted line or counts list")

    written = await StocktakeService.record_counts(
        ctx.session,
        ctx.tenant_id,
        stocktake_id=stocktake_id,
        counts=counts,
        user_id=ctx.user.id,
    )
    return {
        "ok": True,
        "written": written,
        "stocktake_id": str(stocktake_id),
    }


@router.post("/stocktakes/{stocktake_id}/complete")
async def complete_stocktake(
    stocktake_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    res = await StocktakeService.approve(
        ctx.session,
        ctx.tenant_id,
        stocktake_id=stocktake_id,
        user_id=ctx.user.id,
    )
    return res


# ------------------------------------------------ replenishment engine ----


class PolicySetRequest(BaseModel):
    variant_id: uuid.UUID
    warehouse_id: uuid.UUID
    min_stock: int = Field(ge=0)
    max_stock: int | None = Field(default=None, ge=0)
    # None = the shop-wide default (inventory.safety_stock_default).
    safety_stock: int | None = Field(default=None, ge=0)
    lead_time_days: int = Field(default=0, ge=0)
    moq: int = Field(default=1, gt=0)
    order_multiple: int = Field(default=1, gt=0)
    review_period_days: int = Field(default=7, gt=0)
    preferred_supplier_id: uuid.UUID | None = None


@router.get("/replenishment/policies")
async def list_replenishment_policies(
    ctx: TenantCtxDep,
    warehouse_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
):
    """Policies with product/colour/size and branch names."""
    return await InventoryReportingService.policy_views(
        ctx.session, ctx.tenant_id, warehouse_id=warehouse_id, limit=limit
    )


@router.post("/replenishment/policies", status_code=201)
async def set_replenishment_policy(
    body: PolicySetRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    pol = await ReplenishmentService.set_policy(
        ctx.session,
        ctx.tenant_id,
        variant_id=body.variant_id,
        warehouse_id=body.warehouse_id,
        min_stock=body.min_stock,
        max_stock=body.max_stock,
        safety_stock=body.safety_stock,
        lead_time_days=body.lead_time_days,
        moq=body.moq,
        order_multiple=body.order_multiple,
        review_period_days=body.review_period_days,
        preferred_supplier_id=body.preferred_supplier_id,
    )
    return {
        "variant_id": str(pol.variant_id),
        "warehouse_id": str(pol.warehouse_id),
        "min_stock": pol.min_stock,
        "max_stock": pol.max_stock,
    }


@router.get("/replenishment/suggestions")
async def list_reorder_suggestions(
    ctx: TenantCtxDep,
    warehouse_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):
    """Suggestions with product/colour/size, branch names and the arithmetic."""
    return await InventoryReportingService.suggestion_views(
        ctx.session, ctx.tenant_id, warehouse_id=warehouse_id, status=status, limit=limit
    )


@router.post("/replenishment/generate")
async def generate_reorder_suggestions(
    ctx: TenantContext = Depends(require_permission("inventory:write")),
    warehouse_id: uuid.UUID | None = None,
):
    suggestions = await ReplenishmentService.generate_suggestions(
        ctx.session, ctx.tenant_id, warehouse_id=warehouse_id
    )
    return {"generated_count": len(suggestions)}


class SuggestionApproveRequest(BaseModel):
    # Optional: the policy's preferred supplier wins when the caller names
    # none; with neither, the draft purchase order is created supplier-less
    # for the merchant to complete on the purchases page.
    supplier_id: uuid.UUID | None = None


@router.post("/replenishment/suggestions/{suggestion_id}/approve")
async def approve_reorder_suggestion(
    suggestion_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
    body: SuggestionApproveRequest | None = None,
):
    """Approve a suggestion into the document it means.

    A transfer suggestion becomes a draft transfer from the surplus branch; a
    purchase suggestion becomes a draft purchase order. Approving used to
    only flip the status, so the merchant's approval produced nothing.
    """
    suggestion = await ReplenishmentService.get_suggestion(
        ctx.session, ctx.tenant_id, suggestion_id
    )
    if suggestion.source == "transfer":
        from_warehouse_id = (suggestion.reason or {}).get("from_warehouse_id")
        if not from_warehouse_id:
            raise ValidationError("transfer suggestion has no source branch")
        approved = await ReplenishmentService.approve_suggestion(
            ctx.session, ctx.tenant_id, suggestion_id, user_id=ctx.user.id
        )
        transfer = await InventoryService.create_transfer(
            ctx.session,
            ctx.tenant_id,
            from_warehouse_id=uuid.UUID(str(from_warehouse_id)),
            to_warehouse_id=suggestion.warehouse_id,
            lines=[
                {
                    "variant_id": str(suggestion.variant_id),
                    "quantity": suggestion.suggested_quantity,
                }
            ],
            notes=f"Replenishment from suggestion {suggestion.id}",
        )
        return {
            "id": str(approved.id),
            "status": approved.status,
            "source": "transfer",
            "transfer_id": str(transfer.id),
            "transfer_status": transfer.status,
        }
    order = await _purchasing_service().PurchaseService.create_from_reorder_suggestion(
        ctx.session,
        ctx.tenant_id,
        suggestion_id,
        user_id=ctx.user.id,
        supplier_id=body.supplier_id if body else None,
    )
    return {
        "id": str(suggestion_id),
        "status": "accepted",
        "source": "purchase",
        "purchase_order_id": str(order.id),
        "purchase_order_number": order.number,
        "purchase_order_status": order.status,
    }


@router.post("/replenishment/suggestions/{suggestion_id}/dismiss")
async def dismiss_reorder_suggestion(
    suggestion_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    sug = await ReplenishmentService.dismiss_suggestion(
        ctx.session, ctx.tenant_id, suggestion_id=suggestion_id
    )
    return {"id": str(sug.id), "status": sug.status}


# ------------------------------------------------ valuation & landed cost ----


class LandedCostCreateRequest(BaseModel):
    warehouse_id: uuid.UUID
    total: Decimal = Field(gt=0)
    purchase_order_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=500)


@router.get("/valuation")
async def get_valuation(ctx: TenantCtxDep, warehouse_id: uuid.UUID | None = None):
    _require_cost(ctx)
    res = await ValuationService.calculate_valuation(
        ctx.session, ctx.tenant_id, warehouse_id=warehouse_id
    )
    return {
        "total_valuation": f"{res['total_valuation']:.4f}",
        "total_quantity": res["total_quantity"],
        "average_unit_cost": f"{res['average_unit_cost']:.4f}",
        "layer_count": res["layer_count"],
        # The FIFO ledger as its own figure, and the quantity that has neither a moving
        # average nor a layer to price it, so the screen can show what is unpriced
        # instead of the report quietly counting it as zero.
        "fifo_valuation": f"{res['fifo_valuation']:.4f}",
        "fifo_quantity": res["fifo_quantity"],
        "unpriced_quantity": res["unpriced_quantity"],
    }


class SetUnitCostRequest(BaseModel):
    variant_id: uuid.UUID
    # Zero is "unknown", never a price (INV-17): recording 0 permanently
    # priced the variant as free stock.
    unit_cost: Decimal = Field(gt=0)


@router.post("/costs/set")
async def set_unit_cost(
    body: SetUnitCostRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    """Record the cost the shop states for a variant that has none.

    A product created with a price and no cost sat at ``avg_cost = NULL``, so its stock was
    valued as free and its sales dropped out of the margin. The product form can only state a
    cost while creating the product, so a shop that already has the item had no way to say what
    it paid for it. This records that one cost: it never overwrites an average the books
    computed, and it is appended to the cost history with ``received_quantity = 0`` so a typed
    cost is always distinguishable from a delivered one. When the variant is already priced the
    answer says so and returns the cost in force instead of silently changing it.
    """
    CostService = _purchasing_service().CostService

    current = await CostService.get(ctx.session, ctx.tenant_id, body.variant_id)
    if current is not None:
        return {"variant_id": str(body.variant_id), "unit_cost": str(current), "changed": False}
    recorded = await CostService.set_opening(
        ctx.session, ctx.tenant_id, body.variant_id, unit_cost=body.unit_cost
    )
    if recorded is None:
        # The row was priced by another writer between the read and the write: report it, do not
        # overwrite it.
        current = await CostService.get(ctx.session, ctx.tenant_id, body.variant_id)
        return {
            "variant_id": str(body.variant_id),
            "unit_cost": str(current) if current is not None else None,
            "changed": False,
        }
    await ctx.session.commit()
    return {"variant_id": str(body.variant_id), "unit_cost": str(recorded), "changed": True}


@router.post("/costs/cover-missing")
async def cover_missing_costs(
    ctx: TenantContext = Depends(require_permission("inventory:write")),
    apply: bool = True,
):
    """Price every stocked variant that has no cost, from evidence already in the books.

    Stock that arrived by intake, opening balance or adjustment carried no moving average, so
    the valuation and the profit report treated it as free. Each variant is priced from the
    last price actually paid for it, else its sibling sizes on the same product, else the last
    cost ever recorded for it. Whatever has no evidence comes back by name instead of being
    valued at zero. `apply=false` reports what would change without writing.
    """
    CostCoverage = _purchasing_service().CostCoverage

    report = await CostCoverage.cover(ctx.session, ctx.tenant_id, apply=apply)
    if apply:
        await ctx.session.commit()
    return report


@router.post("/landed-costs", status_code=201)
async def create_landed_cost(
    body: LandedCostCreateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    lc = await ValuationService.create_landed_cost(
        ctx.session,
        ctx.tenant_id,
        warehouse_id=body.warehouse_id,
        total=body.total,
        purchase_order_id=body.purchase_order_id,
        note=body.note,
        user_id=ctx.user.id,
    )
    return {
        "id": str(lc.id),
        "warehouse_id": str(lc.warehouse_id),
        "total": f"{lc.total:.2f}",
        "status": lc.status,
    }


class LandedCostAllocateItemIn(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)
    unit_cost: Decimal | None = None


class LandedCostAllocateRequest(BaseModel):
    method: str = Field(default="quantity", pattern="^(quantity|value)$")
    items: list[LandedCostAllocateItemIn] | None = None


@router.post("/landed-costs/{cost_id}/allocate")
async def allocate_landed_cost(
    cost_id: uuid.UUID,
    body: LandedCostAllocateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    items = [item.model_dump(mode="json") for item in body.items] if body.items else None
    lines = await ValuationService.allocate_landed_cost(
        ctx.session,
        ctx.tenant_id,
        landed_cost_id=cost_id,
        method=body.method,
        items=items,
    )
    return {
        "landed_cost_id": str(cost_id),
        "allocated_lines": len(lines),
    }


@router.post("/landed-costs/{cost_id}/post")
async def post_landed_cost(
    cost_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    lc = await ValuationService.post_landed_cost(ctx.session, ctx.tenant_id, cost_id=cost_id)
    return {"id": str(lc.id), "status": lc.status}


# ------------------------------------------------ traceability ----


class TrackingPolicyRequest(BaseModel):
    mode: str = Field(pattern="^(none|batch|serial)$")
    expiry_required: bool = False


class LotCreateRequest(BaseModel):
    lot_code: str = Field(min_length=1, max_length=63)
    expires_at: datetime | None = None
    supplier_id: uuid.UUID | None = None
    unit_cost: Decimal | None = None


class SerialsRegisterRequest(BaseModel):
    warehouse_id: uuid.UUID | None = None
    serial_numbers: list[str] = Field(default_factory=list)
    serial_codes: list[str] = Field(default_factory=list)
    lot_id: uuid.UUID | None = None


@router.get("/variants/{variant_id}/tracking-policy")
async def get_tracking_policy(variant_id: uuid.UUID, ctx: TenantCtxDep):
    pol = await TraceabilityService.get_tracking_policy(
        ctx.session, ctx.tenant_id, variant_id=variant_id
    )
    return {
        "variant_id": str(variant_id),
        "mode": pol.mode if pol else "none",
        "expiry_required": pol.expiry_required if pol else False,
    }


@router.post("/variants/{variant_id}/tracking-policy")
async def set_tracking_policy(
    variant_id: uuid.UUID,
    body: TrackingPolicyRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    pol = await TraceabilityService.set_tracking_policy(
        ctx.session,
        ctx.tenant_id,
        variant_id=variant_id,
        mode=body.mode,
        expiry_required=body.expiry_required,
    )
    return {
        "variant_id": str(pol.variant_id),
        "mode": pol.mode,
        "expiry_required": pol.expiry_required,
    }


@router.get("/expiry-report")
async def get_expiry_report(ctx: TenantCtxDep):
    """Expired and soon-to-expire batches; the owner sets the window."""
    return await expiry_report(ctx.session, ctx.tenant_id)


@router.get("/variants/{variant_id}/lots")
async def list_variant_lots(variant_id: uuid.UUID, ctx: TenantCtxDep):
    rows = await TraceabilityService.list_lots(ctx.session, ctx.tenant_id, variant_id=variant_id)
    return [
        {
            "id": str(lot.id),
            "lot_code": lot.lot_code,
            "expires_at": lot.expires_at.isoformat() if lot.expires_at else None,
            "supplier_id": str(lot.supplier_id) if lot.supplier_id else None,
            "unit_cost": str(lot.unit_cost)
            if lot.unit_cost is not None and _may_see_cost(ctx)
            else None,
        }
        for lot in rows
    ]


@router.post("/variants/{variant_id}/lots", status_code=201)
async def create_variant_lot(
    variant_id: uuid.UUID,
    body: LotCreateRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    lot = await TraceabilityService.create_lot(
        ctx.session,
        ctx.tenant_id,
        variant_id=variant_id,
        lot_code=body.lot_code,
        expires_at=body.expires_at,
        supplier_id=body.supplier_id,
        unit_cost=body.unit_cost,
    )
    return {"id": str(lot.id), "lot_code": lot.lot_code}


@router.get("/variants/{variant_id}/serials")
async def list_variant_serials(
    variant_id: uuid.UUID,
    ctx: TenantCtxDep,
    warehouse_id: uuid.UUID | None = None,
    status: str | None = None,
    lot_id: uuid.UUID | None = None,
):
    rows = await TraceabilityService.list_serials(
        ctx.session, ctx.tenant_id, variant_id=variant_id, status=status, lot_id=lot_id
    )
    return [
        {
            "id": str(s.id),
            "serial_code": s.serial_code,
            "serial_number": s.serial_code,
            "lot_id": str(s.lot_id) if s.lot_id else None,
            "status": s.status,
        }
        for s in rows
    ]


@router.post("/variants/{variant_id}/serials", status_code=201)
async def register_variant_serials(
    variant_id: uuid.UUID,
    body: SerialsRegisterRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    codes = body.serial_codes or body.serial_numbers
    serials = await TraceabilityService.register_serials(
        ctx.session,
        ctx.tenant_id,
        variant_id=variant_id,
        serial_codes=codes,
        lot_id=body.lot_id,
    )
    return {
        "registered_count": len(serials),
        "serials": [
            {
                "id": str(s.id),
                "serial_code": s.serial_code,
                "serial_number": s.serial_code,
                "status": s.status,
            }
            for s in serials
        ],
    }


# ------------------------------------------------ reports ----


@router.get("/reports/summary")
async def get_stock_summary(ctx: TenantCtxDep, warehouse_id: uuid.UUID | None = None):
    res = await InventoryReportingService.stock_summary(
        ctx.session, ctx.tenant_id, warehouse_id=warehouse_id
    )
    return {
        "on_hand": res["on_hand"],
        "sellable": res["sellable"],
        "available": res["available"],
        "reserved": res["reserved"],
        "quarantined": res["quarantined"],
        "in_transit": res["in_transit"],
        # Null, not zero, for a caller without the money gate: counts stay
        # readable, the valuation does not leak (INV-06).
        "total_valuation": f"{res['total_valuation']:.4f}" if _may_see_cost(ctx) else None,
    }


@router.get("/reports/dead-stock")
async def get_dead_stock(
    ctx: TenantCtxDep,
    days_inactive: Annotated[int, Query(ge=7, le=365)] = 90,
    warehouse_id: uuid.UUID | None = None,
):
    rows = await InventoryReportingService.dead_stock(
        ctx.session, ctx.tenant_id, days_inactive=days_inactive, warehouse_id=warehouse_id
    )
    return rows


@router.get("/reports/low-stock-alerts")
async def get_low_stock_alerts(ctx: TenantCtxDep, warehouse_id: uuid.UUID | None = None):
    rows = await InventoryReportingService.low_stock_alerts(
        ctx.session, ctx.tenant_id, warehouse_id=warehouse_id
    )
    return rows


@router.get("/reports/apparel-insights")
async def get_apparel_insights(
    ctx: TenantCtxDep,
    days: Annotated[int, Query(ge=1, le=180)] = 30,
    warehouse_id: uuid.UUID | None = None,
):
    return await InventoryReportingService.apparel_insights(
        ctx.session, ctx.tenant_id, warehouse_id=warehouse_id, days=days
    )


# ------------------------------------------------ channel allocations ----


class ChannelAllocationIn(BaseModel):
    warehouse_id: uuid.UUID
    variant_id: uuid.UUID
    channel: str = Field(min_length=1, max_length=31)
    quantity: int = Field(ge=0)


class ChannelAllocationOut(BaseModel):
    id: uuid.UUID
    warehouse_id: uuid.UUID
    variant_id: uuid.UUID
    channel: str
    allocated_quantity: int
    reserved_in_channel: int


class ChannelAvailabilityOut(BaseModel):
    variant_id: uuid.UUID
    warehouse_id: uuid.UUID
    channel: str
    available_quantity: int
    allocated_quantity: int | None = None
    reserved_in_channel: int = 0
    global_available: int


class MarkSerialsRequest(BaseModel):
    serial_codes: list[str] = Field(min_length=1)


class VisibleScreensOut(BaseModel):
    warehouse_transfers: bool
    channel_allocation: bool


@router.get("/screens", response_model=VisibleScreensOut)
async def get_visible_screens(ctx: TenantCtxDep) -> dict[str, bool]:
    """Which optional stock screens this shop shows. Open to any member: a cashier needs it to draw
    the menu, and it carries no setting value beyond shown or hidden."""
    return await visible_screens(ctx.session, ctx.tenant_id)


@router.get("/channel-allocations", response_model=list[ChannelAllocationOut])
async def list_channel_allocations(
    ctx: TenantCtxDep,
    warehouse_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    channel: str | None = None,
):
    rows = await ChannelAllocationService.list_allocations(
        ctx.session,
        ctx.tenant_id,
        warehouse_id=warehouse_id,
        variant_id=variant_id,
        channel=channel,
    )
    return [
        ChannelAllocationOut(
            id=r.id,
            warehouse_id=r.warehouse_id,
            variant_id=r.variant_id,
            channel=r.channel,
            allocated_quantity=r.allocated_quantity,
            reserved_in_channel=r.reserved_in_channel,
        )
        for r in rows
    ]


@router.post("/channel-allocations", response_model=ChannelAllocationOut, status_code=201)
async def set_channel_allocation(
    body: ChannelAllocationIn,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    alloc = await ChannelAllocationService.set_allocation(
        ctx.session,
        ctx.tenant_id,
        warehouse_id=body.warehouse_id,
        variant_id=body.variant_id,
        channel=body.channel,
        quantity=body.quantity,
    )
    return ChannelAllocationOut(
        id=alloc.id,
        warehouse_id=alloc.warehouse_id,
        variant_id=alloc.variant_id,
        channel=alloc.channel,
        allocated_quantity=alloc.allocated_quantity,
        reserved_in_channel=alloc.reserved_in_channel,
    )


@router.delete("/channel-allocations/{allocation_id}", status_code=200)
async def delete_channel_allocation(
    allocation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    await ChannelAllocationService.delete_allocation(
        ctx.session,
        ctx.tenant_id,
        allocation_id=allocation_id,
    )
    return {"ok": True}


@router.get("/channel-availability", response_model=ChannelAvailabilityOut)
async def get_channel_availability(
    ctx: TenantCtxDep,
    warehouse_id: uuid.UUID,
    variant_id: uuid.UUID,
    channel: str,
):
    res = await ChannelAllocationService.get_channel_availability(
        ctx.session,
        ctx.tenant_id,
        warehouse_id=warehouse_id,
        variant_id=variant_id,
        channel=channel,
    )
    return ChannelAvailabilityOut(**res)


# ------------------------------------------------ checkout traceability ----


@router.get("/variants/{variant_id}/checkout-traceability")
async def get_checkout_traceability(
    variant_id: uuid.UUID,
    ctx: TenantCtxDep,
):
    """Retrieve tracking policy and available lots/serials for checkout."""
    pol = await TraceabilityService.get_tracking_policy(
        ctx.session, ctx.tenant_id, variant_id=variant_id
    )
    mode = pol.mode if pol else "none"
    expiry_req = pol.expiry_required if pol else False

    lots = []
    serials = []
    if mode == "batch":
        lots_rows = await TraceabilityService.list_lots(
            ctx.session, ctx.tenant_id, variant_id=variant_id
        )
        lots = [
            {
                "id": str(lot_item.id),
                "lot_code": lot_item.lot_code,
                "expires_at": lot_item.expires_at.isoformat() if lot_item.expires_at else None,
                "unit_cost": str(lot_item.unit_cost)
                if lot_item.unit_cost is not None and _may_see_cost(ctx)
                else None,
            }
            for lot_item in lots_rows
        ]
    elif mode == "serial":
        serials_rows = await TraceabilityService.list_serials(
            ctx.session, ctx.tenant_id, variant_id=variant_id, status="in_stock"
        )
        serials = [
            {
                "id": str(s.id),
                "serial_code": s.serial_code,
                "lot_id": str(s.lot_id) if s.lot_id else None,
                "status": s.status,
            }
            for s in serials_rows
        ]

    return {
        "variant_id": str(variant_id),
        "mode": mode,
        "expiry_required": expiry_req,
        "lots": lots,
        "serials": serials,
    }


@router.post("/variants/{variant_id}/serials/mark-sold")
async def mark_serials_sold(
    variant_id: uuid.UUID,
    body: MarkSerialsRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    for code in body.serial_codes:
        await TraceabilityService.update_serial_status(
            ctx.session,
            ctx.tenant_id,
            variant_id=variant_id,
            serial_code=code,
            status="sold",
        )
    return {"ok": True, "count": len(body.serial_codes)}


@router.post("/variants/{variant_id}/serials/mark-returned")
async def mark_serials_returned(
    variant_id: uuid.UUID,
    body: MarkSerialsRequest,
    ctx: TenantContext = Depends(require_permission("inventory:write")),
):
    for code in body.serial_codes:
        await TraceabilityService.update_serial_status(
            ctx.session,
            ctx.tenant_id,
            variant_id=variant_id,
            serial_code=code,
            status="returned",
        )
    return {"ok": True, "count": len(body.serial_codes)}

"""Section 08's Peripherals page: the hardware a till is allowed to talk to.

A thin REST layer over ``PeripheralService``. It parses, it authorises, it stages one event per
change, and it never touches a row itself.

Why the routes live on their own prefix
---------------------------------------
``GET /pos/peripherals/{id}`` would be swallowed by ``/pos/registers/{register_id}`` if it sat
under the register path, and the page would report "no register with this name" for a device.
The write routes are therefore keyed by the peripheral id, and only the list/create pair hangs
off the register it belongs to.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.events.writer import add_outbox_event
from app.modules.identity.deps import TenantContext, require_permission
from app.modules.pos.peripherals import PeripheralService, peripheral_out

router = APIRouter(prefix="/pos", tags=["pos"])

PosConfigCtx = Annotated[TenantContext, Depends(require_permission("settings:write"))]
PosReadCtx = Annotated[TenantContext, Depends(require_permission("orders:read"))]


class CreatePeripheralRequest(BaseModel):
    kind: str = Field(min_length=1, max_length=31)
    name: str = Field(min_length=1, max_length=63)
    connection: str = Field(default="browser", max_length=15)
    address: str | None = Field(default=None, max_length=127)
    # Omitted = "make it the default if the till has none"; sent = the shop's own choice.
    is_default: bool | None = None
    is_active: bool = True
    notes: str | None = Field(default=None, max_length=500)


class UpdatePeripheralRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=63)
    connection: str | None = Field(default=None, max_length=15)
    address: str | None = Field(default=None, max_length=127)
    is_default: bool | None = None
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=500)


def _snapshot(row) -> dict:
    """The values an event carries, read while the row is still loaded.

    A deleted row's attributes must not be read after the flush: the delete would make the
    payload a lazy load, and the request would fail after the change already happened.
    """
    return {
        "id": row.id,
        "peripheral_id": str(row.id),
        "register_id": str(row.register_id),
        "kind": row.kind,
        "connection": row.connection,
        "is_default": bool(row.is_default),
        "is_active": bool(row.is_active),
        "workspace_id": row.workspace_id,
    }


async def _stage(
    ctx: TenantContext, snapshot: dict, action: str, actor_user_id: UUID | None = None
) -> None:
    """One event per change, carrying ids and the shape, never a secret.

    The address is a host:port or a device path — configuration, not a credential — so it can
    ride the stream; the audit reader wants to know WHICH device was pointed where.
    """
    await add_outbox_event(
        ctx.session,
        aggregate_type="pos_register_peripheral",
        aggregate_id=snapshot["id"],
        event_type="pos.peripheral.changed",
        tenant_id=ctx.tenant_id,
        workspace_id=snapshot["workspace_id"],
        payload={
            "pos.peripheral.changed": True,
            "action": action,
            "peripheral_id": snapshot["peripheral_id"],
            "register_id": snapshot["register_id"],
            "kind": snapshot["kind"],
            "connection": snapshot["connection"],
            "is_default": snapshot["is_default"],
            "is_active": snapshot["is_active"],
            # The row has no created_by column, so the audit stream is where "who pointed the
            # printer where" is kept. Ids only, never a credential.
            "actor_user_id": str(actor_user_id) if actor_user_id else None,
        },
    )


@router.get("/registers/{register_id}/peripherals")
async def list_peripherals(register_id: UUID, ctx: PosReadCtx):
    rows = await PeripheralService.list_for_register(ctx.session, ctx.tenant_id, register_id)
    return {"items": [peripheral_out(row) for row in rows], "count": len(rows)}


@router.post("/registers/{register_id}/peripherals", status_code=201)
async def create_peripheral(register_id: UUID, body: CreatePeripheralRequest, ctx: PosConfigCtx):
    row = await PeripheralService.create(
        ctx.session,
        ctx.tenant_id,
        register_id,
        kind=body.kind,
        name=body.name,
        connection=body.connection,
        address=body.address,
        is_default=body.is_default,
        is_active=body.is_active,
        notes=body.notes,
    )
    await _stage(ctx, _snapshot(row), "created", ctx.user.id)
    return peripheral_out(row)


@router.get("/peripherals/{peripheral_id}")
async def get_peripheral(peripheral_id: UUID, ctx: PosReadCtx):
    return peripheral_out(await PeripheralService.get(ctx.session, ctx.tenant_id, peripheral_id))


@router.patch("/peripherals/{peripheral_id}")
async def update_peripheral(peripheral_id: UUID, body: UpdatePeripheralRequest, ctx: PosConfigCtx):
    # Only the fields the client actually sent: ``{"is_active": null}`` is a request to clear
    # nothing, while an absent key means "leave it alone".
    sent = body.model_dump(exclude_unset=True)
    row = await PeripheralService.update(
        ctx.session,
        ctx.tenant_id,
        peripheral_id,
        **{key: value for key, value in sent.items()},
    )
    await _stage(ctx, _snapshot(row), "updated", ctx.user.id)
    return peripheral_out(row)


@router.delete("/peripherals/{peripheral_id}", status_code=204)
async def delete_peripheral(peripheral_id: UUID, ctx: PosConfigCtx):
    # Snapshot BEFORE the delete: reading a deleted row's columns afterwards is a lazy load,
    # and the event would fail after the change had already been flushed.
    row = await PeripheralService.get(ctx.session, ctx.tenant_id, peripheral_id)
    snapshot = _snapshot(row)
    await PeripheralService.delete(ctx.session, ctx.tenant_id, peripheral_id)
    await _stage(ctx, snapshot, "deleted", ctx.user.id)

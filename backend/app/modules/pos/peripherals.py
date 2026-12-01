"""The hardware record for a till (section 08, Peripherals).

Why this exists
---------------
Before this module the printer and the drawer were implied twice over: the ``print.*`` keys
decided what a receipt SAID, and the browser's own print dialog decided where it went. A shop
with two tills and a network printer on each counter had nowhere to write that down, so the
Peripherals page of the map was honestly pending: a form writing rows nothing read.

The row is now read where it matters. ``receipt_reads`` asks this service for the register's
default printer and drawer, so the till knows the device it should address instead of guessing,
and falls back to the browser dialog when the shop configured nothing.

What this service refuses, and why
----------------------------------
- A kind or connection outside the closed vocabulary. A row the receipt path cannot interpret
  is a device the shop believes it configured and the till will never use.
- An address that does not match its connection. ``host:port`` for network, a non-empty device
  reference for usb/serial/bluetooth, and NO address for ``browser``: that connection means the
  browser dialog, and an address stored beside it would name a device nothing sends to.
- A disabled row as the default. The receipt path asks "the printer for this till" and must get
  a device that is switched on, so switching a default off clears the mark rather than leaving a
  contradiction the next reader has to untangle.
- Two peripherals with the same name on one till and kind: the shop would have two rows it
  cannot tell apart on a support call.

One default per (register, kind)
--------------------------------
The service clears the previous default before setting a new one, and the database enforces the
same rule with a partial unique index, so a second default cannot appear through a writer that
bypasses this module.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.pos.models import (
    PERIPHERAL_CONNECTIONS,
    PERIPHERAL_KINDS,
    PosRegister,
    PosRegisterPeripheral,
)

# host:port. The host may be an IPv4, a name, or a bracketed IPv6 literal.
_NETWORK = re.compile(r"^(?:\[[0-9a-fA-F:.]+\]|[^\s:]+):(\d{1,5})$")
# Anything a device path or identifier can be, as long as it is one token.
_DEVICE = re.compile(r"^[^\s]{1,127}$")

# A connection that means the till's own print dialog, and therefore stores no address.
_NO_ADDRESS = {"browser"}

# What the receipt path reads. Ordered so a caller can iterate it.
RECEIPT_KINDS: tuple[str, ...] = ("receipt_printer", "cash_drawer")

UNSET: Any = object()


def _clean_name(name: str) -> str:
    clean = (name or "").strip()
    if not clean:
        raise ValidationError("a peripheral needs a name")
    if len(clean) > 63:
        raise ValidationError("the name is longer than 63 characters")
    return clean


def _clean_kind(kind: str) -> str:
    clean = (kind or "").strip()
    if clean not in PERIPHERAL_KINDS:
        raise ValidationError(
            f"unknown peripheral kind '{clean}'; choose one of {', '.join(PERIPHERAL_KINDS)}"
        )
    return clean


def _clean_connection(connection: str) -> str:
    clean = (connection or "").strip()
    if clean not in PERIPHERAL_CONNECTIONS:
        raise ValidationError(
            f"unknown connection '{clean}'; choose one of {', '.join(PERIPHERAL_CONNECTIONS)}"
        )
    return clean


def _clean_address(connection: str, address: str | None) -> str | None:
    """The address, validated against the connection that has to reach it.

    Returned as ``None`` for ``browser`` on purpose: that connection is the till's own print
    dialog, and a stored address beside it would be a device nothing ever contacts.
    """
    if connection in _NO_ADDRESS:
        if (address or "").strip():
            raise ValidationError(
                "a browser-driven peripheral has no address; choose network, usb, serial or "
                "bluetooth to record a device"
            )
        return None

    clean = (address or "").strip()
    if not clean:
        raise ValidationError(f"a {connection} peripheral needs an address")
    if len(clean) > 127:
        raise ValidationError("the address is longer than 127 characters")

    if connection == "network":
        match = _NETWORK.match(clean)
        if match is None:
            raise ValidationError("a network address is host:port, for example 192.168.1.50:9100")
        port = int(match.group(1))
        if not 1 <= port <= 65535:
            raise ValidationError("the port must be between 1 and 65535")
        return clean

    if _DEVICE.match(clean) is None:
        raise ValidationError("the address must be a single device reference with no spaces")
    return clean


def _clean_notes(notes: str | None) -> str | None:
    if notes is None:
        return None
    clean = str(notes).strip()
    if len(clean) > 500:
        raise ValidationError("the note is longer than 500 characters")
    return clean or None


def peripheral_out(row: PosRegisterPeripheral) -> dict:
    """The row as the page and the till read it. Never the tenant or workspace ids."""
    return {
        "id": str(row.id),
        "register_id": str(row.register_id),
        "kind": row.kind,
        "name": row.name,
        "connection": row.connection,
        "address": row.address,
        "is_default": bool(row.is_default),
        "is_active": bool(row.is_active),
        "notes": row.notes,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class PeripheralService:
    """Reads and writes for a till's hardware. Flushes, never commits."""

    @staticmethod
    async def _register(
        session: AsyncSession, tenant_id: uuid.UUID, register_id: uuid.UUID
    ) -> PosRegister:
        register = (
            await session.execute(
                select(PosRegister).where(
                    PosRegister.tenant_id == tenant_id,
                    PosRegister.id == register_id,
                )
            )
        ).scalar_one_or_none()
        if register is None:
            raise NotFoundError("no register with that id")
        return register

    @staticmethod
    async def list_for_register(
        session: AsyncSession, tenant_id: uuid.UUID, register_id: uuid.UUID
    ) -> list[PosRegisterPeripheral]:
        rows = await session.execute(
            select(PosRegisterPeripheral)
            .where(
                PosRegisterPeripheral.tenant_id == tenant_id,
                PosRegisterPeripheral.register_id == register_id,
            )
            .order_by(
                PosRegisterPeripheral.kind.asc(),
                PosRegisterPeripheral.is_default.desc(),
                PosRegisterPeripheral.name.asc(),
            )
        )
        return list(rows.scalars().all())

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: uuid.UUID, peripheral_id: uuid.UUID
    ) -> PosRegisterPeripheral:
        row = (
            await session.execute(
                select(PosRegisterPeripheral).where(
                    PosRegisterPeripheral.tenant_id == tenant_id,
                    PosRegisterPeripheral.id == peripheral_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("no peripheral with that id")
        return row

    @staticmethod
    async def _current_default(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        register_id: uuid.UUID,
        kind: str,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> PosRegisterPeripheral | None:
        stmt = select(PosRegisterPeripheral).where(
            PosRegisterPeripheral.tenant_id == tenant_id,
            PosRegisterPeripheral.register_id == register_id,
            PosRegisterPeripheral.kind == kind,
            PosRegisterPeripheral.is_default.is_(True),
        )
        if exclude_id is not None:
            stmt = stmt.where(PosRegisterPeripheral.id != exclude_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def _clear_default(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        register_id: uuid.UUID,
        kind: str,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> None:
        stmt = (
            update(PosRegisterPeripheral)
            .where(
                PosRegisterPeripheral.tenant_id == tenant_id,
                PosRegisterPeripheral.register_id == register_id,
                PosRegisterPeripheral.kind == kind,
                PosRegisterPeripheral.is_default.is_(True),
            )
            .values(is_default=False)
        )
        if exclude_id is not None:
            stmt = stmt.where(PosRegisterPeripheral.id != exclude_id)
        await session.execute(stmt)

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        register_id: uuid.UUID,
        *,
        kind: str,
        name: str,
        connection: str = "browser",
        address: str | None = None,
        is_default: bool | None = None,
        is_active: bool = True,
        notes: str | None = None,
    ) -> PosRegisterPeripheral:
        """Add a device to a till.

        ``is_default=None`` means "auto": the first active device of its kind on this till
        becomes the default, because a shop that adds one printer means that printer. Any later
        row stays a candidate until the shop marks it.
        """
        register = await PeripheralService._register(session, tenant_id, register_id)
        clean_kind = _clean_kind(kind)
        clean_name = _clean_name(name)
        clean_connection = _clean_connection(connection)
        clean_address = _clean_address(clean_connection, address)
        active = bool(is_active)

        if is_default is None:
            existing_default = await PeripheralService._current_default(
                session, tenant_id, register_id, clean_kind
            )
            want_default = active and existing_default is None
        else:
            want_default = bool(is_default)

        if want_default and not active:
            raise ValidationError(
                "a disabled peripheral cannot be the default; enable it or leave the default "
                "with the device that is switched on"
            )

        duplicate = (
            await session.execute(
                select(PosRegisterPeripheral.id).where(
                    PosRegisterPeripheral.tenant_id == tenant_id,
                    PosRegisterPeripheral.register_id == register_id,
                    PosRegisterPeripheral.kind == clean_kind,
                    PosRegisterPeripheral.name == clean_name,
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise ConflictError(
                f"this till already has a {clean_kind} called '{clean_name}'; give the new one "
                "its own name"
            )

        if want_default:
            await PeripheralService._clear_default(session, tenant_id, register_id, clean_kind)

        row = PosRegisterPeripheral(
            tenant_id=tenant_id,
            workspace_id=register.workspace_id,
            register_id=register_id,
            kind=clean_kind,
            name=clean_name,
            connection=clean_connection,
            address=clean_address,
            is_default=want_default,
            is_active=active,
            notes=_clean_notes(notes),
        )
        session.add(row)
        await session.flush()
        return row

    @staticmethod
    async def update(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        peripheral_id: uuid.UUID,
        *,
        name: Any = UNSET,
        connection: Any = UNSET,
        address: Any = UNSET,
        is_default: Any = UNSET,
        is_active: Any = UNSET,
        notes: Any = UNSET,
    ) -> PosRegisterPeripheral:
        """Change one device. A field left as ``UNSET`` keeps its value; ``None`` clears it.

        Connection and address are validated TOGETHER: switching a printer from ``network`` to
        ``browser`` must also drop the address, so an omitted address is re-derived from the new
        connection rather than left behind from the old one.
        """
        row = await PeripheralService.get(session, tenant_id, peripheral_id)

        clean_name = row.name if name is UNSET else _clean_name(name)
        clean_connection = row.connection if connection is UNSET else _clean_connection(connection)

        if address is UNSET and connection is UNSET:
            clean_address = row.address
        elif address is UNSET:
            # A connection change without an address. Moving a printer onto the browser dialog
            # DROPS the old host:port, because a stored address beside `browser` names a device
            # nothing contacts. Any other move re-validates the old address against the new
            # connection, so a serial path cannot survive as a network address.
            clean_address = (
                None
                if clean_connection in _NO_ADDRESS
                else _clean_address(clean_connection, row.address)
            )
        else:
            clean_address = _clean_address(clean_connection, address)

        active = bool(row.is_active) if is_active is UNSET else bool(is_active)
        want_default = bool(row.is_default) if is_default is UNSET else bool(is_default)

        if clean_name != row.name:
            duplicate = (
                await session.execute(
                    select(PosRegisterPeripheral.id).where(
                        PosRegisterPeripheral.tenant_id == tenant_id,
                        PosRegisterPeripheral.register_id == row.register_id,
                        PosRegisterPeripheral.kind == row.kind,
                        PosRegisterPeripheral.name == clean_name,
                        PosRegisterPeripheral.id != row.id,
                    )
                )
            ).scalar_one_or_none()
            if duplicate is not None:
                raise ConflictError(f"this till already has a {row.kind} called '{clean_name}'")

        # Switching a default off clears the mark instead of storing a contradiction: the
        # receipt path must never be handed a device the shop disabled.
        if not active and want_default:
            want_default = False

        if want_default and not row.is_default:
            await PeripheralService._clear_default(
                session, tenant_id, row.register_id, row.kind, exclude_id=row.id
            )

        row.name = clean_name
        row.connection = clean_connection
        row.address = clean_address
        row.is_default = want_default
        row.is_active = active
        if notes is not UNSET:
            row.notes = _clean_notes(notes)
        await session.flush()
        return row

    @staticmethod
    async def delete(
        session: AsyncSession, tenant_id: uuid.UUID, peripheral_id: uuid.UUID
    ) -> PosRegisterPeripheral:
        """Remove a device for good.

        Deleting is not how a device is switched off (``is_active`` is), but a row entered by
        mistake has to be removable, so the delete is allowed and returns what was removed.
        """
        row = await PeripheralService.get(session, tenant_id, peripheral_id)
        await session.delete(row)
        await session.flush()
        return row

    @staticmethod
    async def print_targets(
        session: AsyncSession, tenant_id: uuid.UUID, register_id: uuid.UUID | None
    ) -> dict:
        """Where this till's receipt goes, for the receipt read model.

        ``None`` for a kind means the shop configured nothing, and the till falls back to the
        browser's own print dialog. That is a real answer, not a missing one, so the payload
        says it explicitly rather than leaving the reader to guess from an empty object.
        """
        empty: dict = {kind: None for kind in RECEIPT_KINDS}
        if register_id is None:
            return {**empty, "source": "browser"}

        rows = await session.execute(
            select(PosRegisterPeripheral).where(
                PosRegisterPeripheral.tenant_id == tenant_id,
                PosRegisterPeripheral.register_id == register_id,
                PosRegisterPeripheral.kind.in_(RECEIPT_KINDS),
                PosRegisterPeripheral.is_default.is_(True),
                PosRegisterPeripheral.is_active.is_(True),
            )
        )
        targets: dict = {kind: None for kind in RECEIPT_KINDS}
        for row in rows.scalars().all():
            targets[row.kind] = {
                "name": row.name,
                "connection": row.connection,
                "address": row.address,
            }
        # The printer decides where paper comes from; a drawer with no printer is its own port.
        source = "browser"
        if targets["receipt_printer"] is not None:
            source = targets["receipt_printer"]["connection"]
        elif targets["cash_drawer"] is not None:
            source = targets["cash_drawer"]["connection"]
        return {**targets, "source": source}

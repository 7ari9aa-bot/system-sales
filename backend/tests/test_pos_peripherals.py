"""A till's hardware record (section 08, Peripherals), DB-free.

What this lane covers
--------------------
The Peripherals page was pending because nothing stored which printer or drawer a
register talks to. The storage now exists, and three claims make it worth having:

* An address is validated AGAINST ITS CONNECTION. ``host:port`` for a network
  printer, one device token for usb/serial/bluetooth, and nothing at all for
  ``browser`` — because ``browser`` means the print dialog, and an address stored
  beside it names a device nothing ever contacts.
* The first device of a kind becomes the default by itself, and a later one does
  not steal the mark. A shop that adds one printer means that printer; a shop that
  adds a second one has not said which is preferred.
* A disabled device is never the default. The receipt path asks for "the printer
  for this till" and must not be handed something switched off for repair.

Venue: the validators are pure, and the service's only database work is three
selects, so a session double supplies the rows. The Postgres-only half (the partial
unique index, the paired CHECK on connection/address) is asserted on the model's
table metadata here and enforced by the database in production.
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.errors import ConflictError, ValidationError
from app.modules.pos.models import (
    PERIPHERAL_CONNECTIONS,
    PERIPHERAL_KINDS,
    PosRegisterPeripheral,
)
from app.modules.pos.peripherals import (
    RECEIPT_KINDS,
    PeripheralService,
    _clean_address,
    _clean_connection,
    _clean_kind,
    _clean_name,
    _clean_notes,
    peripheral_out,
)

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
REGISTER = uuid.UUID("22222222-2222-2222-2222-222222222222")


# ------------------------------------------------------------- vocabulary --


def test_an_unknown_kind_is_refused_with_the_list_of_real_ones() -> None:
    with pytest.raises(ValidationError, match="receipt_printer"):
        _clean_kind("teapot")


def test_a_known_kind_is_accepted_and_trimmed() -> None:
    assert _clean_kind("  receipt_printer  ") == "receipt_printer"


def test_an_unknown_connection_is_refused() -> None:
    with pytest.raises(ValidationError, match="unknown connection"):
        _clean_connection("carrier_pigeon")


def test_the_vocabularies_the_page_offers_are_the_ones_the_service_accepts() -> None:
    for kind in PERIPHERAL_KINDS:
        assert _clean_kind(kind) == kind
    for connection in PERIPHERAL_CONNECTIONS:
        assert _clean_connection(connection) == connection


# ---------------------------------------------------------------- address --


def test_a_network_printer_takes_host_and_port() -> None:
    assert _clean_address("network", "192.168.1.50:9100") == "192.168.1.50:9100"


def test_a_bracketed_ipv6_host_is_a_network_address() -> None:
    assert _clean_address("network", "[::1]:9100") == "[::1]:9100"


@pytest.mark.parametrize("address", ["192.168.1.50", "192.168.1.50:", "printer:99999", "a:b:c"])
def test_a_network_address_that_is_not_host_colon_port_is_refused(address: str) -> None:
    with pytest.raises(ValidationError):
        _clean_address("network", address)


def test_a_network_port_outside_the_range_is_refused() -> None:
    with pytest.raises(ValidationError, match="between 1 and 65535"):
        _clean_address("network", "10.0.0.5:0")


def test_the_browser_connection_stores_no_address() -> None:
    assert _clean_address("browser", None) is None
    assert _clean_address("browser", "   ") is None


def test_the_browser_connection_refuses_an_address_instead_of_dropping_it() -> None:
    # Silently discarding what the person typed would leave them believing the device
    # was recorded. The refusal names the connections that DO take an address.
    with pytest.raises(ValidationError, match="network, usb, serial or bluetooth"):
        _clean_address("browser", "192.168.1.50:9100")


@pytest.mark.parametrize("connection", ["usb", "serial", "bluetooth"])
def test_a_device_connection_needs_one_token(connection: str) -> None:
    assert _clean_address(connection, "/dev/ttyUSB0") == "/dev/ttyUSB0"
    with pytest.raises(ValidationError, match="needs an address"):
        _clean_address(connection, "   ")
    with pytest.raises(ValidationError, match="no spaces"):
        _clean_address(connection, "/dev/tty USB0")


def test_an_address_longer_than_the_column_is_refused() -> None:
    with pytest.raises(ValidationError, match="127"):
        _clean_address("serial", "x" * 128)


# ------------------------------------------------------------------ names --


def test_a_blank_name_is_refused() -> None:
    with pytest.raises(ValidationError, match="needs a name"):
        _clean_name("  ")


def test_a_name_longer_than_the_column_is_refused() -> None:
    with pytest.raises(ValidationError, match="63"):
        _clean_name("x" * 64)


def test_an_empty_note_is_stored_as_nothing() -> None:
    assert _clean_notes("   ") is None
    assert _clean_notes(None) is None
    assert _clean_notes(" on the counter ") == "on the counter"


# --------------------------------------------------------- the page's row --


def test_the_row_the_page_reads_carries_no_tenant_or_workspace_id() -> None:
    row = PosRegisterPeripheral(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        workspace_id=uuid.uuid4(),
        register_id=REGISTER,
        kind="receipt_printer",
        name="Counter 1",
        connection="network",
        address="10.0.0.5:9100",
        is_default=True,
        is_active=True,
        notes=None,
    )
    out = peripheral_out(row)
    assert out["kind"] == "receipt_printer"
    assert out["is_default"] is True
    assert "tenant_id" not in out
    assert "workspace_id" not in out


# ------------------------------------------------------- the service, faked --


class _Result:
    def __init__(self, scalar=None, rows=None) -> None:
        self._scalar = scalar
        self._rows = rows or []

    def scalar_one_or_none(self):
        return self._scalar

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _Session:
    """Just enough session: queue the rows each select should return."""

    def __init__(self, results: list[_Result] | None = None) -> None:
        self.results = list(results or [])
        self.added: list[PosRegisterPeripheral] = []
        self.flushed = 0

    async def execute(self, _stmt):
        return self.results.pop(0) if self.results else _Result()

    def add(self, row) -> None:
        self.added.append(row)

    async def flush(self) -> None:
        self.flushed += 1


def _register_row():
    return type("Register", (), {"id": REGISTER, "workspace_id": uuid.uuid4()})()


@pytest.mark.asyncio
async def test_the_first_printer_on_a_till_becomes_the_default_by_itself() -> None:
    session = _Session([_Result(_register_row()), _Result(None), _Result(None)])
    row = await PeripheralService.create(
        session,
        TENANT,
        REGISTER,
        kind="receipt_printer",
        name="Counter 1",
        connection="network",
        address="10.0.0.5:9100",
    )
    assert row.is_default is True
    assert session.flushed == 1


@pytest.mark.asyncio
async def test_a_second_printer_does_not_take_the_default_from_the_first() -> None:
    existing = PosRegisterPeripheral(
        id=uuid.uuid4(), register_id=REGISTER, kind="receipt_printer", name="Counter 1"
    )
    session = _Session([_Result(_register_row()), _Result(existing), _Result(None)])
    row = await PeripheralService.create(
        session,
        TENANT,
        REGISTER,
        kind="receipt_printer",
        name="Counter 2",
        connection="usb",
        address="/dev/usb/lp0",
    )
    assert row.is_default is False


@pytest.mark.asyncio
async def test_a_disabled_device_may_not_be_the_default() -> None:
    session = _Session([_Result(_register_row())])
    with pytest.raises(ValidationError, match="disabled peripheral cannot be the default"):
        await PeripheralService.create(
            session,
            TENANT,
            REGISTER,
            kind="cash_drawer",
            name="Drawer",
            connection="serial",
            address="/dev/ttyS0",
            is_default=True,
            is_active=False,
        )
    assert session.added == []


@pytest.mark.asyncio
async def test_two_devices_with_one_name_on_a_till_are_refused() -> None:
    session = _Session([_Result(_register_row()), _Result(None), _Result(uuid.uuid4())])
    with pytest.raises(ConflictError, match="already has a receipt_printer"):
        await PeripheralService.create(
            session,
            TENANT,
            REGISTER,
            kind="receipt_printer",
            name="Counter 1",
            connection="browser",
        )


# ---------------------------------------------- where the receipt goes --


@pytest.mark.asyncio
async def test_a_till_with_no_register_prints_through_the_browser_and_says_so() -> None:
    targets = await PeripheralService.print_targets(_Session(), TENANT, None)
    assert targets["source"] == "browser"
    for kind in RECEIPT_KINDS:
        assert targets[kind] is None


@pytest.mark.asyncio
async def test_the_printer_decides_the_source_even_when_a_drawer_is_also_set() -> None:
    printer = PosRegisterPeripheral(
        id=uuid.uuid4(),
        register_id=REGISTER,
        kind="receipt_printer",
        name="Counter 1",
        connection="network",
        address="10.0.0.5:9100",
        is_default=True,
        is_active=True,
    )
    drawer = PosRegisterPeripheral(
        id=uuid.uuid4(),
        register_id=REGISTER,
        kind="cash_drawer",
        name="Drawer",
        connection="serial",
        address="/dev/ttyS0",
        is_default=True,
        is_active=True,
    )
    targets = await PeripheralService.print_targets(
        _Session([_Result(rows=[printer, drawer])]), TENANT, REGISTER
    )
    assert targets["source"] == "network"
    assert targets["receipt_printer"]["address"] == "10.0.0.5:9100"
    assert targets["cash_drawer"]["name"] == "Drawer"


# ------------------------------------------------- what the database keeps --


def _constraint_names() -> set[str]:
    return {c.name for c in PosRegisterPeripheral.__table__.constraints if getattr(c, "name", None)}


def test_the_table_refuses_the_two_shapes_that_cannot_mean_anything() -> None:
    names = _constraint_names()
    assert "ck_pos_peripherals_address" in names
    assert "ck_pos_peripherals_default_active" in names
    assert "ck_pos_peripherals_kind" in names
    assert "ck_pos_peripherals_connection" in names


def test_one_default_per_register_and_kind_is_an_index_not_a_convention() -> None:
    index = next(
        i for i in PosRegisterPeripheral.__table__.indexes if i.name == "uq_pos_peripherals_default"
    )
    assert index.unique is True
    assert str(index.dialect_options["postgresql"]["where"]) == "is_default"

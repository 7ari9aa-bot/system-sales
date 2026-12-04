"""F-C-209: the authority is never called from inside a transaction that can still roll back.

The defect: `issue_einvoice` advanced the device ICV, called the authority and only then inserted
the document — all inside the CALLER's transaction. A rollback after a successful submit lost the
counter, the hash chain and the document row while the authority kept the receipt, so the next sale
re-derived the same ICV and resent the same invoice number (a duplicate fiscal sequence), and the
local previousUUID chain skipped a receipt the authority holds.

The contract these tests hold:

* with ``defer_transmission=True`` nothing is sent from inside the transaction; the receipt is
  stored ``signed`` (the state the delivery worker retries) as part of that transaction;
* a rolled-back sale therefore never reached the authority at all, and the next sale takes the
  SAME ICV rather than a duplicate — no duplicate at the authority and no gap in the local chain;
* what a deferred call stores is exactly what the durable delivery path sends
  (``einvoice.eta_deliver`` -> ``deliver_device``), i.e. status ``signed`` is in its open set.

Needs Postgres with the project's RLS applied (the ``db`` fixture).
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa

import app.core.model_registry  # noqa: F401  (completes Base.metadata so every FK resolves)
from app.modules.einvoice.models import EInvoiceDevice, EInvoiceDocument
from app.modules.einvoice.ports import SubmissionResult
from app.modules.einvoice.providers.eta.provider import EtaEInvoiceProvider
from app.modules.einvoice.service import EInvoiceService
from tests.test_eta_db_layer import _ctx, _device

pytestmark = pytest.mark.usefixtures("db")


class _CountingProvider(EtaEInvoiceProvider):
    """The real ETA provider, with a counter on the irreversible POST."""

    def __init__(self) -> None:
        super().__init__()
        self.submits = 0

    async def submit(self, signed, device) -> SubmissionResult:  # noqa: ANN001 - port signature
        self.submits += 1
        return await super().submit(signed, device)


async def test_a_rolled_back_sale_never_reaches_the_authority(db, tenant_ctx):
    """Red before the fix: the authority was POSTed inside the savepoint that then rolled back."""
    tid = tenant_ctx.tenant_id
    device = await _device(db, tid)
    spy = _CountingProvider()

    savepoint = await db.begin_nested()
    doc = await EInvoiceService.issue_einvoice(
        db, tid, _ctx(tid, "R-1"), device_id=device.id, provider=spy, defer_transmission=True
    )
    # Signed and stored inside the transaction, but nothing left the building.
    assert doc.status == "signed"
    assert spy.submits == 0, "the authority was called from inside a transaction that can roll back"
    await savepoint.rollback()

    # The sale is gone: no receipt, no counter movement, nothing for the authority to reconcile.
    assert (await db.execute(sa.text("SELECT count(*) FROM einvoice_documents"))).scalar_one() == 0
    await db.refresh(device)
    assert device.icv_counter == 0

    # The next sale takes ICV 1, not a duplicate of the number the authority never saw.
    first = await EInvoiceService.issue_einvoice(
        db, tid, _ctx(tid, "R-1"), device_id=device.id, provider=spy
    )
    assert (first.icv, spy.submits) == (1, 1)


async def test_a_deferred_receipt_is_stored_in_a_state_the_delivery_worker_retries(db, tenant_ctx):
    """What is stored must be what `deliver_device` picks up, or a deferred receipt is lost."""
    from app.modules.einvoice.providers.eta.delivery import _OPEN_STORED

    tid = tenant_ctx.tenant_id
    device = await _device(db, tid)
    spy = _CountingProvider()

    first = await EInvoiceService.issue_einvoice(
        db, tid, _ctx(tid, "R-1"), device_id=device.id, provider=spy, defer_transmission=True
    )
    second = await EInvoiceService.issue_einvoice(
        db, tid, _ctx(tid, "R-2"), device_id=device.id, provider=spy, defer_transmission=True
    )

    assert spy.submits == 0
    assert first.status in _OPEN_STORED
    assert first.authority_uuid is None
    # The chain still advances and links, so the deferred batch is internally consistent.
    assert (first.icv, second.icv) == (1, 2)
    assert second.pih == first.invoice_hash
    stored = (
        (await db.execute(sa.select(EInvoiceDocument).order_by(EInvoiceDocument.icv)))
        .scalars()
        .all()
    )
    assert [d.status for d in stored] == ["signed", "signed"]
    row = (await db.execute(sa.select(EInvoiceDevice))).scalar_one()
    assert row.icv_counter == 2 and row.last_pih == second.invoice_hash


def test_every_production_caller_defers_transmission() -> None:
    """F-C-209 residual: the inline path is only safe if nobody takes it.

    ``defer_transmission`` defaults to ``False`` because nine test modules exercise the inline
    submit directly. That default is the hazard: a new production caller that forgets the keyword
    would put the authority POST back inside a transaction that can still roll back — the exact
    duplicate-ICV defect this file exists for. The reachable risk is closed by pinning the call
    sites: every ``issue_einvoice`` call under ``app/`` must pass ``defer_transmission=True``.
    """
    import ast
    from pathlib import Path

    app_root = Path(__file__).resolve().parents[1] / "app"
    offenders: list[str] = []
    calls = 0
    for path in app_root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name != "issue_einvoice":
                continue
            calls += 1
            deferred = any(
                kw.arg == "defer_transmission"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
                for kw in node.keywords
            )
            if not deferred:
                offenders.append(f"{path.relative_to(app_root.parent)}:{node.lineno}")

    assert calls >= 1, "no production caller found — the pin would be vacuous"
    assert offenders == [], (
        "issue_einvoice called without defer_transmission=True: the authority would be contacted "
        f"from inside a transaction that can still roll back: {offenders}"
    )

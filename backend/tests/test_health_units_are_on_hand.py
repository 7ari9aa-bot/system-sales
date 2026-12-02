"""«إجمالي القطع» = اللي على الرف، مش اللي ليه تكلفة مسجّلة.

القياس الحي على fda0dbc4: «كام قطعة إجمالي عندي؟» رد «الإجمالي المسجّل عندك في المخزون 0
قطعة» وبعده «فيه 5 أصناف كل واحد 40 قطعة» — تناقض في نفس الرد. السبب إن قراءة صحة
المخزون كانت بتجمع طبقات التكلفة بس: محل عنده 200 قطعة ومفيش تكلفة مسجّلة بيرجع صفر.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.ai.agents.sales_intelligence.tools import _si_inventory_health


class _Balances:
    """A balances table with 200 pieces and no cost layer at all."""

    def __init__(self, tenant_id: uuid.UUID) -> None:
        self.tenant_id = tenant_id


def _execute_router(tenant_id: uuid.UUID):
    """Answer the two queries the health read makes: balances (200) and cost layers (none)."""

    class _Result:
        def __init__(self, rows=None, scalar=None):
            self._rows = rows or []
            self._scalar = scalar

        def all(self):
            return self._rows

        def scalar_one(self):
            return self._scalar

        def first(self):
            return None

    class _Session:
        async def execute(self, statement, params=None):
            sql = str(statement)
            if "tenants" in sql:
                return _Result(rows=[])
            if "inventory_balances" in sql:
                return _Result(scalar=200)
            if "inventory_cost_layers" in sql:
                return _Result(rows=[])
            return _Result(rows=[])

    return _Session()


@pytest.mark.asyncio
async def test_units_are_every_piece_on_hand_and_the_gap_is_named():
    tenant = uuid.uuid4()
    payload = await _si_inventory_health(_execute_router(tenant), tenant)
    assert payload["summary"]["valuation"]["total_units"] == 200
    assert payload["summary"]["valuation"]["valued_units"] == 0
    note = " ".join(payload["limitations"])
    assert "every piece on hand (200)" in note
    assert "missing cost, not missing stock" in note
    facts = {f["metric"]: f["value"] for f in payload["facts"]}
    assert facts["inventory_total_units"] == "200"
    assert facts["inventory_valued_units"] == "0"

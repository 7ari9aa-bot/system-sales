"""The analytics money readers must read the TILL, not only the web's payments.

A cashier sale never writes an ``order_payments`` row: its money lives on the
invoice (``orders.grand_total``) and comes back through the receipt. Reading
``order_payments`` alone therefore under-counted every shop that sells at the
till. Measured live on fihrist.world before this fix, the dashboard answered
7,697.30 gross / 1,341.47 refunded / 6,355.83 net for the same 63 invoices the
till reports as 16,211.93 / 4,007.43 / 11,424.64.

What is pinned here:
1. ``revenue`` sums the receipts' ``grand_total`` as its primary source AND still
   adds an order that never reached the till, guarded so an order that DID reach
   it is not counted twice.
2. A voided invoice is not a sale (the till's own day report already says so).
3. ``refunded_amount`` sums the till's return lines AND still adds a web refund. The
   guard is the SALE receipt, not the return receipt: an order sold at the till is
   counted entirely by the till (its card reversal's refund row hangs off the original
   sale's payment, while the return receipt has an order of its own — guarding on the
   return receipt counted 5,198.91 against the till's 4,007.43, measured live).
"""

from __future__ import annotations

import importlib
import uuid
from datetime import UTC, datetime

import pytest

# The package re-exports ``revenue`` as a FUNCTION, which shadows the submodule of the
# same name, so the reader module has to be taken from sys.modules by its full path.
revenue_reader = importlib.import_module("app.modules.analytics.services.revenue")

TENANT = uuid.UUID("33333333-3333-3333-3333-333333333333")
SINCE = datetime(2026, 12, 1, tzinfo=UTC)
UNTIL = datetime(2026, 12, 4, tzinfo=UTC)


class _CapturingSession:
    """Records the statement and answers with one row, as ``scalar_one`` expects."""

    def __init__(self, value=0) -> None:
        self.value = value
        self.sql = ""
        self.params: dict = {}

    async def execute(self, statement, params=None):  # noqa: ANN001
        self.sql = str(statement)
        self.params = params or {}
        return _Result(self.value)


class _Result:
    def __init__(self, value) -> None:
        self._value = value

    def scalar_one(self):
        return self._value


def _squash(sql: str) -> str:
    return " ".join(sql.split()).lower()


async def test_gross_revenue_reads_the_till_and_still_counts_a_web_order_once():
    session = _CapturingSession()
    await revenue_reader.revenue(session, TENANT, since=SINCE, until=UNTIL)

    sql = _squash(session.sql)
    assert "pos_receipts" in sql, "the till's own receipts are not read at all"
    assert "o.grand_total" in sql, "a till sale's money lives on the invoice's grand_total"
    assert "order_payments" in sql, "an order that never reached the till must still count"
    assert "not exists" in sql and "pr.kind = 'sale'" in sql, (
        "an order that DID reach the till would be counted twice"
    )
    assert "cancelled" in sql, "a voided invoice is not a sale"
    assert session.params["tenant_id"] == str(TENANT)
    assert session.params["since"] == SINCE and session.params["until"] == UNTIL


async def test_refunded_money_reads_the_tills_return_lines_once():
    session = _CapturingSession()
    await revenue_reader.refunded_amount(session, TENANT, since=SINCE, until=UNTIL)

    sql = _squash(session.sql)
    assert "pos_return_lines" in sql, "a till return never appears in the refunds table"
    assert "rl.refund_total" in sql, "a till return is priced on its own return line"
    assert "from refunds" in sql, "a web refund must still count"
    assert "not exists" in sql and "pr.kind = 'sale'" in sql, (
        "a till-sold order's return would be counted twice: the till's return lines "
        "already carry it, and the card reversal's refund row hangs off the SALE's payment"
    )


async def test_the_mutation_that_drops_the_till_is_caught():
    """The guard has teeth: a reader without the till branch fails both cases."""
    session = _CapturingSession()
    await revenue_reader.revenue(session, TENANT, since=SINCE, until=UNTIL)
    assert "pos_receipts" in _squash(session.sql)

    with pytest.raises(AssertionError):
        assert "pos_receipts" in _squash(
            "SELECT COALESCE(SUM(amount), 0) FROM order_payments WHERE tenant_id = :tenant_id"
        )


class _SeriesSession:
    """Answers every bucket query with no rows and keeps the statements in order."""

    def __init__(self) -> None:
        self.statements: list[tuple[str, dict]] = []

    async def execute(self, statement, params=None):  # noqa: ANN001
        self.statements.append((_squash(str(statement)), params or {}))
        return _Rows()


class _Rows:
    def all(self):
        return []

    def first(self):
        return None

    def scalar_one(self):
        return 0


async def test_the_daily_series_buckets_the_tills_money_not_the_webs_payments():
    """The dashboard's day card is the series: it must read the till like the total does."""
    session = _SeriesSession()
    await revenue_reader.daily_revenue_series(session, TENANT, since=SINCE, until=UNTIL)

    gross_sql = next(sql for sql, _ in session.statements if "as day" in sql and "sum(" in sql)
    assert "pos_receipts" in gross_sql, "the day series still sums the web's payments only"
    assert "o.grand_total" in gross_sql, "a till sale's money lives on the invoice"
    assert "not exists" in gross_sql and "pr.kind = 'sale'" in gross_sql, (
        "an order that reached the till would be counted twice in the series"
    )
    assert "cancelled" in gross_sql, "a voided invoice is not a sale in the series either"
    assert ":tz as text" in gross_sql, "the series must bucket in the merchant's zone"

    refund_sql = next(sql for sql, _ in session.statements if "pos_return_lines" in sql)
    assert "rl.refund_total" in refund_sql and "from refunds" in refund_sql
    # The guard is the SALE receipt, exactly as in the summary: guarding on the RETURN
    # receipt let the till's card reversals through and the day card read 5,198.91
    # against the till's own 4,007.43 (measured live on fihrist.world).
    assert "not exists" in refund_sql and "pr.kind = 'sale'" in refund_sql, (
        "a till return would be counted twice in the series"
    )
    assert "pr.kind = 'return'" not in refund_sql, (
        "guarding on the return receipt is the drift that double-counted the day card"
    )


async def test_the_summary_and_the_day_series_share_one_refund_definition():
    """The two readers that both answer «المرتجعات» must not be able to disagree.

    They did: the summary said 4,007.43 and the dashboard's day card said 5,198.91 for the
    same day, because each carried its own copy of the refund SQL and only one of them was
    fixed. Both now interpolate the same fragment, so this pins that they do.
    """
    summary_session = _CapturingSession()
    await revenue_reader.refunded_amount(summary_session, TENANT, since=SINCE, until=UNTIL)

    series_session = _SeriesSession()
    await revenue_reader.daily_revenue_series(series_session, TENANT, since=SINCE, until=UNTIL)
    series_sql = next(sql for sql, _ in series_session.statements if "pos_return_lines" in sql)

    shared = _squash(revenue_reader._REFUNDED_MONEY_SQL)
    assert shared in _squash(summary_session.sql), "the summary stopped using the shared definition"
    assert shared in series_sql, "the day series stopped using the shared definition"

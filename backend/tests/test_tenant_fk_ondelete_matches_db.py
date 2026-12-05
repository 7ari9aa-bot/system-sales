"""Data-M2 (round 5): model metadata FK ondelete matches the live DB.

fe2026120316 put ON DELETE RESTRICT on every tenant_id FK, but the
SQLAlchemy models carried the mixin's bare tenant_id (no FK declaration
at all), so the metadata said nothing while the database said RESTRICT.
The 8 TenantMixin models now declare an explicit tenant_id with
ondelete="RESTRICT", and SecurityEvent declares its FK too. This test
pins the two sides together: for each of the 9 tables, the model's
tenant_id ForeignKey ondelete must equal the live pg_constraint
confdeltype ('r' = RESTRICT). security_notices has no ORM model — its
table is written only through the SECURITY DEFINER function — so only
its DB side is asserted.

DB-backed: it skips silently without DATABASE_URL_APP_ADMIN.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.models import AgentVersion
from app.modules.customer_accounts.models import CustomerAccount, CustomerLedgerEntry
from app.modules.effects.models import EffectLedger
from app.modules.financial.models import ChartOfAccount, FinancialEntry, FinancialTransaction
from app.modules.platform.models import SecurityEvent

# (table, model or None when the table has no ORM model)
TABLES = [
    ("agent_versions", AgentVersion),
    ("chart_of_accounts", ChartOfAccount),
    ("customer_accounts", CustomerAccount),
    ("customer_ledger", CustomerLedgerEntry),
    ("effect_ledger", EffectLedger),
    ("financial_entries", FinancialEntry),
    ("financial_transactions", FinancialTransaction),
    ("security_events", SecurityEvent),
    ("security_notices", None),
]


async def _db_confdeltype(db: AsyncSession, table: str) -> str | None:
    """The live FK action for <table>.tenant_id, from the catalog."""
    row = (
        await db.execute(
            text(
                # confdeltype is pg's internal "char": it comes back as
                # bytes from asyncpg, so cast it to text to compare.
                "SELECT c.confdeltype::text FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey) "
                "WHERE t.relname = :table AND a.attname = 'tenant_id' AND c.contype = 'f'"
            ),
            {"table": table},
        )
    ).first()
    return row[0] if row else None


@pytest.mark.parametrize("table,model", TABLES, ids=[t for t, _ in TABLES])
async def test_tenant_fk_ondelete_matches_db(db: AsyncSession, table: str, model) -> None:
    assert await _db_confdeltype(db, table) == "r", (
        f"{table}.tenant_id is not ON DELETE RESTRICT in the live database"
    )
    if model is None:
        # security_notices has no ORM model — the DB side above is the
        # whole assertion for it.
        return
    fks = list(model.__table__.c.tenant_id.foreign_keys)
    assert fks, f"{model.__name__} declares no tenant_id ForeignKey in metadata"
    assert [fk.ondelete for fk in fks] == ["RESTRICT"], (
        f"{model.__name__}.tenant_id metadata ondelete is "
        f"{[fk.ondelete for fk in fks]}, not RESTRICT"
    )

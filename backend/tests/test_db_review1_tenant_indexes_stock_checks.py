"""Review team 1 (database): fe2026120801 guards + model/migration agreement.

The migration runs in the production start command, where the commerce
tables live in ``apparel`` and a bad migration crash-loops the deploy.
It must resolve each table's live schema, skip absent tables, be
idempotent, and add the stock checks NOT VALID so a pre-existing
negative row cannot fail the deploy.
"""

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations"
    / "versions"
    / "fe2026120801_tenant_indexes_stock_checks.py"
)


def test_migration_chains_on_previous_head_and_is_guarded() -> None:
    source = MIGRATION.read_text()
    assert 'revision: str = "fe2026120801"' in source
    assert 'down_revision: str | None = "fe2026120701"' in source
    # Live-schema resolution + idempotency + NOT VALID, never bare DDL
    # against an assumed public schema.
    assert "information_schema.tables" in source
    assert "CREATE INDEX IF NOT EXISTS" in source
    assert "NOT VALID" in source
    assert "DROP INDEX IF EXISTS" in source
    assert "DROP CONSTRAINT IF EXISTS" in source


def test_models_declare_the_same_invariants() -> None:
    from app.modules.inventory.models import InventoryBalance
    from app.modules.platform.models import SecurityEvent, WebhookEvent

    checks = {
        constraint.name for constraint in InventoryBalance.__table__.constraints if constraint.name
    }
    assert "ck_inventory_balances_on_hand" in checks
    assert "ck_inventory_balances_reserved" in checks
    assert "ix_security_events_tenant_id" in {
        index.name for index in SecurityEvent.__table__.indexes
    }
    assert "ix_webhook_events_tenant_id" in {index.name for index in WebhookEvent.__table__.indexes}


async def test_tenant_indexes_exist_in_the_live_database(db: AsyncSession) -> None:
    rows = (
        await db.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE indexname IN "
                "('ix_security_events_tenant_created', 'ix_security_notices_tenant_id', "
                "'ix_webhook_events_tenant_received')"
            )
        )
    ).scalars()
    # fe2026120802 replaced the single-column tenant indexes on
    # security_events/webhook_events with tenant-leading composites.
    assert set(rows) == {
        "ix_security_events_tenant_created",
        "ix_security_notices_tenant_id",
        "ix_webhook_events_tenant_received",
    }


def test_provision_preserves_two_schema_search_path() -> None:
    """Re-running provision.py against production must not clobber
    sales_app's `apparel, platform, public` search_path (the old code
    reset it to `"$user", public, extensions`, breaking bare-name
    resolution for every apparel table)."""
    source = (MIGRATION.parent.parent.parent / "scripts" / "provision.py").read_text()
    assert "apparel, platform, public, extensions" in source
    # The clobbering form is gone entirely.
    assert 'search_path = "$user", public, extensions' not in source
    assert "GRANT USAGE ON SCHEMA apparel" in source

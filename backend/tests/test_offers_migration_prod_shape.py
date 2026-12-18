"""Regression: fe2026121802 must survive the production discount_rules shape.

Production diverged from fe2026112614: ``uq_discount_rules_tenant_code``
does not exist there; a unique index
``uq_discount_rules_tenant_workspace_code`` on
(tenant_id, workspace_id, code) NULLS NOT DISTINCT stands in its place.
The migration's first statement dropped the named constraint
unconditionally, died with ``UndefinedObjectError`` on 2026-12-18, the API
deploy never completed, and workers crash-looped on the schema guard —
silencing Pipecat voice, which lives in the workers process. Both objects
forbid seasonal code reuse, so the upgrade drops both, each IF EXISTS, so
fresh databases (constraint only) and production (index only) converge.
"""

from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND / "migrations/versions/fe2026121802_offers_reach_sale.py"


def test_offers_migration_drops_code_uniqueness_if_exists() -> None:
    source = MIGRATION.read_text()
    assert "DROP CONSTRAINT IF EXISTS uq_discount_rules_tenant_code" in source
    assert "DROP INDEX IF EXISTS uq_discount_rules_tenant_workspace_code" in source
    # The unconditional drop is what killed the production deploy.
    assert 'op.drop_constraint("uq_discount_rules_tenant_code"' not in source

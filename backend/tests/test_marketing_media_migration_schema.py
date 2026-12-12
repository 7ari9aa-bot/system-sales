"""Regression: fe2026121204 must not pin catalog FKs to ``public``.

Production keeps commerce tables (``products``, ``product_images``, ...)
in schema ``apparel`` (two-schema reconciliation fe2026120529,
migrations/search_path.py). Pinning the FKs to ``public.product_images``
crashed the 2026-12-12 deploy with ``relation public.product_images does
not exist`` and rolled the whole 1101 -> head upgrade back, leaving the
workers schema guard refusing boot. Catalog references stay bare-named
and resolve through the application/migration search_path
(apparel, platform, public) — the same rule the ORM follows.
"""

from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND / "migrations/versions/fe2026121204_marketing_media_metadata.py"
MARKETING = BACKEND / "app/modules/marketing"

# Commerce tables that live in ``apparel`` in production. Qualifying any
# of them with ``public.`` breaks against the production layout.
APPAREL_TABLES = ("products", "product_images", "product_variants", "inventory_balances")


def test_media_metadata_migration_catalog_fks_are_bare_named() -> None:
    source = MIGRATION.read_text()
    assert 'ForeignKey("product_images.id"' in source
    assert 'ForeignKey("products.id"' in source
    for table in APPAREL_TABLES:
        assert f'ForeignKey("public.{table}.' not in source


def test_marketing_runtime_queries_do_not_pin_apparel_tables_to_public() -> None:
    offenders = []
    for path in MARKETING.rglob("*.py"):
        source = path.read_text()
        for table in APPAREL_TABLES:
            if f"public.{table}" in source:
                offenders.append(f"{path.relative_to(BACKEND)}: public.{table}")
    assert offenders == []

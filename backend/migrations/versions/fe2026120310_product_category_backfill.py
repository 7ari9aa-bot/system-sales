"""Products that were created before the intake kept their category get one.

`POST /products/intake` discarded `category_id`, so every product created through it landed with
no category — 5 models / 181 pieces in the live shop read «بدون تصنيف» in the stock screen. The
routes are fixed (30b98a93, 267832b9); this is the recorded data repair for the rows already
there. It assigns only where the shop already has a matching category and the product has none,
and it never invents a category: a product whose kind has no category in this shop stays
uncategorised, which is the honest state, not a wrong link.

Order matters: the t-shirt pass runs before the shirt pass so «تيشيرت» is not claimed by «قميص».
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120310"
down_revision: str | None = "fe2026120309"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

# (category name, title keywords) in the order they must run.
_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("تيشيرتات", ("تيشيرت", "tshirt", "t-shirt")),
    ("قمصان", ("قميص", "shirt")),
    ("بناطيل", ("بنطلون", "جينز", "jeans", "pants", "trousers")),
    ("جاكيتات", ("جاكيت", "هودي", "hoodie", "jacket", "coat")),
    ("فساتين", ("فستان", "dress")),
    ("أحذية", ("حذاء", "جزمة", "shoe", "sneaker")),
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Static harness (tests/test_migrations.py) calls upgrade() with no live
        # connection: there is nothing to backfill, same guard as 0316/0515.
        return
    if bind.execute(sa.text("SELECT to_regclass('public.products')")).scalar() is None:
        return
    tenant_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM tenants"))]
    for tenant_id in tenant_ids:
        bind.execute(
            sa.text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        for category_name, keywords in _RULES:
            condition = " OR ".join(f"p.title ILIKE :kw{i}" for i in range(len(keywords)))
            params = {f"kw{i}": f"%{kw}%" for i, kw in enumerate(keywords)}
            params.update({"name": category_name, "tenant": str(tenant_id)})
            bind.execute(
                sa.text(
                    f"""UPDATE public.products AS p
                        SET category_id = (
                            SELECT c.id FROM public.categories AS c
                            WHERE c.tenant_id = :tenant AND c.name = :name
                            LIMIT 1
                        )
                        WHERE p.tenant_id = :tenant
                          AND p.category_id IS NULL
                          AND ({condition})
                          AND EXISTS (
                            SELECT 1 FROM public.categories AS c
                            WHERE c.tenant_id = :tenant AND c.name = :name
                          )"""
                ),
                params,
            )
    bind.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def downgrade() -> None:
    # The prior state was the defect; there is nothing meaningful to restore.
    pass

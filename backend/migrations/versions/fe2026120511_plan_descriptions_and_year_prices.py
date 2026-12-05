"""plans: per-plan descriptions + yearly prices at the advertised 15% saving.

Revision ID: fe2026120511
Revises: fe2026120312
Create Date: 2026-12-05

Two pricing-truth fixes (audit F3, F5):

1. `plans` gets `description_ar` / `description_en`. The frontend used to
   pick plan copy by price/index, so the two free plans (Starter and
   Enterprise, both 0) shared one description and Basic/Pro/Business shared
   another. The copy now lives on the plan row, with the same literals as
   `app/modules/billing/plan_copy.py` (pinned equal by
   `tests/test_plan_catalogue_consistency.py`). The UPDATE only fills NULLs,
   so a description the owner already edited is never overwritten.
2. Yearly `plan_prices` rows: 12 x monthly x 0.85 for every active monthly
   price above zero. The page used to advertise "save 15%" while showing
   `monthly * 10` (two months free = 16.7% off), and silently fell back to
   the monthly price when no yearly row existed. Free plans (price 0) get
   no yearly row — there is nothing to discount.

SAFETY. Additive only. Two nullable columns, NULL-only backfill, and
INSERT ... SELECT ... ON CONFLICT DO NOTHING for the yearly rows, so
re-running changes nothing.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120511"
# NOTE (merge order): this re-points to fe2026120315 once the identity branch
# (fix/workspace-model-and-scope, 0312 -> 0313 -> 0314 -> 0315) merges first.
# 0315 does not exist on this branch yet, so pointing at it here would leave
# alembic with a dangling down_revision and a broken chain; 0312 is this
# branch's real head. Re-point + re-verify `alembic heads` at merge time.
down_revision: str | None = "fe2026120312"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "starter": (
        "للمتاجر الناشئة التي تبدأ البيع من المحادثات.",
        "For new stores starting to sell from conversations.",
    ),
    "basic": (
        "للمتاجر الصغيرة التي تحتاج قنوات أكثر ومتابعة منظمة.",
        "For small stores that need more channels and organised follow-up.",
    ),
    "pro": (
        "للمتاجر المتنامية التي تدير فريقًا وقنوات متعددة وتقارير متقدمة.",
        "For growing stores running a team, multiple channels and advanced reports.",
    ),
    "business": (
        "للمتاجر الكبرى والعمليات متعددة الفروع والفرق.",
        "For larger stores and multi-branch, multi-team operations.",
    ),
    "enterprise": (
        "للعمليات الكبيرة — تسعير مخصص حسب احتياجك. تواصل مع المبيعات.",
        "For large operations — custom pricing for your needs. Talk to sales.",
    ),
}


def upgrade() -> None:
    op.add_column("plans", sa.Column("description_ar", sa.Text(), nullable=True))
    op.add_column("plans", sa.Column("description_en", sa.Text(), nullable=True))
    for code, (description_ar, description_en) in DESCRIPTIONS.items():
        op.execute(
            sa.text(
                "UPDATE plans SET description_ar = :ar, description_en = :en "
                "WHERE code = :code AND description_ar IS NULL"
            ).bindparams(ar=description_ar, en=description_en, code=code)
        )
    # Yearly rows at the advertised 15% saving, derived from the monthly rows
    # that exist — never from a hardcoded FX ratio (F6).
    op.execute(
        """
        INSERT INTO plan_prices
            (id, plan_id, country_code, currency, price, interval, is_active)
        SELECT gen_random_uuid(), pp.plan_id, pp.country_code, pp.currency,
               ROUND(pp.price * 12 * 0.85, 2), 'year', true
        FROM plan_prices pp
        WHERE pp.interval = 'month' AND pp.is_active AND pp.price > 0
        ON CONFLICT (plan_id, country_code, interval) DO NOTHING
        """
    )


def downgrade() -> None:
    # Only remove the yearly rows this migration could have created: a year
    # row whose price is exactly 12 x the matching monthly row x 0.85.
    op.execute(
        """
        DELETE FROM plan_prices y
        USING plan_prices m
        WHERE y.interval = 'year'
          AND y.plan_id = m.plan_id
          AND y.country_code = m.country_code
          AND m.interval = 'month'
          AND y.price = ROUND(m.price * 12 * 0.85, 2)
        """
    )
    op.drop_column("plans", "description_en")
    op.drop_column("plans", "description_ar")

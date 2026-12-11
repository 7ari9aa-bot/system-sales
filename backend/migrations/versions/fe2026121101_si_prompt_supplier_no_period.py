"""Sales Intelligence prompt: supplier questions naming no period are all-time.

Revision ID: fe2026121101
Revises: fe2026121001
Create Date: 2026-12-11 21:30:00.000000

Live 2026-12-11 the assistant answered «في آخر 30 يوم … المتحدة … 0»
twice for a supplier question naming no period. Root chain: the
registry default period was injected as an instruction (fixed in
code, same branch) and the stored prompt never said supplier records
are all-recorded. The stored prompt outranks the constant, so the
sentence must reach existing agent rows too.

Anchor swap, not canonical-only: any sales_intelligence prompt still
carrying the period-limits anchor and not yet the supplier sentence
gets it inserted before that anchor; owner edits elsewhere are kept.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026121101"
down_revision: str | None = "fe2026121001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ANCHOR = "Limits: 90 days for sales,"
_SENTENCE = (
    "Supplier and purchase questions naming no period "
    "(«اشترينا من المتحدة بكام؟», last purchase, balance owed) are all "
    "recorded purchases, never an assumed window: omit days on "
    "si_purchasing and say the figure is over everything recorded, "
    "not a period. "
)


def upgrade() -> None:
    op.execute(
        "UPDATE agents "
        f"   SET system_prompt = replace(system_prompt, '{_ANCHOR}', '{_SENTENCE}{_ANCHOR}'), "
        "       updated_at = now() "
        " WHERE kind = 'sales_intelligence' "
        f"   AND system_prompt LIKE '%{_ANCHOR}%' "
        "   AND system_prompt NOT LIKE '%omit days on si_purchasing%'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE agents "
        f"   SET system_prompt = replace(system_prompt, '{_SENTENCE}', ''), "
        "       updated_at = now() "
        " WHERE kind = 'sales_intelligence' "
        "   AND system_prompt LIKE '%omit days on si_purchasing%'"
    )

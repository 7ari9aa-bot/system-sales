"""Contact leads: the waitlist kind the intake already accepts.

Revision ID: fe2026121603
Revises: fe2026121602
Create Date: 2026-12-16

The public intake schema accepts kind='waitlist' (AE/QA + sector
waitlists) but ck_contact_leads_kind from fe2026120517 only allows
contact_sales/support, so every waitlist post died on the check
constraint. Widen the constraint to the schema's three kinds.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026121603"
down_revision: str | None = "fe2026121602"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE contact_leads DROP CONSTRAINT IF EXISTS ck_contact_leads_kind")
    op.execute(
        "ALTER TABLE contact_leads ADD CONSTRAINT ck_contact_leads_kind "
        "CHECK (kind IN ('contact_sales', 'support', 'waitlist'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE contact_leads DROP CONSTRAINT IF EXISTS ck_contact_leads_kind")
    op.execute(
        "ALTER TABLE contact_leads ADD CONSTRAINT ck_contact_leads_kind "
        "CHECK (kind IN ('contact_sales', 'support'))"
    )

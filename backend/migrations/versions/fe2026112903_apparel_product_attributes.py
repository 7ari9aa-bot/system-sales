"""the apparel attributes a garment actually has, as columns instead of loose JSONB

Revision ID: fe2026112903
Revises: fe2026112902

§20 of the audit: the owner could not record fiber composition, care, fit, fabric type, collection
or country of origin as anything but free-form JSONB, so "cotton 70 / polyester 40" and "Egypt"
were accepted as-is. They are columns now, with the closed vocabularies and the arithmetic checks
living in catalog/apparel/attributes.py. Every column is nullable or defaults to an empty list, so
the existing rows and the CSV import keep working untouched.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "fe2026112903"
down_revision = "fe2026112902"
branch_labels = None
depends_on = None

def upgrade() -> None:
    # Written out one call per column on purpose: tests/test_migrations.py reads these calls
    # statically to prove every model column is created by a migration, and a loop over a tuple
    # would hide the column names from that check.
    op.add_column(
        "products",
        sa.Column(
            "fiber_composition",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=True,
        ),
    )
    op.add_column(
        "products",
        sa.Column(
            "care_codes",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=True,
        ),
    )
    op.add_column("products", sa.Column("fit", sa.String(length=32), nullable=True))
    op.add_column("products", sa.Column("fabric_type", sa.String(length=32), nullable=True))
    op.add_column("products", sa.Column("collection", sa.String(length=40), nullable=True))
    op.add_column("products", sa.Column("country_of_origin", sa.String(length=2), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "country_of_origin")
    op.drop_column("products", "collection")
    op.drop_column("products", "fabric_type")
    op.drop_column("products", "fit")
    op.drop_column("products", "care_codes")
    op.drop_column("products", "fiber_composition")

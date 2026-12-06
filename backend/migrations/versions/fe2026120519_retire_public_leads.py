"""Retire marketing's public_leads into team 7's contact_leads.

Revision ID: fe2026120519
Revises: fe2026120518
Create Date: 2026-12-06

HAMED's intake decision (2026-12-05): team 7's ``contact_leads`` wins
wholesale and marketing's ``public_leads`` is retired at the team-7 merge.
The two tables collected the same submissions through different endpoints
(``POST /public/leads`` vs ``POST /public/contact-leads``); the rows are
preserved, not dropped:

- every ``public_leads`` row becomes a ``contact_leads`` row with
  ``kind='contact_sales'`` — the form that wrote them was the contact-sales
  form. ``country_code`` maps to ``country``; ``name``/``locale``/
  ``source_url`` were never collected by the old form, so they land NULL.
- the move is safe against the ``contact_leads`` CHECK constraints added
  in fe2026120517: ``kind`` is the literal ``'contact_sales'`` and the old
  service only ever wrote ``status='new'`` (no update path existed), which
  is in the allowed status set. Column widths also fit: topic 31 -> 63,
  country 2 -> 2, email 320 -> 320.
- ``public_leads`` is then dropped, and its module, router and tests go
  with it (same change, same round).

Downgrade recreates the empty ``public_leads`` table (same schema as
fe2026120512, including its index). Rows are not moved back: the
retirement is one-way for data, and the downgrade exists only so the
migration round-trips cleanly.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "fe2026120519"
down_revision: str | None = "fe2026120518"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO public.contact_leads
            (id, kind, email, name, topic, message, locale, country,
             source_url, status, created_at, updated_at)
        SELECT id, 'contact_sales', email, NULL, topic, message, NULL,
               country_code, NULL, status, created_at, updated_at
          FROM public.public_leads
        """
    )
    op.drop_table("public_leads")


def downgrade() -> None:
    op.create_table(
        "public_leads",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("topic", sa.String(31), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("status", sa.String(15), server_default="new", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_public_leads_status_created", "public_leads", ["status", "created_at"]
    )

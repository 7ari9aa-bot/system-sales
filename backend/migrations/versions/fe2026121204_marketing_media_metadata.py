"""Brand Marketing media: measured product-image facts table.

``marketing_media_metadata`` — one row per product image holding what
marketing measured about its bytes (format, dimensions, byte size,
SHA-256 fingerprint, quality tier, or the reason measurement failed).
The catalog gallery (``product_images``) is untouched; this table is
marketing-owned and every writer sits behind MARKETING_MEDIA_READINESS
(default off), so creating it changes no behaviour.

Tenant table: FORCE RLS with the standard tenant_isolation policy,
sales_app grants, and a DELETION_MANIFEST entry (child-first, before
product_images) in identity offboarding.

Revision ID: fe2026121204
Revises: fe2026121203
Create Date: 2026-12-12

Hotfix 2026-12-12 (deploy crash loop): the catalog FKs were pinned to
``public.product_images`` / ``public.products``, but production keeps
commerce tables in schema ``apparel`` (two-schema reconciliation,
fe2026120529; migrations/search_path.py), so the upgrade died with
``relation public.product_images does not exist`` before this revision
ever applied in production. The catalog FKs are now bare-named like the
ORM (media_models.py) and resolve through the migration search_path
(apparel, platform, public): ``apparel`` in production, ``public`` on a
fresh database — identical DDL where this revision already applied, and
Alembic never re-runs an applied revision. This table itself stays in
``public`` with the other marketing tables; a cross-schema FK to
``apparel`` is legal Postgres. No public copy of an apparel table.

Note for the merge coordinator: down_revision is the head of the base
this branch was cut from (feat/marketing-phase1). If a sibling
fe2026121203 lands first, re-point down_revision at it — the DDL here
does not depend on it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121204"
down_revision: str | None = "fe2026121203"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "marketing_media_metadata"
_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.{table}
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.execute(
        f"""DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{table} TO sales_app;
          END IF;
        END
        $$"""
    )


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "product_image_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_images.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # allowed: ok | unreadable | fetch_failed (service-validated)
        sa.Column("status", sa.String(15), nullable=False),
        sa.Column("format", sa.String(15), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("byte_size", sa.Integer(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        # allowed: good | usable | weak
        sa.Column("quality", sa.String(15), nullable=True),
        sa.Column("issues", postgresql.JSONB(), server_default="[]", nullable=False),
        # allowed: assess | backfill | upload
        sa.Column("source", sa.String(15), nullable=False),
        sa.Column("error_reason", sa.String(63), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.UniqueConstraint(
            "tenant_id", "product_image_id", name="uq_marketing_media_metadata_tenant_image"
        ),
        schema="public",
    )
    # Index names match the ORM metadata (TenantMixin/WorkspaceScopeMixin
    # index=True) exactly; column-level index=True here would render
    # ix_public_* names and drift from the models.
    for column in ("tenant_id", "workspace_id", "location_id"):
        op.create_index(
            f"ix_marketing_media_metadata_{column}",
            _TABLE,
            [column],
            schema="public",
        )
    op.create_index(
        "ix_marketing_media_metadata_tenant_product",
        _TABLE,
        ["tenant_id", "product_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_media_metadata_tenant_sha256",
        _TABLE,
        ["tenant_id", "sha256"],
        schema="public",
    )
    _rls(_TABLE)


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{_TABLE}")
    for column in ("tenant_id", "workspace_id", "location_id"):
        op.drop_index(
            f"ix_marketing_media_metadata_{column}", table_name=_TABLE, schema="public"
        )
    op.drop_index(
        "ix_marketing_media_metadata_tenant_sha256", table_name=_TABLE, schema="public"
    )
    op.drop_index(
        "ix_marketing_media_metadata_tenant_product", table_name=_TABLE, schema="public"
    )
    op.drop_table(_TABLE, schema="public")

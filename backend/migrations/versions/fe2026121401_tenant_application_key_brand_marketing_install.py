"""Legacy apparel tenants: declare tenants.application_key, install Brand Marketing.

Revision ID: fe2026121401
Revises: fe2026121214
Create Date: 2026-12-14

Live defect (2026-12-14): an enterprise apparel tenant on
MARKETING_BRAND_WORKSPACE=shadow saw no Brand Marketing sidebar entry
and /marketing/chat said "not available for your shop". The tenant was
born before ``business.vertical`` existed as a setting: no vertical
row, no sector row, no workspace settings — so every reader resolved
the registry default ``general``. The tenant row itself has carried
``application_key='apparel'`` in production all along (NOT NULL
DEFAULT 'apparel'), but no model or migration ever declared the
column, so no code could read it.

This migration:
1. Declares ``tenants.application_key`` where it is missing (fresh
   databases), matching production's shape. Production already has
   it; the inspector check makes the upgrade a no-op there.
2. Installs ``growth.marketing`` (and its ``retail.core``
   dependency) as ``active`` on workspaces of live tenants whose plan
   includes it AND whose resolved vertical is apparel (setting, else
   sector, else application_key — the core.verticals order). Plan
   inclusion alone was not sufficient: a workspace with any
   installation row is "provisioned", and the gate refuses an
   entitled application with no row as ``not_installed``. Existing
   rows are never touched, so a deliberately deactivated application
   stays closed (install_entitled's rule, fe2026120520's pattern).

Downgrade is a deliberate no-op: which active installation rows
this migration added versus which pre-existed is unknowable after
the fact, and deleting a legitimately installed application to
downgrade would close a paid surface. The column likewise stays:
production carried it before this revision existed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121401"
down_revision: str | None = "fe2026121214"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LIVE = ("trialing", "active", "past_due")

# Resolved-vertical = apparel, in core.verticals source order. The
# workspace-scoped setting wins for that workspace; then the tenant
# setting; then sector; then the tenant row's application_key.
_APPAREL_WORKSPACE = """
    COALESCE(
        (SELECT ws.value->>'v' FROM workspace_settings ws
          WHERE ws.workspace_id = w.id AND ws.key = 'business.vertical'),
        (SELECT ts.value->>'v' FROM tenant_settings ts
          WHERE ts.tenant_id = t.id AND ts.key = 'business.vertical'
            AND ts.scope = 'workspace' AND ts.scope_id = w.id),
        (SELECT ts.value->>'v' FROM tenant_settings ts
          WHERE ts.tenant_id = t.id AND ts.key = 'business.vertical'
            AND ts.scope = 'tenant'),
        CASE (SELECT ts.value->>'v' FROM tenant_settings ts
               WHERE ts.tenant_id = t.id AND ts.key = 'business.sector'
                 AND ts.scope = 'tenant')
            WHEN 'apparel' THEN 'apparel'
            WHEN 'retail' THEN 'general'
        END,
        t.application_key
    ) = 'apparel'
"""

_INSTALL_SQL = f"""
    INSERT INTO workspace_app_installations
        (id, tenant_id, workspace_id, application_key, state, is_active, installed_at)
    SELECT gen_random_uuid(), w.tenant_id, w.id, keys.application_key,
           'active', true, now()
    FROM workspaces w
    JOIN tenants t ON t.id = w.tenant_id
    JOIN subscriptions s ON s.tenant_id = t.id
        AND s.status = ANY(:live)
        AND (s.workspace_id IS NULL OR s.workspace_id = w.id)
    JOIN plan_application_inclusions i
        ON i.plan_id = s.plan_id AND i.application_key = 'growth.marketing'
    CROSS JOIN (VALUES ('retail.core'), ('growth.marketing')) AS keys(application_key)
    WHERE w.tenant_id IS NOT NULL
      AND ({_APPAREL_WORKSPACE})
      AND NOT EXISTS (
          SELECT 1 FROM workspace_app_installations existing
          WHERE existing.workspace_id = w.id
            AND existing.application_key = keys.application_key
      )
"""

def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        return
    columns = {c["name"] for c in sa.inspect(bind).get_columns("tenants")}
    if "application_key" not in columns:
        op.add_column(
            "tenants",
            sa.Column(
                "application_key",
                sa.String(64),
                nullable=False,
                server_default="apparel",
            ),
        )
    bind.execute(sa.text(_INSTALL_SQL), {"live": list(_LIVE)})


def downgrade() -> None:
    # See module docstring: installations and the column stay.
    return

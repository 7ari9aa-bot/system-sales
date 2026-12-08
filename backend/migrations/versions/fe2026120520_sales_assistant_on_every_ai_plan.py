"""Entitlement catch-up: every plan that sells an AI agent includes the sales assistant.

Revision ID: fe2026120520
Revises: fe2026120519
Create Date: 2026-12-06

UX pass 1, bug 2: a fresh starter-trial owner was refused the sales assistant
with ``not_entitled`` — the plan ladder gave starter/basic/pro no
``ai.business_intelligence`` even though every one of them sells AI agents
(the pricing page advertises "1 AI agent" on starter) and the sidebar offers
the assistant to every user. ``PLAN_APPLICATIONS`` now includes the
application on those plans, which fixes new signups at trial start
(``seed_plan_inclusions`` + ``install_entitled_many``). Live tenants do not
get it from that: their inclusion rows were written under the old promise.

This migration re-syncs them the way fe2026112710 did (``reconcile_statements``,
same SQL the tests run), and installs the application as ``active`` on every
workspace of a live tenant on a newly-entitled plan, so the gate's installation
half does not refuse what the entitlement half now grants. A workspace that
deliberately deactivated the application keeps its row — the insert skips any
existing row whatever its state, which is ``install_entitled``'s rule, not a
reopen. A downgrade only removes the rows this migration added (inclusions the
old promise did not carry, installations in state ``active`` that no row
preceded); it never touches a row a person deliberately changed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.plan_applications import PLAN_APPLICATIONS
from app.modules.applications.inclusions import reconcile_statements
from app.modules.billing.models import LIVE_SUBSCRIPTION_STATUSES

revision: str = "fe2026120520"
down_revision: str | None = "fe2026120519"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The plans that gain the sales assistant in this change, read off the promise
#: itself so the migration and the code cannot disagree about which they are.
_GAINING_PLANS: tuple[str, ...] = tuple(
    sorted(
        code
        for code, keys in PLAN_APPLICATIONS.items()
        if "ai.business_intelligence" in keys and code not in ("business", "enterprise")
    )
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Static harness (tests/test_migrations.py) calls upgrade() with no live
        # connection: there is nothing to install, same guard as 0316/0515.
        return
    # 1. The inclusion rows: live tenants' rights become the new promise.
    for statement, params in reconcile_statements():
        bind.execute(sa.text(statement), params)
    # 2. The installation rows: a workspace whose installation rows exist is
    # "provisioned", and a provisioned workspace is refused an application it
    # has no row for — so an existing tenant would flip from ``not_entitled``
    # to ``not_installed`` without this. New signups get the row from
    # install_entitled_many at trial start; this is the catch-up for the rest.
    bind.execute(
        sa.text(
            "INSERT INTO workspace_app_installations "
            "(id, tenant_id, workspace_id, application_key, state, is_active, "
            "installed_at) "
            "SELECT gen_random_uuid(), w.tenant_id, w.id, "
            "'ai.business_intelligence', 'active', true, now() "
            "FROM workspaces w "
            "JOIN subscriptions s ON s.tenant_id = w.tenant_id "
            "JOIN plans p ON p.id = s.plan_id "
            "JOIN tenants t ON t.id = w.tenant_id "
            "WHERE s.status = ANY(:live) AND p.code = ANY(:codes) "
            "AND w.tenant_id IS NOT NULL "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM workspace_app_installations i "
            "  WHERE i.workspace_id = w.id "
            "  AND i.application_key = 'ai.business_intelligence'"
            ")"
        ),
        {"live": list(LIVE_SUBSCRIPTION_STATUSES), "codes": list(_GAINING_PLANS)},
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Static harness (tests/test_migrations.py) calls upgrade() only, but the
        # same guard keeps a downgrade probe from crashing the same way.
        return
    # Only what this migration added: installations in state 'active' on a
    # gaining plan's live subscription (a deliberately deactivated row is
    # never 'active' here, and a row that predates this change is untouched
    # because the old promise never installed the application on these plans).
    bind.execute(
        sa.text(
            "DELETE FROM workspace_app_installations i USING workspaces w, "
            "subscriptions s, plans p "
            "WHERE i.workspace_id = w.id AND w.tenant_id = s.tenant_id "
            "AND s.plan_id = p.id AND s.status = ANY(:live) "
            "AND p.code = ANY(:codes) "
            "AND i.application_key = 'ai.business_intelligence' "
            "AND i.state = 'active'"
        ),
        {"live": list(LIVE_SUBSCRIPTION_STATUSES), "codes": list(_GAINING_PLANS)},
    )
    # The inclusion rows: drop the ones the old promise did not carry. The
    # reconcile delete below is scoped to the gaining plans only, so business
    # and enterprise keep what they always had.
    bind.execute(
        sa.text(
            "DELETE FROM plan_application_inclusions i USING "
            "subscriptions s, plans p "
            "WHERE i.tenant_id = s.tenant_id AND i.plan_id = s.plan_id "
            "AND s.plan_id = p.id AND s.status = ANY(:live) "
            "AND p.code = ANY(:codes) "
            "AND i.application_key = 'ai.business_intelligence'"
        ),
        {"live": list(LIVE_SUBSCRIPTION_STATUSES), "codes": list(_GAINING_PLANS)},
    )

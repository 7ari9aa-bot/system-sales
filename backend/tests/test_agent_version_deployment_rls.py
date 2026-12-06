"""agent_versions / agent_deployments tenant isolation (fe2026100810).

Both tables were created after the RLS sweep and shipped without a policy —
any tenant session could read and write every other tenant's version
snapshots and canary state. The migration gives them the standard tenant
plane treatment; these tests pin it.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.modules.ai.models import Agent, AgentVersion, Deployment

pytestmark = pytest.mark.usefixtures("db")

_TABLES = ("agent_versions", "agent_deployments")


async def _seed_agent_stack(db: AsyncSession, tenant_id: uuid.UUID) -> Agent:
    agent = Agent(
        tenant_id=tenant_id,
        kind="customer",
        name="Isolation Agent",
        model="fast",
        system_prompt="p",
    )
    db.add(agent)
    # The children carry bare agent_id columns (no ORM relationship), so the
    # unit of work has no dependency edge to order on — the agent must be
    # flushed first or agent.id is still None when the rows are built.
    await db.flush()
    db.add_all(
        [
            AgentVersion(
                tenant_id=tenant_id,
                agent_id=agent.id,
                version=1,
                status="published",
                system_prompt="p",
                model="fast",
            ),
            Deployment(tenant_id=tenant_id, agent_id=agent.id),
        ]
    )
    await db.flush()
    return agent


class TestPolicyPresence:
    async def test_enabled_and_forced_with_tenant_isolation(self, db):
        for table in _TABLES:
            row = (
                await db.execute(
                    sa.text(
                        "SELECT relrowsecurity, relforcerowsecurity "
                        "FROM pg_class WHERE relname = :t"
                    ),
                    {"t": table},
                )
            ).one()
            assert row.relrowsecurity is True, f"{table} has no RLS"
            assert row.relforcerowsecurity is True, f"{table} RLS is not forced"

            policy_row = (
                await db.execute(
                    sa.text(
                        "SELECT qual, with_check FROM pg_policies "
                        "WHERE schemaname='public' AND tablename=:t "
                        "AND policyname='tenant_isolation'"
                    ),
                    {"t": table},
                )
            ).one()
            assert "app.tenant_id" in policy_row.qual, f"{table} policy ignores the tenant GUC"
            assert "app.tenant_id" in policy_row.with_check, (
                f"{table} policy write path ignores the tenant GUC"
            )

    async def test_immutability_function_search_path_is_pinned(self, db):
        """fe2026100818: Supabase's function_search_path_mutable lint.

        The immutability trigger function shipped relying on the session's
        search_path; a hostile `SET search_path` before an UPDATE on
        agent_versions could have redirected the names it resolves. The pin
        makes the setting immutable per call. (The body touches no relations —
        only TG_OP/OLD/NEW — so the pin is purely defensive hardening.)
        """
        proconfig = (
            await db.execute(
                sa.text(
                    "SELECT proconfig FROM pg_proc "
                    "WHERE proname = 'agent_versions_published_immutability' "
                    "AND pronamespace = 'public'::regnamespace"
                )
            )
        ).scalar_one_or_none()
        assert proconfig is not None, "immutability trigger function is missing"
        assert "search_path=public" in list(proconfig), (
            "agent_versions_published_immutability search_path is not pinned "
            f"(proconfig={proconfig!r})"
        )


class TestTenantIsolation:
    async def test_other_tenant_rows_are_invisible(self, db, tenant_ctx):
        tenant_id = tenant_ctx.tenant_id
        agent = await _seed_agent_stack(db, tenant_id)

        other_tenant = uuid.uuid4()
        await db.execute(
            sa.text(
                "WITH ws AS (INSERT INTO workspaces (id, tenant_id, name, slug, "
                "is_active, created_at, updated_at) VALUES (CAST(md5(:slug || '::ws') AS "
                "UUID), NULL, 'WS', :slug || '-ws', true, now(), now())) INSERT INTO "
                "tenants (id, slug, name, workspace_id) VALUES (:id, :slug, 'Other', "
                "CAST(md5(:slug || '::ws') AS UUID))"
            ),
            {"id": str(other_tenant), "slug": f"other-{uuid.uuid4().hex[:8]}"},
        )
        await bind_tenant(db, other_tenant)

        for table, agent_col in (
            ("agent_versions", agent.id),
            ("agent_deployments", agent.id),
        ):
            rows = (
                await db.execute(
                    sa.text(f"SELECT count(*) FROM {table} WHERE agent_id = :a"),
                    {"a": str(agent_col)},
                )
            ).scalar_one()
            assert rows == 0, f"a foreign tenant can read {table} rows"

    async def test_own_tenant_rows_stay_visible_under_force(self, db, tenant_ctx):
        agent = await _seed_agent_stack(db, tenant_ctx.tenant_id)
        versions = (
            await db.execute(
                sa.text("SELECT count(*) FROM agent_versions WHERE agent_id = :a"),
                {"a": str(agent.id)},
            )
        ).scalar_one()
        deployments = (
            await db.execute(
                sa.text("SELECT count(*) FROM agent_deployments WHERE agent_id = :a"),
                {"a": str(agent.id)},
            )
        ).scalar_one()
        assert versions == 1 and deployments == 1

    async def test_cross_tenant_write_is_refused(self, db, tenant_ctx):
        tenant_id = tenant_ctx.tenant_id
        agent = await _seed_agent_stack(db, tenant_id)

        other_tenant = uuid.uuid4()
        await db.execute(
            sa.text(
                "WITH ws AS (INSERT INTO workspaces (id, tenant_id, name, slug, "
                "is_active, created_at, updated_at) VALUES (CAST(md5(:slug || '::ws') AS "
                "UUID), NULL, 'WS', :slug || '-ws', true, now(), now())) INSERT INTO "
                "tenants (id, slug, name, workspace_id) VALUES (:id, :slug, 'Other', "
                "CAST(md5(:slug || '::ws') AS UUID))"
            ),
            {"id": str(other_tenant), "slug": f"other-{uuid.uuid4().hex[:8]}"},
        )
        await bind_tenant(db, other_tenant)

        with pytest.raises(Exception, match="row-level security|policy|permission"):
            await db.execute(
                sa.text(
                    "INSERT INTO agent_versions "
                    "(tenant_id, agent_id, version, status) "
                    "VALUES (:t, :a, 1, 'draft')"
                ),
                {"t": str(tenant_id), "a": str(agent.id)},
            )

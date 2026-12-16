"""G8 — AI budget policy + cost caps, owner-facing endpoint (Settings Phase 5).

The budget-policy TABLE (``ai_budget_policies``) existed with no endpoint: the
owner could not see or change the monthly cap, and the per-model allow-list
(``ai_provider_policies.allowed_models``) had no owner surface either — the
§43 gateway check enforced whatever rows existed, but nobody could write one.

Failing-first contract pinned here:

* GET returns the deployment default cap when the tenant has no policy row —
  never "unlimited" (§42 fail-closed rule).
* PUT changes the cap AND the enforcement follows: a cap lowered below current
  spend blocks the next reservation; raising it resumes service.
* PUT validation: negative caps, soft > hard, bad on_exceed / fallback alias /
  warning threshold are refused, not stored.
* Raising the cap above current spend clears a stamped hard stop (the owner
  just paid / raised the ceiling — service resumes; a lower cap never clears it).
* Model gating: enabling it with no explicit list seeds ONLY the cheap aliases
  (fast/cheap/embedding/fallback) — the expensive aliases (strong = the sales
  assistant's reasoning model, omni = the voice model) stay OFF until the
  owner opts in (Notion AI Controls pattern). The gateway then refuses a
  gated-out model on the real send path, and re-allows it once enabled.
* RBAC: reads need ``billing:read``, writes need ``billing:write`` — owner +
  billing_manager only, like the billing section. A member with settings:read
  alone gets 403.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.ai.gateway as ai_gateway
from app.core.errors import ValidationError
from app.main import create_app
from app.modules.ai.budget import AIBudgetExhaustedError, reserve_budget
from app.modules.ai.budget_settings import (
    get_budget_policy_view,
    list_model_gating,
    update_budget_policy,
    update_model_gating,
)
from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import BudgetPolicy, ModelConfig
from app.modules.ai.routers.budget import router as budget_router
from app.modules.ai.usage import PLATFORM_BUCKET, record_usage
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx


class _StubSettings:
    ai_provider_primary = "openai"
    ai_api_key_primary = "test-key"
    ai_base_url_primary = "https://api.test/v1"
    ai_model_primary = "gpt-test"


def _ok_chat_response(content: str = "pong") -> dict:
    return {
        "model": "gpt-test",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4},
    }


async def _seed_models(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Distinct model strings per alias, so the allow-list can tell them apart."""
    # ".invalid" never resolves anywhere (RFC 2606), so the net guard lets it
    # through ("did not resolve") and the MockTransport answers the request —
    # unlike "api.test", which this sandbox's resolver answers with a
    # non-public address and the guard then refuses.
    config = {"base_url": "https://api.invalid/v1", "api_key": "test-key"}
    db.add_all(
        [
            ModelConfig(
                tenant_id=tenant_id,
                alias="fast",
                provider="openai",
                model="gpt-fast",
                config=dict(config),
                is_active=True,
            ),
            ModelConfig(
                tenant_id=tenant_id,
                alias="strong",
                provider="openai",
                model="gpt-strong",
                config=dict(config),
                is_active=True,
            ),
            ModelConfig(
                tenant_id=tenant_id,
                alias="omni",
                provider="openai",
                model="gpt-omni",
                config=dict(config),
                is_active=True,
            ),
        ]
    )
    await db.flush()


async def _stamp_hard_stop(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Stamp the durable hard stop on the tenant policy row, as enforcement does."""
    row = (
        await db.execute(
            select(BudgetPolicy).where(
                BudgetPolicy.tenant_id == tenant_id,
                BudgetPolicy.agent_id.is_(None),
            )
        )
    ).scalar_one()
    row.hard_stopped_at = datetime.now(UTC)
    await db.flush()


async def _spend(db: AsyncSession, tenant_id: uuid.UUID, cost: Decimal) -> None:
    """Book real month spend into ai_usage (no reservation involved)."""
    await record_usage(db, tenant_id, agent_id=PLATFORM_BUCKET, cost=cost)


# ---------------------------------------------------------------------------
# 1. Policy read: default cap, never unlimited
# ---------------------------------------------------------------------------


async def test_policy_get_returns_deployment_default_when_no_row(db, tenant_ctx):
    view = await get_budget_policy_view(db, tenant_ctx.tenant_id)

    assert view["cap_source"] == "default"
    assert Decimal(view["hard_cap"]) == Decimal("50")
    assert view["on_exceed"] == "block"
    assert Decimal(view["month_spend"]) == Decimal("0")
    assert view["hard_stopped"] is False
    assert view["agents"] == []


async def test_policy_get_reports_live_spend_and_per_agent_breakdown(db, tenant_ctx):
    from app.modules.ai.models import Agent

    tenant_id = tenant_ctx.tenant_id
    agent = Agent(
        tenant_id=tenant_id,
        kind="customer",
        name="Reply",
        model="fast",
        system_prompt="s",
        is_active=True,
    )
    db.add(agent)
    await db.flush()
    await record_usage(db, tenant_id, agent_id=agent.id, cost=Decimal("1.25"))
    await record_usage(db, tenant_id, agent_id=PLATFORM_BUCKET, cost=Decimal("0.25"))

    view = await get_budget_policy_view(db, tenant_ctx.tenant_id)

    assert Decimal(view["month_spend"]) == Decimal("1.50")
    by_agent = {row["agent_id"]: row for row in view["agents"]}
    assert Decimal(by_agent[str(agent.id)]["cost"]) == Decimal("1.25")
    assert by_agent[str(agent.id)]["name"] == "Reply"


# ---------------------------------------------------------------------------
# 2. PUT changes the cap AND the enforcement follows (failing-first core)
# ---------------------------------------------------------------------------


async def test_put_policy_lowering_cap_blocks_the_next_reservation(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _spend(db, tenant_id, Decimal("1.00"))

    await update_budget_policy(db, tenant_id, hard_cap=Decimal("0.50"))

    with pytest.raises(AIBudgetExhaustedError):
        await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.10"))


async def test_put_policy_raising_cap_resumes_reservations(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _spend(db, tenant_id, Decimal("1.00"))
    await update_budget_policy(db, tenant_id, hard_cap=Decimal("0.50"))
    with pytest.raises(AIBudgetExhaustedError):
        await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.10"))

    await update_budget_policy(db, tenant_id, hard_cap=Decimal("100"))

    reservation_id = await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.10"))
    assert reservation_id is not None


async def test_put_policy_warn_mode_does_not_block(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _spend(db, tenant_id, Decimal("1.00"))

    await update_budget_policy(db, tenant_id, hard_cap=Decimal("0.50"), on_exceed="warn")

    reservation_id = await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.10"))
    assert reservation_id is not None, "warn must flag, never block"


async def test_put_policy_zero_cap_means_no_spend(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id

    await update_budget_policy(db, tenant_id, hard_cap=Decimal("0"))

    with pytest.raises(AIBudgetExhaustedError):
        await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.10"))


# ---------------------------------------------------------------------------
# 3. PUT validation
# ---------------------------------------------------------------------------


async def test_put_policy_rejects_negative_cap(db, tenant_ctx):
    with pytest.raises(ValidationError):
        await update_budget_policy(db, tenant_ctx.tenant_id, hard_cap=Decimal("-1"))


async def test_put_policy_rejects_soft_cap_above_hard_cap(db, tenant_ctx):
    with pytest.raises(ValidationError):
        await update_budget_policy(
            db, tenant_ctx.tenant_id, hard_cap=Decimal("10"), soft_cap=Decimal("11")
        )


async def test_put_policy_rejects_unknown_on_exceed(db, tenant_ctx):
    with pytest.raises(ValidationError):
        await update_budget_policy(db, tenant_ctx.tenant_id, on_exceed="explode")


async def test_put_policy_rejects_unknown_fallback_alias(db, tenant_ctx):
    with pytest.raises(ValidationError):
        await update_budget_policy(db, tenant_ctx.tenant_id, fallback_alias="ultraviolet")


async def test_put_policy_rejects_warning_threshold_over_100(db, tenant_ctx):
    with pytest.raises(ValidationError):
        await update_budget_policy(db, tenant_ctx.tenant_id, warning_threshold=101)


async def test_put_policy_is_an_upsert_not_a_duplicate(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await update_budget_policy(db, tenant_id, hard_cap=Decimal("10"))
    await update_budget_policy(db, tenant_id, hard_cap=Decimal("20"))

    rows = (
        (await db.execute(select(BudgetPolicy).where(BudgetPolicy.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert Decimal(rows[0].hard_cap) == Decimal("20")


# ---------------------------------------------------------------------------
# 4. Raising the cap clears a stamped hard stop
# ---------------------------------------------------------------------------


async def test_raising_cap_above_spend_clears_the_hard_stop(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _spend(db, tenant_id, Decimal("5.00"))
    await update_budget_policy(db, tenant_id, hard_cap=Decimal("4"))
    await _stamp_hard_stop(db, tenant_id)
    assert (await get_budget_policy_view(db, tenant_id))["hard_stopped"] is True

    await update_budget_policy(db, tenant_id, hard_cap=Decimal("100"))

    view = await get_budget_policy_view(db, tenant_id)
    assert view["hard_stopped"] is False


async def test_lowering_the_cap_further_never_clears_the_hard_stop(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _spend(db, tenant_id, Decimal("5.00"))
    await update_budget_policy(db, tenant_id, hard_cap=Decimal("4"))
    await _stamp_hard_stop(db, tenant_id)

    await update_budget_policy(db, tenant_id, hard_cap=Decimal("3"))

    assert (await get_budget_policy_view(db, tenant_id))["hard_stopped"] is True


# ---------------------------------------------------------------------------
# 5. Model gating: expensive models off by default
# ---------------------------------------------------------------------------


async def test_model_gating_lists_aliases_with_tiers(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    await _seed_models(db, tenant_id)

    view = await list_model_gating(db, tenant_id)

    assert view["gating_enabled"] is False
    by_alias = {row["alias"]: row for row in view["models"]}
    assert by_alias["fast"]["tier"] == "cheap"
    assert by_alias["fast"]["model"] == "gpt-fast"
    assert by_alias["fast"]["allowed"] is True
    assert by_alias["strong"]["tier"] == "expensive"
    assert by_alias["strong"]["model"] == "gpt-strong"
    assert by_alias["omni"]["tier"] == "expensive"
    # No policy row yet: fail-open (house default) — the GET says so plainly.
    assert by_alias["strong"]["allowed"] is True
    assert by_alias["strong"]["allowed_reason"] == "no_policy"


async def test_enabling_gating_with_no_list_seeds_cheap_aliases_only(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    await _seed_models(db, tenant_id)

    view = await update_model_gating(db, tenant_id, gating_enabled=True)

    assert view["gating_enabled"] is True
    by_alias = {row["alias"]: row for row in view["models"]}
    assert by_alias["fast"]["allowed"] is True
    assert by_alias["strong"]["allowed"] is False
    assert by_alias["omni"]["allowed"] is False


async def test_gated_model_is_refused_by_the_gateway(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    await _seed_models(db, tenant_id)
    await update_model_gating(db, tenant_id, gating_enabled=True)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError, match="not in .* allowed_models"):
            await AIGateway().chat(
                db,
                tenant_id,
                alias="strong",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )


async def test_opting_in_to_the_expensive_model_reallows_it(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    await _seed_models(db, tenant_id)
    await update_model_gating(db, tenant_id, gating_enabled=True)
    await update_model_gating(
        db, tenant_id, gating_enabled=True, allowed_aliases=["fast", "strong"]
    )
    # The egress guard is not under test here — and this sandbox's resolver
    # answers EVERY hostname with a non-public address, so no provider URL
    # could pass it. The guard has its own tests; patch it out so the
    # MockTransport below can answer the call the allow-list just permitted.
    monkeypatch.setattr("app.modules.ai.providers.assert_provider_base_url", lambda url: url)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIGateway().chat(
            db,
            tenant_id,
            alias="strong",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )
    assert result.content == "pong"


async def test_disabling_gating_reopens_every_model(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    await _seed_models(db, tenant_id)
    await update_model_gating(db, tenant_id, gating_enabled=True)
    view = await update_model_gating(db, tenant_id, gating_enabled=False)

    assert view["gating_enabled"] is False
    # Unconfigured aliases report allowed=None; every configured one reopens.
    assert all(row["allowed"] for row in view["models"] if row["configured"])


async def test_model_gating_rejects_unknown_alias(db, tenant_ctx):
    with pytest.raises(ValidationError):
        await update_model_gating(
            db, tenant_ctx.tenant_id, gating_enabled=True, allowed_aliases=["ultraviolet"]
        )


# ---------------------------------------------------------------------------
# 6. HTTP: routes exist, billing-gated (tree walk + live gates)
# ---------------------------------------------------------------------------


def _permission_codes(path: str, method: str) -> set[str]:
    for route in budget_router.routes:
        if route.path == path and method in route.methods:
            codes: set[str] = set()
            stack = list(route.dependant.dependencies)
            while stack:
                dependant = stack.pop()
                code = getattr(dependant.call, "code", None)
                if code:
                    codes.add(code)
                stack.extend(dependant.dependencies)
            return codes
    raise AssertionError(f"{method} {path} is not routed")


def test_budget_reads_require_billing_read():
    assert _permission_codes("/ai/budget/policy", "GET") == {"billing:read"}
    assert _permission_codes("/ai/budget/models", "GET") == {"billing:read"}


def test_budget_writes_require_billing_write():
    assert _permission_codes("/ai/budget/policy", "PUT") == {"billing:write"}
    assert _permission_codes("/ai/budget/models", "PUT") == {"billing:write"}


def _app(db: AsyncSession, *, tenant_id, permission_codes: set[str], monkeypatch):
    ctx = TenantContext(
        session=db,
        user=AuthedUser(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            role_code="owner",
            is_platform_admin=False,
        ),
        tenant_id=tenant_id,
        role_code="owner",
        permission_codes=set(permission_codes),
    )
    app = create_app()

    async def _ctx() -> TenantContext:
        return ctx

    app.dependency_overrides[get_tenant_ctx] = _ctx
    return app


async def test_member_without_billing_read_cannot_read_the_policy(
    db: AsyncSession, tenant_ctx, app_sessions_on_test_connection, monkeypatch
):
    app = _app(
        db,
        tenant_id=tenant_ctx.tenant_id,
        permission_codes={"settings:read"},
        monkeypatch=monkeypatch,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/ai/budget/policy")
    assert response.status_code == 403, response.text


async def test_billing_reader_reads_the_policy(
    db: AsyncSession, tenant_ctx, app_sessions_on_test_connection, monkeypatch
):
    app = _app(
        db,
        tenant_id=tenant_ctx.tenant_id,
        permission_codes={"billing:read"},
        monkeypatch=monkeypatch,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/ai/budget/policy")
    assert response.status_code == 200, response.text
    assert response.json()["cap_source"] == "default"


async def test_billing_reader_cannot_write_the_policy(
    db: AsyncSession, tenant_ctx, app_sessions_on_test_connection, monkeypatch
):
    app = _app(
        db,
        tenant_id=tenant_ctx.tenant_id,
        permission_codes={"billing:read"},
        monkeypatch=monkeypatch,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/v1/ai/budget/policy", json={"hard_cap": "10"})
    assert response.status_code == 403, response.text


async def test_billing_writer_writes_the_policy(
    db: AsyncSession, tenant_ctx, app_sessions_on_test_connection, monkeypatch
):
    app = _app(
        db,
        tenant_id=tenant_ctx.tenant_id,
        permission_codes={"billing:read", "billing:write"},
        monkeypatch=monkeypatch,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put(
            "/api/v1/ai/budget/policy",
            json={"hard_cap": "10", "on_exceed": "block"},
        )
    assert response.status_code == 200, response.text
    assert response.json()["hard_cap"] == "10"
    assert response.json()["cap_source"] == "tenant_policy"

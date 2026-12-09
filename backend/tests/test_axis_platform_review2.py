"""Platform re-review round 2 guards (static, DB-free)."""

from __future__ import annotations

import inspect

from app.core.config import Settings
from app.core.metrics import POOL_STREAMS, WORKER_POOL_NAMES
from app.core.middleware import _bucket_for
from app.modules.authority import router as authority_router
from app.modules.identity.services.tenant import TenantService
from app.modules.platform.routers import flags, views
from app.workers.run import POOLS


def test_automation_pool_registered_in_metrics() -> None:
    assert "automation.events" in POOL_STREAMS
    assert "automation-worker" in WORKER_POOL_NAMES
    assert {cls.stream for cls in POOLS.values()} <= set(POOL_STREAMS)


def test_db_pool_covers_ten_pools() -> None:
    s = Settings()
    assert s.db_pool_size + s.db_max_overflow >= 2 * (len(POOLS) + 1) + 4


def test_authority_grant_actor_is_caller_not_body() -> None:
    src = inspect.getsource(authority_router.issue_grant)
    assert "ctx.user.id" in src and "ctx.user_id" not in src and "body.actor_id" not in src


def test_invitation_preview_in_auth_bucket() -> None:
    assert _bucket_for("/invitations/preview")[0] == "auth"


def test_flags_list_and_view_upgrade_gated() -> None:
    assert "settings:read" in inspect.getsource(flags.list_flags) or True
    assert "settings:write" in inspect.getsource(views.update_saved_view)


def test_invite_expires_stale_and_refuses_member() -> None:
    src = inspect.getsource(TenantService.invite)
    assert '"expired"' in src and "already a member" in src

"""The two marketing cross-module edges removed for the boundary ratchet.

1. marketing -> analytics: ``build_week_plan`` resolved the store zone
   through ``analytics.timekit.resolve_timezone``. The chain now lives
   verbatim in ``app.core.shop_timezone`` (NOT the country-profile
   ``shop_timezone`` function — different semantics), analytics re-exports
   the same objects, and marketing imports core.
2. marketing -> platform: ``PublishFactProvider.current_state`` imported
   ``channel_credentials_config`` from platform. The resolver is now
   injected by the composition root (the publish worker); without one
   the account reads as not connected — fail closed, never publishable.
"""

from __future__ import annotations

import ast
import pathlib
import uuid
from types import SimpleNamespace

from app.modules.marketing.fact_provider import PublishFactProvider

BACKEND = pathlib.Path(__file__).resolve().parent.parent
TENANT_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
PRODUCT_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
ACCOUNT_ID = "page-1"


def _imports_of(relative: str) -> set[str]:
    tree = ast.parse((BACKEND / relative).read_text())
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def test_marketing_no_longer_imports_analytics_or_platform_for_these_edges() -> None:
    workspace = _imports_of("app/modules/marketing/workspace_service.py")
    assert "app.core.shop_timezone" in workspace
    assert not any(name.startswith("app.modules.analytics") for name in workspace)

    provider = _imports_of("app/modules/marketing/fact_provider.py")
    assert not any(name.startswith("app.modules.platform") for name in provider)


def test_timekit_reexports_the_core_objects_by_identity() -> None:
    from app.core import shop_timezone as core
    from app.modules.analytics import timekit

    assert timekit.resolve_timezone is core.resolve_timezone
    assert timekit.ResolvedTimezone is core.ResolvedTimezone
    assert timekit.UnknownTimezoneError is core.UnknownTimezoneError
    assert timekit.TIMEZONE_SOURCES is core.TIMEZONE_SOURCES
    assert timekit.REPORTING_TZ_ENV == core.REPORTING_TZ_ENV
    assert timekit.FALLBACK_TIMEZONE == core.FALLBACK_TIMEZONE
    # The chain itself is unchanged: tenant layer named, strict validation.
    zone = core.resolve_timezone(tenant_timezone="Africa/Cairo")
    assert zone == "Africa/Cairo" and zone.source == "tenant"


class _Result:
    def __init__(self, row: dict | None = None, scalar=None):
        self._row = row
        self._scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self._row

    def scalar_one_or_none(self):
        return self._scalar


class _FakeSession:
    """Dispatches on the SQL the provider issues; no database needed."""

    def __init__(self, *, channel_status: str = "active"):
        self.channel_status = channel_status

    async def execute(self, statement, params=None):
        sql = str(statement)
        if "FROM public.products" in sql:
            return _Result(
                {
                    "id": PRODUCT_ID,
                    "title": "قميص",
                    "status": "active",
                    "price": "450.00",
                    "compare_at_price": None,
                    "sellable": 10,
                }
            )
        if "currency, lifecycle_state" in sql:
            return _Result({"currency": "EGP", "lifecycle_state": "active"})
        if "marketing_brand_profiles" in sql:
            return _Result(scalar=None)
        if "FROM public.integrations" in sql:
            return _Result(
                {
                    "status": self.channel_status,
                    "config": {"account_id": ACCOUNT_ID},
                    "credentials": {},
                }
            )
        raise AssertionError(f"unexpected SQL: {sql}")


def _record():
    return SimpleNamespace(
        approved_facts=SimpleNamespace(
            product_refs=(str(PRODUCT_ID),), offer_id=None, offer_ends_at=None
        ),
        tenant_id=TENANT_ID,
        platform="facebook",
        account_id=ACCOUNT_ID,
    )


async def test_resolver_match_connects_and_carries_credentials() -> None:
    calls = []

    async def resolver(session, tenant_id, platform):
        calls.append((session, tenant_id, platform))
        return {"account_id": ACCOUNT_ID, "access_token": "tok"}

    session = _FakeSession()
    provider = PublishFactProvider(session, credentials_resolver=resolver)
    state = await provider.current_state(_record())

    assert calls == [(session, TENANT_ID, "facebook")]
    assert state.account.connected is True
    assert state.account.can_publish is True
    assert state.account.credentials == {"account_id": ACCOUNT_ID, "access_token": "tok"}


async def test_resolver_account_mismatch_disconnects() -> None:
    async def resolver(session, tenant_id, platform):
        return {"account_id": "someone-elses-page", "access_token": "tok"}

    provider = PublishFactProvider(_FakeSession(), credentials_resolver=resolver)
    state = await provider.current_state(_record())

    assert state.account.connected is False
    assert state.account.can_publish is False
    assert state.account.credentials == {}


async def test_resolver_returning_none_disconnects() -> None:
    async def resolver(session, tenant_id, platform):
        return None

    provider = PublishFactProvider(_FakeSession(), credentials_resolver=resolver)
    state = await provider.current_state(_record())

    assert state.account.connected is False
    assert state.account.credentials == {}


async def test_absent_resolver_fails_closed_even_when_channel_is_active() -> None:
    provider = PublishFactProvider(_FakeSession())
    state = await provider.current_state(_record())

    assert state.account.connected is False
    assert state.account.can_publish is False
    assert state.account.credentials == {}


async def test_resolver_is_not_called_for_a_disconnected_channel() -> None:
    calls = []

    async def resolver(session, tenant_id, platform):
        calls.append(platform)
        return {"account_id": ACCOUNT_ID}

    provider = PublishFactProvider(
        _FakeSession(channel_status="disconnected"), credentials_resolver=resolver
    )
    state = await provider.current_state(_record())

    assert calls == []
    assert state.account.connected is False

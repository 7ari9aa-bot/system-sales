"""shop-info-coverage: the assistant can answer what the SHOP decided, not what the code assumes.

A 14-day exchange window, a return restocking rule, the receipt width — every one of them is a
setting (``settings/registry.py``), and an owner asking "الاستبدال كام يوم عندي؟" must get the
shop's own answer. Before this view existed the assistant had no read for settings at all, so the
question either got a refusal or, worse, a remembered constant.

The rules carried over from the settings routes, not re-invented here: SECRET keys are never listed
(they live in the secrets store, and anything a tool returns is text the model can repeat), and a
SENSITIVE value is masked unless the asker holds ``settings:read_sensitive``.
"""

from __future__ import annotations

import pytest

from app.modules.settings.registry import REGISTRY, Scope, Sensitivity, SettingDef, SettingType


async def _settings_rows(
    db, tenant_id, *, codes: set[str], query: str | None = None
) -> tuple[dict, list[dict]]:
    """Ask the assistant for the shop's settings as a given permission set."""
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _si_shop_settings

    with asking_with(codes):
        result = await _si_shop_settings(db, tenant_id, limit=60, query=query)
    return result, result["summary"]["settings"]


@pytest.mark.asyncio
async def test_the_assistant_reads_the_shop_s_own_settings(db, tenant_ctx):
    """Every key carries the value the settings service resolves, not a constant."""
    from app.modules.settings.service import SettingsService

    result, rows = await _settings_rows(
        db, tenant_ctx.tenant_id, codes={"settings:read", "settings:read_sensitive"}
    )

    listed = {row["key"] for row in rows}
    assert listed, "the settings view returned nothing"
    # The registry is the source of truth: only registry keys are returned, nothing invented, and
    # every key it does return carries the settings service's own value.
    known = set(REGISTRY)
    assert listed <= known, f"invented keys: {sorted(listed - known)}"
    assert result["summary"]["total"] > len(rows), "the whole registry fit in one page, unexpected"

    resolved = await SettingsService(db, tenant_ctx.tenant_id).resolve_many(
        sorted(listed), with_history=False
    )
    for row in rows:
        item = resolved[row["key"]]
        assert row["value"] == item.value, f"{row['key']}: {row['value']} != {item.value}"
        assert row["is_default"] == item.is_default, f"{row['key']} misreports its origin"

    # A policy question is about the shop's own choices, so those come first in a truncated list.
    flags = [row["is_default"] for row in rows]
    assert flags == sorted(flags), "defaults are listed before the owner's own values"
    assert result["status"] == "ok" and result["view"] == "settings"


@pytest.mark.asyncio
async def test_a_sensitive_setting_is_masked_without_the_sensitive_permission(db, tenant_ctx):
    """``settings:read`` alone reads the shop's policy but not its restricted values."""
    from app.modules.settings.service import SettingsService

    key = "team.require_2fa"
    assert REGISTRY[key].sensitivity is Sensitivity.SENSITIVE, "the probe key changed class"

    _plain, plain_rows = await _settings_rows(
        db, tenant_ctx.tenant_id, codes={"settings:read"}, query="require_2fa"
    )
    _full, full_rows = await _settings_rows(
        db,
        tenant_ctx.tenant_id,
        codes={"settings:read", "settings:read_sensitive"},
        query="require_2fa",
    )

    assert [row["key"] for row in plain_rows] == [key], "the query did not narrow to one setting"
    assert plain_rows[0]["value"] == "******", "a SENSITIVE value leaked without the permission"
    real = (await SettingsService(db, tenant_ctx.tenant_id).resolve_many([key]))[key].value
    assert full_rows[0]["value"] == real, "the allowed asker must see the real value"


@pytest.mark.asyncio
async def test_a_secret_setting_is_never_listed(db, tenant_ctx, monkeypatch):
    """A SECRET key is a credential: the view must not be able to return it at all."""
    secret_key = "test.assistant_secret_probe"
    probe = SettingDef(
        key=secret_key,
        domain="test",
        type=SettingType.STRING,
        default="s3cr3t-token",
        scopes=(Scope.TENANT,),
        sensitivity=Sensitivity.SECRET,
        label_ar="مفتاح اختبار",
        label_en="Test secret",
    )
    monkeypatch.setitem(REGISTRY, secret_key, probe)
    try:
        result, rows = await _settings_rows(
            db,
            tenant_ctx.tenant_id,
            codes={"settings:read", "settings:read_sensitive"},
            # Narrowed to the probe itself: without the filter this query would return it, so a
            # green here means the filter ran, not that the key fell off the end of a page.
            query="assistant_secret_probe",
        )
    finally:
        REGISTRY.pop(secret_key, None)

    assert secret_key not in {row["key"] for row in rows}, "a SECRET key reached the model"
    assert "s3cr3t-token" not in str(result), "a SECRET value reached the model"

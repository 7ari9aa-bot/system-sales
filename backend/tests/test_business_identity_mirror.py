"""Business identity mirror (decision #5, settings round 2).

``business_profiles`` is the single source of truth for the shop's
identity; the registry ``business.*`` keys mirror it. These tests pin the
three promises: a settings write lands in the profile, a profile write
(direct, the way ETA onboarding does it) is never shadowed by a stale
settings override, and the profile's own rules (9-digit tax number,
legal name always present) are enforced as 422s, not 500s.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.core.errors import ValidationError
from app.modules.settings.service import SettingsService

pytestmark = pytest.mark.asyncio


async def _profile(db, tenant_id):
    row = (
        (
            await db.execute(
                text("SELECT * FROM business_profiles WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    return dict(row) if row is not None else None


async def test_a_settings_write_lands_in_the_profile(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("business.legal_name", "شركة النيل للتجارة", bypass_approval=True)
    await svc.set("business.trade_name", "متجر النيل", bypass_approval=True)
    await svc.set("business.tax_id", "123456789", bypass_approval=True)

    profile = await _profile(db, tenant_ctx.tenant_id)
    assert profile is not None
    assert profile["legal_name"] == "شركة النيل للتجارة"
    assert profile["trade_name"] == "متجر النيل"
    assert profile["tax_registration_number"] == "123456789"
    # And reads come back through the same mirror.
    assert await svc.value("business.legal_name") == "شركة النيل للتجارة"
    assert await svc.value("business.tax_id") == "123456789"


async def test_a_direct_profile_write_is_never_shadowed_by_a_stale_override(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("business.trade_name", "الاسم القديم", bypass_approval=True)
    assert await svc.value("business.trade_name") == "الاسم القديم"

    # ETA onboarding (or taxation) writes the profile directly, the way it
    # always has — no settings row is touched.
    await db.execute(
        text("UPDATE business_profiles SET trade_name = :name WHERE tenant_id = :tid"),
        {"name": "الاسم الجديد", "tid": tenant_ctx.tenant_id},
    )
    await db.flush()
    assert await svc.value("business.trade_name") == "الاسم الجديد"


async def test_a_tax_number_that_is_not_nine_digits_is_refused(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    with pytest.raises(ValidationError, match="exactly 9 digits"):
        await svc.set("business.tax_id", "123", bypass_approval=True)
    with pytest.raises(ValidationError, match="exactly 9 digits"):
        await svc.set("business.tax_id", "12345678A", bypass_approval=True)
    assert await _profile(db, tenant_ctx.tenant_id) is None


async def test_an_empty_legal_name_is_refused(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    with pytest.raises(ValidationError, match="cannot be empty"):
        await svc.set("business.legal_name", "", bypass_approval=True)
    with pytest.raises(ValidationError, match="cannot be empty"):
        await svc.set("business.legal_name", "   ", bypass_approval=True)


async def test_clearing_a_value_clears_the_profile_column(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("business.trade_name", "متجر النيل", bypass_approval=True)
    await svc.set("business.trade_name", "", bypass_approval=True)
    profile = await _profile(db, tenant_ctx.tenant_id)
    assert profile is not None and profile["trade_name"] is None
    assert await svc.value("business.trade_name") == ""


async def test_reset_clears_the_profile_too(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("business.phone", "01000000000", bypass_approval=True)
    assert await svc.reset("business.phone", bypass_approval=True) is True
    profile = await _profile(db, tenant_ctx.tenant_id)
    assert profile is not None and profile["phone"] is None
    assert await svc.value("business.phone") == ""


async def test_no_profile_row_means_the_old_registry_value_still_reads(db, tenant_ctx) -> None:
    # Shops created before profiles existed keep reading: the signup seed
    # wrote business.trade_name straight into tenant_settings.
    await db.execute(
        text(
            "INSERT INTO tenant_settings (id, tenant_id, key, scope, scope_id, value, updated_at) "
            "VALUES (gen_random_uuid(), :tid, 'business.trade_name', 'tenant', NULL, "
            "CAST(:value AS jsonb), now())"
        ),
        {"tid": tenant_ctx.tenant_id, "value": '{"v": "اسم المتجر"}'},
    )
    await db.flush()
    svc = SettingsService(db, tenant_ctx.tenant_id)
    assert await svc.value("business.trade_name") == "اسم المتجر"


async def test_a_vat_registered_business_keeps_its_tax_number(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("business.legal_name", "شركة النيل", bypass_approval=True)
    await svc.set("business.tax_id", "123456789", bypass_approval=True)
    await db.execute(
        text("UPDATE business_profiles SET vat_status = 'registered' WHERE tenant_id = :tid"),
        {"tid": tenant_ctx.tenant_id},
    )
    await db.flush()
    with pytest.raises(ValidationError, match="VAT-registered"):
        await svc.set("business.tax_id", "", bypass_approval=True)
    with pytest.raises(ValidationError, match="VAT-registered"):
        await svc.reset("business.tax_id", bypass_approval=True)
    assert await svc.value("business.tax_id") == "123456789"

"""FIHRIST v2 Phase 9A: product prepare-only capabilities.

product.plan_update + product.plan_variant_add are L2/shadow: they diff
a proposal against a server-side catalog snapshot and store one
immutable Plan, executing nothing. Flag OFF (default) touches nothing;
shadow prepares only; "on" does not exist; execute() raises in every
mode and no executor handler is registered for either capability.
"""

from __future__ import annotations

import dataclasses
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.ai.kernel.plan import InMemoryPlanStore, PlanStatus, compute_changes_hash
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.product_prepare import (
    COLOR_KEYS,
    SIZE_KEYS,
    UPDATE_CAPABILITY,
    VARIANT_CAPABILITY,
    ProductPrepareDisabled,
    ProductPrepareMode,
    ProductPreparer,
    ProductPrepareRefusal,
    ProductPrepareResult,
    ProductSnapshot,
    VariantRow,
    product_prepare_contracts,
    product_prepare_mode,
)
from app.modules.ai.kernel.seed import build_default_registry

TENANT = "tenant-a"
WORKSPACE = "workspace-a"
PRODUCT = "product-1"
PERMS = frozenset({"products:read", "products:write"})


def ctx(**overrides) -> CallerContext:
    base = dict(
        user_id="user-1",
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="product",
        permissions=PERMS,
        branch_id="branch-1",
        channel="chat",
    )
    base.update(overrides)
    return CallerContext(**base)


def snapshot(**overrides) -> ProductSnapshot:
    base = dict(
        tenant_id=TENANT,
        workspace_id=None,
        branch_id="branch-1",
        product_id=PRODUCT,
        title="فستان أسود",
        slug="black-dress",
        description="وصف قديم",
        status="active",
        season="SS26",
        material="قطن",
        variants=(
            VariantRow(
                variant_id="v1",
                sku="SKU-1",
                option_values=(("اللون", "أسود"), ("المقاس", "M")),
                price_minor=45000,
            ),
        ),
        max_variants=10,
    )
    base.update(overrides)
    return ProductSnapshot(**base)


class FakeReader:
    def __init__(self, snap: ProductSnapshot | None = None, *, missing: bool = False):
        self.snap = None if missing else (snapshot() if snap is None else snap)
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def read(self, context, product_id, proposed_skus=()):
        self.calls.append((product_id, tuple(proposed_skus)))
        return self.snap


def preparer(reader=None, **kwargs) -> ProductPreparer:
    kwargs.setdefault("mode", ProductPrepareMode.SHADOW)
    return ProductPreparer(reader=reader or FakeReader(), **kwargs)


async def prepare_update(prep, changes=None, context=None, **kwargs):
    return await prep.maybe_prepare_update(
        context or ctx(),
        task_id=kwargs.pop("task_id", "task-1"),
        step_id=kwargs.pop("step_id", "step-1"),
        product_id=kwargs.pop("product_id", PRODUCT),
        changes={"title": "فستان أسود طويل"} if changes is None else changes,
        **kwargs,
    )


async def prepare_variants(prep, variants=None, context=None, **kwargs):
    return await prep.maybe_prepare_variant_add(
        context or ctx(),
        task_id=kwargs.pop("task_id", "task-1"),
        step_id=kwargs.pop("step_id", "step-1"),
        product_id=kwargs.pop("product_id", PRODUCT),
        variants=(
            [{"colour": "أبيض", "size": "M", "sku": "SKU-2", "price_minor": 47000}]
            if variants is None
            else variants
        ),
        **kwargs,
    )


# --- flag matrix -----------------------------------------------------------


def test_flag_defaults_off_shadow_only_on_raises():
    assert product_prepare_mode("off", kill_switch=False) is ProductPrepareMode.OFF
    assert product_prepare_mode("shadow", kill_switch=False) is ProductPrepareMode.SHADOW
    assert product_prepare_mode("shadow", kill_switch=True) is ProductPrepareMode.OFF
    with pytest.raises(ValueError, match="AI_V2_PRODUCT_PREPARE"):
        product_prepare_mode("on", kill_switch=False)


async def test_flag_off_and_kill_switch_touch_nothing():
    for kwargs in ({"mode": ProductPrepareMode.OFF}, {"kill_switch": True}):
        reader = FakeReader()
        audits: list = []
        prep = preparer(reader, audit_hook=audits.append, **kwargs)
        assert await prepare_update(prep) is None
        assert await prepare_variants(prep) is None
        assert reader.calls == [] and audits == []
        assert prep.plans.list_for_task(TENANT, "task-1") == ()


async def test_execute_refused_in_shadow_and_off():
    for mode in (ProductPrepareMode.OFF, ProductPrepareMode.SHADOW):
        prep = preparer(mode=mode)
        with pytest.raises(ProductPrepareDisabled):
            prep.execute()
        result = await prepare_update(prep) if mode is ProductPrepareMode.SHADOW else None
        if result is not None:
            assert result.executed is False and result.summary.executed is False


def test_no_executor_handler_registered_for_product_capabilities():
    from app.modules.ai.kernel.executor_core import (
        CapabilityExecutorRegistry,
        ExecutorRefused,
    )

    registry = CapabilityExecutorRegistry(build_default_registry())
    for capability in (UPDATE_CAPABILITY, VARIANT_CAPABILITY):
        assert registry.get(capability) is None
        fake = SimpleNamespace(capability=capability)
        with pytest.raises(ExecutorRefused):
            registry.register(fake)  # type: ignore[arg-type]


def test_seed_registry_registers_both_dark_l2():
    registry = build_default_registry()
    for capability in (UPDATE_CAPABILITY, VARIANT_CAPABILITY):
        contract = registry.get(capability)
        assert contract.owner == "product"
        assert contract.risk.name == "L2_DRAFT"
        assert contract.permission == "products:write"
        assert contract.rollout.stage.value == "off"
    assert {c.name for c in product_prepare_contracts()} == {
        UPDATE_CAPABILITY,
        VARIANT_CAPABILITY,
    }
    assert {c.name for c in registry.for_skill("product")} >= {
        UPDATE_CAPABILITY,
        VARIANT_CAPABILITY,
    }


def test_domain_constants_pinned_not_redecided():
    from app.modules.ai.kernel import product_prepare as module
    from app.modules.catalog.apparel.matrix import COLOR_KEYS as DOMAIN_COLOR
    from app.modules.catalog.apparel.matrix import SIZE_KEYS as DOMAIN_SIZE
    from app.modules.catalog.limits import MATERIAL_MAX_LENGTH, SEASON_MAX_LENGTH

    assert SIZE_KEYS == DOMAIN_SIZE and COLOR_KEYS == DOMAIN_COLOR
    assert module._FIELD_MAX_LENGTH["season"] == SEASON_MAX_LENGTH
    assert module._FIELD_MAX_LENGTH["material"] == MATERIAL_MAX_LENGTH


# --- product.plan_update ---------------------------------------------------


async def test_update_prepare_diff_hash_and_immutability():
    audits: list = []
    prep = preparer(audit_hook=audits.append)
    result = await prepare_update(
        prep, {"title": "  فستان أسود طويل ", "season": None, "material": "قطن"}
    )
    assert isinstance(result, ProductPrepareResult)
    plan = result.plan
    assert plan.capability == UPDATE_CAPABILITY and plan.risk.name == "L2_DRAFT"
    assert plan.status is PlanStatus.PREPARED
    by_field = {c.field: c for c in plan.changes}
    assert set(by_field) == {"title", "season"}  # material no-op isolated
    assert by_field["title"].before == "فستان أسود"
    assert by_field["title"].after == "فستان أسود طويل"
    assert by_field["season"].after is None
    assert result.summary.exceptions == ("no_change:material",)
    # Hash binds tenant/capability/scope/changes/snapshot exactly.
    assert plan.changes_hash == compute_changes_hash(
        tenant_id=plan.tenant_id,
        capability=plan.capability,
        capability_version=plan.capability_version,
        workflow=plan.workflow,
        workflow_version=plan.workflow_version,
        scope=plan.scope,
        changes=plan.changes,
        snapshot=plan.snapshot_hash,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.summary = "tampered"  # type: ignore[misc]
    assert [a.outcome for a in audits] == ["prepared"]
    assert audits[0].changes_hash == plan.changes_hash and audits[0].executed is False


async def test_update_unknown_fields_refuse_whole_before_read():
    reader = FakeReader()
    prep = preparer(reader)
    for changes in ({"slug": "new"}, {"status": "archived"}, {"attributes": {}}, {}):
        result = await prepare_update(prep, changes)
        assert isinstance(result, ProductPrepareRefusal)
    assert reader.calls == []


async def test_update_invalid_fields_isolate_rest_prepares():
    prep = preparer()
    result = await prepare_update(
        prep,
        {"title": "   ", "season": "x" * 41, "material": 7, "description": "وصف جديد"},
    )
    assert isinstance(result, ProductPrepareResult)
    assert [c.field for c in result.plan.changes] == ["description"]
    assert result.summary.exceptions == (
        "invalid_field:material:must_be_text_or_null",
        "invalid_field:season:exceeds_40_characters",
        "invalid_field:title:must_be_non_empty_text",
    )


async def test_update_all_noop_refuses_with_exceptions():
    result = await prepare_update(preparer(), {"title": "فستان أسود"})
    assert isinstance(result, ProductPrepareRefusal)
    assert result.reasons == ("no_draftable_changes",)
    assert result.exceptions == ("no_change:title",)


# --- product.plan_variant_add ----------------------------------------------


async def test_variant_prepare_clean_rows_and_total():
    prep = preparer()
    result = await prepare_variants(
        prep,
        [
            {"colour": "أبيض", "size": "M", "sku": "SKU-2", "price_minor": 47000},
            {"color": "أبيض", "size": "L", "price_minor": 47000},
        ],
    )
    assert isinstance(result, ProductPrepareResult)
    assert result.summary.change_count == 2
    assert result.summary.total_price_minor == 94000
    assert result.plan.changes[0].after == {
        "colour": "أبيض",
        "size": "M",
        "sku": "SKU-2",
        "price_minor": 47000,
    }
    assert result.plan.changes[0].amount_minor == 47000


async def test_variant_exceptions_isolate_broken_rows():
    snap = snapshot(sku_taken=frozenset({"SKU-9"}))
    prep = preparer(FakeReader(snap))
    result = await prepare_variants(
        prep,
        [
            {"colour": "أسود", "size": "M", "price_minor": 1},  # existing pair
            {"colour": "أبيض", "size": "M", "price_minor": 47000},  # clean
            {"colour": "أبيض", "size": "m", "price_minor": 47000},  # repeat (casefold)
            {"colour": "بيج", "size": "S"},  # missing price: never invented
            {"colour": "بيج", "size": "L", "sku": "SKU-1", "price_minor": 1},  # own SKU
            {"colour": "بيج", "size": "XL", "sku": "SKU-9", "price_minor": 1},  # tenant SKU
            {"size": "S", "price_minor": 1},  # missing colour
            {"colour": "أحمر", "color": "أزرق", "size": "S", "price_minor": 1},
            {"colour": "أحمر", "size": "S", "price_minor": True},  # bool is not a price
        ],
    )
    assert isinstance(result, ProductPrepareResult)
    assert result.summary.change_count == 1
    exceptions = result.summary.exceptions
    assert "duplicate_variant:أسود:M:already_exists" in exceptions
    assert "duplicate_variant:أبيض:m:repeated_in_proposal" in exceptions
    assert "invalid_variant:بيج:S:price_minor_must_be_positive_integer" in exceptions
    assert "duplicate_sku:بيج:L:SKU-1" in exceptions
    assert "duplicate_sku:بيج:XL:SKU-9" in exceptions
    assert "invalid_variant:row_6:colour_and_size_required" in exceptions
    assert "invalid_variant:row_7:colour_spellings_disagree" in exceptions


async def test_variant_cap_isolates_excess_rows():
    snap = snapshot(max_variants=2)  # 1 existing -> room for 1
    result = await prepare_variants(
        preparer(FakeReader(snap)),
        [
            {"colour": "أبيض", "size": "M", "price_minor": 100},
            {"colour": "أبيض", "size": "L", "price_minor": 100},
        ],
    )
    assert isinstance(result, ProductPrepareResult)
    assert result.summary.change_count == 1
    assert result.summary.exceptions == ("variant_cap_reached:أبيض:L:max_2",)


async def test_variant_proposal_bounds_refuse_before_read():
    reader = FakeReader()
    prep = preparer(reader)
    assert isinstance(await prepare_variants(prep, []), ProductPrepareRefusal)
    too_many = [{"colour": "أبيض", "size": str(i), "price_minor": 1} for i in range(101)]
    result = await prepare_variants(prep, too_many)
    assert isinstance(result, ProductPrepareRefusal)
    assert result.reasons == ("too_many_variants:max_100",)
    assert reader.calls == []


# --- isolation / permissions / origin ---------------------------------------


async def test_permissions_origin_and_context_refuse_before_read():
    reader = FakeReader()
    prep = preparer(reader)
    for context, kwargs in (
        (ctx(permissions=frozenset({"products:read"})), {}),
        (ctx(permissions=frozenset({"products:write"})), {}),
        (ctx(user_id=None), {}),
        (ctx(workspace_id=None), {}),
        (ctx(skill="analytics"), {}),
        (ctx(), {"origin": "customer_message"}),
    ):
        result = await prepare_update(prep, context=context, **kwargs)
        assert isinstance(result, ProductPrepareRefusal), (context, kwargs)
    assert reader.calls == []


async def test_snapshot_scope_mismatches_refuse():
    cases = (
        (snapshot(tenant_id="tenant-b"), "snapshot_scope_mismatch"),
        (snapshot(workspace_id="workspace-b"), "snapshot_workspace_mismatch"),
        (snapshot(branch_id="branch-2"), "snapshot_branch_mismatch"),
        (snapshot(product_id="product-2"), "snapshot_product_mismatch"),
        (snapshot(status="archived"), "product_archived"),
    )
    for snap, reason in cases:
        result = await prepare_update(preparer(FakeReader(snap)))
        assert isinstance(result, ProductPrepareRefusal)
        assert result.reasons == (reason,)
    # Tenant-wide product (workspace None) prepares for any workspace;
    # a pinned workspace matching the caller also prepares.
    ok = await prepare_update(preparer(FakeReader(snapshot(workspace_id=WORKSPACE))))
    assert isinstance(ok, ProductPrepareResult)


async def test_missing_product_is_indistinguishable_refusal():
    result = await prepare_update(preparer(FakeReader(missing=True)))  # type: ignore[arg-type]
    assert isinstance(result, ProductPrepareRefusal)
    assert result.reasons == ("product_not_found",)


async def test_cross_tenant_plan_read_sees_nothing():
    store = InMemoryPlanStore()
    prep = preparer(plans=store)
    result = await prepare_update(prep)
    assert isinstance(result, ProductPrepareResult)
    assert store.get(TENANT, result.plan.plan_id) is not None
    assert store.get("tenant-b", result.plan.plan_id) is None


# --- idempotency / supersede / audit ----------------------------------------


async def test_idempotent_retry_deduplicates_and_supersede_on_change():
    audits: list = []
    prep = preparer(audit_hook=audits.append)
    first = await prepare_update(prep)
    retry = await prepare_update(prep)
    assert isinstance(first, ProductPrepareResult) and isinstance(retry, ProductPrepareResult)
    assert retry.deduplicated is True and retry.plan.plan_id == first.plan.plan_id

    changed = await prepare_update(prep, {"title": "عنوان آخر"})
    assert isinstance(changed, ProductPrepareResult)
    assert changed.plan.plan_id != first.plan.plan_id
    assert changed.plan.supersedes_plan_id == first.plan.plan_id
    assert prep.plans.get(TENANT, first.plan.plan_id).status is PlanStatus.SUPERSEDED
    assert [a.outcome for a in audits] == ["prepared", "deduplicated", "prepared"]


async def test_snapshot_change_is_new_hash_not_same_plan():
    prep = preparer()
    first = await prepare_update(prep)
    prep.reader = FakeReader(snapshot(title="فستان أسود معدّل", description="x"))
    second = await prepare_update(prep, {"description": "وصف أحدث"})
    assert isinstance(first, ProductPrepareResult) and isinstance(second, ProductPrepareResult)
    assert second.plan.changes_hash != first.plan.changes_hash
    assert second.plan.snapshot_hash != first.plan.snapshot_hash


async def test_audit_hook_failure_fails_closed():
    def boom(record):
        raise RuntimeError("audit down")

    prep = preparer(audit_hook=boom)
    with pytest.raises(RuntimeError, match="audit down"):
        await prepare_update(prep)


async def test_voice_and_chat_identical_path():
    chat = await prepare_update(preparer(), context=ctx(channel="chat"))
    voice = await prepare_update(preparer(), context=ctx(channel="voice"))
    assert isinstance(chat, ProductPrepareResult) and isinstance(voice, ProductPrepareResult)
    assert chat.plan.changes_hash == voice.plan.changes_hash


# --- real reader adapter (fake session, no DB) -------------------------------


async def test_catalog_reader_maps_domain_rows_and_not_found(monkeypatch):
    from app.modules.ai import product_prepare_reader as reader_module
    from app.modules.errors import NotFoundError

    tenant_id, product_id = uuid4(), uuid4()
    product = SimpleNamespace(
        id=product_id,
        tenant_id=tenant_id,
        workspace_id=None,
        title="فستان",
        slug="dress",
        description=None,
        status="active",
        season=None,
        material=None,
    )
    variant = SimpleNamespace(
        id=uuid4(),
        sku="SKU-1",
        option_values={"color": "black", "size": "M"},
        price=Decimal("450.00"),
        is_active=True,
    )

    class FakeSession:
        async def execute(self, statement):
            return SimpleNamespace(scalars=lambda: ["SKU-9"])

    class SessionCtx:
        async def __aenter__(self):
            return FakeSession()

        async def __aexit__(self, *args):
            return False

    async def fake_get(session, tenant, product_uuid):
        if product_uuid != product_id:
            raise NotFoundError("nope")
        return product

    async def fake_list(session, tenant, product_uuid):
        return [variant]

    class FakeSettings:
        def __init__(self, session, tenant):
            pass

        async def value(self, key):
            assert key == "catalog.max_variants_per_product"
            return 25

    monkeypatch.setattr(reader_module.CatalogService, "get_product", staticmethod(fake_get))
    monkeypatch.setattr(reader_module.CatalogService, "list_variants", staticmethod(fake_list))
    # SettingsService is imported function-scope in the reader
    # (module-boundary ratchet), so patch it at its home module.
    from app.modules.settings import service as settings_service

    monkeypatch.setattr(settings_service, "SettingsService", FakeSettings)

    reader = reader_module.CatalogProductReader(lambda: SessionCtx())
    context = ctx(tenant_id=str(tenant_id))
    snap = await reader.read(context, str(product_id), ("SKU-9",))
    assert snap is not None
    assert snap.product_id == str(product_id) and snap.max_variants == 25
    assert snap.sku_taken == frozenset({"SKU-9"})
    assert snap.variants[0].price_minor == 45000
    assert snap.branch_id == "branch-1"
    # Foreign/missing and unparseable ids are the same None.
    assert await reader.read(context, str(uuid4())) is None
    assert await reader.read(context, "not-a-uuid") is None

"""Product PREPARE ONLY capabilities (FIHRIST v2 Phase 9, Team A).

Two L2/shadow capabilities over the existing catalog domain, and stop:

- ``product.plan_update`` (Phase-0 P10 prepare): descriptive field diff
  (title/description/season/material) against the product's current
  server-side snapshot. Slug (identity), status (archive is its own
  capability), attributes (free-form, carries tax stamps) and taxonomy
  links are deliberately NOT preparable here.
- ``product.plan_variant_add`` (Phase-0 P12/P15 prepare): proposed
  colour x size variants checked against the existing matrix --
  duplicate colour/size, duplicate SKU and the per-product variant cap
  isolate the offending rows as named exceptions while the clean rows
  still prepare (product skill: prepare the complete, isolate the
  broken, never guess a missing price/colour/size).

Structural no-write guarantee, not a flag someone can forget:

- No executor parameter, no ``execute`` path (calling it raises), and no
  import of any catalog service or model. ``CatalogService.update_product``
  / ``add_variant`` are a later phase behind their own approval; nothing
  here can call them. The Phase-8 executor registry is settings-only and
  refuses these capabilities by construction.
- The only store touched is the injected :class:`~.plan.PlanStore`
  protocol (in-memory by default; DB implementation plugs in at runtime
  wiring). A prepared Plan changes no product, variant, price or stock.
- Reads go through an injected read-only protocol; the real reader
  (``app.modules.ai.product_prepare_reader``) wraps the existing
  tenant-scoped ``CatalogService.get_product`` / ``list_variants``.

Flag: ``AI_V2_PRODUCT_PREPARE`` -- ``off`` (default) returns ``None``
before touching reader/store/audit (zero behaviour change, and the kill
switch); ``shadow`` prepares and records only. Any other value,
including ``on``, raises: there is no execute mode to turn on, so
execute is refused flag-off AND in shadow alike.

Tenant/workspace/branch isolation: identity is server-injected via
:class:`~.policy.CallerContext`; model-supplied copies are refused. A
snapshot from another tenant, a product pinned to another workspace, or
a branch mismatch refuses the whole prepare (reader leak, never a
silent filter). A product the reader cannot see (missing or foreign
tenant) is one indistinguishable refusal -- no existence oracle.
Catalog rows are tenant/workspace scoped, not branch scoped, so branch
is recorded in the plan scope and must match, never required.

Validation exceptions are separated from refusals: a refusal means no
plan could exist (bad scope/permission/unknown fields/nothing valid);
exceptions name the isolated fields/rows a prepared plan excludes.
Voice and chat take the identical path; ``channel`` is recorded, never
branched on. Deterministic throughout: no LLM, no templates, no regex.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Protocol

from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .contract import (
    SERVER_INJECTED_FIELDS,
    BranchScope,
    CapabilityContract,
    FieldSpec,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
)
from .plan import (
    Change,
    InMemoryPlanStore,
    Plan,
    PlanStatus,
    PlanStore,
    build_plan,
    store_list_for_task,
    store_put,
    store_transition,
)
from .policy import CallerContext, Decision, ExecutionKernel, Impact, Outcome
from .registry import CapabilityRegistry

logger = logging.getLogger(__name__)

UPDATE_CAPABILITY = "product.plan_update"
VARIANT_CAPABILITY = "product.plan_variant_add"
CAPABILITIES = (UPDATE_CAPABILITY, VARIANT_CAPABILITY)
CAPABILITY_VERSION = "1"
WORKFLOW = "product_prepare"
WORKFLOW_VERSION = "1"
FLAG_NAME = "AI_V2_PRODUCT_PREPARE"

#: Both grants required: preparing a catalog write plan joins the current
#: catalog read with a future write intent; read alone must not stage
#: writes and write alone must not read the matrix it diffs against.
#: Mirrors the catalog routers (products:read / products:write).
REQUIRED_PERMISSIONS = frozenset({"products:read", "products:write"})

#: Only intent origin that may prepare. Server-set from where the request
#: actually came from -- never by the model. Attachment/customer content
#: is data, never an instruction to edit the catalog.
MERCHANT_REQUEST = "merchant_request"

#: Descriptive fields preparable in this phase: a strict subset of
#: ``CatalogService.update_product``'s allowlist. Lengths mirror the
#: domain (Product.title String(255); catalog/limits.py season/material)
#: and are pinned against it by test, not re-decided here.
UPDATE_FIELDS = ("title", "description", "season", "material")
_FIELD_MAX_LENGTH = {"title": 255, "season": 40, "material": 60}
_SKU_MAX_LENGTH = 63  # ProductVariant.sku String(63)

#: Closed proposed-variant row surface. ``colour``/``color`` are the two
#: spellings the catalog itself reads (apparel/matrix.py COLOR_KEYS);
#: both present and disagreeing isolates the row.
VARIANT_ROW_FIELDS = frozenset({"colour", "color", "size", "sku", "price_minor"})
MAX_PROPOSED_VARIANTS = 100

#: Axis spellings a stored variant's option_values may carry, restated
#: from catalog/apparel/matrix.py (SIZE_KEYS / COLOR_KEYS) so duplicate
#: detection sees the same matrix the reports see. Pinned by test.
SIZE_KEYS = ("المقاس", "مقاس", "size", "Size", "SIZE")
COLOR_KEYS = ("اللون", "لون", "color", "colour", "Color", "Colour", "COLOR", "COLOUR")


class ProductPrepareDisabled(PermissionError):
    """Kill switch on, or execute attempted on a prepare-only seam."""


class ProductPrepareMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # prepare + record only; zero effect, by construction


def product_prepare_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> ProductPrepareMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``.
    Only ``off`` | ``shadow`` exist; ``on`` raises, no execute path exists.
    """
    return ProductPrepareMode(resolve_mode("ai_v2_product_prepare", raw, kill_switch=kill_switch))


def _contract(name: str, description: str, inputs: tuple[FieldSpec, ...]) -> CapabilityContract:
    """One L2 prepare-only contract, shipped dark (rollout OFF)."""
    return CapabilityContract(
        name=name,
        description=description,
        owner="product",
        risk=RiskLevel.L2_DRAFT,
        permission="products:write",
        allowed_skills=frozenset({"orchestrator", "product"}),
        input_schema=inputs,
        output_schema=(
            FieldSpec("plan_id", "string"),
            FieldSpec("changes_hash", "string"),
            FieldSpec("change_count", "integer"),
            FieldSpec("exception_count", "integer"),
        ),
        verification=Verification.READ_BACK,
        verification_detail=(
            "re-read the stored Plan by id + changes_hash and the product "
            "snapshot; catalog rows must be unchanged by preparation"
        ),
        rollout=RolloutFlag(flag=f"cap.{name}"),
        branch_scope=BranchScope.TENANT,
    )


def product_plan_update_contract() -> CapabilityContract:
    return _contract(
        UPDATE_CAPABILITY,
        "Prepare a descriptive product update (title/description/season/"
        "material) as an immutable diff Plan. Prepare only: writes no "
        "catalog rows.",
        (FieldSpec("product_id", "string"), FieldSpec("changes", "object")),
    )


def product_plan_variant_add_contract() -> CapabilityContract:
    return _contract(
        VARIANT_CAPABILITY,
        "Prepare adding colour x size variants to a product as an "
        "immutable Plan, isolating duplicate/invalid rows. Prepare "
        "only: creates no variants and sets no prices.",
        (FieldSpec("product_id", "string"), FieldSpec("variants", "array")),
    )


def product_prepare_contracts() -> tuple[CapabilityContract, ...]:
    return (product_plan_update_contract(), product_plan_variant_add_contract())


@dataclass(frozen=True)
class VariantRow:
    """One existing variant, read server-side. Operands are real system
    values; the model never supplies or edits them."""

    variant_id: str
    sku: str | None
    option_values: tuple[tuple[str, object], ...] = ()
    price_minor: int | None = None
    is_active: bool = True

    def axis(self, keys: tuple[str, ...]) -> str | None:
        values = dict(self.option_values)
        for key in keys:
            value = values.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if value is not None and not isinstance(value, str) and str(value).strip():
                return str(value).strip()
        return None


@dataclass(frozen=True)
class ProductSnapshot:
    """The exact read-set a plan is prepared against.

    ``workspace_id=None`` is the catalog's tenant-wide semantics (NULL =
    not pinned to a workspace); a pinned workspace must equal the
    caller's. ``sku_taken`` is the subset of the proposed SKUs that
    already exist tenant-wide (SKU uniqueness is per tenant, not per
    product), resolved by the reader for exactly the proposed set.
    """

    tenant_id: str
    workspace_id: str | None
    branch_id: str | None
    product_id: str
    title: str
    slug: str
    description: str | None
    status: str
    season: str | None
    material: str | None
    variants: tuple[VariantRow, ...] = ()
    max_variants: int | None = None  # catalog.max_variants_per_product
    sku_taken: frozenset[str] = frozenset()
    data_version: str | None = None


class ProductReader(Protocol):
    """Read-only governed reads for one product. ``None`` means missing
    OR foreign-tenant, indistinguishably. Read-only by contract -- there
    is no write method to call."""

    async def read(
        self,
        ctx: CallerContext,
        product_id: str,
        proposed_skus: tuple[str, ...] = (),
    ) -> ProductSnapshot | None: ...


@dataclass(frozen=True)
class ProductPrepareSummary:
    """Immutable, render-as-is summary. The Plan's changes are the
    operands of record; this is their counted view."""

    capability: str
    plan_id: str
    changes_hash: str
    snapshot_hash: str
    data_version: str
    product_id: str
    branch_id: str | None
    change_count: int
    exceptions: tuple[str, ...]
    total_price_minor: int = 0  # variant-add only; sum of proposed prices
    status: str = "prepared_not_executed"
    executed: bool = False  # always False here, by construction


@dataclass(frozen=True)
class ProductPrepareResult:
    plan: Plan
    summary: ProductPrepareSummary
    decision: Decision
    deduplicated: bool = False  # identical retry returned the stored plan
    executed: bool = False


@dataclass(frozen=True)
class ProductPrepareRefusal:
    """Recorded refusal: understood, deterministically refused before any
    plan existed. ``executed`` is always False."""

    capability: str
    reasons: tuple[str, ...]
    exceptions: tuple[str, ...] = ()
    decision: Decision | None = None
    executed: bool = False


@dataclass(frozen=True)
class ProductPrepareDecisionRecord:
    """Audit record for one prepare decision. No operand values; the
    plan's changes_hash binds the exact diff."""

    capability: str
    tenant_id: str
    user_id: str | None
    workspace_id: str | None
    branch_id: str | None
    channel: str
    origin: str
    outcome: str  # "prepared" | "refused" | "deduplicated"
    reasons: tuple[str, ...] = ()
    plan_id: str | None = None
    changes_hash: str | None = None
    change_count: int = 0
    exception_count: int = 0
    executed: bool = False


#: Audit seam. A failing hook propagates (fail closed): a prepare
#: decision that cannot be recorded must not silently proceed.
ProductPrepareAuditHook = Callable[[ProductPrepareDecisionRecord], None]


def _log_decision(record: ProductPrepareDecisionRecord) -> None:
    logger.info(
        "ai.kernel.product_prepare capability=%s tenant=%s user=%s branch=%s "
        "channel=%s origin=%s outcome=%s reasons=%s plan=%s changes=%s "
        "exceptions=%s executed=%s",
        record.capability,
        record.tenant_id,
        record.user_id,
        record.branch_id,
        record.channel,
        record.origin,
        record.outcome,
        ",".join(record.reasons) or "-",
        record.plan_id or "-",
        record.change_count,
        record.exception_count,
        record.executed,
    )


def _clean_text(value: object) -> str | None:
    """Trimmed text or None; non-strings are not text (never coerced)."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _update_changes(
    snapshot: ProductSnapshot, proposed: dict
) -> tuple[tuple[Change, ...], tuple[str, ...]]:
    """Diff proposed descriptive fields against the snapshot.

    Invalid/no-op fields isolate as exceptions; the rest still prepare.
    Cleaning mirrors the domain (season/material: trim, blank = none,
    too long refused rather than cut).
    """
    current = {
        "title": snapshot.title,
        "description": snapshot.description,
        "season": snapshot.season,
        "material": snapshot.material,
    }
    changes: list[Change] = []
    exceptions: list[str] = []
    for name in UPDATE_FIELDS:
        if name not in proposed:
            continue
        raw = proposed[name]
        if name == "title":
            after = _clean_text(raw)
            if after is None:
                exceptions.append("invalid_field:title:must_be_non_empty_text")
                continue
        elif raw is None:
            after = None
        elif isinstance(raw, str):
            after = raw.strip() or None
        else:
            exceptions.append(f"invalid_field:{name}:must_be_text_or_null")
            continue
        limit = _FIELD_MAX_LENGTH.get(name)
        if limit is not None and after is not None and len(after) > limit:
            exceptions.append(f"invalid_field:{name}:exceeds_{limit}_characters")
            continue
        if after == current[name]:
            exceptions.append(f"no_change:{name}")
            continue
        changes.append(
            Change(
                entity="product",
                entity_id=snapshot.product_id,
                field=name,
                before=current[name],
                after=after,
            )
        )
    return tuple(changes), tuple(sorted(exceptions))


def _variant_changes(
    snapshot: ProductSnapshot, proposed: list
) -> tuple[tuple[Change, ...], tuple[str, ...], int]:
    """Validate proposed variants against the existing matrix.

    Each broken row isolates as a named exception (missing/duplicate
    colour-size, duplicate SKU, missing price, over the variant cap);
    clean rows prepare in proposal order. Nothing is invented: a row
    without a merchant-supplied positive price never prepares.
    """
    existing_pairs = {
        (colour.casefold(), size.casefold())
        for row in snapshot.variants
        if (colour := row.axis(COLOR_KEYS)) and (size := row.axis(SIZE_KEYS))
    }
    existing_skus = {row.sku for row in snapshot.variants if row.sku}
    cap = snapshot.max_variants if snapshot.max_variants and snapshot.max_variants > 0 else None
    room = None if cap is None else max(cap - len(snapshot.variants), 0)

    changes: list[Change] = []
    exceptions: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()
    seen_skus: set[str] = set()
    total_price_minor = 0
    for index, raw in enumerate(proposed):
        tag = f"row_{index}"
        if not isinstance(raw, dict):
            exceptions.append(f"invalid_variant:{tag}:must_be_object")
            continue
        unknown = sorted(set(raw) - VARIANT_ROW_FIELDS)
        if unknown:
            exceptions.append(f"invalid_variant:{tag}:unknown_fields:{','.join(unknown)}")
            continue
        colour = _clean_text(raw.get("colour"))
        color = _clean_text(raw.get("color"))
        if colour and color and colour.casefold() != color.casefold():
            exceptions.append(f"invalid_variant:{tag}:colour_spellings_disagree")
            continue
        colour = colour or color
        size = _clean_text(raw.get("size"))
        if not colour or not size:
            exceptions.append(f"invalid_variant:{tag}:colour_and_size_required")
            continue
        tag = f"{colour}:{size}"
        price = raw.get("price_minor")
        if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
            exceptions.append(f"invalid_variant:{tag}:price_minor_must_be_positive_integer")
            continue
        sku = raw.get("sku")
        if sku is not None:
            sku = _clean_text(sku)
            if sku is None or len(sku) > _SKU_MAX_LENGTH:
                exceptions.append(f"invalid_variant:{tag}:sku_invalid")
                continue
        pair = (colour.casefold(), size.casefold())
        if pair in existing_pairs:
            exceptions.append(f"duplicate_variant:{tag}:already_exists")
            continue
        if pair in seen_pairs:
            exceptions.append(f"duplicate_variant:{tag}:repeated_in_proposal")
            continue
        if sku is not None and (sku in existing_skus or sku in snapshot.sku_taken):
            exceptions.append(f"duplicate_sku:{tag}:{sku}")
            continue
        if sku is not None and sku in seen_skus:
            exceptions.append(f"duplicate_sku:{tag}:{sku}:repeated_in_proposal")
            continue
        if room is not None and len(changes) >= room:
            exceptions.append(f"variant_cap_reached:{tag}:max_{cap}")
            continue
        seen_pairs.add(pair)
        if sku is not None:
            seen_skus.add(sku)
        total_price_minor += price
        changes.append(
            Change(
                entity="product_variant",
                entity_id=f"{snapshot.product_id}:{colour}:{size}",
                field="create_variant",
                before=None,
                after={"colour": colour, "size": size, "sku": sku, "price_minor": price},
                amount_minor=price,
            )
        )
    return tuple(changes), tuple(sorted(exceptions)), total_price_minor


def product_read_set(snapshot: ProductSnapshot, branch_id: str | None) -> dict:
    """The exact read-set a product plan's snapshot_hash binds.

    Single-sourced so prepare and the Phase-12 drift re-check hash the
    identical shape; a second copy would drift from the first and
    report phantom drift (or hide real drift) forever.
    """
    return {
        "branch_id": branch_id,
        "product": {
            "product_id": snapshot.product_id,
            "title": snapshot.title,
            "slug": snapshot.slug,
            "description": snapshot.description,
            "status": snapshot.status,
            "season": snapshot.season,
            "material": snapshot.material,
            "workspace_id": snapshot.workspace_id,
        },
        "variants": [
            {
                "variant_id": row.variant_id,
                "sku": row.sku,
                "option_values": dict(row.option_values),
                "price_minor": row.price_minor,
                "is_active": row.is_active,
            }
            for row in sorted(snapshot.variants, key=lambda r: r.variant_id)
        ],
        "max_variants": snapshot.max_variants,
        "sku_taken": sorted(snapshot.sku_taken),
        "data_version": snapshot.data_version,
    }


@dataclass
class ProductPreparer:
    """Flag-gated prepare seam for both product capabilities. Construct
    once per process (or per test); only state held is the injected
    PlanStore plus the idempotency index of plans this process prepared."""

    reader: ProductReader
    mode: ProductPrepareMode = ProductPrepareMode.OFF
    plans: PlanStore = field(default_factory=InMemoryPlanStore)
    audit_hook: ProductPrepareAuditHook | None = None
    kill_switch: bool = False
    tenant_allowlist: frozenset[str] | None = None
    _by_key: dict[str, ProductPrepareResult] = field(default_factory=dict)
    _latest_by_step: dict[tuple[str, str, str, str], str] = field(default_factory=dict)

    @classmethod
    def from_flag(cls, reader: ProductReader, **kwargs: object) -> ProductPreparer:
        return cls(reader=reader, mode=product_prepare_mode(), **kwargs)  # type: ignore[arg-type]

    async def maybe_prepare_update(
        self,
        ctx: CallerContext,
        *,
        task_id: str,
        step_id: str,
        product_id: str,
        changes: dict,
        origin: str = MERCHANT_REQUEST,
        now: datetime | None = None,
    ) -> ProductPrepareResult | ProductPrepareRefusal | None:
        return await self._maybe_prepare(
            UPDATE_CAPABILITY,
            ctx,
            task_id=task_id,
            step_id=step_id,
            product_id=product_id,
            model_args={"product_id": product_id, "changes": changes},
            origin=origin,
            now=now,
        )

    async def maybe_prepare_variant_add(
        self,
        ctx: CallerContext,
        *,
        task_id: str,
        step_id: str,
        product_id: str,
        variants: list,
        origin: str = MERCHANT_REQUEST,
        now: datetime | None = None,
    ) -> ProductPrepareResult | ProductPrepareRefusal | None:
        return await self._maybe_prepare(
            VARIANT_CAPABILITY,
            ctx,
            task_id=task_id,
            step_id=step_id,
            product_id=product_id,
            model_args={"product_id": product_id, "variants": variants},
            origin=origin,
            now=now,
        )

    async def _maybe_prepare(
        self,
        capability: str,
        ctx: CallerContext,
        *,
        task_id: str,
        step_id: str,
        product_id: str,
        model_args: dict,
        origin: str,
        now: datetime | None,
    ) -> ProductPrepareResult | ProductPrepareRefusal | None:
        """Prepare a Plan, refuse, or -- flag off -- return ``None``
        having touched nothing (no reader, no store, no audit).
        Executes nothing, ever."""
        if self.mode is ProductPrepareMode.OFF or self.kill_switch or kill_switch_engaged():
            return None
        now = now or datetime.now(UTC)

        def refuse(
            reasons: tuple[str, ...],
            exceptions: tuple[str, ...] = (),
            decision: Decision | None = None,
        ) -> ProductPrepareRefusal:
            self._audit(capability, ctx, origin, "refused", reasons, None, len(exceptions))
            return ProductPrepareRefusal(capability, reasons, exceptions, decision)

        if self.tenant_allowlist is not None and ctx.tenant_id not in self.tenant_allowlist:
            return refuse(("tenant_not_allowlisted",))
        if origin != MERCHANT_REQUEST:
            return refuse(("origin_not_merchant_request",))
        injected = sorted(set(model_args) & SERVER_INJECTED_FIELDS)
        if injected:
            return refuse((f"server_injected_fields_supplied:{','.join(injected)}",))
        if not (isinstance(product_id, str) and product_id.strip()):
            return refuse(("product_id_required",))
        # Closed proposal surface, checked before any read: an unknown
        # update field (slug/status/attributes/...) refuses whole --
        # it is outside this capability, not a row to isolate.
        if capability == UPDATE_CAPABILITY:
            proposed = model_args["changes"]
            if not isinstance(proposed, dict) or not proposed:
                return refuse(("changes_must_be_non_empty_object",))
            unknown = sorted(set(proposed) - set(UPDATE_FIELDS))
            if unknown:
                return refuse((f"fields_not_preparable:{','.join(unknown)}",))
            impact_rows = len(proposed)
        else:
            proposed = model_args["variants"]
            if not isinstance(proposed, list) or not proposed:
                return refuse(("variants_must_be_non_empty_array",))
            if len(proposed) > MAX_PROPOSED_VARIANTS:
                return refuse((f"too_many_variants:max_{MAX_PROPOSED_VARIANTS}",))
            impact_rows = len(proposed)
        if not (ctx.tenant_id and ctx.user_id and ctx.workspace_id):
            return refuse(("missing_authenticated_context",))
        missing_perms = sorted(REQUIRED_PERMISSIONS - ctx.permissions)
        if missing_perms:
            return refuse((f"permission_not_held:{','.join(missing_perms)}",))

        # Kernel authorization on the closed schema. Contracts ship OFF;
        # this seam's shadow flag lifts the one being prepared to SHADOW
        # for this call only -- L2 prepare, never execute.
        contract = next(c for c in product_prepare_contracts() if c.name == capability)
        contract = replace(
            contract, rollout=RolloutFlag(flag=f"cap.{capability}", stage=RolloutStage.SHADOW)
        )
        registry = CapabilityRegistry()
        registry.register(contract)
        registry.freeze()
        decision = ExecutionKernel(registry).authorize(
            capability, ctx, model_args, impact=Impact(rows=impact_rows), now=now
        )
        if decision.outcome not in (Outcome.ALLOW, Outcome.PREPARE_ONLY):
            return refuse(decision.reasons or ("kernel_denied",), decision=decision)

        proposed_skus: tuple[str, ...] = ()
        if capability == VARIANT_CAPABILITY:
            proposed_skus = tuple(
                sku
                for row in proposed
                if isinstance(row, dict) and (sku := _clean_text(row.get("sku")))
            )
        snapshot = await self.reader.read(ctx, product_id.strip(), proposed_skus)
        if snapshot is None:
            # Missing and foreign-tenant are the same answer: no oracle.
            return refuse(("product_not_found",), decision=decision)
        if snapshot.tenant_id != ctx.tenant_id:
            return refuse(("snapshot_scope_mismatch",), decision=decision)
        if snapshot.workspace_id is not None and snapshot.workspace_id != ctx.workspace_id:
            return refuse(("snapshot_workspace_mismatch",), decision=decision)
        if snapshot.branch_id != ctx.branch_id:
            return refuse(("snapshot_branch_mismatch",), decision=decision)
        if snapshot.product_id != product_id.strip():
            return refuse(("snapshot_product_mismatch",), decision=decision)
        if snapshot.status == "archived":
            return refuse(("product_archived",), decision=decision)
        if snapshot.status not in ("draft", "active"):
            return refuse(("snapshot_status_unknown",), decision=decision)

        total_price_minor = 0
        if capability == UPDATE_CAPABILITY:
            changes, exceptions = _update_changes(snapshot, proposed)
        else:
            changes, exceptions, total_price_minor = _variant_changes(snapshot, proposed)
        if not changes:
            return refuse(("no_draftable_changes",), exceptions=exceptions, decision=decision)

        read_set = product_read_set(snapshot, ctx.branch_id)
        plan = build_plan(
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            task_id=task_id,
            step_id=step_id,
            capability=capability,
            capability_version=CAPABILITY_VERSION,
            workflow=WORKFLOW,
            workflow_version=WORKFLOW_VERSION,
            scope={
                "branch_id": ctx.branch_id,
                "product_id": snapshot.product_id,
                "change_fields": sorted({c.field for c in changes}),
                # The exact SKU probe set the snapshot read, stamped so
                # the drift re-check re-reads the identical set instead
                # of guessing it back from the surviving changes
                # (exception rows' SKUs are not in the changes).
                "proposed_skus": sorted(set(proposed_skus)),
            },
            changes=changes,
            summary=(
                f"{capability}: {len(changes)} change(s) on product "
                f"{snapshot.product_id}, {len(exceptions)} exception(s); "
                "prepare only, no catalog write"
            ),
            read_set=read_set,
            risk=RiskLevel.L2_DRAFT,
            reversibility=contract.reversibility,
            exceptions=exceptions,
            data_version=snapshot.data_version,
            now=now,
        )

        # Idempotency: plan key derives from task+step+exact content
        # hash, so a retry of the same intent against the same snapshot
        # returns the stored plan instead of preparing a second one.
        existing = self._by_key.get(plan.idempotency_key)
        if existing is not None and existing.plan.tenant_id == ctx.tenant_id:
            self._audit(
                capability,
                ctx,
                origin,
                "deduplicated",
                (),
                existing.plan,
                len(existing.summary.exceptions),
            )
            return replace(existing, deduplicated=True)

        # Same task/step/capability, changed snapshot or proposal: new
        # plan supersedes the still-prepared old one; approval can never
        # cover stale operands. Cross-process truth is the store, not
        # this process's index (Phase 11: the caller builds a fresh
        # preparer per tool call, so a process-local latest-by-step
        # would leave the stale draft live beside its successor).
        step_key = (ctx.tenant_id, task_id, step_id, capability)
        priors = [
            prior
            for prior in await store_list_for_task(self.plans, ctx.tenant_id, task_id)
            if prior.capability == capability
            and prior.step_id == step_id
            and prior.workspace_id == ctx.workspace_id
            and prior.status is PlanStatus.PREPARED
            and prior.idempotency_key != plan.idempotency_key
        ]
        for prior in priors:
            superseded = await store_transition(
                self.plans, ctx.tenant_id, prior.plan_id, PlanStatus.SUPERSEDED
            )
            cached = self._by_key.get(prior.idempotency_key)
            if cached is not None:
                self._by_key[prior.idempotency_key] = replace(cached, plan=superseded)
            plan = replace(plan, supersedes_plan_id=prior.plan_id)

        stored = await store_put(self.plans, plan)
        summary = ProductPrepareSummary(
            capability=capability,
            plan_id=stored.plan_id,
            changes_hash=stored.changes_hash,
            snapshot_hash=stored.snapshot_hash,
            data_version=stored.data_version,
            product_id=snapshot.product_id,
            branch_id=ctx.branch_id,
            change_count=len(stored.changes),
            exceptions=exceptions,
            total_price_minor=total_price_minor,
        )
        # Store-backed dedupe: a fresh preparer instance (per assistant
        # call) has no process-local index, so the live-key store
        # returning an earlier plan_id IS the dedupe signal.
        result = ProductPrepareResult(
            plan=stored,
            summary=summary,
            decision=decision,
            deduplicated=stored.plan_id != plan.plan_id,
        )
        self._by_key[stored.idempotency_key] = result
        self._latest_by_step[step_key] = stored.idempotency_key
        self._audit(capability, ctx, origin, "prepared", (), stored, len(exceptions))
        return result

    def execute(self, *args: object, **kwargs: object) -> None:
        raise ProductPrepareDisabled(
            "product prepare is prepare-only; no execute/catalog-write "
            "path exists in this phase (flag off and shadow alike)"
        )

    def _audit(
        self,
        capability: str,
        ctx: CallerContext,
        origin: str,
        outcome: str,
        reasons: tuple[str, ...],
        plan: Plan | None,
        exception_count: int,
    ) -> None:
        record = ProductPrepareDecisionRecord(
            capability=capability,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            workspace_id=ctx.workspace_id,
            branch_id=ctx.branch_id,
            channel=ctx.channel,
            origin=origin,
            outcome=outcome,
            reasons=reasons,
            plan_id=plan.plan_id if plan else None,
            changes_hash=plan.changes_hash if plan else None,
            change_count=len(plan.changes) if plan else 0,
            exception_count=exception_count,
        )
        (self.audit_hook or _log_decision)(record)

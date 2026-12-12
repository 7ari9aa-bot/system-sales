"""``settings.set_single`` capability: prepare / execute / verify / compensate.

FIHRIST v2 Phase 8 (Team B). The first L3 Execute capability, built as a
self-contained handler the Phase-8 executor registry (Team A, parallel)
plugs in without depending on that branch:

- :func:`settings_set_single_contract` -- the registry contract
  (owner ``system``, L3, reversible, read-back verification, UNKNOWN
  probe). :func:`register_settings_set_single` registers it on any
  :class:`~.registry.CapabilityRegistry` and returns the handler.
- :class:`SettingsSetSingleCapability` -- the handler. ``prepare`` builds
  the immutable Plan (before/after operands, OCC ``data_version`` =
  expected settings-history id, exceptions) and writes nothing.
  ``execute`` runs an APPROVED plan through the settings domain service
  only. ``verify`` re-reads and compares. ``probe`` resolves UNKNOWN by
  re-reading actual vs intended. ``prepare_compensation`` builds a NEW
  correctable plan restoring the previous value; it never auto-executes
  (compensation needs its own approval, like any L3 write).

Flag ``AI_V2_SETTINGS_EXECUTE`` (``Settings.ai_v2_settings_execute``),
default **off**. Phase 8 integration wires this handler into the
executor core (``settings_executor_adapter``) behind BOTH this flag
and ``AI_V2_SETTINGS_EXECUTOR``: either flag off/shadow means no
domain write, whatever the other says.

- ``off``    -- prepare/execute/verify/probe/compensation all refuse
  before touching the domain adapter. Zero behaviour change.
- ``shadow`` -- prepare/verify/probe (read-only) work; execute refuses.
- ``on``     -- execute allowed, but only through the executor gate
  (the executor flag must also be ``on``; see ``executor_core``).
- The global kill switch forces ``off`` over every mode, including on
  an already-constructed handler.

Safety shape, deterministic (no LLM, no templates/regex/canned answers):

- Closed allowlist only (:data:`SAFE_SETTING_KEYS`, the same list shadow
  prepare pinned against the real settings registry). Billing / roles /
  secrets / permissions / security / tax / pricing / POS-money keys are
  explicitly denied by name-prefix domain and by absence from the list;
  there is no raw-key path from the model.
- Tenant / workspace / user / branch / permissions are server-injected
  via :class:`~.policy.CallerContext`. A plan executes only for the exact
  tenant+workspace+branch scope it was prepared in, only with
  ``settings:write``, only for an allowed skill, only APPROVED and
  unexpired. Model-supplied server-injected fields are refused.
- Execution goes through the existing settings domain service ONLY
  (:class:`SettingsDomainAdapter` wraps an injected ``SettingsService``
  instance -- composition root constructs it; this module imports no
  settings domain code and contains no SQL/DB access). The domain
  service re-checks per-key permission, scope, value validation, OCC
  (``expected_history_id`` / ``expect_no_history``), history and audit.
  The caller owns the transaction (services never commit).
- OCC: execute re-reads first. History moved and value is not the
  intended one -> ``occ_conflict`` refusal, no write, plan excluded
  (a fresh prepare + approval is required). Value already equals the
  intended one -> verified idempotent replay, no second write.
- Idempotency: an in-process ledger keyed by (tenant, kernel
  idempotency key) returns the recorded outcome on replay without
  calling the domain service again; the re-read state check above makes
  replay safe even without the ledger (desired state already reached).
  Durable cross-process replay records are the executor's execution
  store (Team A); this handler never double-writes either way.
- UNKNOWN: if the domain call fails ambiguously, the handler probes by
  re-reading actual vs intended before reporting anything. Applied ->
  confirmed; exact before-state with unchanged history -> conclusively
  not applied; anything else -> ``unknown`` (never a guessed success or
  failure, never an automatic retry).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Protocol

from app.core.errors import ConflictError, PermissionDeniedError, ValidationError
from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .contract import (
    SERVER_INJECTED_FIELDS,
    BranchScope,
    CapabilityContract,
    FieldSpec,
    Idempotency,
    ProbeKind,
    ProbeSpec,
    Reversibility,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
)
from .plan import Change, Plan, PlanStatus, build_plan
from .policy import CallerContext
from .registry import CapabilityRegistry
from .unknown import ProbeOutcome

logger = logging.getLogger(__name__)

CAPABILITY = "settings.set_single"
CAPABILITY_VERSION = "1"
OWNER = "system"
PERMISSION = "settings:write"
ALLOWED_SKILLS = frozenset({"orchestrator", "system_admin"})

#: Closed allowlist of setting keys this capability may touch. Hand-picked
#: cosmetic / alerting / presentation keys: a wrong value annoys, it never
#: moves money, stock, tax, access, or customer promises. A test pins every
#: key against the real settings registry (exists, NORMAL sensitivity,
#: ``settings:write``, low impact, rollback supported, not
#: approval-required, enforced) so the list cannot silently rot.
SAFE_SETTING_KEYS = frozenset(
    {
        "analytics_agent.default_period",
        "customer_agent.formality",
        "customer_agent.response_language",
        "inventory.dead_stock_days",
        "inventory.expiry_alert_days",
        "notifications.low_stock_alert",
        "print.copies",
        "print.footer_text",
        "print.header_text",
        "print.paper_width",
    }
)

#: Keys that may actually EXECUTE at L3 in Phase 8 (integration
#: decision, Team C allowlist review). The other six shadow-preparable
#: keys are deliberately NOT executable here: ``print.header_text`` /
#: ``print.footer_text`` are free text printed on every customer
#: receipt, ``customer_agent.*`` changes external customer-facing
#: replies, ``notifications.low_stock_alert`` can silence a safety
#: alert, and ``analytics_agent.default_period`` silently changes the
#: assumed period of future answers. Those need an L4/screen-confirm
#: design (and a HAMED decision) before any execute path; a plan for
#: them prepares in shadow but execute refuses
#: ``setting_not_executable_l3`` -- including plans approved before
#: this restriction, which can never become executable retroactively.
EXECUTABLE_SETTING_KEYS = frozenset(
    {
        "inventory.dead_stock_days",
        "inventory.expiry_alert_days",
        "print.copies",
        "print.paper_width",
    }
)

#: Domains explicitly denied even if a future allowlist edit is careless:
#: billing, roles/team, secrets/security, permissions/capability switches,
#: e-invoice/tax, pricing, POS money rules, business legal identity, voice
#: model config. Denial is by exact domain segment, never by pattern
#: matching on the whole key, and absence from the allowlist denies the
#: rest. No L4 surface is reachable through this capability.
DENIED_SETTING_DOMAINS = frozenset(
    {
        "billing",
        "business",
        "capability",
        "einvoice",
        "pos",
        "pricing",
        "security",
        "team",
        "taxation",
        "voice",
    }
)

#: The only intent origin that may prepare a write plan (server-set).
MERCHANT_REQUEST = "merchant_request"

#: OCC sentinel for "no history revision yet" (first write), bound into
#: the plan hash/read-set so a first-write plan can never replay as an
#: update against an existing revision.
NO_HISTORY = "no-history"


class SettingsExecuteMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # prepare/verify/probe only; execute refuses
    ON = "on"  # execute allowed through the dual-flag executor gate


def settings_execute_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> SettingsExecuteMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``.
    """
    return SettingsExecuteMode(resolve_mode("ai_v2_settings_execute", raw, kill_switch=kill_switch))


def settings_set_single_contract(*, stage: RolloutStage = RolloutStage.OFF) -> CapabilityContract:
    """The one contract for this capability. Ships dark (rollout OFF)."""
    return CapabilityContract(
        name=CAPABILITY,
        description=(
            "Set one allowlisted tenant setting to an approved value "
            "(closed key list, OCC-checked, verified by re-read)."
        ),
        owner=OWNER,
        risk=RiskLevel.L3_INTERNAL_WRITE,
        permission=PERMISSION,
        allowed_skills=ALLOWED_SKILLS,
        input_schema=(
            FieldSpec("key", "string"),
            # Wrapped scalar: {"value": <coerced value>} -- the closed
            # schema cannot carry a per-key scalar type, and the plan's
            # before/after operands carry the real value.
            FieldSpec("value", "object"),
            FieldSpec("expected_history_id", "string"),
        ),
        output_schema=(FieldSpec("history_id", "string"),),
        reversibility=Reversibility.REVERSIBLE,
        idempotency=Idempotency.KERNEL_KEY,
        verification=Verification.READ_BACK,
        verification_detail=(
            "re-read effective value + latest history id via the settings "
            "domain service and compare with the approved after-value"
        ),
        probe=ProbeSpec(
            kind=ProbeKind.READ_BACK_STATE,
            description=(
                "re-read actual value + history id: intended value with "
                "history moved past the plan OCC head = applied; exact "
                "before value with history head unchanged since prepare "
                "= conclusively not applied (no write landed at all); "
                "anything else = inconclusive, stays UNKNOWN"
            ),
            # NOT_FOUND is only ever returned for the exact
            # before-state above, which proves non-application. A
            # value match alone is never conclusive either way:
            # settings history carries no kernel idempotency key, so
            # FOUND also requires the history head to have moved.
            conclusive_not_found=True,
        ),
        rollout=RolloutFlag(flag="cap.settings.set_single", stage=stage),
        branch_scope=BranchScope.ANY,
        external=False,
        moves_money=False,
        # Compensation is this same capability restoring the previous
        # value as a new approved plan (prepare_compensation).
        compensation_capability=CAPABILITY,
    )


class SettingsCapabilityRefused(ValueError):
    """Deterministic refusal before any effect. ``reasons`` are stable
    machine codes; nothing was written."""

    def __init__(self, reasons: tuple[str, ...]) -> None:
        self.reasons = reasons
        super().__init__(f"{CAPABILITY} refused: {', '.join(reasons)}")


@dataclass(frozen=True)
class SettingSnapshot:
    """Server-read current state of one setting (the OCC read-set)."""

    current_value: object
    history_id: str | None  # None = never written (first-write CAS)


class SettingsDomain(Protocol):
    """The domain boundary. Implementations call the existing settings
    domain service only -- never SQL, never another module's tables."""

    async def read(self, ctx: CallerContext, key: str) -> SettingSnapshot: ...

    async def set_single(
        self,
        ctx: CallerContext,
        key: str,
        value: object,
        *,
        expected_history_id: str | None,
        expect_no_history: bool,
        reason: str,
    ) -> SettingSnapshot:
        """Write via the domain service; return the post-write snapshot.

        Raises ConflictError on OCC loss, ValidationError /
        PermissionDeniedError on domain refusal. Any other exception is
        ambiguous (UNKNOWN) and the caller probes before reporting.
        """
        ...


def _as_uuid(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return None


@dataclass
class SettingsDomainAdapter:
    """Adapter over an injected ``SettingsService`` instance.

    The composition root (executor wiring) constructs
    ``SettingsService(session, tenant_uuid)`` -- tenant binding and the
    transaction stay with the caller, exactly like every other settings
    caller. This adapter is the only path from the capability to the
    domain, and it calls ``resolve`` / ``set`` only.
    """

    service: object  # SettingsService (duck-typed; no domain import here)

    async def read(self, ctx: CallerContext, key: str) -> SettingSnapshot:
        resolved = await self.service.resolve(key)  # type: ignore[attr-defined]
        history_id = getattr(resolved, "latest_history_id", None)
        return SettingSnapshot(
            current_value=resolved.value,
            history_id=str(history_id) if history_id is not None else None,
        )

    async def set_single(
        self,
        ctx: CallerContext,
        key: str,
        value: object,
        *,
        expected_history_id: str | None,
        expect_no_history: bool,
        reason: str,
    ) -> SettingSnapshot:
        await self.service.set(  # type: ignore[attr-defined]
            key,
            value,
            user_id=_as_uuid(ctx.user_id),
            reason=reason,
            # The caller's real grants: the domain service re-authorizes
            # per key/scope. Never None (None means internal owner caller).
            permissions=set(ctx.permissions),
            scope="tenant",
            scope_id=None,
            bypass_approval=False,
            trusted_apply=False,
            expected_history_id=_as_uuid(expected_history_id),
            expect_no_history=expect_no_history,
            source="ai_v2_settings_capability",
        )
        return await self.read(ctx, key)


class ExecuteStatus(Enum):
    APPLIED = "applied"  # written and verified by re-read
    ALREADY_APPLIED = "already_applied"  # intended state already reached
    REFUSED = "refused"  # deterministic refusal, no write attempted
    OCC_CONFLICT = "occ_conflict"  # history moved; plan excluded, no write
    VERIFY_MISMATCH = "verify_mismatch"  # wrote, re-read disagrees
    NOT_APPLIED = "not_applied"  # probe proved the effect did not land
    UNKNOWN = "unknown"  # outcome unproven; probe, never retry blindly


@dataclass(frozen=True)
class ExecuteOutcome:
    status: ExecuteStatus
    plan_id: str
    changes_hash: str
    idempotency_key: str
    reasons: tuple[str, ...] = ()
    history_id: str | None = None  # post-write history head, when known
    verified: bool = False
    idempotent_replay: bool = False

    @property
    def applied(self) -> bool:
        return self.status in (ExecuteStatus.APPLIED, ExecuteStatus.ALREADY_APPLIED)


@dataclass(frozen=True)
class VerifyResult:
    matches: bool
    actual_value: object
    intended_value: object
    history_id: str | None
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProbeResult:
    """UNKNOWN probe: actual vs intended, three-way and honest."""

    outcome: ProbeOutcome
    conclusive: bool  # True only for applied, or exact before-state
    actual_value: object
    intended_value: object
    history_id: str | None
    reasons: tuple[str, ...] = ()


@dataclass
class SettingsSetSingleCapability:
    """Handler for ``settings.set_single`` (executor-registry pluggable)."""

    domain: SettingsDomain
    #: Injected settings-registry lookup (``REGISTRY.get``); None fails closed.
    definition_lookup: Callable[[str], object | None] | None = None
    mode: SettingsExecuteMode = SettingsExecuteMode.OFF
    kill_switch: bool = False
    _ledger: dict[tuple[str, str], ExecuteOutcome] = field(default_factory=dict)
    _ledger_hash: dict[tuple[str, str], str] = field(default_factory=dict)

    @property
    def contract(self) -> CapabilityContract:
        return settings_set_single_contract()

    @classmethod
    def from_settings(cls, domain: SettingsDomain, **kwargs: object) -> SettingsSetSingleCapability:
        return cls(domain=domain, mode=settings_execute_mode(), **kwargs)  # type: ignore[arg-type]

    def register_into(self, registry: CapabilityRegistry) -> CapabilityContract:
        """Register the contract on the shared capability registry."""
        return registry.register(self.contract)

    # -- prepare -----------------------------------------------------------

    async def prepare(
        self,
        ctx: CallerContext,
        *,
        key: str,
        value: object,
        task_id: str,
        step_id: str,
        origin: str = MERCHANT_REQUEST,
        model_args: dict | None = None,
        now: datetime | None = None,
    ) -> Plan:
        """Build the immutable plan. Writes nothing, in any mode."""
        self._require_mode(allow_shadow=True)
        self._require_caller(ctx)
        if origin != MERCHANT_REQUEST:
            raise SettingsCapabilityRefused(("origin_not_merchant_request",))
        if model_args:
            injected = sorted(set(model_args) & SERVER_INJECTED_FIELDS)
            if injected:
                raise SettingsCapabilityRefused(
                    (f"server_injected_fields_supplied:{','.join(injected)}",)
                )
            unknown = sorted(set(model_args) - {"key", "value"})
            if unknown:
                raise SettingsCapabilityRefused((f"unknown_argument_fields:{','.join(unknown)}",))
        coerced = self._validate_key_value(key, value)
        snapshot = await self.domain.read(ctx, key)
        if coerced == snapshot.current_value:
            raise SettingsCapabilityRefused(("no_change",))
        return self._build_plan(
            ctx,
            key=key,
            before=snapshot.current_value,
            after=coerced,
            history_id=snapshot.history_id,
            task_id=task_id,
            step_id=step_id,
            exceptions=(),
            extra_scope={},
            now=now,
        )

    # -- execute -----------------------------------------------------------

    async def execute(
        self, ctx: CallerContext, plan: Plan, *, now: datetime | None = None
    ) -> ExecuteOutcome:
        """Execute one APPROVED plan via the domain service only."""
        now = now or datetime.now(UTC)
        refusal = self._execute_refusal(ctx, plan, now=now)
        if refusal is not None:
            return refusal

        ledger_key = (plan.tenant_id, plan.idempotency_key)
        recorded = self._ledger.get(ledger_key)
        if recorded is not None:
            if self._ledger_hash[ledger_key] != plan.changes_hash:
                return self._outcome(
                    ExecuteStatus.REFUSED, plan, ("idempotency_key_bound_to_other_plan",)
                )
            return replace(recorded, idempotent_replay=True)

        change = plan.changes[0]
        key, before, after = change.entity_id, change.before, change.after
        try:
            snapshot = await self.domain.read(ctx, key)
        except Exception:
            return self._outcome(ExecuteStatus.UNKNOWN, plan, ("pre_read_failed",))

        if snapshot.current_value == after:
            # Intended state already reached (replay without the ledger,
            # or the same approved value landed): verified, no 2nd write.
            outcome = self._outcome(
                ExecuteStatus.ALREADY_APPLIED,
                plan,
                ("intended_value_already_present",),
                history_id=snapshot.history_id,
                verified=True,
                idempotent_replay=True,
            )
            return self._record(ledger_key, plan, outcome)
        if (snapshot.history_id or NO_HISTORY) != plan.data_version:
            # OCC: the setting moved since prepare. Plan is excluded;
            # never overwrite the newer value. Fresh prepare+approval.
            return self._outcome(ExecuteStatus.OCC_CONFLICT, plan, ("history_moved",))
        if snapshot.current_value != before:
            return self._outcome(ExecuteStatus.OCC_CONFLICT, plan, ("before_value_moved",))

        try:
            written = await self.domain.set_single(
                ctx,
                key,
                after,
                expected_history_id=None if plan.data_version == NO_HISTORY else plan.data_version,
                expect_no_history=plan.data_version == NO_HISTORY,
                reason=f"ai_v2 {CAPABILITY} plan {plan.plan_id}",
            )
        except ConflictError:
            return self._outcome(ExecuteStatus.OCC_CONFLICT, plan, ("domain_occ_conflict",))
        except (ValidationError, PermissionDeniedError):
            return self._outcome(ExecuteStatus.REFUSED, plan, ("domain_refused",))
        except Exception:
            # Ambiguous: the write may have landed. Probe, never guess.
            return await self._probe_outcome(ctx, plan, ledger_key)

        if written.current_value != after:
            return self._outcome(
                ExecuteStatus.VERIFY_MISMATCH,
                plan,
                ("post_write_value_mismatch",),
                history_id=written.history_id,
            )
        outcome = self._outcome(
            ExecuteStatus.APPLIED, plan, (), history_id=written.history_id, verified=True
        )
        return self._record(ledger_key, plan, outcome)

    # -- verify / probe ------------------------------------------------------

    async def verify(self, ctx: CallerContext, plan: Plan) -> VerifyResult:
        """Re-read and compare with the approved after-value. Read-only."""
        self._require_mode(allow_shadow=True)
        self._require_plan_scope(ctx, plan)
        change = plan.changes[0]
        snapshot = await self.domain.read(ctx, change.entity_id)
        matches = snapshot.current_value == change.after
        return VerifyResult(
            matches=matches,
            actual_value=snapshot.current_value,
            intended_value=change.after,
            history_id=snapshot.history_id,
            reasons=() if matches else ("actual_differs_from_intended",),
        )

    async def probe(self, ctx: CallerContext, plan: Plan) -> ProbeResult:
        """Resolve UNKNOWN by re-reading actual vs intended. Read-only."""
        self._require_mode(allow_shadow=True)
        self._require_plan_scope(ctx, plan)
        change = plan.changes[0]
        snapshot = await self.domain.read(ctx, change.entity_id)
        return self._classify_probe(plan, snapshot)

    # -- compensation --------------------------------------------------------

    async def prepare_compensation(
        self,
        ctx: CallerContext,
        plan: Plan,
        *,
        task_id: str,
        step_id: str,
        now: datetime | None = None,
    ) -> Plan:
        """New correctable plan restoring the previous value.

        The compensation plan is PREPARED, not executed: it needs its own
        approval and executes through :meth:`execute` like any L3 write,
        and can itself be compensated. Refuses when the current value is
        neither the applied value nor already the previous one (a third
        party moved it; restoring blindly would overwrite their change).
        """
        self._require_mode(allow_shadow=True)
        self._require_caller(ctx)
        self._require_plan_scope(ctx, plan)
        change = plan.changes[0]
        snapshot = await self.domain.read(ctx, change.entity_id)
        if snapshot.current_value == change.before:
            raise SettingsCapabilityRefused(("already_compensated",))
        if snapshot.current_value != change.after:
            raise SettingsCapabilityRefused(("compensation_conflict",))
        return self._build_plan(
            ctx,
            key=change.entity_id,
            before=snapshot.current_value,
            after=change.before,
            history_id=snapshot.history_id,
            task_id=task_id,
            step_id=step_id,
            exceptions=("compensation_restore_previous",),
            extra_scope={
                "compensates_plan_id": plan.plan_id,
                "compensates_changes_hash": plan.changes_hash,
            },
            now=now,
        )

    # -- internals -----------------------------------------------------------

    def _effective_mode(self) -> SettingsExecuteMode:
        if self.kill_switch or kill_switch_engaged():
            return SettingsExecuteMode.OFF
        return self.mode

    def _require_mode(self, *, allow_shadow: bool) -> None:
        mode = self._effective_mode()
        if mode is SettingsExecuteMode.OFF:
            raise SettingsCapabilityRefused(("flag_off",))
        if mode is SettingsExecuteMode.SHADOW and not allow_shadow:
            raise SettingsCapabilityRefused(("shadow_prepare_only",))

    def _require_caller(self, ctx: CallerContext) -> None:
        reasons: list[str] = []
        if not (ctx.tenant_id and ctx.workspace_id and ctx.user_id):
            reasons.append("missing_authenticated_context")
        if ctx.skill not in ALLOWED_SKILLS:
            reasons.append("skill_not_allowed")
        if PERMISSION not in ctx.permissions:
            reasons.append("permission_not_held")
        if reasons:
            raise SettingsCapabilityRefused(tuple(reasons))

    def _validate_key_value(self, key: str, value: object) -> object:
        domain = key.split(".", 1)[0] if key else ""
        if domain in DENIED_SETTING_DOMAINS:
            raise SettingsCapabilityRefused(("setting_domain_denied",))
        if key not in SAFE_SETTING_KEYS:
            raise SettingsCapabilityRefused(("setting_not_allowlisted",))
        if self.definition_lookup is None:
            raise SettingsCapabilityRefused(("definition_lookup_not_wired",))
        definition = self.definition_lookup(key)
        if definition is None:
            raise SettingsCapabilityRefused(("setting_not_in_registry",))
        # Defence in depth against allowlist rot: re-check the live
        # definition's safety attributes at prepare time when present.
        sensitivity = getattr(definition, "sensitivity", None)
        if sensitivity is not None and str(getattr(sensitivity, "value", sensitivity)) != "normal":
            raise SettingsCapabilityRefused(("setting_not_normal_sensitivity",))
        if getattr(definition, "permission", PERMISSION) != PERMISSION:
            raise SettingsCapabilityRefused(("setting_permission_not_settings_write",))
        try:
            return definition.validate(value)  # type: ignore[attr-defined]
        except ValueError:
            raise SettingsCapabilityRefused(("invalid_value_for_setting",)) from None

    def _build_plan(
        self,
        ctx: CallerContext,
        *,
        key: str,
        before: object,
        after: object,
        history_id: str | None,
        task_id: str,
        step_id: str,
        exceptions: tuple[str, ...],
        extra_scope: dict,
        now: datetime | None,
    ) -> Plan:
        expected_history_id = history_id or NO_HISTORY
        all_exceptions = exceptions + (("first_write_no_history",) if history_id is None else ())
        return build_plan(
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id or "",
            task_id=task_id,
            step_id=step_id,
            capability=CAPABILITY,
            capability_version=CAPABILITY_VERSION,
            workflow=CAPABILITY,
            workflow_version=CAPABILITY_VERSION,
            scope={
                "setting_key": key,
                "scope": "tenant",
                "branch_id": ctx.branch_id,
                **extra_scope,
            },
            changes=(
                Change(
                    entity="workspace_setting",
                    entity_id=key,
                    field="value",
                    before=before,
                    after=after,
                ),
            ),
            summary=f"{CAPABILITY} {key}",
            read_set={"key": key, "value": before, "history_id": expected_history_id},
            risk=RiskLevel.L3_INTERNAL_WRITE,
            reversibility=Reversibility.REVERSIBLE,
            exceptions=all_exceptions,
            data_version=expected_history_id,
            now=now,
        )

    def _plan_shape_reasons(self, plan: Plan) -> tuple[str, ...]:
        reasons: list[str] = []
        if plan.capability != CAPABILITY:
            reasons.append("wrong_capability")
        if plan.risk is not RiskLevel.L3_INTERNAL_WRITE:
            reasons.append("risk_not_l3")
        if len(plan.changes) != 1:
            reasons.append("not_single_change")
            return tuple(reasons)
        change = plan.changes[0]
        if change.entity != "workspace_setting" or change.field != "value":
            reasons.append("wrong_change_entity")
        if plan.scope.get("setting_key") != change.entity_id:
            reasons.append("scope_key_mismatch")
        domain = change.entity_id.split(".", 1)[0]
        if domain in DENIED_SETTING_DOMAINS:
            reasons.append("setting_domain_denied")
        elif change.entity_id not in SAFE_SETTING_KEYS:
            reasons.append("setting_not_allowlisted")
        if change.before == change.after:
            reasons.append("no_change")
        if not plan.data_version:
            reasons.append("missing_occ_data_version")
        return tuple(reasons)

    def _require_plan_scope(self, ctx: CallerContext, plan: Plan) -> None:
        reasons = list(self._plan_shape_reasons(plan))
        if plan.tenant_id != ctx.tenant_id:
            reasons.append("tenant_mismatch")
        if plan.workspace_id != ctx.workspace_id:
            reasons.append("workspace_mismatch")
        if plan.scope.get("branch_id") != ctx.branch_id:
            reasons.append("branch_scope_mismatch")
        if reasons:
            raise SettingsCapabilityRefused(tuple(reasons))

    def _execute_refusal(
        self, ctx: CallerContext, plan: Plan, *, now: datetime
    ) -> ExecuteOutcome | None:
        mode = self._effective_mode()
        if mode is SettingsExecuteMode.OFF:
            return self._outcome(ExecuteStatus.REFUSED, plan, ("flag_off",))
        if mode is SettingsExecuteMode.SHADOW:
            return self._outcome(ExecuteStatus.REFUSED, plan, ("shadow_prepare_only",))
        reasons: list[str] = []
        try:
            self._require_caller(ctx)
        except SettingsCapabilityRefused as refused:
            reasons.extend(refused.reasons)
        try:
            self._require_plan_scope(ctx, plan)
        except SettingsCapabilityRefused as refused:
            reasons.extend(refused.reasons)
        if plan.status is not PlanStatus.APPROVED:
            reasons.append("plan_not_approved")
        if plan.is_expired(now):
            reasons.append("plan_expired")
        if len(plan.changes) == 1:
            change = plan.changes[0]
            if change.entity_id not in EXECUTABLE_SETTING_KEYS:
                reasons.append("setting_not_executable_l3")
            else:
                # Re-pin the live registry definition at execute time
                # (sensitivity/permission may have drifted since
                # prepare) and require the approved after-value to
                # still validate/coerce to exactly itself.
                try:
                    coerced = self._validate_key_value(change.entity_id, change.after)
                except SettingsCapabilityRefused as refused:
                    reasons.extend(refused.reasons)
                else:
                    if coerced != change.after:
                        reasons.append("approved_value_no_longer_valid")
        if reasons:
            return self._outcome(ExecuteStatus.REFUSED, plan, tuple(reasons))
        return None

    def _classify_probe(self, plan: Plan, snapshot: SettingSnapshot) -> ProbeResult:
        change = plan.changes[0]
        if snapshot.current_value == change.after:
            if (snapshot.history_id or NO_HISTORY) == plan.data_version:
                # Intended value but no write since prepare: this is
                # not proof the assistant effect landed (default drift
                # / manual state), and there is no new history id to
                # claim. Inconclusive -- stays UNKNOWN, never a
                # fabricated confirmation.
                return ProbeResult(
                    outcome=ProbeOutcome.INCONCLUSIVE,
                    conclusive=False,
                    actual_value=snapshot.current_value,
                    intended_value=change.after,
                    history_id=snapshot.history_id,
                    reasons=("intended_value_without_history_move",),
                )
            return ProbeResult(
                outcome=ProbeOutcome.FOUND,
                conclusive=True,
                actual_value=snapshot.current_value,
                intended_value=change.after,
                history_id=snapshot.history_id,
            )
        if (
            snapshot.current_value == change.before
            and (snapshot.history_id or NO_HISTORY) == plan.data_version
        ):
            return ProbeResult(
                outcome=ProbeOutcome.NOT_FOUND,
                conclusive=True,
                actual_value=snapshot.current_value,
                intended_value=change.after,
                history_id=snapshot.history_id,
                reasons=("exact_before_state",),
            )
        return ProbeResult(
            outcome=ProbeOutcome.INCONCLUSIVE,
            conclusive=False,
            actual_value=snapshot.current_value,
            intended_value=change.after,
            history_id=snapshot.history_id,
            reasons=("actual_is_neither_before_nor_intended",),
        )

    async def _probe_outcome(
        self, ctx: CallerContext, plan: Plan, ledger_key: tuple[str, str]
    ) -> ExecuteOutcome:
        change = plan.changes[0]
        try:
            snapshot = await self.domain.read(ctx, change.entity_id)
        except Exception:
            return self._outcome(ExecuteStatus.UNKNOWN, plan, ("probe_read_failed",))
        probe = self._classify_probe(plan, snapshot)
        if probe.outcome is ProbeOutcome.FOUND:
            outcome = self._outcome(
                ExecuteStatus.APPLIED,
                plan,
                ("confirmed_by_probe_after_ambiguous_failure",),
                history_id=snapshot.history_id,
                verified=True,
            )
            return self._record(ledger_key, plan, outcome)
        if probe.outcome is ProbeOutcome.NOT_FOUND and probe.conclusive:
            return self._outcome(ExecuteStatus.NOT_APPLIED, plan, ("probe_conclusive_not_applied",))
        return self._outcome(ExecuteStatus.UNKNOWN, plan, probe.reasons)

    def _outcome(
        self,
        status: ExecuteStatus,
        plan: Plan,
        reasons: tuple[str, ...],
        *,
        history_id: str | None = None,
        verified: bool = False,
        idempotent_replay: bool = False,
    ) -> ExecuteOutcome:
        outcome = ExecuteOutcome(
            status=status,
            plan_id=plan.plan_id,
            changes_hash=plan.changes_hash,
            idempotency_key=plan.idempotency_key,
            reasons=reasons,
            history_id=history_id,
            verified=verified,
            idempotent_replay=idempotent_replay,
        )
        logger.info(
            "ai.kernel.settings_capability plan=%s status=%s reasons=%s replay=%s",
            plan.plan_id,
            status.value,
            ",".join(reasons) or "-",
            idempotent_replay,
        )
        return outcome

    def _record(
        self, ledger_key: tuple[str, str], plan: Plan, outcome: ExecuteOutcome
    ) -> ExecuteOutcome:
        self._ledger[ledger_key] = outcome
        self._ledger_hash[ledger_key] = plan.changes_hash
        return outcome


def register_settings_set_single(
    registry: CapabilityRegistry,
    *,
    domain: SettingsDomain,
    definition_lookup: Callable[[str], object | None] | None = None,
    mode: SettingsExecuteMode = SettingsExecuteMode.OFF,
) -> SettingsSetSingleCapability:
    """Plug into the executor/capability registry (Team A surface).

    Registers the contract on ``registry`` and returns the handler; the
    executor keeps the handler keyed by ``CAPABILITY`` and calls
    prepare/execute/verify/probe/prepare_compensation with a
    server-injected CallerContext and an APPROVED Plan. Mode defaults
    OFF: registration alone enables nothing.
    """
    handler = SettingsSetSingleCapability(
        domain=domain, definition_lookup=definition_lookup, mode=mode
    )
    handler.register_into(registry)
    return handler

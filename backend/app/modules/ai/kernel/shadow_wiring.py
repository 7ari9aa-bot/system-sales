"""Shadow wiring seam for the first L3 write capability (Phase 3, Team B).

``settings.set_single`` PREPARE ONLY, behind ``AI_V2_SHADOW_WRITE``
(``Settings.ai_v2_shadow_write``), default **off**:

- ``off``    -- zero behaviour change: :meth:`ShadowWriteWiring.maybe_prepare`
  returns ``None`` before touching the snapshot reader, the stores, the
  audit hook, or the settings registry. Nothing is registered on the
  assistant tool surface in this phase either; this module is the seam the
  runtime calls, and with the flag off the call is a no-op.
- ``shadow`` -- an assistant write-intent for ONE allowlisted setting key
  produces the exact immutable Plan a merchant would later approve (scope,
  before/after operands, OCC ``expected_history_id`` as ``data_version``,
  changes hash, L3 risk, reversibility, 60m expiry, exceptions), stores it
  through the injected :class:`~.plan.PlanStore` protocol with a shadow
  execution record, records the shadow decision, and executes NOTHING.
  There is no execute method and no approval-UI execution path here.
- anything else (including ``on``) raises: this phase has no execute mode,
  and a typo must never leave an operator believing writes are live. The
  kill switch is the same flag set back to ``off`` (plus
  ``ShadowConfig.kill_switch`` for in-process drills).

Safety shape, all deterministic (no LLM, no templates/regex routing):

- Allowlist only: :data:`SAFE_SETTING_KEYS` is a closed, hand-picked list of
  low-impact, reversible, enforced keys. Billing / security / team-role keys
  (and every other key) are refused by name, never by pattern. A test pins
  every allowlisted key against the real settings registry (exists, NORMAL
  sensitivity, ``settings:write``, low impact, rollback supported, not
  approval-required, enforced) so the list cannot silently rot.
- Tenant / workspace / user / permissions / channel are server-injected via
  :class:`~.policy.CallerContext`; model-supplied copies in the argument
  dict are refused as injection. The current value and OCC history id are
  read server-side through the injected snapshot reader, never taken from
  the model.
- Prompt injection: an intent carries a server-set ``origin``. Only
  ``merchant_request`` may prepare a plan; intent derived from attachment /
  customer-message content is refused and recorded. Attachments are data,
  never instructions.
- Voice and chat are the same path (one brain, one policy); ``channel`` is
  recorded, never branched on for L3. L4 is refused outright in this phase
  on every channel -- L4 is never voice-confirmed, and no L4 capability is
  shadow-wired here.
- Stores are injected protocols only. The DB-backed PlanStore / execution
  store implementations are Team A's; this module depends on the protocol
  surface (in-memory defaults for tests/local), never on a DB store.

The proposed value is validated and coerced by the settings registry's own
``SettingDef.validate`` -- the same validation the settings service applies
-- so a shadow plan can never carry a value the real write would reject.
The definition lookup is injected (``REGISTRY.get`` at the runtime call
site) so the kernel itself never imports the settings domain; without it,
shadow prepare fails closed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Protocol

from .contract import SERVER_INJECTED_FIELDS, RiskLevel, RolloutFlag, RolloutStage
from .execution import ExecutionStore, InMemoryExecutionStore
from .plan import Change, InMemoryPlanStore, Plan, PlanStore
from .policy import CallerContext, Decision, ExecutionKernel, Outcome
from .registry import CapabilityRegistry
from .seed import build_default_registry
from .shadow import ShadowConfig, ShadowPreparer, ShadowResult

logger = logging.getLogger(__name__)

CAPABILITY = "settings.set_single"

#: Closed allowlist of setting keys the assistant may shadow-prepare.
#: Hand-picked: cosmetic / alerting / presentation keys whose wrong value
#: annoys, never moves money, stock, tax, access, or customer promises.
#: Denied by construction (not in the list): billing.*, security.*,
#: team.* (roles/2FA/invites), einvoice.*, pricing.*, pos.* money rules,
#: business legal identity, capability.* feature switches, voice.*.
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

#: The only intent origin that may prepare a write plan. Set by the server
#: from where the request actually came from -- never by the model.
MERCHANT_REQUEST = "merchant_request"

#: OCC sentinel for "no history revision yet" (first write). The settings
#: service expresses this as expect_no_history; the plan binds the sentinel
#: in its hash/read-set so a first-write plan can never be replayed as an
#: update against an existing revision.
NO_HISTORY = "no-history"


class ShadowWriteMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # prepare + record only; zero effect, by construction


def shadow_write_mode(raw: str | None = None) -> ShadowWriteMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Only ``off`` | ``shadow`` exist in this phase. ``on`` raises instead of
    silently meaning anything: there is no execute path to turn on yet.
    """
    if raw is None:
        from app.core.config import get_settings

        raw = get_settings().ai_v2_shadow_write
    try:
        return ShadowWriteMode(str(raw).strip().lower())
    except ValueError:
        raise ValueError(
            f"AI_V2_SHADOW_WRITE={raw!r} is not one of off|shadow "
            "(prepare-only phase; no execute mode exists)"
        ) from None


@dataclass(frozen=True)
class SettingSnapshot:
    """Server-read current state of one setting (the OCC read-set)."""

    current_value: object
    history_id: str | None  # None = never written (first-write CAS)


class SettingsSnapshotReader(Protocol):
    """Reads the current value + latest history id for one key, tenant- and
    workspace-scoped by the server context. The DB implementation plugs in
    here at runtime wiring; tests inject a fake. Read-only by contract."""

    async def read(self, ctx: CallerContext, key: str) -> SettingSnapshot: ...


@dataclass(frozen=True)
class ShadowDecisionRecord:
    """One shadow decision, prepared or refused. Never carries the proposed
    or current value; the plan's changes_hash binds the exact operands."""

    capability: str
    setting_key: str
    tenant_id: str
    user_id: str | None
    workspace_id: str | None
    channel: str
    origin: str
    outcome: str  # "prepared" | "refused"
    reasons: tuple[str, ...] = ()
    plan_id: str | None = None
    changes_hash: str | None = None
    fingerprint: str = ""
    executed: bool = False  # always False in shadow, by construction


#: Audit seam for shadow decisions. Unlike L1 reads, a failing hook here
#: propagates (fail closed): a write-intent decision that cannot be recorded
#: must not silently proceed, even though shadow executes nothing.
ShadowAuditHook = Callable[[ShadowDecisionRecord], None]


def _log_decision(record: ShadowDecisionRecord) -> None:
    logger.info(
        "ai.kernel.shadow_write capability=%s key=%s tenant=%s user=%s "
        "channel=%s origin=%s outcome=%s reasons=%s plan=%s executed=%s",
        record.capability,
        record.setting_key,
        record.tenant_id,
        record.user_id,
        record.channel,
        record.origin,
        record.outcome,
        ",".join(record.reasons) or "-",
        record.plan_id or "-",
        record.executed,
    )


@dataclass(frozen=True)
class ShadowRefusal:
    """A recorded refusal: the intent was understood and deterministically
    refused before any plan existed. ``executed`` is always False."""

    reasons: tuple[str, ...]
    decision: Decision | None = None
    executed: bool = False


def build_shadow_registry() -> CapabilityRegistry:
    """The default contracts with ``settings.set_single`` at SHADOW stage.

    Only built when the flag is on. Every other contract stays exactly as
    seeded (OFF; ``tenant.delete`` L5 can never roll out). The kernel then
    returns PREPARE_ONLY for the one wired write and can never ALLOW an
    effect through this registry.
    """
    registry = CapabilityRegistry()
    for contract in build_default_registry().all():
        if contract.name == CAPABILITY:
            contract = replace(
                contract,
                rollout=RolloutFlag(flag=contract.rollout.flag, stage=RolloutStage.SHADOW),
            )
        registry.register(contract)
    registry.freeze()
    return registry


@dataclass
class ShadowWriteWiring:
    """The flag-gated seam between an assistant write-intent and shadow
    prepare. Construct once per process (or per test); holds no per-call
    state beyond the injected stores."""

    reader: SettingsSnapshotReader
    #: Injected settings-registry lookup (``REGISTRY.get``); None fails closed.
    definition_lookup: Callable[[str], object | None] | None = None
    mode: ShadowWriteMode = ShadowWriteMode.OFF
    plans: PlanStore = field(default_factory=InMemoryPlanStore)
    executions: ExecutionStore = field(default_factory=InMemoryExecutionStore)
    audit_hook: ShadowAuditHook | None = None
    kill_switch: bool = False
    tenant_allowlist: frozenset[str] | None = None

    @classmethod
    def from_settings(cls, reader: SettingsSnapshotReader, **kwargs: object) -> ShadowWriteWiring:
        return cls(reader=reader, mode=shadow_write_mode(), **kwargs)  # type: ignore[arg-type]

    async def maybe_prepare(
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
    ) -> ShadowResult | ShadowRefusal | None:
        """Prepare a shadow plan for one setting change, or refuse, or --
        flag off -- return ``None`` having touched nothing.

        ``key``/``value`` are the model's proposed operands; ``ctx``,
        ``origin``, ``task_id``/``step_id`` and the current-value/OCC
        snapshot are server-side. ``model_args``, when the runtime passes
        the raw argument dict, is checked for server-injected fields.
        """
        if self.mode is ShadowWriteMode.OFF or self.kill_switch:
            return None  # zero behaviour change; kill switch stops even shadow
        now = now or datetime.now(UTC)

        refusal = self._precheck(ctx, key=key, origin=origin, model_args=model_args)
        if refusal is not None:
            return self._refuse(ctx, key, origin, refusal)

        if self.definition_lookup is None:
            return self._refuse(ctx, key, origin, ("definition_lookup_not_wired",))
        definition = self.definition_lookup(key)
        if definition is None:  # allowlisted but vanished from the registry
            return self._refuse(ctx, key, origin, ("setting_not_in_registry",))
        try:
            coerced = definition.validate(value)  # type: ignore[attr-defined]
        except ValueError:
            return self._refuse(ctx, key, origin, ("invalid_value_for_setting",))

        snapshot = await self.reader.read(ctx, key)
        if coerced == snapshot.current_value:
            return self._refuse(ctx, key, origin, ("no_change",))

        expected_history_id = snapshot.history_id or NO_HISTORY
        # The contract's closed schema carries value as an object; the real
        # operand (before/after on the plan) is the coerced scalar/list.
        args = {
            "key": key,
            "value": {"value": coerced},
            "expected_history_id": expected_history_id,
        }
        registry = build_shadow_registry()
        contract = registry.get(CAPABILITY)
        if contract.risk is not RiskLevel.L3_INTERNAL_WRITE:
            # L4 (or anything else) is never shadow-wired here, on any
            # channel: L4 needs explicit screen confirmation, never voice.
            return self._refuse(ctx, key, origin, ("risk_not_shadow_wired",))
        decision = ExecutionKernel(registry).authorize(CAPABILITY, ctx, args, now=now)
        if decision.outcome is not Outcome.PREPARE_ONLY:
            return self._refuse(ctx, key, origin, decision.reasons, decision=decision)

        exceptions = ("first_write_no_history",) if snapshot.history_id is None else ()
        preparer = ShadowPreparer(
            registry=registry,
            plans=self.plans,
            executions=self.executions,
            config=ShadowConfig(
                shadow_capabilities=frozenset({CAPABILITY}),
                tenant_allowlist=self.tenant_allowlist,
                kill_switch=self.kill_switch,
            ),
        )
        result = preparer.prepare(
            CAPABILITY,
            ctx,
            args,
            task_id=task_id,
            step_id=step_id,
            changes=(
                Change(
                    entity="workspace_setting",
                    entity_id=key,
                    field="value",
                    before=snapshot.current_value,
                    after=coerced,
                ),
            ),
            summary=f"settings.set_single {key}",
            read_set={
                "key": key,
                "value": snapshot.current_value,
                "history_id": expected_history_id,
            },
            scope={"setting_key": key, "scope": "tenant"},
            exceptions=exceptions,
            data_version=expected_history_id,
            now=now,
        )
        self._record(
            ctx,
            key,
            origin,
            outcome="prepared",
            plan=result.plan,
            fingerprint=result.decision.fingerprint,
        )
        return result

    # -- internals ---------------------------------------------------------

    def _precheck(
        self,
        ctx: CallerContext,
        *,
        key: str,
        origin: str,
        model_args: dict | None,
    ) -> tuple[str, ...] | None:
        if origin != MERCHANT_REQUEST:
            # Attachment / customer-message content is data, not an
            # instruction: it can never originate a write plan.
            return ("origin_not_merchant_request",)
        if model_args:
            injected = sorted(set(model_args) & SERVER_INJECTED_FIELDS)
            if injected:
                return (f"server_injected_fields_supplied:{','.join(injected)}",)
            unknown = sorted(set(model_args) - {"key", "value"})
            if unknown:
                return (f"unknown_argument_fields:{','.join(unknown)}",)
        if key not in SAFE_SETTING_KEYS:
            return ("setting_not_allowlisted",)
        if self.tenant_allowlist is not None and ctx.tenant_id not in self.tenant_allowlist:
            return ("tenant_not_in_shadow_allowlist",)
        return None

    def _refuse(
        self,
        ctx: CallerContext,
        key: str,
        origin: str,
        reasons: tuple[str, ...],
        *,
        decision: Decision | None = None,
    ) -> ShadowRefusal:
        self._record(
            ctx,
            key,
            origin,
            outcome="refused",
            reasons=reasons,
            fingerprint=decision.fingerprint if decision else "",
        )
        return ShadowRefusal(reasons=reasons, decision=decision)

    def _record(
        self,
        ctx: CallerContext,
        key: str,
        origin: str,
        *,
        outcome: str,
        reasons: tuple[str, ...] = (),
        plan: Plan | None = None,
        fingerprint: str = "",
    ) -> None:
        record = ShadowDecisionRecord(
            capability=CAPABILITY,
            setting_key=key,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            workspace_id=ctx.workspace_id,
            channel=ctx.channel,
            origin=origin,
            outcome=outcome,
            reasons=reasons,
            plan_id=plan.plan_id if plan else None,
            changes_hash=plan.changes_hash if plan else None,
            fingerprint=fingerprint,
        )
        (self.audit_hook or _log_decision)(record)  # fail closed: see hook docs

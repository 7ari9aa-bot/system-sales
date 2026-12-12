"""Assistant-runtime wiring to the v2 kernel shadow path (Phase 5, Team A).

The one call site is ``AgentRunner._prepare_tool_call`` -- the choke point
every owner-assistant tool call passes exactly once, chat and voice alike
(early-streamed and parallel reads prepare through it too, and a deduped or
idempotent-replay call prepares once). Voice is only an interface: the same
wiring, the same policy, the same record; ``channel`` is recorded, never
branched on for L1/L3.

Flag ``AI_V2_RUNTIME_WIRING`` (``Settings.ai_v2_runtime_wiring``), default
**off**, registered in ``app.core.v2_flags`` like every v2 flag:

- ``off``    -- zero behaviour change: :meth:`RuntimeKernelWiring.observe`
  returns ``None`` before touching the tool registry, the asker/scope
  contextvars, or the audit hook. The global ``AI_V2_KILL_SWITCH`` forces
  this mode at resolution and is re-checked per call, so an already
  constructed shadow wiring stops when it engages.
- ``shadow`` -- each prepared owner-assistant (``sales_intelligence``) tool
  call is authorized through the execution kernel and the decision is
  recorded, but nothing is ever blocked, altered, or executed by this
  module: the handler, its arguments, its result, and the runtime's own
  policy outcome are exactly what they were. A would-be denial is recorded
  as ``shadow_denied`` so shadow measures disagreement with the live path
  (the Phase-0 shadow gate) at zero behaviour change.
- anything else (including ``on``) raises: there is no execute mode to turn
  on yet, and a typo must never leave an operator believing the kernel is
  enforcing.

What shadow observes, deterministically (no LLM, no templates/regex):

- L1 reads (the ``si_*`` tools carrying v2 owner/readers metadata, minus
  :data:`~.read_gateway.NON_READ_SI_TOOLS`) go through
  :class:`~.read_gateway.ReadGateway.authorize` on a SHADOW-stage registry
  derived from the live ToolSpecs, so registry and tool surface cannot
  drift. This is the per-call seam the registration-time handler wrap
  (``AI_V2_READ_KERNEL``) could not be: the flag is read per call, the real
  channel (chat vs voice) is recorded instead of always ``chat``, and a
  call the runtime itself denies still produces a kernel decision to
  compare against. If the handler is already kernel-wrapped
  (``AI_V2_READ_KERNEL`` shadow/on), the read is not double-counted: the
  record says ``already_gated`` and no second authorize runs.
- ``si_memory`` is the one owner write on the surface (kernel L3, never
  L1). Its Plan-prepare path is not shadow-wired yet, so the intent is
  recorded as ``shadow_refused`` / ``write_capability_not_shadow_wired``
  rather than silently bypassing the kernel seam; the old inline path runs
  unchanged. The record carries a fingerprint of the arguments, never
  their values (a memory note is the owner's words).
- Every other agent kind and tool is untouched (``None``): the customer
  agent is a separate trust domain and never inherits owner-assistant
  wiring.

Identity is server-injected exactly as the read gateway does it: tenant
from the runner's bound argument, asker user/permissions and
workspace/branch scope from the contextvars the turn bound -- never from
model arguments. A model-supplied server-injected field in the raw
arguments fails the tool's strict args schema inside ``authorize`` and is
recorded as a shadow denial, named, never valued.

Failure shape: shadow must never cost the merchant an answer. An audit
hook failure is logged and the record still returned (the runtime's
durable ToolCall row remains the audit of record, as with L1 reads); the
runner additionally contains any wiring error. The one loud failure is an
unrecognised flag value, raised before the model call.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum

from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .policy import canonical_fingerprint
from .read_gateway import (
    NON_READ_SI_TOOLS,
    ReadGateway,
    ReadKernelMode,
    build_caller_context,
    capability_name,
)

logger = logging.getLogger(__name__)

#: The owner assistant's agent kind. Every other kind (customer agent
#: included) is a separate trust domain and is never observed here.
OWNER_ASSISTANT_KIND = "sales_intelligence"

#: Channels the one brain answers on. Recorded, never branched on.
CHANNELS = frozenset({"chat", "voice"})


class RuntimeWiringMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # authorize + record only; never blocks, never executes


def runtime_wiring_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> RuntimeWiringMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``.
    Only ``off`` | ``shadow`` exist in this phase; ``on`` raises.
    """
    return RuntimeWiringMode(
        resolve_mode("ai_v2_runtime_wiring", raw, kill_switch=kill_switch)
    )


@dataclass(frozen=True)
class RuntimeShadowRecord:
    """One runtime shadow decision. Never carries argument values; the
    fingerprint binds the exact arguments the model proposed."""

    capability: str
    tool: str
    tenant_id: str
    user_id: str | None
    workspace_id: str | None
    branch_id: str | None
    channel: str
    # "allow" | "shadow_denied" | "shadow_refused" | "already_gated"
    outcome: str
    reasons: tuple[str, ...] = ()
    fingerprint: str = ""
    run_id: str | None = None
    tool_call_id: str | None = None
    executed: bool = False  # always False: this module executes nothing


#: Audit seam for runtime shadow decisions. A failing hook is logged and
#: the turn proceeds (see module docstring); persistence plugs in here.
RuntimeAuditHook = Callable[[RuntimeShadowRecord], None]


def _log_record(record: RuntimeShadowRecord) -> None:
    logger.info(
        "ai.kernel.runtime_shadow capability=%s tool=%s tenant=%s user=%s "
        "channel=%s outcome=%s reasons=%s fingerprint=%s run=%s executed=%s",
        record.capability,
        record.tool,
        record.tenant_id,
        record.user_id,
        record.channel,
        record.outcome,
        ",".join(record.reasons) or "-",
        record.fingerprint[:16],
        record.run_id or "-",
        record.executed,
    )


#: Process-wide shadow read gateway + the spec-set key it was built from.
_GATEWAY: ReadGateway | None = None
_GATEWAY_KEY: tuple | None = None


def _registered_owner_specs() -> list:
    """Live ToolSpecs carrying v2 owner/readers metadata (the si_* surface).

    Read at call time from the one tool registry, so a tool registered
    after process start is covered and a removed one stops being observed;
    customer-agent tools carry no v2 owner and are excluded by data, not
    by name pattern.
    """
    from app.modules.ai.tools import TOOLS

    return [spec for spec in TOOLS.values() if spec.owner and spec.readable_by]


@dataclass
class RuntimeKernelWiring:
    """The flag-gated seam between the assistant runtime and kernel shadow.

    Cheap to construct per call (the runner does, so the flag is read
    fresh); the read gateway itself is cached process-wide keyed by the
    live spec set, so shadow adds one deterministic authorize per call --
    no registry rebuild on the voice path -- while a re-registered tool
    surface rebuilds instead of authorizing against a stale registry.
    """

    mode: RuntimeWiringMode = RuntimeWiringMode.OFF
    audit_hook: RuntimeAuditHook | None = None
    kill_switch: bool = False
    #: Injectable for tests; defaults to the live owner-assistant specs.
    specs_provider: Callable[[], Iterable] | None = None

    @classmethod
    def from_settings(cls, **kwargs: object) -> RuntimeKernelWiring:
        return cls(mode=runtime_wiring_mode(), **kwargs)  # type: ignore[arg-type]

    def observe(
        self,
        *,
        tenant_id: object,
        agent_kind: str | None,
        tool_name: str,
        arguments: dict | None,
        channel: str = "chat",
        run_id: object = None,
        tool_call_id: str | None = None,
        handler_already_gated: bool = False,
    ) -> RuntimeShadowRecord | None:
        """Authorize + record one prepared tool call, or -- flag off, or
        not the owner assistant's surface -- return ``None`` having
        touched nothing. Never blocks, never executes, never alters the
        call; the runner proceeds exactly as it would have."""
        if self.mode is RuntimeWiringMode.OFF or self.kill_switch or kill_switch_engaged():
            return None  # zero behaviour change; kill switch stops even shadow
        if agent_kind != OWNER_ASSISTANT_KIND:
            return None  # separate trust domain; never observed here
        if channel not in CHANNELS:
            raise ValueError(f"unknown assistant channel {channel!r}")

        specs = list((self.specs_provider or _registered_owner_specs)())
        spec = next((s for s in specs if s.name == tool_name), None)
        if spec is None:
            return None  # not an owner-assistant v2 tool; old path only

        ctx = self._caller_context(tenant_id, channel)
        capability = capability_name(tool_name)
        args = arguments or {}

        if tool_name.startswith("si_prepare_"):
            # Phase 10 prepare tools authorize + audit through their own
            # preparers; this read shadow must not double-record them as
            # L1 reads or as refused writes.
            return None
        if tool_name in NON_READ_SI_TOOLS:
            # The one owner write: recorded as refused-by-shadow, never
            # registered L1, never prepared/executed here. The old inline
            # path is the runtime's business, unchanged.
            return self._record(
                RuntimeShadowRecord(
                    capability=capability,
                    tool=tool_name,
                    tenant_id=ctx.tenant_id,
                    user_id=ctx.user_id,
                    workspace_id=ctx.workspace_id,
                    branch_id=ctx.branch_id,
                    channel=ctx.channel,
                    outcome="shadow_refused",
                    reasons=("write_capability_not_shadow_wired",),
                    fingerprint=canonical_fingerprint(capability, ctx.tenant_id, args),
                    run_id=str(run_id) if run_id else None,
                    tool_call_id=tool_call_id,
                )
            )

        if handler_already_gated:
            # AI_V2_READ_KERNEL already authorized + audited this handler at
            # wrap time; a second decision would double-count one call.
            return self._record(
                RuntimeShadowRecord(
                    capability=capability,
                    tool=tool_name,
                    tenant_id=ctx.tenant_id,
                    user_id=ctx.user_id,
                    workspace_id=ctx.workspace_id,
                    branch_id=ctx.branch_id,
                    channel=ctx.channel,
                    outcome="already_gated",
                    reasons=("read_kernel_handler_wrap_active",),
                    fingerprint=canonical_fingerprint(capability, ctx.tenant_id, args),
                    run_id=str(run_id) if run_id else None,
                    tool_call_id=tool_call_id,
                )
            )

        decision = self._read_gateway(specs).authorize(tool_name, ctx, args)
        return self._record(
            RuntimeShadowRecord(
                capability=decision.capability,
                tool=tool_name,
                tenant_id=ctx.tenant_id,
                user_id=ctx.user_id,
                workspace_id=ctx.workspace_id,
                branch_id=ctx.branch_id,
                channel=ctx.channel,
                outcome="allow" if decision.allowed else "shadow_denied",
                reasons=decision.reasons,
                fingerprint=decision.fingerprint,
                run_id=str(run_id) if run_id else None,
                tool_call_id=tool_call_id,
            )
        )

    # -- internals ---------------------------------------------------------

    @staticmethod
    def _caller_context(tenant_id: object, channel: str):
        """Server-injected identity, read at call time inside the turn that
        bound it -- the same contextvars the read gateway wrap reads."""
        from app.core.tenancy import current_scope
        from app.modules.ai.agents.sales_intelligence.permissions import (
            asker_user_id,
            held,
        )

        workspace_id, branch_id = current_scope()
        return build_caller_context(
            tenant_id=tenant_id,
            user_id=asker_user_id(),
            workspace_id=workspace_id,
            branch_id=branch_id,
            permissions=held(),
            channel=channel,
        )

    @staticmethod
    def _read_gateway(specs: list) -> ReadGateway:
        global _GATEWAY, _GATEWAY_KEY
        key = tuple(sorted((s.name, id(s)) for s in specs))
        if _GATEWAY is None or _GATEWAY_KEY != key:
            _GATEWAY = ReadGateway(specs, mode=ReadKernelMode.SHADOW)
            _GATEWAY_KEY = key
        return _GATEWAY

    def _record(self, record: RuntimeShadowRecord) -> RuntimeShadowRecord:
        try:
            (self.audit_hook or _log_record)(record)
        except Exception:  # noqa: BLE001 -- shadow audit must not cost the turn
            logger.warning(
                "ai.kernel.runtime_shadow audit hook failed tool=%s",
                record.tool,
                exc_info=True,
            )
        return record

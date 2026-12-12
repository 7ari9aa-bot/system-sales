"""Capability Gateway for the existing assistant READ path (FIHRIST v2 Phase 2A).

The 18 read-only ``si_*`` tools are re-registered as L1 capabilities in the
one Capability Registry and, when the feature flag is on, every call is
authorized by the deterministic Execution Kernel before its handler runs:
known capability -> rollout stage -> tenant context -> skill allowlist ->
asker permission -> closed-schema argument validation. No LLM, no Plan, no
approval friction: L1 is the fast path voice latency depends on, and the
handler, its arguments, its result and its inner per-read permission checks
are exactly what they were before. The gateway only adds a blocking gate in
front and an audit record behind.

Flag (``AI_V2_READ_KERNEL`` / ``Settings.ai_v2_read_kernel``), default off:

- ``off``    -- the old path, byte for byte: handlers are not even wrapped.
- ``shadow`` -- authorize + audit, never block. A would-be denial is logged
  (``shadow_denied``) and the read still runs, so shadow can measure
  disagreement with zero behaviour change (Phase-0 shadow gate).
- ``on``     -- authorize + audit, denial blocks before the handler runs.

``si_memory`` is deliberately NOT registered here: despite riding the si_*
surface it writes (remember / forget_all / pause / resume the asking
owner's notes), so classifying it L1 would be a lie. It stays on the old
path untouched until the Plan/Approval work (Team B) classifies it.

Interfaces for the parallel Phase-2 teams (do not fork these):

- Team B (Plan/Approval/UNKNOWN): build a ``CallerContext`` with
  ``build_caller_context`` and call ``ExecutionKernel.authorize`` /
  ``prepare`` on the same registry shape; ``Decision.fingerprint`` is the
  approval-binding fingerprint. ``AuditHook`` / ``ReadAuditRecord`` is the
  audit seam -- for writes, audit failure must fail closed (here, for L1
  reads, a broken hook is logged and the read proceeds, because the
  runtime's durable ToolCall row remains the audit of record).
- Team C (task checkpoint): ``ReadAuditRecord`` carries capability, tenant,
  user, outcome, reasons, fingerprint and duration -- the fields a task
  step needs to checkpoint/resume a read without re-deciding policy.
"""

from __future__ import annotations

import functools
import logging
import time
import types
import typing
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import ValidationError as PydanticValidationError

from app.core.errors import ValidationError
from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .contract import (
    BranchScope,
    CapabilityContract,
    FieldSpec,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
)
from .policy import CallerContext, Decision, ExecutionKernel, Outcome
from .registry import CapabilityRegistry

logger = logging.getLogger(__name__)

#: si_* tools that are not reads and must never be registered L1.
#: si_memory writes the asking owner's notes: core risk MEDIUM, kernel
#: L3_INTERNAL_WRITE. It stays on the old inline path until the write
#: kernel (Plan prepare + L3 grouped approval, flag-gated) takes it over;
#: the read flag never wraps it in any mode.
NON_READ_SI_TOOLS = frozenset(
    {
        "si_memory",
        # Marketing control writes/prepares through the Control API with
        # its own hash-bound confirmation + audit; never an L1 read.
        # (si_marketing, the read half, IS an L1 capability.)
        "si_marketing_control",
        # Phase 10 prepare tools (app.modules.ai.prepare_tools, pinned by
        # test): plan prepares, never L1 reads; their own preparers
        # authorize + audit, the read gateway must never wrap them.
        "si_prepare_product_update",
        "si_prepare_product_variant_add",
        "si_prepare_purchase_draft",
        "si_prepare_stock_adjustment",
        "si_prepare_setting_change",
    }
)

#: The one brain that talks to the owner; every si_* read is shared with it
#: (``ToolSpec.readable_by``), so it is the skill the live path presents.
ORCHESTRATOR_SKILL = "orchestrator"


class ReadKernelMode(Enum):
    OFF = "off"
    SHADOW = "shadow"
    ON = "on"


def read_kernel_mode(raw: str | None = None, *, kill_switch: bool | None = None) -> ReadKernelMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``. An unrecognised value
    raises instead of silently meaning "off": a typo
    must never leave the operator believing the kernel is enforcing.
    """
    return ReadKernelMode(resolve_mode("ai_v2_read_kernel", raw, kill_switch=kill_switch))


def capability_name(tool_name: str) -> str:
    """Registry name for an si_* tool: ``si_inventory`` -> ``assistant.si_inventory``."""
    return f"assistant.{tool_name}"


@dataclass(frozen=True)
class ReadAuditRecord:
    """One read decision + outcome. Never carries argument values (a query
    can be a customer name/phone); the fingerprint binds the exact args."""

    capability: str
    tool: str
    tenant_id: str
    user_id: str | None
    workspace_id: str | None
    branch_id: str | None
    skill: str
    channel: str
    mode: str
    outcome: str  # Decision outcome, or "shadow_denied" when shadow let it run
    reasons: tuple[str, ...]
    fingerprint: str
    duration_ms: int
    error_type: str | None = None


#: Audit seam. Team C persists these; the default is a structured log line.
AuditHook = Callable[[ReadAuditRecord], None]


def _log_audit(record: ReadAuditRecord) -> None:
    logger.info(
        "ai.kernel.read capability=%s tenant=%s user=%s mode=%s outcome=%s "
        "reasons=%s fingerprint=%s duration_ms=%d error=%s",
        record.capability,
        record.tenant_id,
        record.user_id,
        record.mode,
        record.outcome,
        ",".join(record.reasons) or "-",
        record.fingerprint[:16],
        record.duration_ms,
        record.error_type or "-",
    )


def build_caller_context(
    *,
    tenant_id: object,
    user_id: object = None,
    workspace_id: object = None,
    branch_id: object = None,
    permissions: Iterable[str] = (),
    skill: str = ORCHESTRATOR_SKILL,
    channel: str = "chat",
) -> CallerContext:
    """Server-injected identity for one call. Every field comes from the
    authenticated request context (tenant binding, asker permissions
    contextvar, ``current_scope()``) -- never from model arguments."""
    return CallerContext(
        user_id=str(user_id) if user_id else None,
        tenant_id=str(tenant_id) if tenant_id else "",
        workspace_id=str(workspace_id) if workspace_id else None,
        skill=skill,
        permissions=frozenset(p for p in permissions if isinstance(p, str) and p.strip()),
        branch_id=str(branch_id) if branch_id else None,
        channel=channel,
    )


def _field_type(annotation: object) -> str:
    """Pydantic field annotation -> closed-schema type name.

    The kernel validates the JSON-mode dump of the arguments, so dates,
    UUIDs and literals arrive as strings. An annotation this cannot map
    fails registration loudly rather than registering a wrong schema.
    """
    origin = typing.get_origin(annotation)
    if origin is typing.Union or isinstance(annotation, types.UnionType):
        parts = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(parts) == 1:
            return _field_type(parts[0])
        raise ValueError(f"unsupported union annotation {annotation!r}")
    if origin is typing.Literal:
        return "string"
    if origin in (list, tuple, set, frozenset):
        return "array"
    if origin is dict:
        return "object"
    if annotation is bool:
        return "boolean"
    if annotation is int:
        return "integer"
    if annotation in (float, Decimal):
        return "number"
    if annotation in (str, date, datetime, uuid.UUID):
        return "string"
    raise ValueError(f"unsupported tool argument annotation {annotation!r}")


def contract_for_tool(spec, *, stage: RolloutStage) -> CapabilityContract:
    """The L1 contract for one existing read ToolSpec, derived from the spec
    itself so registry and tool surface cannot drift: owner and readers from
    the v2 ownership metadata, permission from ``requires`` (None = the
    ungated reads, exactly as today), input schema from the strict pydantic
    args model the model already sees."""
    if spec.name in NON_READ_SI_TOOLS:
        raise ValueError(f"{spec.name} is not a read and must not register as L1")
    if not spec.owner or not spec.readable_by:
        raise ValueError(f"{spec.name} has no v2 owner/readers to register")
    return CapabilityContract(
        name=capability_name(spec.name),
        description=spec.description,
        owner=spec.owner,
        risk=RiskLevel.L1_READ,
        permission=spec.requires,
        allowed_skills=frozenset(spec.readable_by),
        input_schema=tuple(
            FieldSpec(name, _field_type(field.annotation), required=field.is_required())
            for name, field in spec.args_schema.model_fields.items()
        ),
        rollout=RolloutFlag(flag=f"cap.assistant.{spec.name}", stage=stage),
        # Reads are tenant/workspace scoped inside the handlers (the same
        # current_scope() the screens use); the kernel does not narrow
        # branch scope in this slice, it records it in the audit record.
        branch_scope=BranchScope.TENANT,
    )


def build_read_registry(specs: Iterable, *, mode: ReadKernelMode) -> CapabilityRegistry:
    """Frozen registry of the si_* reads for ``mode`` (shadow/on)."""
    stage = RolloutStage.SHADOW if mode is ReadKernelMode.SHADOW else RolloutStage.GA
    registry = CapabilityRegistry()
    for spec in specs:
        if spec.name in NON_READ_SI_TOOLS:
            continue
        registry.register(contract_for_tool(spec, stage=stage))
    registry.freeze()
    return registry


class ReadGateway:
    """Authorize-then-run for L1 reads. Holds no state between calls."""

    def __init__(
        self,
        specs: Iterable,
        *,
        mode: ReadKernelMode,
        audit_hook: AuditHook | None = None,
    ) -> None:
        if mode is ReadKernelMode.OFF:
            raise ValueError("ReadGateway is not constructed when the flag is off")
        self.mode = mode
        self.registry = build_read_registry(specs, mode=mode)
        self._kernel = ExecutionKernel(self.registry)
        self._audit = audit_hook or _log_audit
        self._specs = {s.name: s for s in specs if s.name not in NON_READ_SI_TOOLS}

    def authorize(self, tool_name: str, ctx: CallerContext, args: dict) -> Decision:
        """Policy only, no execution -- the seam Team B/C reuse."""
        spec = self._specs.get(tool_name)
        if spec is None:
            return Decision(Outcome.DENY, capability_name(tool_name), ("unknown_capability",))
        normalized, problem = self._normalize(spec, args)
        if problem is not None:
            return Decision(Outcome.DENY, capability_name(tool_name), (problem,))
        return self._kernel.authorize(capability_name(tool_name), ctx, normalized)

    def wrap(self, spec, handler):
        """Wrap one read handler with the gate. The wrapper keeps the
        handler's signature (the runner inspects it for ``context``) and
        passes session/tenant/kwargs through untouched."""

        @functools.wraps(handler)
        async def wrapped(session, *args, **kwargs):
            # Bound manually so a model-supplied ``tenant_id`` kwarg reaches
            # the gate and is denied as injection, instead of dying as a
            # duplicate-argument TypeError before policy ever sees it.
            if args:
                tenant_id, args = args[0], args[1:]
            elif "tenant_id" in kwargs:
                tenant_id = kwargs.pop("tenant_id")
            else:
                raise TypeError(f"{spec.name} handler requires tenant_id")
            # The asker/scope contextvars are read at call time, inside the
            # turn that bound them -- never captured at registration.
            from app.core.tenancy import current_scope
            from app.modules.ai.agents.sales_intelligence.permissions import (
                asker_user_id,
                held,
            )

            workspace_id, branch_id = current_scope()
            ctx = build_caller_context(
                tenant_id=tenant_id,
                user_id=asker_user_id(),
                workspace_id=workspace_id,
                branch_id=branch_id,
                permissions=held(),
            )
            return await self._run(spec, handler, ctx, session, tenant_id, args, kwargs)

        wrapped.kernel_read_gateway = True  # type: ignore[attr-defined]
        return wrapped

    async def _run(self, spec, handler, ctx, session, tenant_id, args, kwargs):
        if kill_switch_engaged():
            # Global kill switch (Phase 5C): mode was captured at tool
            # registration, so without this per-call check an ON gateway
            # would keep blocking reads after the kill. Killed = the old
            # path exactly: no authorize, no audit, handler untouched.
            return await handler(session, tenant_id, *args, **kwargs)
        # ``context`` is the runner's server-side binding, not a model
        # argument; it never enters kernel validation or the fingerprint.
        model_args = {k: v for k, v in kwargs.items() if k != "context"}
        decision = self.authorize(spec.name, ctx, model_args)
        denied = decision.outcome is not Outcome.ALLOW
        if denied and self.mode is ReadKernelMode.ON:
            self._emit(spec, ctx, decision, duration_ms=0)
            # Same words the inner per-read checks already refuse with, so
            # the model hears one refusal shape whichever layer said no.
            raise ValidationError(f"the owner is not allowed to read {spec.name} here")
        started = time.perf_counter()
        error_type = None
        try:
            return await handler(session, tenant_id, *args, **kwargs)
        except BaseException as exc:
            error_type = type(exc).__name__
            raise
        finally:
            self._emit(
                spec,
                ctx,
                decision,
                duration_ms=int((time.perf_counter() - started) * 1000),
                error_type=error_type,
                shadow_denied=denied,
            )

    def _normalize(self, spec, args: dict) -> tuple[dict, str | None]:
        """Validate with the tool's own strict args model (the exact schema
        the runtime already validated with) and dump JSON-mode for the
        kernel's closed-schema check + fingerprint. Unknown/server-injected
        keys are refused by the strict model and named, never valued."""
        try:
            dumped = spec.args_schema(**args).model_dump(mode="json")
        except PydanticValidationError as exc:
            first = exc.errors()[0]
            field = ".".join(str(part) for part in first.get("loc", ()))
            return {}, f"invalid_args:{field or 'arguments'}"
        return dumped, None

    def _emit(self, spec, ctx, decision, *, duration_ms, error_type=None, shadow_denied=False):
        record = ReadAuditRecord(
            capability=decision.capability,
            tool=spec.name,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            workspace_id=ctx.workspace_id,
            branch_id=ctx.branch_id,
            skill=ctx.skill,
            channel=ctx.channel,
            mode=self.mode.value,
            outcome="shadow_denied" if shadow_denied else decision.outcome.value,
            reasons=decision.reasons,
            fingerprint=decision.fingerprint,
            duration_ms=duration_ms,
            error_type=error_type,
        )
        try:
            self._audit(record)
        except Exception:  # noqa: BLE001 -- audit hook must not cost the read
            logger.warning("ai.kernel.read audit hook failed tool=%s", spec.name, exc_info=True)


# Re-exported for callers that only need the handler type.
ReadHandler = Callable[..., Awaitable[dict]]

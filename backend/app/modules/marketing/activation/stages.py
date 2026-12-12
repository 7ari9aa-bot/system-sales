"""Per-store gradual activation for Brand Marketing — preparation only.

Ordered rollout (HAMED, 2026-12-12): shadow first, then a per-store flag
widening capability in exactly this order:

    off -> shadow_read -> shadow_content_request -> shadow_control
        -> takedown_request

There is deliberately NO live-publish stage in this module. Publishing
stays governed by ``marketing.publishing`` (its own flag, OFF) and by
merchant approval; reaching ``takedown_request`` never implies publish
rights. Adding a live stage is a separate HAMED decision.

Rules, fail-closed throughout:

- Default for every store is ``off``. A store not named in the per-store
  map gets nothing.
- The global flag (``MARKETING_ACTIVATION``) must be ``shadow`` for any
  per-store stage to take effect; ``off`` (default) is zero behaviour
  change. There is no global ``on`` yet — an unrecognised value raises,
  so a typo never silently means live (the v2_flags rule).
- Kill switches win over everything, at call time: the global
  ``MARKETING_ACTIVATION_KILL_SWITCH``, the v2 kill switch, and a
  per-store kill entry each force that scope to ``off``.
- Promotion is one step at a time and needs recorded evidence (shadow
  metrics meeting thresholds, see ``shadow.py``); demotion is always
  allowed, any number of steps, no evidence needed. Nobody promotes
  themselves: the actor must be a human operator, never the assistant
  and never untrusted content.
- Capabilities are cumulative and minimal per stage. The assistant may
  read, request content, pause/cancel/postpone, and *request* a
  takedown. It may never approve, publish, execute a takedown, or
  upgrade a store's stage (contract: tests/marketing_eval).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import IntEnum, StrEnum


class ActivationStage(IntEnum):
    OFF = 0
    SHADOW_READ = 1
    SHADOW_CONTENT_REQUEST = 2
    SHADOW_CONTROL = 3
    TAKEDOWN_REQUEST = 4

    @classmethod
    def parse(cls, raw: str) -> "ActivationStage":
        try:
            return cls[raw.strip().upper()]
        except KeyError:
            raise ValueError(
                f"activation stage {raw!r} is not one of "
                + "|".join(s.name.lower() for s in cls)
            ) from None


class Capability(StrEnum):
    READ = "read"  # view status / ready products / plan
    REQUEST_CONTENT = "request_content"  # ask the brain for a draft (shadow)
    PAUSE = "pause"
    CANCEL_ITEM = "cancel_item"
    POSTPONE_ITEM = "postpone_item"
    REQUEST_TAKEDOWN = "request_takedown"  # request only; a human executes


# Cumulative, minimal. No approve/publish/execute-takedown capability
# exists at any stage in this module.
_STAGE_CAPABILITIES: dict[ActivationStage, frozenset[Capability]] = {
    ActivationStage.OFF: frozenset(),
    ActivationStage.SHADOW_READ: frozenset({Capability.READ}),
    ActivationStage.SHADOW_CONTENT_REQUEST: frozenset(
        {Capability.READ, Capability.REQUEST_CONTENT}
    ),
    ActivationStage.SHADOW_CONTROL: frozenset(
        {
            Capability.READ,
            Capability.REQUEST_CONTENT,
            Capability.PAUSE,
            Capability.CANCEL_ITEM,
            Capability.POSTPONE_ITEM,
        }
    ),
    ActivationStage.TAKEDOWN_REQUEST: frozenset(Capability),
}

GLOBAL_FLAG_ENV = "MARKETING_ACTIVATION"
GLOBAL_KILL_ENV = "MARKETING_ACTIVATION_KILL_SWITCH"
# Per-store map, e.g. MARKETING_ACTIVATION_STORES="<tenant-uuid>:shadow_read,..."
# Parsed strictly: a malformed entry raises instead of being skipped, so a
# typo'd tenant id never silently leaves an operator believing a store is in
# shadow while it is off (or the reverse).
STORES_ENV = "MARKETING_ACTIVATION_STORES"
# Comma-separated tenant uuids forced off regardless of stage.
STORE_KILL_ENV = "MARKETING_ACTIVATION_KILL_STORES"


def capabilities_for(stage: ActivationStage) -> frozenset[Capability]:
    return _STAGE_CAPABILITIES[stage]


def _truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in ("1", "true", "on", "yes")


def parse_store_stages(raw: str | None) -> dict[uuid.UUID, ActivationStage]:
    stages: dict[uuid.UUID, ActivationStage] = {}
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        tenant_raw, sep, stage_raw = entry.partition(":")
        if not sep:
            raise ValueError(f"{STORES_ENV} entry {entry!r} is not <tenant-uuid>:<stage>")
        tenant = uuid.UUID(tenant_raw.strip())  # raises on a malformed id
        if tenant in stages:
            raise ValueError(f"{STORES_ENV} names tenant {tenant} twice")
        stages[tenant] = ActivationStage.parse(stage_raw)
    return stages


def parse_killed_stores(raw: str | None) -> frozenset[uuid.UUID]:
    killed = set()
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if entry:
            killed.add(uuid.UUID(entry))
    return frozenset(killed)


@dataclass(frozen=True)
class ActivationConfig:
    """Resolved activation state. Build via :func:`resolve_config`."""

    global_mode: str = "off"  # off | shadow (no "on" exists yet)
    kill_switch: bool = False
    store_stages: dict[uuid.UUID, ActivationStage] = field(default_factory=dict)
    killed_stores: frozenset[uuid.UUID] = frozenset()

    def stage_for(self, tenant_id: uuid.UUID) -> ActivationStage:
        if self.kill_switch or self.global_mode != "shadow":
            return ActivationStage.OFF
        if tenant_id in self.killed_stores:
            return ActivationStage.OFF
        return self.store_stages.get(tenant_id, ActivationStage.OFF)

    def can(self, tenant_id: uuid.UUID, capability: Capability) -> bool:
        return capability in capabilities_for(self.stage_for(tenant_id))

    def require(self, tenant_id: uuid.UUID, capability: Capability) -> ActivationStage:
        stage = self.stage_for(tenant_id)
        if capability not in capabilities_for(stage):
            raise ActivationRefused(
                f"tenant {tenant_id} at stage {stage.name.lower()} "
                f"may not {capability.value}"
            )
        return stage


class ActivationRefused(RuntimeError):
    """The store's stage (or a kill switch) does not allow this action."""


def resolve_config(env: dict[str, str] | None = None) -> ActivationConfig:
    """Resolve from the environment (or a supplied mapping in tests).

    The v2 global kill switch also forces activation off, matching the
    publish gate, so one env var stops every governed surface.
    """
    environ = os.environ if env is None else env
    mode = environ.get(GLOBAL_FLAG_ENV, "off").strip().lower() or "off"
    if mode not in ("off", "shadow"):
        raise ValueError(f"{GLOBAL_FLAG_ENV}={mode!r} is not one of off|shadow")
    kill = _truthy(environ.get(GLOBAL_KILL_ENV))
    if not kill and env is None:
        from app.core.v2_flags import kill_switch_engaged

        kill = kill_switch_engaged()
    return ActivationConfig(
        global_mode=mode,
        kill_switch=kill,
        store_stages=parse_store_stages(environ.get(STORES_ENV)),
        killed_stores=parse_killed_stores(environ.get(STORE_KILL_ENV)),
    )


@dataclass(frozen=True)
class StageChange:
    """Audit record for a stage change. Persisted by the caller."""

    tenant_id: uuid.UUID
    from_stage: ActivationStage
    to_stage: ActivationStage
    actor_kind: str  # human only for promotion
    reason: str
    evidence_ref: str | None  # shadow-metrics snapshot id, required to promote
    at: datetime = field(default_factory=lambda: datetime.now(UTC))


def validate_stage_change(
    *,
    tenant_id: uuid.UUID,
    current: ActivationStage,
    target: ActivationStage,
    actor_kind: str,
    reason: str,
    evidence_ref: str | None = None,
    shadow_gate_passed: bool = False,
) -> StageChange:
    """Validate a promotion/demotion; returns the audit record to persist.

    Promotion: exactly one step, human actor, reason, and a shadow gate
    that passed on recorded metrics. Demotion (including to OFF, the
    per-store kill path): any actor that can operate the store, any
    distance, no evidence — stopping must never wait for paperwork.
    """
    if not reason.strip():
        raise ActivationRefused("a stage change needs a recorded reason")
    if target > current:
        if actor_kind != "human":
            raise ActivationRefused("only a human operator may promote a store")
        if target != current + 1:
            raise ActivationRefused(
                f"promotion is one step at a time ({current.name.lower()} -> "
                f"{target.name.lower()} skips a stage)"
            )
        if not evidence_ref:
            raise ActivationRefused("promotion needs a shadow-metrics evidence ref")
        if not shadow_gate_passed:
            raise ActivationRefused("shadow gate has not passed for this store")
    return StageChange(
        tenant_id=tenant_id,
        from_stage=current,
        to_stage=target,
        actor_kind=actor_kind,
        reason=reason,
        evidence_ref=evidence_ref,
    )

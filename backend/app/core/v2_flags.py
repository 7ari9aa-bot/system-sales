"""FIHRIST v2 feature flags: one registry, OFF defaults, one kill switch.

Phase 5C. Before this module each v2 surface parsed its own
``Settings.ai_v2_*`` string in its own module, with its own allowed values
and its own idea of a kill switch ("set my flag back to off"). An operator
facing a bad shadow/on rollout had to find and flip up to eight env vars,
and nothing pinned the full set: a new flag could ship with a non-off
default and no test would notice.

Now:

- ``V2_FLAGS`` is the single registry. A test pins it against every
  ``ai_v2_*`` field on ``Settings`` -- a new flag that is not registered
  here (or registered with a non-off default) fails CI.
- Every flag defaults to ``off``. ``shadow`` prepares/records and executes
  nothing; ``on`` exists only where a real enforce/attach path exists
  (read kernel, analytics evidence, settings.set_single execute).
  Everywhere else ``on`` raises: there
  is no execute mode to turn on, and a typo must never silently mean off
  while the operator believes a surface is live.
- ``AI_V2_KILL_SWITCH`` (``Settings.ai_v2_kill_switch``, default ``False``
  = not engaged) is the single emergency stop. Engaged, it forces every
  v2 mode to ``off`` -- including a flag set to ``shadow``/``on`` and
  including an unrecognised flag value, because the emergency path must
  not crash on the very misconfiguration it is stopping. It is consulted
  at mode-resolution time and again at each prepare/runtime guard, so an
  object constructed while its flag was ``shadow`` still stops when the
  kill switch engages (settings are process-cached, so engaging it in
  production is an env change + restart/redeploy, as with every flag).

This lives in ``core`` (plumbing, like ``config``) because both
``modules.ai`` and ``modules.analytics`` resolve flags and the endorsed
dependency direction is ai -> analytics, never analytics -> ai.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

OFF = "off"
SHADOW = "shadow"
ON = "on"


@dataclass(frozen=True)
class V2Flag:
    """One registered v2 flag. ``default`` is pinned to ``off`` by test."""

    env_name: str  # AI_V2_...
    settings_field: str  # Settings.ai_v2_...
    allowed: tuple[str, ...]
    surface: str  # what it gates, for operators reading a flag dump
    # True only where a production caller actually consults the flag
    # today. False = built + tested but not wired into the live
    # assistant; flipping it changes nothing until the wiring lands.
    # Pinned by test so the wiring gap cannot silently grow or shrink.
    wired: bool
    default: str = OFF


V2_FLAGS: tuple[V2Flag, ...] = (
    V2Flag(
        env_name="AI_V2_READ_KERNEL",
        settings_field="ai_v2_read_kernel",
        allowed=(OFF, SHADOW, ON),
        surface="si_* read tools through the execution kernel (L1)",
        wired=True,  # sales_intelligence tool registration
    ),
    V2Flag(
        env_name="AI_V2_SHADOW_WRITE",
        settings_field="ai_v2_shadow_write",
        allowed=(OFF, SHADOW),
        surface="settings.set_single shadow prepare (L3, prepare-only)",
        wired=True,  # si_prepare_setting_change, chat + voice (Phase 10)
    ),
    V2Flag(
        env_name="AI_V2_APPROVAL_RUNTIME",
        settings_field="ai_v2_approval_runtime",
        allowed=(OFF, SHADOW),
        surface="async approval/shadow runtime lifecycle",
        wired=True,  # decide surface + expiry worker (also need AI_V2_DECIDE_SURFACE)
    ),
    V2Flag(
        env_name="AI_V2_PRODUCT_IMPORT_STAGING",
        settings_field="ai_v2_product_import_staging",
        allowed=(OFF, SHADOW),
        surface="product import staging + import plan prepare (L4)",
        wired=False,  # no intake caller yet; server file intake, never a model tool
    ),
    V2Flag(
        env_name="AI_V2_OPERATIONS_PURCHASE_DRAFT",
        settings_field="ai_v2_operations_purchase_draft",
        allowed=(OFF, SHADOW),
        surface="low-stock purchase-draft plan prepare (L2)",
        wired=True,  # si_prepare_purchase_draft, chat + voice (Phase 10)
    ),
    V2Flag(
        env_name="AI_V2_OPERATIONS_STOCK_ADJUSTMENT",
        settings_field="ai_v2_operations_stock_adjustment",
        allowed=(OFF, SHADOW),
        surface="stock-adjustment plan prepare from a count (L2, prepare-only)",
        wired=True,  # si_prepare_stock_adjustment via workers.operations_prepare (Phase 10)
    ),
    V2Flag(
        env_name="AI_V2_ANALYTICS_EVIDENCE",
        settings_field="ai_v2_analytics_evidence",
        allowed=(OFF, SHADOW, ON),
        surface="analytics evidence envelope on metric dispatch (L1)",
        wired=True,  # metric_tools.dispatch, shared by chat + voice
    ),
    V2Flag(
        env_name="AI_V2_RUNTIME_WIRING",
        settings_field="ai_v2_runtime_wiring",
        allowed=(OFF, SHADOW),
        surface="assistant runtime per-call kernel shadow authorize+record (L1/L3 intent)",
        wired=True,  # AgentRunner._prepare_tool_call, shared by chat + voice
    ),
    V2Flag(
        env_name="AI_V2_SETTINGS_EXECUTE",
        settings_field="ai_v2_settings_execute",
        allowed=(OFF, SHADOW, ON),
        surface="settings.set_single execute capability (L3, allowlisted keys)",
        wired=True,  # settings_executor_adapter via workers/settings_executor composition
    ),
    V2Flag(
        env_name="AI_V2_DECIDE_SURFACE",
        settings_field="ai_v2_decide_surface",
        allowed=(OFF, SHADOW),
        surface="plan-approval decide API + task waiting wiring + expiry worker",
        wired=True,  # routers/plan_approvals + workers/plan_approval_expiry
    ),
    V2Flag(
        env_name="AI_V2_PRODUCT_PREPARE",
        settings_field="ai_v2_product_prepare",
        allowed=(OFF, SHADOW),
        surface="product update/variant-add plan prepare (L2, prepare-only)",
        wired=True,  # si_prepare_product_*, chat + voice (Phase 10)
    ),
    V2Flag(
        env_name="AI_V2_DRAFT_REVIEW",
        settings_field="ai_v2_draft_review",
        allowed=(OFF, SHADOW),
        surface="L2 draft-review API (list/get/review-mark/dismiss, no approval)",
        wired=True,  # routers/draft_reviews + kernel/draft_review
    ),
    V2Flag(
        env_name="AI_V2_SETTINGS_EXECUTOR",
        settings_field="ai_v2_settings_executor",
        allowed=(OFF, SHADOW, ON),
        surface="settings.set_single L3 executor core (approve queues, worker executes)",
        wired=True,  # decide_surface enqueue gate + workers/settings_executor
    ),
)

_BY_FIELD = {flag.settings_field: flag for flag in V2_FLAGS}

KILL_SWITCH_ENV = "AI_V2_KILL_SWITCH"
KILL_SWITCH_FIELD = "ai_v2_kill_switch"


def flag_for(settings_field: str) -> V2Flag:
    try:
        return _BY_FIELD[settings_field]
    except KeyError:
        raise KeyError(f"unregistered v2 flag field: {settings_field!r}") from None


def kill_switch_engaged(raw: object | None = None) -> bool:
    """The global kill switch. ``raw`` given (tests) wins; else settings.

    Settings types the field ``bool``, so an unrecognised env value fails
    at settings load, before any v2 surface runs -- never silently
    "not killed".
    """
    if raw is not None:
        return bool(raw)
    from app.core.config import get_settings

    return bool(get_settings().ai_v2_kill_switch)


def resolve_mode(
    settings_field: str,
    raw: str | None = None,
    *,
    kill_switch: bool | None = None,
) -> str:
    """Resolve one flag to its mode string, kill switch first.

    ``raw=None`` reads the flag from settings. The kill switch is
    consulted ALWAYS, explicit ``raw`` or not: a caller passing a raw
    value must not be able to resurrect a surface the operator killed
    (the raw= bypass). Only an explicit ``kill_switch=`` argument —
    a test/drill stating the switch state outright — overrides the
    settings read. Engaged kill switch returns ``off`` without
    parsing ``raw`` at all.
    """
    flag = flag_for(settings_field)
    if kill_switch is None:
        kill_switch = kill_switch_engaged()
    if kill_switch:
        logger.warning("ai.v2.kill_switch engaged: %s forced off", flag.env_name)
        return OFF
    if raw is None:
        from app.core.config import get_settings

        raw = getattr(get_settings(), settings_field)
    mode = str(raw).strip().lower()
    if mode not in flag.allowed:
        allowed = "|".join(flag.allowed)
        suffix = "" if ON in flag.allowed else " (prepare-only phase; no execute mode exists)"
        raise ValueError(f"{flag.env_name}={raw!r} is not one of {allowed}{suffix}")
    return mode


def flag_dump() -> dict[str, str | bool]:
    """Operator snapshot: every flag's resolved mode + the kill switch.

    Resolving can raise on an unrecognised value -- that is the point:
    a dump that hides a typo would certify a surface as off when the
    operator believes it is shadow/on.
    """
    dump: dict[str, str | bool] = {KILL_SWITCH_ENV: kill_switch_engaged()}
    for flag in V2_FLAGS:
        dump[flag.env_name] = resolve_mode(flag.settings_field)
    return dump

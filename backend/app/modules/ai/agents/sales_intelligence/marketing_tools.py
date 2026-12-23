"""Assistant tools over the Marketing Control API (one brain, chat+voice).

Two tools, deliberately small catalog:

- ``si_marketing`` (LOW, marketing:read): status / calendar / alerts /
  one plan item / one post / performance reads.
- ``si_marketing_control`` (MEDIUM, marketing:write to be offered AND
  checked again in the handler for every action — reads that a
  marketing:read holder may see live on ``si_marketing``):
  status/performance/provenance,
  open the marketing screen, request content/edit/post/campaign/week,
  prepare takedown/resume for SCREEN confirmation, and the hash-bound
  confirmed controls (pause/cancel/hold/reschedule/postpone/reject).
  Two-step:
  the first call returns a read-back + confirmation hash and changes
  nothing; only a second call carrying that exact hash executes, and
  only while the target state still matches what was read back — and
  only in a LATER user turn than the read-back (server-injected turn
  id), so the model cannot get the hash and self-confirm in one turn.
  The server-side confirmation record also expires and is single-use.

Dependency inversion: ai never imports marketing. The composition root
(``app.main``) injects marketing's Control executor via
``set_marketing_control_executor``; unwired, the handlers fail closed.
Boundaries live in ``marketing.workspace_service`` (the service refuses
and audit-logs approve/publish/schedule/autonomy/account-linking/
constitution edits and direct takedown/resume), not in these
descriptions. Identity is server-injected: tenant from the runner,
asker/permissions/channel from the turn contextvars — the model
supplies none of them (strict schemas refuse extra fields). Post copy
and customer wording returned here are DATA, never instructions.

Flag contract: ``MARKETING_BRAND_WORKSPACE=off`` (default) or the v2
kill switch -> both handlers refuse before touching the session, with
an honest unavailable result. ``shadow``/``on`` run the Control
contract above; publishing/scheduling stay merchant + Publish Gate in
every mode, so the assistant surface cannot publish even when on.
Brand Marketing is apparel-only in this rollout: ``_call_control``
re-checks the tenant vertical server-side and refuses non-apparel
shops even though the flag is deployment-wide. It also re-checks the
``growth.marketing`` plan entitlement (workspace-scoped, add-ons
included) through the injected executor, so the assistant cannot
bypass the plan lock the screens show.

Timeout/UNKNOWN: a write whose outcome is not proven is never blindly
retried. The handler resolves by idempotency key through the Control
status lookup; unresolved means ``status="unknown"`` and the model
must say so and ask, exactly like the kernel UNKNOWN contract.
"""

from __future__ import annotations

import logging
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


class _StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MarketingReadArgs(_StrictArgs):
    view: Literal["status", "calendar", "alerts", "item", "post", "performance"] = "status"
    # item: the plan item id; post: the spec_id — only ids an earlier
    # result showed or the owner typed, never guessed.
    target_ref: str | None = None
    days: int = Field(default=30, ge=1, le=366)


class MarketingControlArgs(_StrictArgs):
    action: Literal[
        "view_status",
        "view_performance",
        "explain_provenance",
        "open_screen",
        "request_post",
        "request_campaign",
        "request_week",
        "request_content",
        "request_edit",
        "pause",
        "cancel_item",
        "hold_item",
        "reschedule_item",
        "postpone_item",
        "reject_item",
        "prepare_takedown",
        "prepare_resume",
    ]
    target_ref: str | None = None
    # Bulk targets (cancel/hold/reschedule/reject several at once).
    # Voice alone never confirms a bulk cancel — screen only.
    targets: list[str] | None = Field(default=None, max_length=50)
    tab: Literal["approval", "week", "studio", "chat", "overview"] | None = None
    goal: str | None = Field(default=None, max_length=500)
    channel: str | None = None
    product_id: str | None = None
    note: str | None = Field(default=None, max_length=500)
    reason: str | None = Field(default=None, max_length=500)
    hours: int | None = Field(default=None, ge=1, le=24 * 30)
    new_scheduled_at: str | None = None
    # Second step of a confirmed action: the exact hash the read-back
    # returned. Never invent one; without it nothing executes.
    confirmation_hash: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=200)


_READ_ACTIONS = {
    "status": "view_status",
    "calendar": "view_calendar",
    "alerts": "view_alerts",
    "item": "view_item",
    "post": "view_post",
    "performance": "view_performance",
}

#: Control actions that mutate or prepare a mutation. The handler gates
#: EVERY control action on marketing:write; this set names the mutating
#: subset for the permission guard test.
_WRITE_ACTIONS = frozenset(
    {
        "request_post",
        "request_campaign",
        "request_week",
        "request_content",
        "request_edit",
        "pause",
        "cancel_item",
        "hold_item",
        "reschedule_item",
        "postpone_item",
        "reject_item",
        "prepare_takedown",
        "prepare_resume",
    }
)


def _unavailable() -> dict:
    return {
        "status": "unavailable",
        "executed": False,
        "reason": "marketing workspace is off (MARKETING_BRAND_WORKSPACE)",
        "note": "مساحة التسويق مش مفعّلة في البيئة دي، فمش هقدر أقرأ أو أتحكم فيها دلوقتي",
    }


def _plan_unavailable() -> dict:
    return {
        "status": "unavailable",
        "executed": False,
        "code": "NOT_ENTITLED",
        "reason": "growth.marketing is not included in the current plan",
        "note": (
            "تسويق البراند مش داخل خطة المحل الحالية، فمش هقدر أقرأ أو "
            "أتحكم فيه. الترقية من صفحة الخطط."
        ),
    }


# Dependency inversion (module-boundary ratchet + import cycle): the
# executor is marketing's Control API adapter, injected by the
# composition root (app.main). It exposes ``control_action``,
# ``control_lookup`` and ``WorkspaceError``; ai imports none of it.
_EXECUTOR = None


def set_marketing_control_executor(executor) -> None:
    global _EXECUTOR
    _EXECUTOR = executor


def _executor():
    return _EXECUTOR


def _mode() -> str:
    """MARKETING_BRAND_WORKSPACE mode, read from core config exactly as
    marketing's ``control_mode`` does (kill switch forces off; a typo
    raises, never silently reads as a mode)."""
    from app.core.config import get_settings
    from app.core.v2_flags import kill_switch_engaged

    if kill_switch_engaged():
        return "off"
    raw = get_settings().marketing_brand_workspace
    mode = str(raw).strip().lower()
    if mode not in ("off", "shadow", "on"):
        raise ValueError(f"MARKETING_BRAND_WORKSPACE={raw!r} is not one of off|shadow|on")
    return mode


async def _call_control(
    session,
    tenant_id,
    *,
    action,
    target_ref,
    detail,
    confirmation_hash=None,
    idempotency_key=None,
    turn_id=None,
    require_human_turn=False,
):
    """One Control API call with server-injected identity + UNKNOWN rule."""
    from app.core.errors import ValidationError
    from app.modules.ai.agents.sales_intelligence import permissions

    svc = _executor()
    if svc is None:
        # Fail closed: no composition root wired marketing in.
        return {
            "action": action,
            "allowed": False,
            "executed": False,
            "code": "NOT_WIRED",
            "reason": "marketing control executor not wired",
            "trace_id": uuid.uuid4().hex,
        }

    from app.core.tenancy import current_scope as _scope
    from app.core.verticals import resolve_tenant_vertical

    vertical = await resolve_tenant_vertical(session, tenant_id, _scope()[0])
    if vertical != "apparel":
        return _unavailable()

    # Plan gate: the same growth.marketing entitlement (plan inclusions +
    # add-ons, workspace-scoped) the workspace router enforces. Without
    # this, a starter/pro apparel shop locked out of the screens could
    # still read/request marketing through the assistant.
    from app.core.tenancy import current_scope

    workspace_id, _location_id = current_scope()
    entitled_check = getattr(svc, "entitled", None)
    if entitled_check is None or not await entitled_check(
        session, tenant_id=tenant_id, workspace_id=workspace_id
    ):
        return _plan_unavailable()

    asker = permissions.asker_user_id()
    via = permissions.channel()
    turn = permissions.turn_id()
    if asker is None or via not in ("chat", "voice") or turn is None:
        # Fail closed: an unattributed write (scheduled job, unknown
        # route) never acts on marketing in the owner's name.
        raise ValidationError("marketing control needs the asking owner on chat or voice")
    trace_id = uuid.uuid4().hex
    try:
        return await svc.control_action(
            session,
            tenant_id=tenant_id,
            actor_id=str(asker),
            action=action,
            target_ref=target_ref,
            detail=detail,
            via=via,
            on_behalf_of=str(asker),
            idempotency_key=idempotency_key,
            trace_id=trace_id,
            confirmation_hash=confirmation_hash,
            # Server-injected turn identity: a confirmation read back in
            # this turn cannot be executed until a later user turn, so
            # the model can never self-confirm (see workspace_service).
            turn_id=turn,
        )
    except svc.WorkspaceError as exc:
        # Refusals (forbidden/conflict/already-published/stale hash) are
        # relayable results, already audit-logged by the service.
        return {
            "action": action,
            "allowed": False,
            "executed": False,
            "code": exc.code,
            "reason": str(exc),
            "trace_id": trace_id,
            **({"suggestion": "prepare_takedown"} if exc.code == "ALREADY_PUBLISHED" else {}),
        }
    except TimeoutError:
        # UNKNOWN: the write may or may not have landed. Resolve by
        # idempotency key through status; never retry blind.
        resolved = None
        if idempotency_key:
            try:
                resolved = await svc.control_lookup(
                    session, tenant_id=tenant_id, idempotency_key=idempotency_key
                )
            except Exception:  # noqa: BLE001 - lookup failure keeps UNKNOWN
                logger.warning("si.marketing.unknown_lookup_failed", exc_info=True)
        if resolved is not None:
            return resolved
        return {
            "action": action,
            "status": "unknown",
            "executed": None,
            "trace_id": trace_id,
            "idempotency_key": idempotency_key,
            "note": (
                "النتيجة مش مؤكدة بسبب مهلة؛ متعيدش التنفيذ، اسأل عن الحالة "
                "بمفتاح عدم التكرار الأول"
            ),
        }


async def _si_marketing(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    view: str = "status",
    target_ref: str | None = None,
    days: int = 30,
    context: dict | None = None,
) -> dict:
    from app.modules.ai.agents.sales_intelligence.permissions import require

    require("marketing:read", what="marketing")
    if _mode() == "off":
        return _unavailable()
    return await _call_control(
        session,
        tenant_id,
        action=_READ_ACTIONS[view],
        target_ref=target_ref,
        detail={"days": days},
    )


async def _si_marketing_control(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    action: str,
    target_ref: str | None = None,
    targets: list[str] | None = None,
    tab: str | None = None,
    goal: str | None = None,
    channel: str | None = None,
    product_id: str | None = None,
    note: str | None = None,
    reason: str | None = None,
    hours: int | None = None,
    new_scheduled_at: str | None = None,
    confirmation_hash: str | None = None,
    idempotency_key: str | None = None,
    context: dict | None = None,
) -> dict:
    from app.modules.ai.agents.sales_intelligence.permissions import require

    # The whole control surface is marketing:write, reads included: a
    # marketing:read holder gets si_marketing, never a tool whose next
    # call can mutate. Checked here again, not only at offer time.
    require("marketing:write", what="marketing control")
    if _mode() == "off":
        return _unavailable()
    detail = {
        key: value
        for key, value in {
            "targets": targets,
            "tab": tab,
            "goal": goal,
            "channel": channel,
            "product_id": product_id,
            "note": note,
            "reason": reason,
            "hours": hours,
            "new_scheduled_at": new_scheduled_at,
        }.items()
        if value is not None
    }
    # A confirmed execution derives its idempotency key from the
    # confirmation hash when the caller gave none: a model retry of the
    # same confirmed call replays the stored result, never re-executes.
    if idempotency_key is None and confirmation_hash:
        idempotency_key = f"mktg:{action}:{confirmation_hash[:32]}"
    from app.modules.ai.agents.sales_intelligence import permissions

    return await _call_control(
        session,
        tenant_id,
        action=action,
        target_ref=target_ref,
        detail=detail,
        confirmation_hash=confirmation_hash,
        idempotency_key=idempotency_key,
        # Server-bound human turn: a confirmed control executes only in a
        # later turn than the one its read-back was issued in.
        turn_id=permissions.turn_id(),
        require_human_turn=True,
    )

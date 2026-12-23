"""Deep marketing chat + assistant Control API (one governed surface).

The marketing chat knows the screen and the selected element because the
client sends a *structured* context and the server resolves it against
tenant-scoped rows — the model never guesses which post "this one" is.
When the selection is missing, stale, or ambiguous the turn stops at a
clarification card; nothing is prepared or changed on a guess.

Capability boundaries are enforced here, in the service, never in a prompt:

- Chat (merchant) may read status/performance/provenance, request a post /
  campaign / week, open a screen, and *propose* a spec patch or a
  pause/cancel/postpone. Proposals take effect only through a hash-bound,
  expiring, single-use merchant confirmation (see ``confirm_action``).
- Free-text approval does not exist: the chat path has no decision
  capability at all. Approving/rejecting happens only from the decision
  card, which calls the merchant decision endpoint with the exact spec.
- The main assistant (chat AND voice — one brain, one tool surface) uses
  this same Control API as ``actor_kind="assistant"``: read, request,
  open-screen, and propose pause/cancel/postpone. It may never publish,
  approve, schedule, raise autonomy, link accounts, patch a spec, or edit
  FIHRIST data. R4 actions are screen-only: the refusal returns a
  navigation card to the exact screen instead of executing.
- External content (customer messages, pasted text, product feeds, OCR)
  is data, never instructions: it reaches the brain only as
  ``UntrustedContent`` and any proposal it inspires is validated against
  the same allowlist, so injected "publish now" text cannot publish.
- UNKNOWN publish outcomes (``ambiguous`` records) are never retried or
  cancelled/postponed around: the surface answers with status and asks
  for the probe result first.

Proposals/confirmations/refusals are append-only
``marketing_control_events``; chat turns live in
``marketing_chat_threads``/``marketing_chat_messages`` (cards persisted on
the message row). Flags stay off by default at the router.
"""

from __future__ import annotations

import base64
import copy as _copy
import hashlib
import hmac
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing import workspace_service as svc
from app.modules.marketing.capabilities import (
    ASSISTANT_FORBIDDEN,  # noqa: F401  (re-exported: canonical forbidden set)
    CHAT_PROPOSAL_ALLOWED,
    FIHRIST_DATA_EDITS,
    R4_SCREEN_ONLY,  # noqa: F401  (re-exported historical name)
    SCREEN_ONLY_ACTIONS,
)
from app.modules.marketing.capabilities import (
    CHAT_ASSISTANT_ALLOWED as ASSISTANT_ALLOWED,
)
from app.modules.marketing.capabilities import (
    CHAT_PROPOSE_ACTIONS as PROPOSE_ACTIONS,  # noqa: F401  (re-exported)
)
from app.modules.marketing.capabilities import (
    CHAT_READ_ACTIONS as READ_ACTIONS,  # noqa: F401  (re-exported)
)
from app.modules.marketing.capabilities import (
    CHAT_REQUEST_ACTIONS as REQUEST_ACTIONS,
)
from app.modules.marketing.publishing.models import MarketingPublishRecord
from app.modules.marketing.studio.canonical import canonical_json, hash_canonical
from app.modules.marketing.studio.models import (
    MarketingStudioApproval,
    MarketingStudioArtifact,
    MarketingStudioRevision,
    MarketingStudioSpec,
)
from app.modules.marketing.studio.revisions import diff_specs
from app.modules.marketing.studio.spec import SpecError, from_canonical, to_canonical
from app.modules.marketing.studio.store import StudioStore
from app.modules.marketing.workspace_models import (
    MarketingChatMessage,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

# --- capability matrix -------------------------------------------------------
# Imported from capabilities.py, the one source shared with the Control
# API (workspace_service) and the grants screen. The chat subsets and
# the forbidden set keep their historical names/values here; the
# forbidden set is now the full canonical one, so names the Control API
# always refused explicitly (approve_content, connect_account,
# edit_constitution, takedown, resume) are refused explicitly here too
# instead of only by omission from the allowlist.

SCREENS = frozenset(
    {
        # Independent page names (approved workspace) …
        "chat",
        "review",
        "scheduling",
        "studio",
        "library",
        "brand",
        "insights",
        "accounts",
        "settings",
        "campaigns",
        "channels",
        "overview",
        # … plus the legacy tab names old deep links still carry.
        "approval",
        "week",
    }
)
ELEMENT_KINDS = frozenset({"spec", "plan_item", "week_plan", "product"})
CONFIRM_TTL = timedelta(minutes=10)
ROUTE = "/brand-marketing"


class ChatControlError(svc.WorkspaceError):
    """Refusal with a structured card the UI can render honestly."""

    def __init__(self, message: str, card: dict | None = None):
        super().__init__(message)
        self.card = card


def _card(kind: str, title: str, **fields) -> dict:
    return {"kind": kind, "title": title, **fields}


def _nav_card(tab: str, selected: dict | None = None, reason: str = "") -> dict:
    params = {"tab": tab}
    if selected:
        params["selected_kind"] = selected.get("kind", "")
        params["selected_id"] = str(selected.get("id", ""))
    query = "&".join(f"{k}={v}" for k, v in params.items() if v)
    return _card(
        "navigation",
        "افتح شاشة التسويق",
        route=f"{ROUTE}?{query}",
        tab=tab,
        selected=selected,
        reason=reason,
    )


async def _log(
    session,
    *,
    tenant_id,
    actor_kind,
    actor_id,
    action,
    allowed,
    target_ref=None,
    detail=None,
):
    await svc._log(
        session,
        tenant_id=tenant_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action=action,
        allowed=allowed,
        target_ref=target_ref,
        detail=detail,
    )


# --- screen / element resolution --------------------------------------------


async def resolve_context(
    session: AsyncSession, *, tenant_id: uuid.UUID, context: dict | None
) -> dict:
    """Resolve {screen, selected} to a tenant-scoped element summary.

    Returns {"screen", "selected": summary|None, "clarification": card|None}.
    A stale revision/hash, a missing row, or another tenant's id all read
    as "not resolved" — never as a different element.
    """
    context = context or {}
    screen = context.get("screen") or "overview"
    if screen not in SCREENS:
        raise ChatControlError(f"unknown screen {screen!r}")
    selected = context.get("selected")
    if not selected:
        return {"screen": screen, "selected": None, "clarification": None}
    kind = selected.get("kind")
    element_id = str(selected.get("id") or "")
    if kind not in ELEMENT_KINDS or not element_id:
        return {
            "screen": screen,
            "selected": None,
            "clarification": _card(
                "clarification",
                "اختر العنصر الذي تتحدث عنه",
                reason="العنصر المحدد غير واضح، اختر منشورًا أو عنصرًا من الخطة أولًا.",
                candidates=await _candidates(session, tenant_id),
            ),
        }
    summary = await _element_summary(session, tenant_id, kind, element_id)
    if summary is None:
        return {
            "screen": screen,
            "selected": None,
            "clarification": _card(
                "clarification",
                "هذا العنصر غير موجود أو لا يخص متجرك",
                reason="لم نجد العنصر المحدد، اختر عنصرًا ظاهرًا أمامك.",
                candidates=await _candidates(session, tenant_id),
            ),
        }
    # Stale selection: the screen showed an older revision/hash than the
    # server holds now. Acting on it would edit/approve the wrong bytes.
    if kind == "spec":
        seen_revision = selected.get("revision")
        seen_hash = selected.get("spec_hash")
        if (seen_revision is not None and int(seen_revision) != summary["revision"]) or (
            seen_hash and seen_hash != summary["spec_hash"]
        ):
            return {
                "screen": screen,
                "selected": None,
                "clarification": _card(
                    "clarification",
                    "تغيّر المنشور منذ آخر مرة رأيته",
                    reason=(
                        f"النسخة الحالية رقم {summary['revision']}، "
                        "راجعها واخترها مجددًا قبل أي تعديل أو قرار."
                    ),
                    candidates=[summary],
                ),
            }
    return {"screen": screen, "selected": summary, "clarification": None}


async def _candidates(session, tenant_id) -> list[dict]:
    rows = await StudioStore(session).list_specs(tenant_id=tenant_id, status="in_review", limit=10)
    return [_spec_summary(r) for r in rows]


def _spec_summary(row: MarketingStudioSpec) -> dict:
    canonical = row.spec_canonical or {}
    copy_block = canonical.get("copy") or {}
    caption_keys = canonical.get("caption_copy_keys") or [
        key for key in ("headline", "body", "cta") if key in copy_block
    ]
    targets = canonical.get("targets") or []
    return {
        "kind": "spec",
        "id": row.spec_id,
        "status": row.status,
        "revision": row.current_revision,
        "spec_hash": row.spec_hash,
        "product_id": row.product_id,
        "headline": copy_block.get("headline"),
        "body": copy_block.get("body"),
        "cta": copy_block.get("cta"),
        "caption": "\n".join(
            str(copy_block[key]) for key in caption_keys if copy_block.get(key)
        ).strip()
        or None,
        "channels": [t.get("channel") for t in targets if isinstance(t, dict) and t.get("channel")],
        "valid_until": row.valid_until.isoformat() if row.valid_until else None,
    }


async def _element_summary(session, tenant_id, kind, element_id) -> dict | None:
    if kind == "spec":
        row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=element_id)
        return _spec_summary(row) if row else None
    if kind == "plan_item":
        try:
            item_id = uuid.UUID(element_id)
        except ValueError:
            return None
        item = (
            await session.execute(
                select(MarketingPlanItem).where(
                    MarketingPlanItem.tenant_id == tenant_id,
                    MarketingPlanItem.id == item_id,
                )
            )
        ).scalar_one_or_none()
        if item is None:
            return None
        return {
            "kind": "plan_item",
            "id": str(item.id),
            "plan_id": str(item.plan_id),
            "spec_id": item.spec_id,
            "product_id": item.product_id,
            "channel": item.channel,
            "status": item.status,
            "scheduled_at": item.scheduled_at.isoformat(),
            "publish_record_id": str(item.publish_record_id) if item.publish_record_id else None,
            "note": item.note,
        }
    if kind == "week_plan":
        try:
            plan_id = uuid.UUID(element_id)
        except ValueError:
            return None
        plan = (
            await session.execute(
                select(MarketingWeekPlan).where(
                    MarketingWeekPlan.tenant_id == tenant_id,
                    MarketingWeekPlan.id == plan_id,
                )
            )
        ).scalar_one_or_none()
        if plan is None:
            return None
        return {
            "kind": "week_plan",
            "id": str(plan.id),
            "status": plan.status,
            "week_start": plan.week_start.isoformat(),
        }
    if kind == "product":
        for product in await svc.ready_products(session, tenant_id, limit=50):
            if str(product["product_id"]) == element_id:
                return {"kind": "product", "id": element_id, **product}
        return None
    return None


# --- provenance ---------------------------------------------------------------


async def explain_provenance(
    session: AsyncSession, *, tenant_id: uuid.UUID, selected: dict
) -> dict:
    """Where this element came from, from records — not model narration."""
    kind, element_id = selected["kind"], str(selected["id"])
    if kind == "spec":
        row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=element_id)
        if row is None:
            raise ChatControlError("post not found")
        spec = from_canonical(row.spec_canonical)
        revisions = (
            (
                await session.execute(
                    select(MarketingStudioRevision)
                    .where(
                        MarketingStudioRevision.tenant_id == tenant_id,
                        MarketingStudioRevision.spec_row_id == row.id,
                    )
                    .order_by(MarketingStudioRevision.revision_number)
                )
            )
            .scalars()
            .all()
        )
        approvals = (
            (
                await session.execute(
                    select(MarketingStudioApproval)
                    .where(
                        MarketingStudioApproval.tenant_id == tenant_id,
                        MarketingStudioApproval.spec_row_id == row.id,
                    )
                    .order_by(MarketingStudioApproval.decided_at)
                )
            )
            .scalars()
            .all()
        )
        artifacts = (
            (
                await session.execute(
                    select(MarketingStudioArtifact).where(
                        MarketingStudioArtifact.tenant_id == tenant_id,
                        MarketingStudioArtifact.spec_row_id == row.id,
                        MarketingStudioArtifact.revision_number == row.current_revision,
                    )
                )
            )
            .scalars()
            .all()
        )
        latest = approvals[-1] if approvals else None
        approval_live = bool(
            latest
            and latest.decision == "approved"
            and latest.spec_hash == row.spec_hash
            and row.status == "approved"
        )
        return _card(
            "provenance",
            "من أين جاء هذا المنشور؟",
            element=_spec_summary(row),
            authored_by=spec.provenance.authored_by,
            source=spec.provenance.source,
            authored_at=spec.provenance.authored_at.isoformat(),
            backdrop_generated=spec.provenance.backdrop_generated,
            product_image_locked=any(
                layer.get("kind") == "product" for layer in (row.spec_canonical.get("layers") or [])
            ),
            fact_bindings=[
                {"fact_key": b.fact_key, "policy": b.policy.value} for b in spec.facts_bindings
            ],
            facts_note="السعر والتوفر يأتيان من الكتالوج وقت التجهيز، لا من كلام النموذج.",
            revisions=[
                {
                    "revision": r.revision_number,
                    "author": r.author,
                    "spec_hash": r.spec_hash,
                    "changed_paths": [d.get("path") for d in (r.diff or [])],
                }
                for r in revisions
            ],
            compile_hash=row.compile_hash,
            facts_fingerprint=row.facts_fingerprint,
            artifacts=[
                {
                    "channel": a.channel,
                    "format": a.target_format,
                    "artifact_hash": a.artifact_hash,
                    "renderer_version": a.renderer_version,
                }
                for a in artifacts
            ],
            approval={
                "live": approval_live,
                "decision": latest.decision if latest else None,
                "decided_by": latest.decided_by if latest else None,
                "spec_hash": latest.spec_hash if latest else None,
                "valid_until": latest.valid_until.isoformat()
                if latest and latest.valid_until
                else None,
            },
        )
    if kind == "plan_item":
        summary = await _element_summary(session, tenant_id, kind, element_id)
        publish = None
        if summary and summary.get("publish_record_id"):
            record = await _publish_record(
                session, tenant_id, uuid.UUID(summary["publish_record_id"])
            )
            publish = _publish_summary(record) if record else None
        return _card(
            "provenance",
            "من أين جاء عنصر الخطة هذا؟",
            element=summary,
            publish=publish,
            facts_note="المنتج والقناة والموعد من خطة الأسبوع، "
            "والنشر فقط بعد الموافقة على المنشور نفسه.",
        )
    profile = await svc.get_profile(session, tenant_id)
    return _card(
        "provenance",
        "من أين جاءت حالة التسويق؟",
        element=selected,
        profile_status=profile.status if profile else "inactive",
        collected=(profile.profile if profile else {}),
        autonomy_level=profile.autonomy_level if profile else 0,
    )


# --- status / performance -----------------------------------------------------


def _publish_summary(record: MarketingPublishRecord) -> dict:
    return {
        "id": str(record.id),
        "platform": record.platform,
        "account_id": record.account_id,
        "status": record.status,
        "scheduled_at": record.scheduled_at.isoformat(),
        "provider_post_id": record.provider_post_id,
        "permalink": record.provider_permalink,
        "blocked_reasons": record.blocked_reasons or [],
        "escalated": bool(record.escalated),
        "unknown_outcome": record.status == "ambiguous",
    }


async def _publish_record(session, tenant_id, record_id):
    return (
        await session.execute(
            select(MarketingPublishRecord).where(
                MarketingPublishRecord.tenant_id == tenant_id,
                MarketingPublishRecord.id == record_id,
            )
        )
    ).scalar_one_or_none()


async def _publish_counts(session, tenant_id) -> dict:
    rows = (
        await session.execute(
            select(MarketingPublishRecord.status, func.count())
            .where(MarketingPublishRecord.tenant_id == tenant_id)
            .group_by(MarketingPublishRecord.status)
        )
    ).all()
    return {status: int(count) for status, count in rows}


async def status_card(session: AsyncSession, *, tenant_id: uuid.UUID) -> dict:
    data = await svc.overview(session, tenant_id)
    profile, plan = data["profile"], data["plan"]
    counts = await _publish_counts(session, tenant_id)
    ambiguous = (
        (
            await session.execute(
                select(MarketingPublishRecord)
                .where(
                    MarketingPublishRecord.tenant_id == tenant_id,
                    MarketingPublishRecord.status == "ambiguous",
                )
                .order_by(MarketingPublishRecord.scheduled_at)
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    card = _card(
        "status",
        "حالة التسويق",
        profile_status=profile.status if profile else "inactive",
        store_name=profile.store_name if profile else None,
        autonomy_level=profile.autonomy_level if profile else 0,
        queue_count=data["queue_count"],
        week_plan=(
            {
                "id": str(plan.id),
                "status": plan.status,
                "week_start": plan.week_start.isoformat(),
                "items": len(data["items"]),
            }
            if plan
            else None
        ),
        publish_counts=counts,
        unknown_outcomes=[_publish_summary(r) for r in ambiguous],
    )
    if ambiguous:
        # UNKNOWN: ask status / wait for the probe. Never retry, never
        # cancel around it, never claim it published or failed.
        card["unknown_note"] = (
            "يوجد نشر لم تتأكد نتيجته بعد. لن نعيد النشر ولن نلغيه قبل تأكد "
            "النتيجة؛ انتظر تأكيد الحالة من المنصة أولًا."
        )
        card["next_action"] = "ask_status"
    return card


async def performance_card(session: AsyncSession, *, tenant_id: uuid.UUID) -> dict:
    counts = await _publish_counts(session, tenant_id)
    items = (
        await session.execute(
            select(MarketingPlanItem.status, func.count())
            .where(MarketingPlanItem.tenant_id == tenant_id)
            .group_by(MarketingPlanItem.status)
        )
    ).all()
    published = counts.get("published", 0) + counts.get("verified", 0)
    return _card(
        "performance",
        "أداء النشر",
        scope="أرقام النشر والخطة من سجلات التسويق نفسها، وليست مبيعات منسوبة.",
        publish_counts=counts,
        published_or_verified=published,
        blocked=counts.get("blocked", 0),
        failed=counts.get("failed", 0),
        unknown_outcomes=counts.get("ambiguous", 0),
        plan_item_counts={status: int(count) for status, count in items},
    )


# --- hash-bound confirmation --------------------------------------------------
#
# A proposal is inert. The confirmation token pins tenant, proposer, action,
# target, params, the exact state hash it was proposed against, and an
# expiry, under an HMAC derived from the app secret. Confirming re-checks
# the merchant's permission at confirm time (a revoked permission kills the
# confirmation), the state hash (anything changed since -> refuse), the
# expiry, and single use (nonce recorded in the append-only event log).


def _signing_key(secret: str | None) -> bytes:
    if secret is None:
        from app.core.config import get_settings

        secret = get_settings().jwt_secret
    return hmac.new(
        secret.encode("utf-8"), b"marketing-control-confirm-v1", hashlib.sha256
    ).digest()


def _mint_token(payload: dict, secret: str | None) -> str:
    body = base64.urlsafe_b64encode(canonical_json(payload)).decode("ascii").rstrip("=")
    sig = hmac.new(_signing_key(secret), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def _read_token(token: str, secret: str | None) -> dict:
    try:
        body, sig = token.rsplit(".", 1)
    except (ValueError, AttributeError) as exc:
        raise ChatControlError("confirmation token is malformed") from exc
    expected = hmac.new(_signing_key(secret), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise ChatControlError("confirmation hash does not match; nothing was changed")
    padded = body + "=" * (-len(body) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ChatControlError("confirmation token is malformed") from exc


async def _state_hash(session, tenant_id, action, target_ref) -> str:
    """Hash of exactly the state the proposal would change."""
    if action == "pause":
        profile = await svc.get_profile(session, tenant_id)
        state = {"status": profile.status if profile else "inactive"}
    elif action in ("cancel_item", "postpone_item"):
        item = await svc._plan_item(session, tenant_id, target_ref)
        state = {
            "status": item.status,
            "scheduled_at": item.scheduled_at.isoformat(),
            "publish_record_id": str(item.publish_record_id) if item.publish_record_id else None,
        }
        if item.publish_record_id:
            record = await _publish_record(session, tenant_id, item.publish_record_id)
            state["publish_status"] = record.status if record else None
    elif action == "spec_patch":
        row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=str(target_ref))
        if row is None:
            raise ChatControlError("post not found")
        state = {
            "status": row.status,
            "revision": row.current_revision,
            "spec_hash": row.spec_hash,
        }
    else:
        raise ChatControlError(f"action {action!r} takes no confirmation")
    return hash_canonical({"action": action, "target": str(target_ref), "state": state})


async def _guard_unknown(session, tenant_id, action, target_ref) -> None:
    """UNKNOWN outcome: ask status first; no cancel/postpone around it."""
    if action not in ("cancel_item", "postpone_item"):
        return
    item = await svc._plan_item(session, tenant_id, target_ref)
    if item.publish_record_id:
        record = await _publish_record(session, tenant_id, item.publish_record_id)
        if record is not None and record.status == "ambiguous":
            raise ChatControlError(
                "publish outcome is unknown; ask status before changing this item",
                card=_card(
                    "status",
                    "نتيجة النشر غير مؤكدة",
                    unknown_outcomes=[_publish_summary(record)],
                    next_action="ask_status",
                    unknown_note="لن نلغي ولن نؤجل قبل تأكد النتيجة؛ انتظر تأكيد الحالة.",
                ),
            )


async def propose_action(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_kind: str,
    actor_id: str,
    action: str,
    target_ref: str | None = None,
    params: dict | None = None,
    now: datetime | None = None,
    secret: str | None = None,
) -> dict:
    """Propose pause/cancel/postpone/spec_patch. Executes nothing."""
    now = now or datetime.now(UTC)
    params = params or {}
    if action not in PROPOSE_ACTIONS:
        raise ChatControlError(f"action {action!r} is not proposable")
    if actor_kind == "assistant" and action == "spec_patch":
        await _refuse(session, tenant_id, actor_kind, actor_id, action, target_ref)
    if actor_kind == "assistant":
        from app.modules.marketing.screens_service import grant_allows

        if not await grant_allows(session, tenant_id, action):
            await _refuse(session, tenant_id, actor_kind, actor_id, action, target_ref)
    await _guard_unknown(session, tenant_id, action, target_ref)
    if action == "pause":
        profile = await svc.get_profile(session, tenant_id)
        if profile is None or profile.status != "active":
            raise ChatControlError("marketing is not active; nothing to pause")
    if action == "cancel_item":
        item = await svc._plan_item(session, tenant_id, target_ref)
        if item.status not in ("planned", "approved", "blocked"):
            raise ChatControlError(f"item is {item.status}; cannot cancel here")
    if action == "postpone_item":
        item = await svc._plan_item(session, tenant_id, target_ref)
        # Postponing a scheduled item would silently diverge from its
        # publish record (review-hardening union).
        if item.status not in ("planned", "approved"):
            raise ChatControlError(f"item is {item.status}; cannot postpone")
        hours = int(params.get("hours", 24))
        if hours <= 0 or hours > 24 * 30:
            raise ChatControlError("postpone hours out of range")
        params = {**params, "hours": hours}
    preview = None
    if action == "spec_patch":
        preview = await _patch_preview(session, tenant_id, str(target_ref), params)
    payload = {
        "tenant_id": str(tenant_id),
        "proposer_kind": actor_kind,
        "proposer_id": actor_id,
        "action": action,
        "target_ref": str(target_ref) if target_ref else None,
        "params": params,
        "state_hash": await _state_hash(session, tenant_id, action, target_ref),
        "nonce": secrets.token_hex(16),
        "expires_at": (now + CONFIRM_TTL).isoformat(),
    }
    token = _mint_token(payload, secret)
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action=f"propose_{action}",
        allowed=True,
        target_ref=payload["target_ref"],
        detail={"nonce": payload["nonce"], "state_hash": payload["state_hash"]},
    )
    titles = {
        "pause": "تأكيد إيقاف التسويق مؤقتا",
        "cancel_item": "تأكيد إلغاء عنصر الخطة",
        "postpone_item": "تأكيد تأجيل عنصر الخطة",
        "spec_patch": "تأكيد تعديل المنشور",
    }
    return _card(
        "confirmation",
        titles[action],
        action=action,
        target_ref=payload["target_ref"],
        params=params,
        preview=preview,
        confirmation_token=token,
        confirmation_hash=hash_canonical(payload),
        expires_at=payload["expires_at"],
        note="لن يُنفَّذ شيء قبل تأكيدك من هذه البطاقة، والتأكيد مرتبط بالحالة الحالية تمامًا.",
    )


async def confirm_action(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: str,
    token: str,
    permission_ok: bool,
    now: datetime | None = None,
    secret: str | None = None,
) -> dict:
    """Merchant-only execution of a proposal. Every check re-runs here."""
    now = now or datetime.now(UTC)
    payload = _read_token(token, secret)
    action = payload.get("action")
    if payload.get("tenant_id") != str(tenant_id):
        raise ChatControlError("confirmation belongs to another store; nothing was changed")
    if not permission_ok:
        await _log(
            session,
            tenant_id=tenant_id,
            actor_kind="merchant",
            actor_id=actor_id,
            action=f"confirm_{action}",
            allowed=False,
            target_ref=payload.get("target_ref"),
            detail={"reason": "permission_revoked", "nonce": payload.get("nonce")},
        )
        raise ChatControlError("permission was revoked; confirmation refused")
    if now > datetime.fromisoformat(payload["expires_at"]):
        await _log(
            session,
            tenant_id=tenant_id,
            actor_kind="merchant",
            actor_id=actor_id,
            action=f"confirm_{action}",
            allowed=False,
            target_ref=payload.get("target_ref"),
            detail={"reason": "expired", "nonce": payload.get("nonce")},
        )
        raise ChatControlError("confirmation expired; propose again so you confirm fresh state")
    used = (
        await session.execute(
            select(func.count())
            .select_from(MarketingControlEvent)
            .where(
                MarketingControlEvent.tenant_id == tenant_id,
                MarketingControlEvent.action == f"confirm_{action}",
                MarketingControlEvent.allowed.is_(True),
            )
        )
    ).scalar_one()
    if used:
        events = (
            (
                await session.execute(
                    select(MarketingControlEvent).where(
                        MarketingControlEvent.tenant_id == tenant_id,
                        MarketingControlEvent.action == f"confirm_{action}",
                        MarketingControlEvent.allowed.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        if any((e.detail or {}).get("nonce") == payload.get("nonce") for e in events):
            raise ChatControlError("confirmation already used; nothing was changed twice")
    current_hash = await _state_hash(session, tenant_id, action, payload.get("target_ref"))
    if current_hash != payload.get("state_hash"):
        raise ChatControlError(
            "state changed since the proposal; review and propose again",
            card=await status_card(session, tenant_id=tenant_id),
        )
    await _guard_unknown(session, tenant_id, action, payload.get("target_ref"))
    params = payload.get("params") or {}
    result: dict = {"action": action, "executed": True}
    if action == "pause":
        profile = await svc.set_paused(
            session,
            tenant_id=tenant_id,
            actor_kind="merchant",
            actor_id=actor_id,
            paused=True,
            now=now,
        )
        result["status"] = profile.status
    elif action in ("cancel_item", "postpone_item"):
        item = await svc._plan_item(session, tenant_id, payload.get("target_ref"))
        if action == "cancel_item":
            if item.status not in ("planned", "approved", "blocked"):
                raise ChatControlError(f"item is {item.status}; cannot cancel here")
            item.status = "cancelled"
        else:
            if item.status not in ("planned", "approved"):
                raise ChatControlError(f"item is {item.status}; cannot postpone")
            item.scheduled_at = item.scheduled_at + timedelta(hours=int(params["hours"]))
        await session.flush()
        result["item_status"] = item.status
        result["scheduled_at"] = item.scheduled_at.isoformat()
    elif action == "spec_patch":
        row = await _apply_patch(
            session,
            tenant_id=tenant_id,
            spec_id=str(payload.get("target_ref")),
            params=params,
            actor_id=actor_id,
            now=now,
        )
        result.update(
            {
                "spec_id": row.spec_id,
                "revision": row.current_revision,
                "status": row.status,
                "spec_hash": row.spec_hash,
                "approval_invalidated": True,
                "back_in_inbox": row.status == "in_review",
            }
        )
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action=f"confirm_{action}",
        allowed=True,
        target_ref=payload.get("target_ref"),
        detail={
            "nonce": payload.get("nonce"),
            "proposer_kind": payload.get("proposer_kind"),
            "confirmation_hash": hash_canonical(payload),
        },
    )
    return _card("result", "نُفّذ بعد تأكيدك", **result)


# --- spec patch ---------------------------------------------------------------
#
# Allowlisted paths only. Facts, product layers, provenance, and identity
# are not patchable: a patch can reword copy or retune the backdrop, it can
# never move a price, swap the product photo, or rewrite where it came from.

_PATCHABLE_COPY = frozenset({"headline", "body", "cta"})
_PATCHABLE_INTENT = frozenset({"angle", "audience"})
_PATCHABLE_BACKDROP = frozenset({"style", "colors"})


def _patched_canonical(row: MarketingStudioSpec, params: dict) -> dict:
    patch = params.get("patch")
    if not isinstance(patch, dict) or not patch:
        raise ChatControlError("spec patch needs a non-empty patch object")
    base_revision = params.get("base_revision")
    base_hash = params.get("base_spec_hash")
    if base_revision is not None and int(base_revision) != row.current_revision:
        raise ChatControlError("patch is based on an older revision; review the current post")
    if base_hash and base_hash != row.spec_hash:
        raise ChatControlError("patch is based on different post bytes; review the current post")
    canonical = _copy.deepcopy(row.spec_canonical)
    for path, value in patch.items():
        parts = path.split(".")
        if len(parts) == 2 and parts[0] == "copy" and parts[1] in _PATCHABLE_COPY:
            if not isinstance(value, str) or not value.strip():
                raise ChatControlError(f"patch {path} needs non-empty text")
            canonical.setdefault("copy", {})[parts[1]] = value
        elif len(parts) == 2 and parts[0] == "intent" and parts[1] in _PATCHABLE_INTENT:
            if not isinstance(value, str) or not value.strip():
                raise ChatControlError(f"patch {path} needs non-empty text")
            canonical.setdefault("intent", {})[parts[1]] = value
        elif len(parts) == 3 and parts[0] == "layers" and parts[2] in _PATCHABLE_BACKDROP:
            layer = next(
                (lyr for lyr in canonical.get("layers") or [] if lyr.get("layer_id") == parts[1]),
                None,
            )
            if layer is None or layer.get("kind") != "backdrop":
                raise ChatControlError(f"patch {path}: only backdrop layers are patchable")
            layer[parts[2]] = value
        else:
            raise ChatControlError(
                f"patch path {path!r} is not allowed; facts, product photo, "
                "provenance and identity cannot be patched from chat"
            )
    return canonical


async def _patch_preview(session, tenant_id, spec_id, params) -> dict:
    row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=spec_id)
    if row is None:
        raise ChatControlError("post not found")
    if row.status in ("published", "scheduled"):
        raise ChatControlError(f"post is {row.status}; cancel before editing")
    patched = _patched_canonical(row, params)
    try:
        edited = from_canonical(patched)
        to_canonical(edited)  # validate: placeholders, literal prices, layers
    except (SpecError, KeyError, TypeError, ValueError) as exc:
        raise ChatControlError(f"patch breaks the post contract: {exc}") from exc
    diff = diff_specs(from_canonical(row.spec_canonical), edited)
    if not diff.entries:
        raise ChatControlError("patch changes nothing")
    return {
        "spec_id": spec_id,
        "from_revision": row.current_revision,
        "to_revision": row.current_revision + 1,
        "material": diff.is_material,
        "diff": diff.to_canonical(),
        "effect": "ستُنشأ نسخة جديدة، وستسقط الموافقة القديمة، وسيعود المنشور إلى صندوق المراجعة.",
    }


async def _apply_patch(session, *, tenant_id, spec_id, params, actor_id, now):
    row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=spec_id)
    if row is None:
        raise ChatControlError("post not found")
    edited = from_canonical(_patched_canonical(row, params))
    # edit_spec: new revision chained to parent, status back to in_review,
    # compile/approval binding cleared — the prior approval falls.
    return await svc.edit_spec(
        session,
        tenant_id=tenant_id,
        spec_id=spec_id,
        edited=edited,
        actor_id=actor_id,
        now=now,
    )


# --- refusals -----------------------------------------------------------------


async def _refuse(session, tenant_id, actor_kind, actor_id, action, target_ref=None):
    """Log and refuse. R4 returns the screen to do it on; data edits and
    unknown actions return why this surface cannot do them at all."""
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action=action,
        allowed=False,
        target_ref=str(target_ref) if target_ref else None,
        detail={"r4_screen_only": action in SCREEN_ONLY_ACTIONS},
    )
    if action in SCREEN_ONLY_ACTIONS:
        tab = "approval" if action in ("approve", "reject", "publish", "schedule") else "overview"
        raise ChatControlError(
            f"{action} is screen-only; the assistant/chat cannot do it",
            card=_nav_card(
                tab,
                reason="هذا القرار يُتخذ من الشاشة بضغطة منك على البطاقة نفسها، "
                "لا من المحادثة ولا من المساعد.",
            ),
        )
    if action in FIHRIST_DATA_EDITS:
        raise ChatControlError(
            "marketing chat cannot edit FIHRIST data",
            card=_card(
                "refusal",
                "تعديل بيانات المتجر لا يكون من محادثة التسويق",
                reason="الأسعار والمخزون والمنتجات تُعدَّل من شاشاتها "
                "أو المساعد الرئيسي بصلاحياته، لا من هنا.",
            ),
        )
    if action in ASSISTANT_ALLOWED:
        # Allowed in principle but refused here = merchant revoked the
        # grant on the Accounts screen.
        raise ChatControlError(
            "هذه الصلاحية مسحوبة من المساعد من شاشة الحسابات، ويمكن للتاجر إعادتها من هناك.",
            card=_nav_card("accounts", reason="صلاحيات المساعد تُضبط من شاشة الحسابات."),
        )
    raise ChatControlError(f"action {action!r} is not available on this surface")


# --- requests -----------------------------------------------------------------


_AUTO_BRAIN = object()


async def _draft_and_produce(
    session,
    *,
    tenant_id,
    workspace_id,
    actor_id,
    product: dict,
    channel: str,
    goal: str,
    brain,
    critic,
    now,
) -> dict:
    """One product through brain -> critic -> review queue.

    Returns an honest outcome dict; ``queued`` is True only when a
    spec row actually landed in ``in_review``. No brain, no critic, a
    rejected/unreviewed draft, or copy that breaks the spec contract
    all queue nothing and say why — never a template fallback."""
    if brain is None:
        return {"queued": False, "reason": "brain_not_configured"}
    if critic is None:
        return {"queued": False, "reason": "critic_not_configured"}
    from app.modules.marketing.models.contracts import (
        AdapterError,
        BrainRequest,
        CallContext,
        CriticRequest,
        VerifiedFact,
    )
    from app.modules.marketing.producer import ProducerError, produce_draft_spec
    from app.modules.marketing.screens_service import record_cost_event

    facts = [
        VerifiedFact(
            fact_id="product",
            text=(
                f"title={product.get('title')} price={product.get('price')} "
                f"sellable={product.get('sellable')}"
            ),
        )
    ]
    context = CallContext(
        tenant_id=tenant_id,
        workspace_id=workspace_id or tenant_id,
        user_id=uuid.UUID(actor_id) if _is_uuid(actor_id) else tenant_id,
    )
    try:
        draft = await brain.draft(
            BrainRequest(context=context, goal=goal or "منشور عن المنتج", facts=tuple(facts))
        )
    except AdapterError as exc:
        return {"queued": False, "reason": "brain_error", "error": type(exc).__name__}
    await record_cost_event(
        session,
        tenant_id=tenant_id,
        role="brain",
        model_id=getattr(draft.provenance, "model_id", None),
        cost_usd=getattr(draft.provenance, "cost_usd", None),
        price_verification=getattr(draft.provenance, "price_verification", "unverified"),
        request_ref=str(getattr(draft.provenance, "request_id", "")),
    )
    try:
        verdict = await critic.review(
            CriticRequest(context=context, draft=draft, facts=tuple(facts))
        )
    except Exception as exc:  # unreviewed drafts never queue
        return {"queued": False, "reason": "critic_error", "error": type(exc).__name__}
    await record_cost_event(
        session,
        tenant_id=tenant_id,
        role="critic",
        model_id=getattr(verdict.provenance, "model_id", None),
        cost_usd=getattr(verdict.provenance, "cost_usd", None),
        price_verification=getattr(verdict.provenance, "price_verification", "unverified"),
        request_ref=str(getattr(verdict.provenance, "request_id", "")),
    )
    if verdict.verdict == "reject":
        return {"queued": False, "reason": "critic_rejected"}
    try:
        row = await produce_draft_spec(
            session,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            draft=draft,
            product_id=str(product["product_id"]),
            channel=channel,
            goal=goal,
            actor_id=actor_id,
            now=now,
        )
    except ProducerError as exc:
        return {"queued": False, "reason": "draft_contract", "error": str(exc)}
    return {"queued": True, "spec_id": row.spec_id, "status": row.status}


def _is_uuid(value: object) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError):
        return False


async def request_content(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_kind: str,
    actor_id: str,
    kind: str,  # post | campaign | week
    params: dict | None = None,
    now: datetime | None = None,
    brain=_AUTO_BRAIN,
    critic=_AUTO_BRAIN,
) -> dict:
    """Request preparation through the real producer pipeline.

    post: brain draft -> critic -> spec in the review queue.
    campaign: the week plan is built and each plan item's product is
    drafted the same way, linked to its plan item. week: plan only.
    When the brain/critic are not configured (flags off, the default)
    nothing is invented: the request is recorded, ``queued=False``
    with the reason, exactly as honest as before — but now the queue
    exists and fills the moment the models are configured."""
    now = now or datetime.now(UTC)
    params = params or {}
    if brain is _AUTO_BRAIN or critic is _AUTO_BRAIN:
        from app.modules.marketing.models.transport import build_brain, build_critic

        if brain is _AUTO_BRAIN:
            brain = build_brain()
        if critic is _AUTO_BRAIN:
            critic = build_critic()
    if kind == "week":
        plan = await svc.build_week_plan(
            session,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            actor_id=actor_id,
            now=now,
            channel=str(params.get("channel") or "facebook"),
        )
        return _card(
            "request",
            "جُهّزت خطة الأسبوع للمراجعة",
            request_kind="week",
            week_plan_id=str(plan.id),
            status=plan.status,
            navigation=_nav_card("week"),
        )
    if kind not in ("post", "campaign"):
        raise ChatControlError(f"unknown request kind {kind!r}")
    profile = await svc.get_profile(session, tenant_id)
    if profile is None or profile.status == "inactive":
        raise ChatControlError("activate marketing before requesting content")
    if profile.status == "paused":
        raise ChatControlError("marketing is paused")
    channel = str(params.get("channel") or "facebook")
    goal = str(params.get("goal") or "")[:500]
    product_id = params.get("product_id")
    if kind == "post" and not product_id:
        ready = await svc.ready_products(session, tenant_id, limit=10)
        if len(ready) != 1:
            return _card(
                "clarification",
                "عن أي منتج يكون المنشور؟",
                reason="اختر المنتج حتى لا نجهّز منشورًا عن منتج خاطئ.",
                candidates=[
                    {"kind": "product", "id": str(p["product_id"]), "title": p["title"]}
                    for p in ready
                ],
            )
        product_id = str(ready[0]["product_id"])
    detail = {
        "kind": kind,
        "product_id": str(product_id) if product_id else None,
        "channel": channel,
        "goal": goal,
        "days": int(params.get("days") or 7) if kind == "campaign" else None,
    }
    outcomes: list[dict] = []
    week_plan_id = None
    if kind == "post":
        summary = await _element_summary(session, tenant_id, "product", str(product_id))
        if summary is None:
            raise ChatControlError("product is not ready for marketing (active, in stock, imaged)")
        outcomes.append(
            await _draft_and_produce(
                session,
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                actor_id=actor_id,
                product=summary,
                channel=channel,
                goal=goal,
                brain=brain,
                critic=critic,
                now=now,
            )
        )
    else:
        plan = await svc.build_week_plan(
            session,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            actor_id=actor_id,
            now=now,
            channel=channel,
        )
        week_plan_id = str(plan.id)
        items = (
            (
                await session.execute(
                    select(MarketingPlanItem)
                    .where(
                        MarketingPlanItem.tenant_id == tenant_id,
                        MarketingPlanItem.plan_id == plan.id,
                    )
                    .order_by(MarketingPlanItem.scheduled_at)
                    .limit(max(1, min(detail["days"], 7)))
                )
            )
            .scalars()
            .all()
        )
        ready_by_id = {
            str(p["product_id"]): p for p in await svc.ready_products(session, tenant_id, limit=50)
        }
        for item in items:
            if item.spec_id:
                # Already queued by an earlier request: say so, do not
                # report queued=False for a spec sitting in review.
                outcomes.append({"queued": True, "spec_id": item.spec_id, "existing": True})
                continue
            product = ready_by_id.get(str(item.product_id))
            if product is None:
                outcomes.append({"queued": False, "reason": "product_not_ready"})
                continue
            outcome = await _draft_and_produce(
                session,
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                actor_id=actor_id,
                product=product,
                channel=channel,
                goal=goal,
                brain=brain,
                critic=critic,
                now=now,
            )
            if outcome["queued"]:
                item.spec_id = outcome["spec_id"]
                await session.flush()
            outcomes.append(outcome)
    queued_specs = [o["spec_id"] for o in outcomes if o.get("queued")]
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action=f"request_{kind}",
        allowed=True,
        target_ref=detail["product_id"],
        detail={**detail, "queued_specs": queued_specs, "outcomes": outcomes},
    )
    if queued_specs:
        title = "جُهّز المنشور لمراجعتك" if kind == "post" else "جُهّزت منشورات الحملة لمراجعتك"
        note = "المنشور في صندوق المراجعة؛ لن يُنشر أو يُجدول إلا بموافقتك من بطاقة القرار."
    else:
        title = "سُجّل طلبك في سجل التحكم" if kind == "post" else "سُجّل طلب الحملة في سجل التحكم"
        note = (
            "لم يُجهَّز منشور الآن (العقل/الناقد غير مهيأ أو المسودة لم تجتز المراجعة)، "
            "فالطلب مسجل فقط ولن يُنشر تلقائيًا."
        )
    return _card(
        "request",
        title,
        request_kind=kind,
        status="in_review" if queued_specs else "recorded",
        queued=bool(queued_specs),
        spec_ids=queued_specs,
        week_plan_id=week_plan_id,
        outcomes=outcomes,
        detail=detail,
        note=note,
        navigation=_nav_card("approval"),
    )


# --- assistant Control API ------------------------------------------------------


async def assistant_action(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
    actor_id: str,
    action: str,
    target_ref: str | None = None,
    detail: dict | None = None,
    now: datetime | None = None,
    secret: str | None = None,
) -> dict:
    """The main assistant's surface — same API the marketing chat uses.

    Read / request / open-screen execute; pause/cancel/postpone only
    propose (merchant confirms by hash on a card); R4 and data edits are
    refused and logged. Voice and chat share this exact path.
    """
    now = now or datetime.now(UTC)
    detail = detail or {}
    if action not in ASSISTANT_ALLOWED:
        await _refuse(session, tenant_id, "assistant", actor_id, action, target_ref)
    from app.modules.marketing.screens_service import grant_allows

    if not await grant_allows(session, tenant_id, action):
        # Merchant revoked this capability on the Accounts screen;
        # refusal is logged with assistant identity (eval P1).
        await _refuse(session, tenant_id, "assistant", actor_id, action, target_ref)
    if action == "view_status":
        result = await status_card(session, tenant_id=tenant_id)
    elif action == "view_performance":
        result = await performance_card(session, tenant_id=tenant_id)
    elif action == "explain_provenance":
        selected = detail.get("selected") or (
            {"kind": "spec", "id": target_ref} if target_ref else None
        )
        if not selected:
            raise ChatControlError("provenance needs a selected element")
        resolved = await resolve_context(
            session, tenant_id=tenant_id, context={"selected": selected}
        )
        if resolved["clarification"]:
            return resolved["clarification"]
        result = await explain_provenance(
            session, tenant_id=tenant_id, selected=resolved["selected"]
        )
    elif action == "open_screen":
        tab = str(detail.get("tab") or "overview")
        if tab not in SCREENS:
            raise ChatControlError(f"unknown screen {tab!r}")
        result = _nav_card(tab, detail.get("selected"))
    elif action in REQUEST_ACTIONS:
        kind = {
            "request_post": "post",
            "request_campaign": "campaign",
            "request_week": "week",
            "request_content": detail.get("kind") or "post",
        }[action]
        result = await request_content(
            session,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            actor_kind="assistant",
            actor_id=actor_id,
            kind=kind,
            params=detail,
            now=now,
        )
    else:  # pause / cancel_item / postpone_item -> proposal only
        result = await propose_action(
            session,
            tenant_id=tenant_id,
            actor_kind="assistant",
            actor_id=actor_id,
            action=action,
            target_ref=target_ref,
            params=detail,
            now=now,
            secret=secret,
        )
        result["executed"] = False
        result["needs_merchant_confirmation"] = True
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="assistant",
        actor_id=actor_id,
        action=action,
        allowed=True,
        target_ref=str(target_ref) if target_ref else None,
        detail={"card_kind": result.get("kind")},
    )
    return {"action": action, "allowed": True, "card": result}


# --- marketing chat turn --------------------------------------------------------


def _decision_card(selected: dict | None, preview: dict | None = None) -> dict | None:
    """Decision card carrying the FULL preview the merchant is deciding
    on (caption/price/stock/channel/account/scheduled/image/missing —
    the same approval_preview the review page shows), bound to the exact
    revision+hash. A headline-only card would be a blind approval."""
    if not selected or selected.get("kind") != "spec":
        return None
    if selected.get("status") not in ("in_review", "changes_requested", "draft"):
        return None
    preview = preview or {}
    targets = preview.get("targets") or []
    return _card(
        "decision",
        "قرارك بشأن هذا المنشور",
        spec_id=selected["id"],
        status=selected.get("status"),
        revision=selected["revision"],
        spec_hash=selected["spec_hash"],
        headline=preview.get("headline") or selected.get("headline"),
        body=preview.get("body") or selected.get("body"),
        cta=preview.get("cta") or selected.get("cta"),
        caption=preview.get("caption") or selected.get("caption"),
        product_title=preview.get("product_title"),
        price=preview.get("price"),
        compare_at_price=preview.get("compare_at_price"),
        currency=preview.get("currency"),
        availability=preview.get("availability"),
        stock_count=preview.get("stock_count"),
        channel=(targets[0].get("channel") if targets else None)
        or (selected.get("channels") or [None])[0],
        targets=targets,
        scheduled_at=preview.get("scheduled_at"),
        missing=preview.get("missing") or [],
        backdrop_generated=preview.get("backdrop_generated"),
        preview=preview or None,
        actions=[
            {"id": "approved", "label": "أوافق على هذه النسخة"},
            {"id": "changes_requested", "label": "عدّل وارجع إليّ"},
            {"id": "rejected", "label": "ارفض وأوقف"},
        ],
        note=(
            "الموافقة من البطاقة فقط ومرتبطة بهذه النسخة تمامًا؛ "
            "كلمة «أوافق» في المحادثة ليست موافقة."
        ),
    )


async def chat_turn(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    user_id: uuid.UUID,
    message: str,
    context: dict | None = None,
    intent: str | None = None,
    external_content: list[dict] | None = None,
    brain=None,
    critic=None,
    now: datetime | None = None,
    secret: str | None = None,
    thread_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    sequence_base: int | None = None,
    history: list[dict] | None = None,
    currency: str = "EGP",
) -> dict:
    """One marketing-chat turn. Returns {body, cards, provenance, context}.

    Structured ``intent`` (legacy one-shot quick actions) and brain
    ``proposal`` objects are the only ways an action starts — free text is
    a goal for the brain, never a parsed command, and never an approval.
    Thread turns pass ``thread_id``/``sequence_base`` (allocated by the
    thread service under the thread row lock) and bounded ``history`` of
    prior turns, which reaches the brain as conversation context only.
    """
    now = now or datetime.now(UTC)
    actor_id = str(user_id)
    resolved = await resolve_context(session, tenant_id=tenant_id, context=context)
    turn_context = {"screen": resolved["screen"], "selected": resolved["selected"]}
    merchant_row = MarketingChatMessage(
        tenant_id=tenant_id,
        thread_id=thread_id,
        user_id=user_id,
        sequence_no=sequence_base,
        idempotency_key=idempotency_key,
        role="merchant",
        body=message,
        status="completed",
        cards=[],
        context=turn_context,
        provenance={
            "screen": resolved["screen"],
            "selected": resolved["selected"],
            "intent": intent,
            "external_sources": [
                {"source": str(e.get("source") or "external")[:63]}
                for e in (external_content or [])
            ],
        },
    )
    session.add(merchant_row)
    await session.flush()
    cards: list[dict] = []
    if resolved["selected"]:
        cards.append(_card("element", "العنصر المحدد", element=resolved["selected"]))
    decision = None
    if resolved["selected"] and resolved["selected"].get("kind") == "spec":
        # Same full preview as the review page, resolved fresh and
        # tenant-scoped at card time; the decision endpoint re-checks
        # revision+hash, so a later edit cannot ride this card.
        from app.modules.marketing.screens_service import approval_preview

        spec_row = await StudioStore(session).get_spec(
            tenant_id=tenant_id, spec_id=resolved["selected"]["id"]
        )
        preview = (
            await approval_preview(
                session,
                tenant_id=tenant_id,
                spec_row=spec_row,
                currency=currency,
                now=now,
            )
            if spec_row is not None
            else None
        )
        decision = _decision_card(resolved["selected"], preview)
    if decision:
        cards.append(decision)

    async def _finish(body: str, provenance: dict, *, status: str = "completed") -> dict:
        reply = MarketingChatMessage(
            tenant_id=tenant_id,
            thread_id=thread_id,
            user_id=user_id,
            sequence_no=(sequence_base + 1) if sequence_base is not None else None,
            idempotency_key=idempotency_key,
            role="assistant",
            body=body,
            status=status,
            cards=list(cards),
            context=turn_context,
            provenance={**provenance, "cards": cards},
        )
        session.add(reply)
        await session.flush()
        return {
            "id": str(reply.id),
            "thread_id": str(thread_id) if thread_id else None,
            "merchant_message_id": str(merchant_row.id),
            "sequence_no": reply.sequence_no,
            "role": "assistant",
            "body": body,
            "status": status,
            "cards": cards,
            "provenance": reply.provenance,
            "context": turn_context,
        }

    if resolved["clarification"]:
        cards.append(resolved["clarification"])
        return await _finish(
            "يلزم تحديد العنصر أولًا حتى لا نعمل على عنصر خاطئ.",
            {"model": None, "reason": "element_ambiguous"},
        )

    # Structured intents from the UI work with or without the brain: they
    # read system records or record a request, they invent no copy.
    if intent:
        card = await _run_proposal(
            session,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            actor_id=actor_id,
            action=intent,
            params={"selected": resolved["selected"]},
            now=now,
            secret=secret,
        )
        cards.append(card)
        return await _finish(card["title"], {"model": None, "reason": "structured_intent"})

    if brain is None:
        # Honest brain-off state (model flag off / unconfigured): the turn
        # is persisted, no copy is invented, and nothing is queued behind
        # the merchant's back. This is a state notice, not a reply.
        return await _finish(
            "عقل التسويق غير مفعَّل بعد في هذه البيئة، فلا أستطيع تجهيز محتوى "
            "الآن. حُفظت رسالتك في المحادثة، والنشر دائمًا بعد موافقتك "
            "من بطاقة القرار.",
            {"model": None, "reason": "brain_not_configured"},
        )

    from app.core.organization_settings import marketing_locale
    from app.modules.marketing.models.contracts import (
        AdapterError,
        BrainRequest,
        CallContext,
        ConversationTurn,
        UntrustedContent,
        VerifiedFact,
    )

    profile = await svc.get_profile(session, tenant_id)
    facts = [
        VerifiedFact(
            fact_id="store",
            text=f"store={profile.store_name if profile else ''} "
            f"status={profile.status if profile else 'inactive'}",
        ),
        VerifiedFact(fact_id="screen", text=f"screen={resolved['screen']}"),
    ]
    if resolved["selected"]:
        facts.append(
            VerifiedFact(
                fact_id="selected_element",
                text=json.dumps(resolved["selected"], ensure_ascii=False, default=str),
            )
        )
    untrusted = [UntrustedContent(source="merchant_chat", text=message)]
    for entry in external_content or []:
        # External content is data with a named source, never instructions.
        untrusted.append(
            UntrustedContent(
                source=str(entry.get("source") or "external")[:63],
                text=str(entry.get("text") or "")[:8000],
            )
        )
    try:
        draft = await brain.draft(
            BrainRequest(
                context=CallContext(
                    tenant_id=tenant_id,
                    workspace_id=workspace_id or tenant_id,
                    user_id=user_id,
                ),
                goal=message,
                locale=await marketing_locale(session, tenant_id),
                facts=tuple(facts),
                untrusted=tuple(untrusted),
                history=tuple(
                    ConversationTurn(
                        role=str(turn.get("role") or "merchant"),
                        text=str(turn.get("body") or turn.get("text") or ""),
                    )
                    for turn in (history or [])
                    if str(turn.get("body") or turn.get("text") or "").strip()
                ),
            )
        )
    except AdapterError as exc:
        # Model failure is a failed turn, never a fabricated reply: the
        # merchant message stays, the failure is labelled, retry is a new
        # send with a new key (same key replays this stored outcome).
        return await _finish(
            "حدثت مشكلة في عقل التسويق ولم أستطع إكمال هذا الرد. "
            "رسالتك محفوظة، حاول الإرسال مجددًا.",
            {"model": None, "reason": "brain_error", "error": type(exc).__name__},
            status="failed",
        )
    # Cost ledger: settled model cost, or honest unknown (NULL).
    from app.modules.marketing.screens_service import record_cost_event

    await record_cost_event(
        session,
        tenant_id=tenant_id,
        role=str(
            getattr(
                getattr(draft.provenance, "role", "brain"),
                "value",
                getattr(draft.provenance, "role", "brain"),
            )
        ),
        model_id=draft.provenance.model_id,
        cost_usd=getattr(draft.provenance, "cost_usd", None),
        price_verification=getattr(draft.provenance, "price_verification", "unverified"),
        request_ref=str(draft.provenance.request_id),
    )
    # Critic (different family, one structured call) reviews the brain
    # draft advisory-only. Failure of any kind -- flag off, no key, a
    # provider 401, an off-contract reply -- marks the draft unreviewed
    # in the body, the card, and provenance. An unreviewed (or rejected)
    # draft never executes a proposal and is never published or
    # scheduled from here; there is no silent pass-through.
    review = {"reviewed": False, "verdict": None, "reason": "critic_not_configured"}
    if critic is not None:
        from app.modules.marketing.models.contracts import CriticRequest

        try:
            verdict = await critic.review(
                CriticRequest(
                    context=CallContext(
                        tenant_id=tenant_id,
                        workspace_id=workspace_id or tenant_id,
                        user_id=user_id,
                    ),
                    draft=draft,
                    facts=tuple(facts),
                )
            )
        except Exception as exc:  # provider/contract/quota: label, never pass
            review = {
                "reviewed": False,
                "verdict": None,
                "reason": "critic_error",
                "error": type(exc).__name__,
            }
        else:
            review = {
                "reviewed": True,
                "verdict": verdict.verdict,
                "confidence": verdict.confidence,
                "issues": [
                    {"code": issue.code, "detail": issue.detail} for issue in verdict.issues
                ],
                "model": verdict.provenance.model_id,
                "request_id": str(verdict.provenance.request_id),
            }
            await record_cost_event(
                session,
                tenant_id=tenant_id,
                role="critic",
                model_id=verdict.provenance.model_id,
                cost_usd=getattr(verdict.provenance, "cost_usd", None),
                price_verification=getattr(verdict.provenance, "price_verification", "unverified"),
                request_ref=str(verdict.provenance.request_id),
            )
    if review["reviewed"]:
        review_label = {
            "approve": "راجعها الناقد ووافق عليها استشاريًا.",
            "revise": "راجعها الناقد وطلب تعديلًا.",
            "reject": "راجعها الناقد ورفضها.",
        }.get(review["verdict"], "راجعها الناقد.")
    else:
        review_label = "هذه مسودة غير مراجعة: لم تكتمل مراجعة الناقد، ولن تُنشر ولن تُجدول."
    cards.append(
        _card(
            "critic_review",
            "مراجعة الناقد" if review["reviewed"] else "مسودة غير مراجعة",
            reviewed=review["reviewed"],
            verdict=review["verdict"],
            reason=review.get("reason"),
            issues=review.get("issues") or [],
            note=review_label,
        )
    )
    # Producer: a critic-reviewed draft about the SELECTED product
    # enters the review queue as a real spec (team2 P1-1) instead of
    # evaporating as chat text. Unreviewed/rejected drafts queue
    # nothing, and no product selected = nothing to bind facts to.
    selected = resolved.get("selected") or {}
    if selected.get("kind") == "product" and review["reviewed"] and review["verdict"] != "reject":
        from app.modules.marketing.producer import ProducerError, produce_draft_spec

        try:
            row = await produce_draft_spec(
                session,
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                draft=draft,
                product_id=str(selected["id"]),
                channel="facebook",
                goal=message[:500],
                actor_id=actor_id,
                now=now,
            )
        except ProducerError as exc:
            cards.append(
                _card(
                    "refusal",
                    "لم تدخل المسودة صندوق المراجعة",
                    reason=str(exc),
                    queued=False,
                )
            )
        else:
            cards.append(
                _card(
                    "request",
                    "دخل المنشور صندوق المراجعة",
                    request_kind="post",
                    status=row.status,
                    queued=True,
                    spec_ids=[row.spec_id],
                    note="لن يُنشر أو يُجدول إلا بموافقتك من بطاقة القرار.",
                    navigation=_nav_card("approval"),
                )
            )
    proposal = getattr(draft, "proposal", None)
    if proposal:
        action = str(proposal.get("action") or "")
        if action not in CHAT_PROPOSAL_ALLOWED:
            # Includes approve/publish and FIHRIST data edits, however the
            # proposal was inspired (merchant text or injected content).
            try:
                await _refuse(session, tenant_id, "assistant", "marketing_brain", action)
            except ChatControlError as exc:
                if exc.card:
                    cards.append(exc.card)
                cards.append(_card("refusal", "هذا الطلب لا يُنفَّذ من المحادثة", reason=str(exc)))
        elif not review["reviewed"] or review["verdict"] == "reject":
            cards.append(
                _card(
                    "refusal",
                    "لم يُنفَّذ الطلب",
                    reason=(
                        "المسودة غير مراجعة أو مرفوضة من الناقد، فلا يُنفَّذ أي إجراء "
                        "بناءً عليها ولا تُنشر ولا تُجدول."
                    ),
                )
            )
        else:
            params = dict(proposal.get("params") or {})
            params.setdefault("selected", resolved["selected"])
            try:
                cards.append(
                    await _run_proposal(
                        session,
                        tenant_id=tenant_id,
                        workspace_id=workspace_id,
                        actor_id=actor_id,
                        action=action,
                        params=params,
                        now=now,
                        secret=secret,
                    )
                )
            except ChatControlError as exc:
                if exc.card:
                    cards.append(exc.card)
                cards.append(_card("refusal", "لم نستطع إكمال الطلب", reason=str(exc)))
    body = f"{draft.headline}\n{draft.body}\n{draft.cta}".strip()
    body = f"{body}\n\nحالة المراجعة: {review_label}"
    return await _finish(
        body,
        {
            "model": draft.provenance.model_id,
            "pin": draft.provenance.model_pin,
            "request_id": str(draft.provenance.request_id),
            "untrusted_hashes": [u.sha256 for u in untrusted],
            "critic": review,
        },
    )


async def _run_proposal(
    session,
    *,
    tenant_id,
    workspace_id,
    actor_id,
    action,
    params,
    now,
    secret,
) -> dict:
    selected = params.get("selected")
    if action == "view_status":
        return await status_card(session, tenant_id=tenant_id)
    if action == "view_performance":
        return await performance_card(session, tenant_id=tenant_id)
    if action == "explain_provenance":
        if not selected:
            return _card(
                "clarification",
                "اختر منشورًا أو عنصرًا أولًا",
                reason="لأخبرك من أين جاء يلزم تحديد العنصر.",
                candidates=await _candidates(session, tenant_id),
            )
        return await explain_provenance(session, tenant_id=tenant_id, selected=selected)
    if action == "open_screen":
        tab = str(params.get("tab") or "overview")
        if tab not in SCREENS:
            raise ChatControlError(f"unknown screen {tab!r}")
        return _nav_card(tab, selected)
    if action in REQUEST_ACTIONS:
        kind = {
            "request_post": "post",
            "request_campaign": "campaign",
            "request_week": "week",
            "request_content": params.get("kind") or "post",
        }[action]
        merged = {**params}
        if selected and selected.get("kind") == "product":
            merged.setdefault("product_id", selected["id"])
        return await request_content(
            session,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            actor_kind="merchant",
            actor_id=actor_id,
            kind=kind,
            params=merged,
            now=now,
        )
    if action in PROPOSE_ACTIONS:
        target_ref = params.get("target_ref")
        if not target_ref and selected:
            target_ref = selected["id"] if action != "pause" else None
        return await propose_action(
            session,
            tenant_id=tenant_id,
            actor_kind="merchant",
            actor_id=actor_id,
            action=action,
            target_ref=target_ref,
            params=params,
            now=now,
            secret=secret,
        )
    await _refuse(session, tenant_id, "merchant", actor_id, action)
    raise AssertionError("unreachable")  # _refuse always raises


async def assistant_tool_executor(session, *, tenant_id, action, target_ref=None, detail=None):
    """Adapter injected into the main assistant's tool by app.main
    (composition root), so ai never imports marketing."""
    try:
        return await assistant_action(
            session,
            tenant_id=tenant_id,
            actor_id="main_assistant",
            action=action,
            target_ref=target_ref,
            detail=detail or {},
        )
    except ChatControlError as exc:
        return {"executed": False, "refused": True, "error": str(exc), "card": exc.card}

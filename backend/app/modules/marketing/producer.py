"""The content producer: brain draft -> ContentSpec -> review queue.

Review-loop team2 P1-1: the queue -> decision -> schedule -> publish
gate machine was complete and well tested, but nothing fed it —
``StudioStore.save_new_spec`` had zero production callers and brain
drafts returned chat text only. This module is the one producer:
a critic-reviewed brain draft for a real, ready product becomes a
studio spec in ``in_review`` through ``save_new_spec``, so the
merchant's existing decision card is the next step. Nothing here
approves, schedules or publishes; an unreviewed or critic-rejected
draft is refused by the caller before it reaches this module, and a
draft whose copy breaks the spec contract (a model-written literal
price, an unbound placeholder) is refused here rather than repaired
into something the model did not say.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing.studio.revisions import make_revision
from app.modules.marketing.studio.spec import (
    BackdropLayer,
    ContentSpec,
    FactBinding,
    Intent,
    Provenance,
    SpecError,
    Target,
    TemplateRef,
    TextLayer,
)
from app.modules.marketing.studio.store import StudioStore

#: A produced draft is reviewable for a week; facts are re-checked at
#: compile/publish regardless, so this bounds staleness of the copy.
SPEC_TTL = timedelta(days=7)

_TARGETS = {
    "facebook": Target(channel="facebook", format="post_square", width=1080, height=1080),
    "instagram": Target(channel="instagram", format="post_portrait", width=1080, height=1350),
}


class ProducerError(ValueError):
    """The draft cannot honestly become a reviewable spec."""


def spec_from_draft(
    draft,
    *,
    product_id: str,
    channel: str = "facebook",
    goal: str = "",
    audience: str = "",
    now: datetime | None = None,
) -> ContentSpec:
    """Build (and validate) the spec for one brain draft.

    Copy is the draft's headline/body/cta verbatim plus a price line
    that is ONLY placeholders — the compiler late-binds {price} from
    the catalog, so the model never writes the number. The spec id is
    derived from the brain request id: producing the same draft twice
    converges on the same spec instead of stacking duplicates."""
    now = now or datetime.now(UTC)
    target = _TARGETS.get(str(channel).lower())
    if target is None:
        raise ProducerError(f"channel {channel!r} has no post target; use facebook/instagram")
    headline = str(getattr(draft, "headline", "") or "").strip()
    body = str(getattr(draft, "body", "") or "").strip()
    cta = str(getattr(draft, "cta", "") or "").strip()
    if not headline or not body:
        raise ProducerError("brain draft has no headline/body to review")
    provenance = getattr(draft, "provenance", None)
    request_id = str(getattr(provenance, "request_id", "") or "")
    model_id = str(getattr(provenance, "model_id", "") or "brain")
    digest = hashlib.sha256(f"{request_id}|{product_id}|{headline}|{body}".encode()).hexdigest()
    spec = ContentSpec(
        spec_id=f"draft-{digest[:24]}",
        intent=Intent(
            goal="sell_product",
            product_id=str(product_id),
            audience=audience[:200],
            angle=goal[:500],
        ),
        template=TemplateRef(template_id="brain-draft", template_version=1),
        layers=(
            BackdropLayer(layer_id="bg", z=0, style="solid", colors=("#111111",)),
            TextLayer(layer_id="headline", z=1, copy_key="headline", role="headline"),
            TextLayer(layer_id="body", z=2, copy_key="body", role="body"),
            TextLayer(layer_id="price", z=3, copy_key="price_line", role="price_line"),
            TextLayer(layer_id="cta", z=4, copy_key="cta", role="cta"),
        ),
        copy={
            "headline": headline,
            "body": body,
            "price_line": "{product_title} — {price} {currency}",
            "cta": cta or "اطلب الآن",
        },
        facts_bindings=(
            FactBinding(fact_key="product_title"),
            FactBinding(fact_key="price"),
            FactBinding(fact_key="currency"),
            FactBinding(fact_key="availability"),
            FactBinding(fact_key="store_name"),
        ),
        targets=(target,),
        valid_until=now + SPEC_TTL,
        provenance=Provenance(
            authored_by=f"assistant:{model_id}",
            authored_at=now,
            source="assistant",
            backdrop_generated=False,
        ),
        caption_copy_keys=("headline", "body", "price_line", "cta"),
    )
    try:
        spec.validate()
    except SpecError as exc:
        raise ProducerError(f"draft breaks the post contract: {exc}") from exc
    return spec


async def produce_draft_spec(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    draft,
    product_id: str,
    channel: str = "facebook",
    goal: str = "",
    audience: str = "",
    actor_id: str,
    now: datetime | None = None,
):
    """Persist one reviewed draft into the review queue (idempotent).

    Returns the spec row, status ``in_review``. Re-producing the same
    draft returns the existing row untouched — a retry after a lost
    response must not queue the same post twice."""
    now = now or datetime.now(UTC)
    spec = spec_from_draft(
        draft, product_id=product_id, channel=channel, goal=goal, audience=audience, now=now
    )
    store = StudioStore(session)
    existing = await store.get_spec(tenant_id=tenant_id, spec_id=spec.spec_id)
    if existing is not None:
        return existing
    revision = make_revision(
        spec, author=f"assistant:{actor_id}", created_at=now, parent=None, parent_spec=None
    )
    try:
        async with session.begin_nested():
            return await store.save_new_spec(
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                spec=spec,
                revision=revision,
                status="in_review",
            )
    except IntegrityError:
        # Concurrent produce of the same draft won the unique
        # (tenant, spec_id) race: converge on its row, never 500.
        existing = await store.get_spec(tenant_id=tenant_id, spec_id=spec.spec_id)
        if existing is None:
            raise
        return existing

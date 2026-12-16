"""Shadow wiring: critic reviews brain drafts advisory-only, FLUX
backgrounds composite under the locked product. Fail-closed everywhere:
a critic failure (incl. provider 401) marks the draft unreviewed and
blocks proposal execution; no backdrop adapter means no image."""

from __future__ import annotations

import base64
import hashlib
import io
import types
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import Base
from app.modules.marketing import chat_control as cc
from app.modules.marketing.models.adapters import (
    BackgroundImageAdapter,
    ChatReply,
    CriticAdapter,
    FakeTransport,
    QuotaTracker,
)
from app.modules.marketing.models.contracts import (
    AdapterError,
    ModelNotConfiguredError,
    QuotaExceededError,
    Usage,
)
from app.modules.marketing.publishing.models import MarketingPublishRecord
from app.modules.marketing.screens_models import (
    MarketingAssistantGrant,
    MarketingBrandConstitution,
    MarketingCostEvent,
    MarketingExperiment,
    MarketingFeedbackEvent,
    MarketingLibraryAsset,
)
from app.modules.marketing.studio.backdrop import generate_backdrop_preview
from app.modules.marketing.studio.models import (
    MarketingStudioApproval,
    MarketingStudioArtifact,
    MarketingStudioRevision,
    MarketingStudioSpec,
)
from app.modules.marketing.workspace_models import (
    MarketingBrandProfile,
    MarketingChatMessage,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
USER = uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
ALL_ON = {
    "MARKETING_MODEL_BRAIN": "on",
    "MARKETING_MODEL_CRITIC": "on",
    "MARKETING_MODEL_BACKGROUND_IMAGE": "on",
}


@pytest_asyncio.fixture
async def session():
    for name in ("tenants", "workspaces", "locations", "users"):
        if name not in Base.metadata.tables:
            sa.Table(name, Base.metadata, sa.Column("id", sa.Uuid, primary_key=True))
    engine = create_async_engine("sqlite+aiosqlite://")
    tables = [
        MarketingStudioSpec.__table__,
        MarketingStudioRevision.__table__,
        MarketingStudioArtifact.__table__,
        MarketingStudioApproval.__table__,
        MarketingBrandProfile.__table__,
        MarketingWeekPlan.__table__,
        MarketingPlanItem.__table__,
        MarketingControlEvent.__table__,
        MarketingChatMessage.__table__,
        MarketingLibraryAsset.__table__,
        MarketingBrandConstitution.__table__,
        MarketingFeedbackEvent.__table__,
        MarketingExperiment.__table__,
        MarketingCostEvent.__table__,
        MarketingAssistantGrant.__table__,
        MarketingPublishRecord.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
        await conn.execute(sa.text("ATTACH DATABASE ':memory:' AS public"))
        await conn.execute(
            sa.text("CREATE TABLE public.tenants (id TEXT PRIMARY KEY, name TEXT, timezone TEXT)")
        )
        await conn.execute(
            sa.text("INSERT INTO public.tenants VALUES (:id, 'Funny Baby', 'Africa/Cairo')"),
            {"id": str(TENANT)},
        )
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        sess.add(
            MarketingBrandProfile(
                tenant_id=TENANT, workspace_id=None, status="active", store_name="Funny Baby"
            )
        )
        await sess.flush()
        yield sess
    await engine.dispose()


class FakeBrain:
    def __init__(self, proposal=None):
        self.proposal = proposal

    async def draft(self, request):
        return types.SimpleNamespace(
            headline="عنوان",
            body="نص المسودة",
            cta="اطلبي الآن",
            claims=(),
            proposal=self.proposal,
            provenance=types.SimpleNamespace(
                role="brain",
                model_id="openai/gpt-6-luna",
                model_pin="openai/gpt-6-luna",
                request_id=uuid.uuid4(),
                cost_usd=None,
                price_verification="official",
            ),
        )


def _critic(reply_text=None, fail=False):
    fake = FakeTransport()
    if fail:

        async def boom(**kwargs):
            raise AdapterError("chat provider returned HTTP 401")

        fake.complete = boom
    else:
        fake.chat_replies = [
            ChatReply(
                text=reply_text or '{"verdict": "approve", "issues": [], "confidence": 0.9}',
                usage=Usage(tokens_in=10, tokens_out=5),
            )
        ]
    return CriticAdapter(fake, env=ALL_ON), fake


async def _turn(session, *, critic, proposal=None):
    return await cc.chat_turn(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        user_id=USER,
        message="جهّز منشورًا",
        brain=FakeBrain(proposal=proposal),
        critic=critic,
        now=NOW,
    )


@pytest.mark.asyncio
async def test_critic_reviews_draft_advisory(session):
    critic, fake = _critic()
    reply = await _turn(session, critic=critic)
    assert reply["provenance"]["critic"]["reviewed"] is True
    assert reply["provenance"]["critic"]["verdict"] == "approve"
    assert reply["provenance"]["critic"]["model"] == "alibaba/qwen3.8-flash"
    assert "غير مراجعة" not in reply["body"]
    card = next(c for c in reply["cards"] if c["kind"] == "critic_review")
    assert card["reviewed"] is True
    assert fake.chat_calls[0]["model_id"] == "alibaba/qwen3.8-flash"
    costs = (await session.execute(sa.select(MarketingCostEvent))).scalars().all()
    assert {c.role for c in costs} == {"brain", "critic"}


@pytest.mark.asyncio
async def test_critic_401_marks_unreviewed_and_blocks_proposal(session):
    critic, _ = _critic(fail=True)
    reply = await _turn(session, critic=critic, proposal={"action": "request_post", "params": {}})
    assert reply["provenance"]["critic"]["reviewed"] is False
    assert reply["provenance"]["critic"]["reason"] == "critic_error"
    assert "غير مراجعة" in reply["body"]
    assert "لن تُنشر ولن تُجدول" in reply["body"]
    kinds = [c["kind"] for c in reply["cards"]]
    assert "critic_review" in kinds and "refusal" in kinds and "request" not in kinds


@pytest.mark.asyncio
async def test_no_critic_is_unreviewed_not_silent_pass(session):
    reply = await _turn(session, critic=None)
    assert reply["provenance"]["critic"] == {
        "reviewed": False,
        "verdict": None,
        "reason": "critic_not_configured",
    }
    assert "غير مراجعة" in reply["body"]


@pytest.mark.asyncio
async def test_critic_reject_blocks_proposal(session):
    critic, _ = _critic(
        '{"verdict": "reject", "issues": [{"code": "x", "detail": "y"}], "confidence": 0.8}'
    )
    reply = await _turn(session, critic=critic, proposal={"action": "request_post", "params": {}})
    assert reply["provenance"]["critic"]["verdict"] == "reject"
    assert "request" not in [c["kind"] for c in reply["cards"]]


def _png(color, size=(200, 200)):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_flux_background_composites_locked_product():
    background_png = _png((10, 20, 30), (512, 640))
    product_png = _png((200, 0, 0), (300, 300))
    fake = FakeTransport(
        media_replies=[
            {
                "image_base64": base64.b64encode(background_png).decode(),
                "media_type": "image/png",
            }
        ]
    )
    adapter = BackgroundImageAdapter(
        fake,
        env=ALL_ON,
        provider_override="cloudflare-workers-ai",
        model_id_override="@cf/black-forest-labs/flux-1-schnell",
    )
    preview = await generate_backdrop_preview(
        adapter=adapter,
        tenant_id=TENANT,
        workspace_id=None,
        user_id=USER,
        scene_prompt="خلفية استوديو هادئة",
        product_image_bytes=product_png,
        product_sha256=hashlib.sha256(product_png).hexdigest(),
    )
    assert preview.backdrop_generated is True
    assert preview.publishable is False
    assert preview.provenance.model_id == "@cf/black-forest-labs/flux-1-schnell"
    assert preview.provenance.synthetic is True
    # The product photo never entered the model call.
    assert fake.media_calls[0]["payload"]["reference_data"] == []
    from PIL import Image

    image = Image.open(io.BytesIO(preview.png_bytes))
    assert image.size == (1080, 1350)
    # Locked product (red) is composited over the backdrop (dark blue).
    assert image.getpixel((540, 400))[0] > 150
    assert image.getpixel((5, 5))[2] > image.getpixel((5, 5))[0]


@pytest.mark.asyncio
async def test_backdrop_fail_closed_without_adapter_or_wrong_product():
    product_png = _png((200, 0, 0))
    with pytest.raises(ModelNotConfiguredError):
        await generate_backdrop_preview(
            adapter=None,
            tenant_id=TENANT,
            workspace_id=None,
            user_id=USER,
            scene_prompt="خلفية",
            product_image_bytes=product_png,
            product_sha256=hashlib.sha256(product_png).hexdigest(),
        )
    adapter = BackgroundImageAdapter(FakeTransport(), env=ALL_ON)
    with pytest.raises(Exception, match="pinned catalog hash"):
        await generate_backdrop_preview(
            adapter=adapter,
            tenant_id=TENANT,
            workspace_id=None,
            user_id=USER,
            scene_prompt="خلفية",
            product_image_bytes=product_png,
            product_sha256="0" * 64,
        )


@pytest.mark.asyncio
async def test_failed_calls_still_count_against_quota():
    quota = QuotaTracker()
    critic, _ = _critic(fail=True)
    critic._quota = quota
    from app.modules.marketing.models import registry
    from app.modules.marketing.models.contracts import ModelRole

    spec = registry.spec_for(ModelRole.CRITIC)
    for _ in range(spec.quota.max_calls_per_day):
        with pytest.raises(AdapterError):
            await critic.review(
                types.SimpleNamespace(
                    context=types.SimpleNamespace(
                        tenant_id=TENANT, workspace_id=TENANT, user_id=USER
                    ),
                    draft=types.SimpleNamespace(
                        headline="h",
                        body="b",
                        cta="c",
                        claims=(),
                        provenance=types.SimpleNamespace(request_id=uuid.uuid4()),
                    ),
                    facts=(),
                    policy_notes="",
                    max_tokens=10,
                )
            )
    with pytest.raises(QuotaExceededError):
        quota.check(spec, TENANT)

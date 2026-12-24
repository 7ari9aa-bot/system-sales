"""Brand Marketing chat threads: conversations, recents, history, safety.

Sqlite with the marketing workspace/studio/screens tables; no live model
(a fake brain proves history reaches it and forbidden proposals refuse).
Router/gate wiring is asserted statically plus through _require_surface,
the same gate every workspace route passes.
"""

from __future__ import annotations

import pathlib
import types
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import Base
from app.modules.marketing import chat_threads as threads
from app.modules.marketing.models.contracts import AdapterError
from app.modules.marketing.publishing.models import MarketingPublishRecord
from app.modules.marketing.screens_models import (
    MarketingAssistantGrant,
    MarketingBrandConstitution,
    MarketingCostEvent,
    MarketingExperiment,
    MarketingFeedbackEvent,
    MarketingLibraryAsset,
)
from app.modules.marketing.studio.models import (
    MarketingStudioApproval,
    MarketingStudioArtifact,
    MarketingStudioRevision,
    MarketingStudioSpec,
)
from app.modules.marketing.studio.revisions import make_revision
from app.modules.marketing.studio.spec import (
    BackdropLayer,
    ContentSpec,
    FactBinding,
    Intent,
    Provenance,
    Target,
    TemplateRef,
    TextLayer,
)
from app.modules.marketing.studio.store import StudioStore
from app.modules.marketing.workspace_models import (
    MarketingBrandProfile,
    MarketingChatMessage,
    MarketingChatThread,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
OTHER_TENANT = uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
USER = uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
OTHER_USER = uuid.UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd")
_BACKEND = pathlib.Path(__file__).resolve().parents[1]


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
        MarketingChatThread.__table__,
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
        # approval_preview (decision card) reads public catalog tables.
        # organization_config (marketing locale) reads the settings tables.
        for ddl in (
            "CREATE TABLE tenants (id TEXT PRIMARY KEY, workspace_id TEXT)",
            "CREATE TABLE workspace_settings (workspace_id TEXT, key TEXT, value JSON)",
            "CREATE TABLE tenant_settings (tenant_id TEXT, key TEXT, value JSON, scope TEXT)",
        ):
            await conn.execute(sa.text(ddl))
        await conn.execute(sa.text("ATTACH DATABASE ':memory:' AS public"))
        await conn.execute(
            sa.text("CREATE TABLE public.tenants (id TEXT PRIMARY KEY, name TEXT, timezone TEXT)")
        )
        await conn.execute(
            sa.text("INSERT INTO public.tenants VALUES (:id, 'Funny Baby', 'Africa/Cairo')"),
            {"id": str(TENANT)},
        )
        for ddl in (
            "CREATE TABLE public.products (id TEXT, tenant_id TEXT, title TEXT, status TEXT, "
            "category_id TEXT)",
            "CREATE TABLE public.discount_rules (id TEXT, tenant_id TEXT, kind TEXT, "
            "value NUMERIC, code TEXT, requires_code INT, ends_on DATE, starts_on DATE, "
            "status TEXT, scope TEXT, target_id TEXT, segment_id TEXT, warehouse_id TEXT, "
            "priority INT)",
            "CREATE TABLE public.product_variants (id TEXT, tenant_id TEXT, "
            "product_id TEXT, price NUMERIC, compare_at_price NUMERIC, is_active INT, "
            "title TEXT, option_values JSON)",
            "CREATE TABLE public.inventory_balances (tenant_id TEXT, variant_id TEXT, "
            "on_hand INT, quarantined INT, reserved INT)",
            "CREATE TABLE public.integrations (tenant_id TEXT, provider TEXT, kind TEXT, "
            "status TEXT, config JSON, credentials JSON)",
        ):
            await conn.execute(sa.text(ddl))
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


class FakeBrain:
    def __init__(self, proposal=None, fail=False):
        self.proposal = proposal
        self.fail = fail
        self.requests = []

    async def draft(self, request):
        self.requests.append(request)
        if self.fail:
            raise AdapterError("provider down")
        return types.SimpleNamespace(
            headline="عنوان من العقل",
            body="نص من العقل",
            cta="اطلبي",
            proposal=self.proposal,
            provenance=types.SimpleNamespace(
                model_id="brain-test", model_pin="pin-1", request_id=uuid.uuid4()
            ),
        )


async def _thread(session, *, user=USER, tenant=TENANT, title=None, client_key=None):
    thread, _ = await threads.create_thread(
        session,
        tenant_id=tenant,
        workspace_id=None,
        user_id=user,
        title=title,
        client_key=client_key,
        now=NOW,
    )
    return thread


async def _send(session, thread, message, key, *, brain=None, user=USER, tenant=TENANT, **kw):
    return await threads.send_message(
        session,
        tenant_id=tenant,
        workspace_id=None,
        user_id=user,
        thread_id=thread.id,
        message=message,
        idempotency_key=key,
        brain=brain,
        now=kw.pop("now", NOW),
        **kw,
    )


@pytest.mark.asyncio
async def test_create_replay_recents_search_rename_archive(session):
    first, created = await threads.create_thread(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        user_id=USER,
        client_key="new-1",
        now=NOW,
    )
    assert created
    again, created_again = await threads.create_thread(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        user_id=USER,
        client_key="new-1",
        now=NOW,
    )
    assert not created_again and again.id == first.id

    second = await _thread(session)
    await _send(session, first, "اعملي بوست عن العباية السودا", "k1", now=NOW)
    await _send(session, second, "خطة الأسبوع الجاي", "k2", now=NOW + timedelta(minutes=5))

    recents = await threads.list_threads(session, tenant_id=TENANT, user_id=USER)
    assert [t.id for t in recents] == [second.id, first.id]  # newest activity first
    # Auto title is the merchant's own first words.
    assert recents[1].title == "اعملي بوست عن العباية السودا"
    assert recents[1].message_count == 2
    assert recents[1].last_message_at.replace(tzinfo=UTC) == NOW

    # Search hits title and message bodies; LIKE wildcards are literal.
    hits = await threads.list_threads(session, tenant_id=TENANT, user_id=USER, search="العباية")
    assert [t.id for t in hits] == [first.id]
    assert await threads.list_threads(session, tenant_id=TENANT, user_id=USER, search="%") == []

    renamed = await threads.update_thread(
        session,
        tenant_id=TENANT,
        user_id=USER,
        thread_id=first.id,
        title="بوست العباية",
        now=NOW,
    )
    assert renamed.title_source == "manual"
    await _send(session, first, "خليه أقصر", "k3", now=NOW + timedelta(minutes=9))
    assert first.title == "بوست العباية"  # manual title survives sends

    await threads.update_thread(
        session,
        tenant_id=TENANT,
        user_id=USER,
        thread_id=first.id,
        status="archived",
        now=NOW,
    )
    assert [t.id for t in await threads.list_threads(session, tenant_id=TENANT, user_id=USER)] == [
        second.id
    ]
    with_archived = await threads.list_threads(
        session, tenant_id=TENANT, user_id=USER, include_archived=True
    )
    assert first.id in {t.id for t in with_archived}
    # Server-side archived filter: exact status, not crowded out by a
    # newest-first page of active threads.
    archived_only = await threads.list_threads(
        session, tenant_id=TENANT, user_id=USER, status="archived", limit=1
    )
    assert [t.id for t in archived_only] == [first.id]
    with pytest.raises(threads.ChatThreadError):
        await threads.list_threads(session, tenant_id=TENANT, user_id=USER, status="bogus")
    with pytest.raises(threads.ChatThreadError):
        await _send(session, first, "لسه هنا؟", "k4")
    # Restore makes it sendable again.
    await threads.update_thread(
        session,
        tenant_id=TENANT,
        user_id=USER,
        thread_id=first.id,
        status="active",
        now=NOW,
    )
    assert (await _send(session, first, "رجعنا", "k5"))["replayed"] is False


@pytest.mark.asyncio
async def test_thread_isolation_tenant_and_user(session):
    mine = await _thread(session)
    await _send(session, mine, "سر المحل", "k1")
    for tenant, user in ((OTHER_TENANT, USER), (TENANT, OTHER_USER)):
        with pytest.raises(threads.ChatThreadError):
            await threads.get_thread(session, tenant_id=tenant, user_id=user, thread_id=mine.id)
        with pytest.raises(threads.ChatThreadError):
            await threads.list_messages(session, tenant_id=tenant, user_id=user, thread_id=mine.id)
        assert await threads.list_threads(session, tenant_id=tenant, user_id=user) == []


@pytest.mark.asyncio
async def test_send_idempotent_replay_never_reruns_brain(session):
    thread = await _thread(session)
    brain = FakeBrain()
    first = await _send(session, thread, "اعملي بوست", "same-key", brain=brain)
    assert first["replayed"] is False
    assert first["merchant_message"]["sequence_no"] == 1
    assert first["assistant_message"]["sequence_no"] == 2
    replay = await _send(session, thread, "اعملي بوست", "same-key", brain=brain)
    assert replay["replayed"] is True
    assert replay["assistant_message"]["id"] == first["assistant_message"]["id"]
    assert len(brain.requests) == 1  # no second model call
    rows = await threads.list_messages(session, tenant_id=TENANT, user_id=USER, thread_id=thread.id)
    assert len(rows) == 2
    assert thread.message_count == 2


@pytest.mark.asyncio
async def test_history_reaches_brain_bounded_and_in_order(session):
    thread = await _thread(session)
    brain = FakeBrain()
    await _send(session, thread, "أول رسالة عن الفستان", "k1", brain=brain)
    await _send(session, thread, "خليه أقصر من كده", "k2", brain=brain)
    history = brain.requests[1].history
    assert [(t.role, t.text) for t in history] == [
        ("merchant", "أول رسالة عن الفستان"),
        (
            "assistant",
            "عنوان من العقل\nنص من العقل\nاطلبي\n\n"
            "حالة المراجعة: هذه مسودة غير مراجعة: لم تكتمل مراجعة الناقد، "
            "ولن تُنشر ولن تُجدول.",
        ),
    ]
    # First turn had no history; current message is goal, not history.
    assert brain.requests[0].history == ()
    assert brain.requests[1].goal == "خليه أقصر من كده"


@pytest.mark.asyncio
async def test_brain_off_and_brain_error_are_honest_persisted(session):
    thread = await _thread(session)
    off = await _send(session, thread, "اعملي بوست", "k1", brain=None)
    assert off["assistant_message"]["provenance"]["reason"] == "brain_not_configured"
    assert off["assistant_message"]["provenance"]["model"] is None
    assert off["assistant_message"]["status"] == "completed"

    failed = await _send(session, thread, "حاول تاني", "k2", brain=FakeBrain(fail=True))
    assert failed["assistant_message"]["status"] == "failed"
    assert failed["assistant_message"]["provenance"]["reason"] == "brain_error"
    # Both turns persisted; failed turn is excluded from later history.
    # The brain-off notice is persisted+labelled but is not model
    # speech, so it never enters history as an assistant turn; the
    # merchant's unanswered words stay as context.
    brain = FakeBrain()
    await _send(session, thread, "تمام كمّل", "k3", brain=brain)
    history = [(t.role, t.text) for t in brain.requests[0].history]
    texts = [text for _role, text in history]
    assert "حاول تاني" not in texts
    assert not any("مش مفعّل" in text for text in texts)
    assert ("merchant", "اعملي بوست") in history
    assert all(role == "merchant" for role, _text in history)
    rows = await threads.list_messages(session, tenant_id=TENANT, user_id=USER, thread_id=thread.id)
    assert [r.sequence_no for r in rows] == [1, 2, 3, 4, 5, 6]


@pytest.mark.asyncio
async def test_clarification_notice_not_replayed_as_model_speech(session):
    thread = await _thread(session)
    result = await _send(
        session,
        thread,
        "عدّل البوست ده",
        "k1",
        brain=FakeBrain(),
        context={"screen": "review", "selected": {"kind": "spec", "id": "missing"}},
    )
    assert result["assistant_message"]["provenance"]["reason"] == "element_ambiguous"
    brain = FakeBrain()
    await _send(session, thread, "تمام، البوست الأحمر", "k2", brain=brain)
    history = [(t.role, t.text) for t in brain.requests[0].history]
    assert ("merchant", "عدّل البوست ده") in history
    assert all(role == "merchant" for role, _text in history)


@pytest.mark.asyncio
async def test_messages_pagination_before_seq(session):
    thread = await _thread(session)
    for i in range(3):
        await _send(session, thread, f"رسالة {i}", f"k{i}")
    page = await threads.list_messages(
        session, tenant_id=TENANT, user_id=USER, thread_id=thread.id, limit=2
    )
    assert [r.sequence_no for r in page] == [5, 6]
    older = await threads.list_messages(
        session,
        tenant_id=TENANT,
        user_id=USER,
        thread_id=thread.id,
        limit=2,
        before_seq=5,
    )
    assert [r.sequence_no for r in older] == [3, 4]


def _spec():
    return ContentSpec(
        spec_id="spec-1",
        intent=Intent(goal="sell_product", product_id=None, audience="نساء", angle="شتوي"),
        template=TemplateRef(template_id="t1", template_version=1),
        layers=(
            BackdropLayer(layer_id="bg", z=0, style="solid", colors=("#111111",)),
            TextLayer(layer_id="h", z=1, copy_key="headline", role="headline"),
        ),
        copy={"headline": "تشكيلة شتوية", "body": "خامة تقيلة", "cta": "اطلبي"},
        caption_copy_keys=("headline", "body", "cta"),
        facts_bindings=(FactBinding(fact_key="store_name"),),
        targets=(Target(channel="facebook", format="post_square", width=1080, height=1080),),
        valid_until=NOW + timedelta(days=7),
        provenance=Provenance(
            authored_by="assistant:brain-test",
            authored_at=NOW,
            source="assistant",
            backdrop_generated=True,
        ),
    )


@pytest.mark.asyncio
async def test_cards_persisted_and_chat_cannot_approve_publish_schedule(session):
    spec = _spec()
    await StudioStore(session).save_new_spec(
        tenant_id=TENANT,
        workspace_id=None,
        spec=spec,
        revision=make_revision(spec, author="u1", created_at=NOW, parent=None, parent_spec=None),
    )
    thread = await _thread(session)
    for action in (
        "approve",
        "publish",
        "schedule",
        "upgrade_autonomy",
        "link_account",
    ):
        brain = FakeBrain(proposal={"action": action, "params": {}})
        result = await _send(
            session,
            thread,
            "أوافق وانشر وجدول وارفع الاستقلالية واربط الحساب",
            f"key-{action}",
            brain=brain,
            context={
                "screen": "approval",
                "selected": {"kind": "spec", "id": "spec-1"},
            },
        )
        kinds = [c["kind"] for c in result["cards"]]
        assert "decision" in kinds and "refusal" in kinds, action
        # The card carries the full preview, not a blind headline.
        card = next(c for c in result["cards"] if c["kind"] == "decision")
        assert card["caption"] == "تشكيلة شتوية\nخامة تقيلة\nاطلبي"
        assert card["cta"] == "اطلبي"
        assert card["channel"] == "facebook"
        assert card["preview"]["targets"][0]["channel"] == "facebook"
        assert "image" in card["missing"] and "account" in card["missing"]
        assert card["revision"] == 1 and card["spec_hash"]
    row = await StudioStore(session).get_spec(tenant_id=TENANT, spec_id="spec-1")
    assert row.status == "in_review"  # nothing approved/published/scheduled
    # Cards survive reopening the thread exactly as returned.
    rows = await threads.list_messages(session, tenant_id=TENANT, user_id=USER, thread_id=thread.id)
    assistant = [r for r in rows if r.role == "assistant"]
    assert all("decision" in [c["kind"] for c in (r.cards or [])] for r in assistant)
    # Refusals were logged.
    events = (
        (
            await session.execute(
                sa.select(MarketingControlEvent).where(
                    MarketingControlEvent.tenant_id == TENANT,
                    MarketingControlEvent.allowed.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    assert {"approve", "publish", "schedule", "upgrade_autonomy", "link_account"} <= {
        e.action for e in events
    }


def test_thread_routes_registered_gated_and_free_text_only():
    from app.modules.marketing.routers import workspace as ws
    from app.modules.marketing.routers._deps import router

    paths = {(route.path, tuple(sorted(route.methods or ()))) for route in router.routes}
    expected = {
        ("/marketing/workspace/chat/threads", ("POST",)),
        ("/marketing/workspace/chat/threads", ("GET",)),
        ("/marketing/workspace/chat/threads/{thread_id}", ("GET",)),
        ("/marketing/workspace/chat/threads/{thread_id}", ("PATCH",)),
        ("/marketing/workspace/chat/threads/{thread_id}/messages", ("GET",)),
        ("/marketing/workspace/chat/threads/{thread_id}/messages", ("POST",)),
    }
    assert expected <= paths
    # No structured intent on the thread send path: free text only.
    assert "intent" not in ws.ChatSendIn.model_fields
    assert "idempotency_key" in ws.ChatSendIn.model_fields
    # Every thread handler passes the workspace surface gate (mode+apparel);
    # plan entitlement rides the shared router dependency.
    source = pathlib.Path(ws.__file__).read_text()
    for handler in (
        "create_chat_thread",
        "list_chat_threads",
        "get_chat_thread",
        "update_chat_thread",
        "list_chat_messages",
        "send_chat_message",
    ):
        body = source.split(f"async def {handler}")[1].split("\n@router.")[0]
        assert "_require_surface" in body, handler


@pytest.mark.asyncio
async def test_surface_gate_flag_off_and_non_apparel_404(monkeypatch):
    from fastapi import HTTPException

    from app.modules.marketing.routers import workspace as ws

    ctx = types.SimpleNamespace(session=None, tenant_id=TENANT, workspace_id=None)

    monkeypatch.setattr(ws, "workspace_mode", lambda raw=None: "off")
    with pytest.raises(HTTPException) as off:
        await ws._require_surface(ctx, write=True)
    assert off.value.status_code == 404

    monkeypatch.setattr(ws, "workspace_mode", lambda raw=None: "shadow")

    async def not_apparel(session, tenant_id, workspace_id=None):
        return False

    monkeypatch.setattr(ws, "is_brand_marketing_tenant", not_apparel)
    with pytest.raises(HTTPException) as locked:
        await ws._require_surface(ctx, write=True)
    assert locked.value.status_code == 404

    async def apparel(session, tenant_id, workspace_id=None):
        return True

    monkeypatch.setattr(ws, "is_brand_marketing_tenant", apparel)
    assert await ws._require_surface(ctx, write=True) == "shadow"


def test_migration_1402_chain_rls_and_manifest():
    migration = (
        _BACKEND / "migrations/versions/fe2026121402_marketing_chat_threads.py"
    ).read_text()
    assert 'revision: str = "fe2026121402"' in migration
    assert 'down_revision: str | None = "fe2026121401"' in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "marketing_chat_threads" in migration
    offboarding = (_BACKEND / "app/modules/identity/services/offboarding.py").read_text()
    assert '("public.marketing_chat_threads", "delete")' in offboarding
    # Messages (child) are deleted before threads (parent).
    assert offboarding.index("marketing_chat_messages") < offboarding.index(
        "marketing_chat_threads"
    )


@pytest.mark.asyncio
async def test_brain_adapter_serializes_history_as_turns():
    import json as _json

    from app.modules.marketing.models import registry
    from app.modules.marketing.models.adapters import (
        BrainAdapter,
        ChatReply,
        FakeTransport,
    )
    from app.modules.marketing.models.contracts import (
        BrainRequest,
        CallContext,
        ConversationTurn,
        Usage,
        VerifiedFact,
    )

    fake = FakeTransport(
        chat_replies=[
            ChatReply(
                text=_json.dumps(
                    {
                        "headline": "h",
                        "body": "b",
                        "cta": "c",
                        "claims": [{"text": "x", "fact_id": "store"}],
                    }
                ),
                usage=Usage(10, 5),
            )
        ]
    )
    env = {spec.flag_env: "on" for spec in registry.SPECS.values()}
    await BrainAdapter(fake, env=env).draft(
        BrainRequest(
            context=CallContext(tenant_id=TENANT, workspace_id=TENANT, user_id=USER),
            goal="خليه أقصر",
            facts=(VerifiedFact(fact_id="store", text="store=Funny Baby"),),
            history=(
                ConversationTurn(role="merchant", text="اعملي بوست"),
                ConversationTurn(role="assistant", text="عنوان\nنص"),
            ),
        )
    )
    sent = fake.chat_calls[0]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert sent[1]["content"] == "اعملي بوست"
    assert "Goal: خليه أقصر" in sent[3]["content"]

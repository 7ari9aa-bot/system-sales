"""Marketing Publish Gate tests (Brand Marketing).

Fake provider boundary only: no platform is ever called. The gate is
exercised against the in-memory store (identical semantics to the DB
store) with a fake adapter and fake fact provider, covering the
state machine, idempotency, hash-bound approval, fact re-checks,
Facebook native scheduling + pre-live drift, Instagram internal
scheduling, timeout-after-submit AMBIGUOUS + reconciliation probe,
verify-by-read-back, and the flag contract.
"""

from __future__ import annotations

import asyncio
import pathlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.core.errors import (
    CircuitOpenError,
    ConflictError,
    ExternalProviderError,
    NotFoundError,
    ValidationError,
)
from app.modules.marketing.publishing.adapters import (
    FacebookPublishAdapter,
    InstagramPublishAdapter,
    classify_provider_error,
)
from app.modules.marketing.publishing.contracts import (
    AccountSnapshot,
    ApprovalMismatchError,
    CurrentState,
    FactSnapshot,
    FactsUnavailableError,
    GateDisabledError,
    IdempotencyConflictError,
    ProviderNotSubmitted,
    ProviderOutcomeUnknown,
    ProviderPost,
    ProviderReceipt,
    ProviderRejected,
    PublishIntent,
    PublishRecord,
    approval_hash,
)
from app.modules.marketing.publishing.effects import InMemoryEffectRecorder
from app.modules.marketing.publishing.flags import PublishGateMode, publish_gate_mode
from app.modules.marketing.publishing.gate import PublishGate
from app.modules.marketing.publishing.states import (
    IllegalTransitionError,
    PublishStatus,
    assert_transition,
)
from app.modules.marketing.publishing.store import (
    ConcurrentUpdateError,
    InMemoryPublishStore,
)

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_TENANT = uuid.UUID("22222222-2222-2222-2222-222222222222")
T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
CAPTION = "تشكيلة الشتاء وصلت — 450 جنيه"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def facts(**over: Any) -> FactSnapshot:
    base = dict(
        product_refs=("prod-1",),
        price="450.00",
        currency="EGP",
        available=True,
        quantity=35,
        offer_id="offer-1",
        offer_ends_at=T0 + timedelta(days=7),
    )
    base.update(over)
    return FactSnapshot(**base)


def intent(
    *,
    platform: str = "instagram",
    scheduled_at: datetime | None = None,
    caption: str = CAPTION,
    fact_snapshot: FactSnapshot | None = None,
    key: str = "key-1",
    account_id: str = "acct-1",
) -> PublishIntent:
    scheduled_at = scheduled_at or T0 + timedelta(hours=2)
    fact_snapshot = fact_snapshot or facts()
    media = ("https://cdn.example.com/a.jpg",)
    return PublishIntent(
        tenant_id=TENANT,
        platform=platform,
        account_id=account_id,
        caption=caption,
        media_urls=media,
        facts=fact_snapshot,
        approval_hash=approval_hash(
            platform=platform,
            account_id=account_id,
            caption=caption,
            media_urls=media,
            link=None,
            scheduled_at=scheduled_at,
            facts=fact_snapshot,
        ),
        scheduled_at=scheduled_at,
        idempotency_key=key,
        approved_by=uuid.uuid4(),
        approved_at=T0,
    )


class FakeAdapter:
    """Platform boundary fake: scripted publish outcomes, readable posts."""

    def __init__(self) -> None:
        self.publish_calls: list[dict[str, Any]] = []
        self.delete_calls: list[str] = []
        self.posts: dict[str, ProviderPost] = {}
        self.outcomes: list[Any] = []  # receipt | exception, per publish call
        self.readable = True

    async def publish(
        self, credentials, *, caption, media_urls, link, schedule_at, media_format="feed"
    ):
        self.publish_calls.append(
            {
                "caption": caption,
                "media_urls": media_urls,
                "schedule_at": schedule_at,
                "media_format": media_format,
            }
        )
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is not None:
            return outcome
        post_id = f"post-{len(self.publish_calls)}"
        self.posts[post_id] = ProviderPost(
            post_id=post_id,
            caption=caption,
            permalink=f"https://example.com/{post_id}",
            published_at=None if schedule_at else T0 + timedelta(hours=2),
            scheduled_at=schedule_at,
            is_published=schedule_at is None,
        )
        return ProviderReceipt(post_id=post_id, scheduled_at=schedule_at)

    async def read_post(self, credentials, post_id):
        if not self.readable:
            return None
        return self.posts.get(post_id)

    async def find_candidates(self, credentials, *, caption, since, until):
        return [
            post
            for post in self.posts.values()
            if (post.caption or "").strip() == caption.strip()
            and (
                (post.published_at and since <= post.published_at <= until)
                or (post.scheduled_at and post.scheduled_at >= since)
            )
        ]

    async def delete_post(self, credentials, post_id):
        self.delete_calls.append(post_id)
        self.posts.pop(post_id, None)


class FakeFacts:
    def __init__(self) -> None:
        self.state = CurrentState(
            facts=facts(),
            account=AccountSnapshot(
                account_id="acct-1", connected=True, can_publish=True, credentials={"k": "v"}
            ),
        )
        self.error: Exception | None = None

    async def current_state(self, record: PublishRecord) -> CurrentState:
        if self.error is not None:
            raise self.error
        return self.state


class Harness:
    def __init__(self, mode: PublishGateMode = PublishGateMode.ON, *, checkpoint: bool = True):
        self.store = InMemoryPublishStore()
        self.adapter = FakeAdapter()
        self.facts = FakeFacts()
        self.effects = InMemoryEffectRecorder()
        self.checkpoints = 0

        async def _checkpoint() -> None:
            self.checkpoints += 1

        self.gate = PublishGate(
            self.store,
            {"facebook": self.adapter, "instagram": self.adapter},
            self.facts,
            self.effects,
            mode=mode,
            checkpoint=_checkpoint if checkpoint else None,
        )

    def schedule(self, publish_intent: PublishIntent | None = None, now: datetime = T0):
        return run(self.gate.schedule(publish_intent or intent(), now=now))

    def process(self, record: PublishRecord, now: datetime):
        return run(self.gate.process(TENANT, record.id, now=now))

    def events(self, record: PublishRecord) -> list[str]:
        return [e.event_type for e in run(self.store.list_events(TENANT, record.id))]


# ------------------------------------------------------------- states --


def test_state_machine_refuses_illegal_and_terminal_transitions():
    assert_transition(PublishStatus.SCHEDULED, PublishStatus.GATE_PENDING)
    assert_transition(PublishStatus.PUBLISHING, PublishStatus.AMBIGUOUS)
    assert_transition(PublishStatus.AMBIGUOUS, PublishStatus.PUBLISHED)
    for current, target in [
        (PublishStatus.SCHEDULED, PublishStatus.PUBLISHED),
        (PublishStatus.AMBIGUOUS, PublishStatus.PUBLISHING),  # never retry ambiguous
        (PublishStatus.AMBIGUOUS, PublishStatus.SCHEDULED),
        (PublishStatus.CANCELLED, PublishStatus.SCHEDULED),
        (PublishStatus.EXPIRED, PublishStatus.GATE_PENDING),
        (PublishStatus.VERIFIED, PublishStatus.PUBLISHING),
    ]:
        with pytest.raises(IllegalTransitionError):
            assert_transition(current, target)


def test_flag_contract_off_by_default_shadow_on_and_kill_switch():
    assert publish_gate_mode("off") is PublishGateMode.OFF
    assert publish_gate_mode("shadow") is PublishGateMode.SHADOW
    assert publish_gate_mode(" ON ") is PublishGateMode.ON
    assert publish_gate_mode("on", kill_switch=True) is PublishGateMode.OFF
    with pytest.raises(ValueError):
        publish_gate_mode("enabled")


def test_approval_hash_covers_price_but_not_stock_drain():
    base = dict(
        platform="instagram",
        account_id="acct-1",
        caption=CAPTION,
        media_urls=("https://cdn.example.com/a.jpg",),
        link=None,
        scheduled_at=T0,
    )
    assert approval_hash(**base, facts=facts(quantity=35)) == approval_hash(
        **base, facts=facts(quantity=90)
    )
    assert approval_hash(**base, facts=facts()) != approval_hash(
        **base, facts=facts(price="499.00")
    )


# ----------------------------------------------------------- schedule --


def test_schedule_is_idempotent_and_conflict_is_refused():
    h = Harness()
    first = h.schedule()
    again = h.schedule()
    assert again.id == first.id
    assert first.status is PublishStatus.SCHEDULED
    with pytest.raises(IdempotencyConflictError):
        h.schedule(intent(caption="نص مختلف تماما"))
    # Another tenant cannot read it.
    with pytest.raises(NotFoundError):
        run(h.gate.get(OTHER_TENANT, first.id))


def test_schedule_refuses_flag_off_bad_approval_and_bad_content():
    off = Harness(mode=PublishGateMode.OFF)
    with pytest.raises(GateDisabledError):
        off.schedule()

    h = Harness()
    bad = intent()
    object.__setattr__(bad, "approval_hash", "0" * 64)
    with pytest.raises(ApprovalMismatchError):
        h.schedule(bad)
    with pytest.raises(ValidationError):
        h.schedule(intent(caption="   "))


def test_shadow_schedules_and_checks_but_never_calls_adapter():
    h = Harness(mode=PublishGateMode.SHADOW)
    record = h.schedule()
    due = record.scheduled_at
    checked = h.process(record, due)
    assert checked.status is PublishStatus.SCHEDULED
    assert h.adapter.publish_calls == []
    assert "shadow_would_publish" in h.events(record)


def test_on_without_checkpoint_refuses_to_submit():
    h = Harness(checkpoint=False)
    record = h.schedule()
    with pytest.raises(GateDisabledError):
        h.process(record, record.scheduled_at)
    assert h.adapter.publish_calls == []


# ---------------------------------------------------- instagram (internal) --


def test_instagram_due_publish_verifies_by_read_back():
    h = Harness()
    record = h.schedule()
    early = h.process(record, T0 + timedelta(hours=1))
    assert early.status is PublishStatus.SCHEDULED
    assert h.adapter.publish_calls == []

    done = h.process(record, record.scheduled_at)
    assert done.status is PublishStatus.VERIFIED
    assert done.provider_post_id == "post-1"
    assert done.live_verified_at is not None
    assert len(h.adapter.publish_calls) == 1
    assert h.adapter.publish_calls[0]["schedule_at"] is None  # internal scheduling
    assert h.effects.status_of(done) == "COMPLETED"
    assert h.checkpoints >= 1  # claim committed before the adapter call
    assert h.events(record) == [
        "scheduled",
        "gate_pending",
        "publishing",
        "published",
        "verified",
    ]
    # Processing a verified record again never re-publishes.
    assert h.process(done, record.scheduled_at + timedelta(hours=1)).status is (
        PublishStatus.VERIFIED
    )
    assert len(h.adapter.publish_calls) == 1


def test_fact_drift_blocks_and_recovery_publishes():
    cases = [
        ("price_changed", facts(price="499.00"), {}),
        ("out_of_stock", facts(available=False, quantity=0), {}),
        ("offer_changed", facts(offer_id="offer-2"), {}),
        ("product_changed", facts(product_refs=("prod-2",)), {}),
    ]
    for reason, drifted, _ in cases:
        h = Harness()
        record = h.schedule()
        h.facts.state = CurrentState(facts=drifted, account=h.facts.state.account)
        blocked = h.process(record, record.scheduled_at)
        assert blocked.status is PublishStatus.BLOCKED, reason
        assert reason in blocked.blocked_reasons
        assert h.adapter.publish_calls == []
        # Facts match the approval again inside the window: publishes.
        h.facts.state = CurrentState(facts=facts(), account=h.facts.state.account)
        done = h.process(blocked, record.scheduled_at + timedelta(minutes=20))
        assert done.status is PublishStatus.VERIFIED, reason


def test_account_and_pause_and_facts_unavailable_block():
    for account, reason in [
        (AccountSnapshot("acct-1", connected=False, can_publish=False), "account_disconnected"),
        (AccountSnapshot("acct-9", connected=True, can_publish=True), "account_changed"),
        (AccountSnapshot("acct-1", connected=True, can_publish=False), "permission_missing"),
        (
            AccountSnapshot("acct-1", connected=True, can_publish=True, paused=True),
            "paused",
        ),
    ]:
        h = Harness()
        record = h.schedule()
        h.facts.state = CurrentState(facts=facts(), account=account)
        blocked = h.process(record, record.scheduled_at)
        assert blocked.status is PublishStatus.BLOCKED
        assert reason in blocked.blocked_reasons
        assert h.adapter.publish_calls == []

    h = Harness()
    record = h.schedule()
    h.facts.error = FactsUnavailableError("catalog down")
    blocked = h.process(record, record.scheduled_at)
    assert blocked.status is PublishStatus.BLOCKED
    assert blocked.blocked_reasons == ("facts_unavailable",)
    assert h.adapter.publish_calls == []


def test_blocked_record_expires_after_window():
    h = Harness()
    record = h.schedule()
    h.facts.state = CurrentState(facts=facts(price="1.00"), account=h.facts.state.account)
    blocked = h.process(record, record.scheduled_at)
    expired = h.process(blocked, record.expires_at + timedelta(seconds=1))
    assert expired.status is PublishStatus.EXPIRED
    assert h.adapter.publish_calls == []


def test_rejected_is_failed_proven_and_explicit_retry_works():
    h = Harness()
    h.adapter.outcomes = [ProviderRejected("content refused", provider_code="368")]
    record = h.schedule()
    failed = h.process(record, record.scheduled_at)
    assert failed.status is PublishStatus.FAILED
    assert failed.failure_proven_not_applied is True
    assert h.effects.status_of(failed) == "FAILED"

    retried = run(h.gate.retry_failed(TENANT, record.id, now=record.scheduled_at))
    assert retried.status is PublishStatus.SCHEDULED
    done = h.process(retried, record.scheduled_at + timedelta(minutes=1))
    assert done.status is PublishStatus.VERIFIED
    assert len(h.adapter.publish_calls) == 2


def test_not_submitted_blocks_and_sweep_retries():
    h = Harness()
    h.adapter.outcomes = [ProviderNotSubmitted("circuit breaker open")]
    record = h.schedule()
    blocked = h.process(record, record.scheduled_at)
    assert blocked.status is PublishStatus.BLOCKED
    assert blocked.blocked_reasons == ("provider_not_submitted",)
    done = h.process(blocked, record.scheduled_at + timedelta(minutes=16))
    assert done.status is PublishStatus.VERIFIED


def test_verify_not_found_yet_retries_without_republishing():
    h = Harness()
    record = h.schedule()
    h.adapter.readable = False
    published = h.process(record, record.scheduled_at)
    assert published.status is PublishStatus.PUBLISHED
    assert "verify_not_found_yet" in h.events(record)
    h.adapter.readable = True
    done = h.process(published, record.scheduled_at + timedelta(minutes=6))
    assert done.status is PublishStatus.VERIFIED
    assert len(h.adapter.publish_calls) == 1


def test_verify_caption_mismatch_becomes_ambiguous():
    h = Harness()
    record = h.schedule()
    original = h.adapter.publish

    async def lying_publish(
        credentials, *, caption, media_urls, link, schedule_at, media_format="feed"
    ):
        receipt = await original(
            credentials,
            caption=caption,
            media_urls=media_urls,
            link=link,
            schedule_at=schedule_at,
            media_format=media_format,
        )
        post = h.adapter.posts[receipt.post_id]
        h.adapter.posts[receipt.post_id] = ProviderPost(
            post_id=post.post_id, caption="نص تاني خالص", published_at=post.published_at
        )
        return receipt

    h.adapter.publish = lying_publish  # type: ignore[method-assign]
    ambiguous = h.process(record, record.scheduled_at)
    assert ambiguous.status is PublishStatus.AMBIGUOUS
    assert h.effects.status_of(ambiguous) == "AMBIGUOUS"


# ------------------------------------------------------ ambiguous / probe --


def test_timeout_after_submit_is_ambiguous_and_never_retried():
    h = Harness()
    h.adapter.outcomes = [ProviderOutcomeUnknown("read timeout")]
    record = h.schedule()
    ambiguous = h.process(record, record.scheduled_at)
    assert ambiguous.status is PublishStatus.AMBIGUOUS
    assert ambiguous.next_action_at is not None
    assert h.effects.status_of(ambiguous) == "AMBIGUOUS"

    # Probe finds nothing: still ambiguous, publish NOT re-attempted.
    probed = h.process(ambiguous, ambiguous.next_action_at)
    assert probed.status is PublishStatus.AMBIGUOUS
    assert probed.probe_attempts == 1
    assert len(h.adapter.publish_calls) == 1


def test_probe_found_reconciles_to_verified():
    h = Harness()
    h.adapter.outcomes = [ProviderOutcomeUnknown("read timeout")]
    record = h.schedule()
    ambiguous = h.process(record, record.scheduled_at)
    # Meta had in fact accepted it.
    h.adapter.posts["post-x"] = ProviderPost(
        post_id="post-x",
        caption=CAPTION,
        permalink="https://example.com/post-x",
        published_at=record.scheduled_at,
    )
    done = h.process(ambiguous, ambiguous.next_action_at)
    assert done.status is PublishStatus.VERIFIED
    assert done.provider_post_id == "post-x"
    assert len(h.adapter.publish_calls) == 1
    assert h.effects.status_of(done) == "COMPLETED"
    assert "probe_found" in h.events(record)


def test_probe_multiple_candidates_is_inconclusive():
    h = Harness()
    h.adapter.outcomes = [ProviderOutcomeUnknown("read timeout")]
    record = h.schedule()
    ambiguous = h.process(record, record.scheduled_at)
    for post_id in ("post-a", "post-b"):
        h.adapter.posts[post_id] = ProviderPost(
            post_id=post_id, caption=CAPTION, published_at=record.scheduled_at
        )
    probed = h.process(ambiguous, ambiguous.next_action_at)
    assert probed.status is PublishStatus.AMBIGUOUS
    assert probed.provider_post_id is None


def test_probe_escalates_after_budget_and_operator_resolves():
    h = Harness()
    h.adapter.outcomes = [ProviderOutcomeUnknown("read timeout")]
    record = h.schedule()
    ambiguous = h.process(record, record.scheduled_at)
    # Burn the probe budget.
    current = ambiguous
    for _ in range(8):
        assert current.next_action_at is not None
        current = h.process(current, current.next_action_at)
    assert current.status is PublishStatus.AMBIGUOUS
    assert current.escalated is True
    assert current.next_action_at is None
    assert len(h.adapter.publish_calls) == 1

    resolved = run(
        h.gate.resolve_ambiguous(
            TENANT,
            record.id,
            found_post_id=None,
            evidence="checked the account feed by hand: no such post",
            now=record.scheduled_at + timedelta(hours=3),
        )
    )
    assert resolved.status is PublishStatus.FAILED
    assert resolved.failure_proven_not_applied is True
    assert h.effects.status_of(resolved) == "FAILED"


def test_stale_publishing_claim_recovers_to_ambiguous():
    h = Harness()
    record = h.schedule()
    # Simulate a worker that claimed and died after the checkpoint.
    claimed = run(
        h.store.save(
            PublishRecord(
                **{
                    **record.__dict__,
                    "status": PublishStatus.PUBLISHING,
                    "submitted_at": record.scheduled_at,
                    "next_action_at": record.scheduled_at + timedelta(minutes=5),
                }
            ),
            expected_version=record.version,
        )
    )
    still_leased = h.process(claimed, record.scheduled_at + timedelta(minutes=1))
    assert still_leased.status is PublishStatus.PUBLISHING
    recovered = h.process(claimed, record.scheduled_at + timedelta(minutes=6))
    assert recovered.status is PublishStatus.AMBIGUOUS
    assert h.adapter.publish_calls == []


# ------------------------------------------------- facebook native schedule --


def test_facebook_native_schedule_then_live_verify():
    h = Harness()
    record = h.schedule(intent(platform="facebook"))
    # Sweep an hour before: submits into Meta's native schedule.
    submitted = h.process(record, record.scheduled_at - timedelta(minutes=30))
    assert submitted.status is PublishStatus.VERIFIED
    assert submitted.is_native_scheduled is True
    assert submitted.live_verified_at is None
    assert h.adapter.publish_calls[0]["schedule_at"] == record.scheduled_at
    assert "verified_scheduled" in h.events(record)

    # It goes live at the approved time; read-back stamps it.
    post = h.adapter.posts[submitted.provider_post_id]
    h.adapter.posts[post.post_id] = ProviderPost(
        post_id=post.post_id,
        caption=post.caption,
        permalink=post.permalink,
        published_at=record.scheduled_at,
        scheduled_at=None,
        is_published=True,
    )
    live = h.process(submitted, record.scheduled_at + timedelta(minutes=1))
    assert live.status is PublishStatus.VERIFIED
    assert live.live_verified_at is not None
    assert h.effects.status_of(live) == "COMPLETED"
    assert "verified_live" in h.events(record)


def test_facebook_pre_live_fact_drift_deletes_and_blocks():
    h = Harness()
    record = h.schedule(intent(platform="facebook"))
    submitted = h.process(record, record.scheduled_at - timedelta(minutes=30))
    assert submitted.is_native_scheduled
    h.facts.state = CurrentState(facts=facts(price="999.00"), account=h.facts.state.account)
    blocked = h.process(submitted, record.scheduled_at - timedelta(minutes=10))
    assert blocked.status is PublishStatus.BLOCKED
    assert "price_changed" in blocked.blocked_reasons
    assert h.adapter.delete_calls == [submitted.provider_post_id]


def test_facebook_too_close_for_native_waits_and_publishes_immediately():
    h = Harness()
    record = h.schedule(intent(platform="facebook"))
    deferred = h.process(record, record.scheduled_at - timedelta(minutes=5))
    assert deferred.status is PublishStatus.SCHEDULED
    assert h.adapter.publish_calls == []
    done = h.process(deferred, record.scheduled_at)
    assert done.status is PublishStatus.VERIFIED
    assert h.adapter.publish_calls[0]["schedule_at"] is None


def test_cancel_rules():
    h = Harness()
    record = h.schedule()
    cancelled = run(h.gate.cancel(TENANT, record.id, now=T0))
    assert cancelled.status is PublishStatus.CANCELLED
    assert h.process(cancelled, record.scheduled_at).status is PublishStatus.CANCELLED
    assert h.adapter.publish_calls == []

    # Verified native-scheduled can be cancelled (deleted at Meta).
    fb = h.schedule(intent(platform="facebook", key="fb-1"))
    submitted = h.process(fb, fb.scheduled_at - timedelta(minutes=30))
    cancelled_fb = run(h.gate.cancel(TENANT, fb.id, now=fb.scheduled_at - timedelta(minutes=20)))
    assert cancelled_fb.status is PublishStatus.CANCELLED
    assert h.adapter.delete_calls == [submitted.provider_post_id]

    # Ambiguous cannot be cancelled honestly.
    h.adapter.outcomes = [ProviderOutcomeUnknown("timeout")]
    ig = h.schedule(intent(key="ig-amb"))
    h.process(ig, ig.scheduled_at)
    with pytest.raises(ConflictError):
        run(h.gate.cancel(TENANT, ig.id, now=ig.scheduled_at))


def test_run_due_sweep_and_flag_off_noop():
    h = Harness()
    first = h.schedule(intent(key="a"))
    second = h.schedule(intent(key="b", caption="عرض تاني"))
    results = run(h.gate.run_due(TENANT, now=first.scheduled_at))
    assert {r.id for r in results} == {first.id, second.id}
    assert all(r.status is PublishStatus.VERIFIED for r in results)

    off = Harness(mode=PublishGateMode.OFF)
    assert run(off.gate.run_due(TENANT, now=T0)) == []


def test_concurrent_claim_loses_with_version_conflict():
    h = Harness()
    record = h.schedule()
    stale = run(h.store.get(TENANT, record.id))
    assert stale is not None
    run(h.store.save(stale, expected_version=stale.version))
    with pytest.raises(ConcurrentUpdateError):
        run(h.store.save(stale, expected_version=stale.version))


# ------------------------------------------------------- adapter boundary --


def test_provider_error_classification_is_structured():
    assert isinstance(classify_provider_error(httpx.ReadTimeout("t")), ProviderOutcomeUnknown)
    assert isinstance(classify_provider_error(httpx.ConnectError("c")), ProviderNotSubmitted)
    assert isinstance(classify_provider_error(httpx.ConnectTimeout("c")), ProviderNotSubmitted)
    assert isinstance(classify_provider_error(CircuitOpenError("open")), ProviderNotSubmitted)
    assert isinstance(classify_provider_error(ValueError("too long")), ProviderRejected)
    assert isinstance(
        classify_provider_error(
            ExternalProviderError("refused", details={"provider_http_status": 400})
        ),
        ProviderRejected,
    )
    assert isinstance(
        classify_provider_error(
            ExternalProviderError("boom", details={"provider_http_status": 503})
        ),
        ProviderOutcomeUnknown,
    )
    assert isinstance(
        classify_provider_error(
            ExternalProviderError(
                "limited", details={"provider_http_status": 400, "provider_error_code": 4}
            )
        ),
        ProviderNotSubmitted,
    )
    assert isinstance(
        classify_provider_error(ExternalProviderError("x", details={"outcome": "not_submitted"})),
        ProviderNotSubmitted,
    )
    # Unstructured provider error: outcome unproven, never guessed.
    assert isinstance(
        classify_provider_error(ExternalProviderError("mystery")), ProviderOutcomeUnknown
    )


class _FakeFacebookClient:
    def __init__(self) -> None:
        self.published: list[dict[str, Any]] = []
        self.scheduled_items = [
            {
                "id": "111_222",
                "message": CAPTION,
                "permalink_url": "https://facebook.com/111_222",
                "created_time": "2026-12-12T14:00:00+0000",
                "scheduled_publish_time": int((T0 + timedelta(hours=2)).timestamp()),
                "is_published": False,
            }
        ]

    async def publish_post(self, credentials, *, message, link, photo_urls, schedule_at):
        self.published.append({"message": message, "schedule_at": schedule_at})
        return "111_222"

    async def list_posts(self, credentials, *, limit, after, scheduled):
        return {"items": self.scheduled_items if scheduled else [], "next": None}

    async def delete_post(self, credentials, post_id):
        self.scheduled_items = []


def test_facebook_adapter_maps_native_schedule_and_read_back():
    client = _FakeFacebookClient()
    adapter = FacebookPublishAdapter(client=client)
    credentials = {"page_access_token": "tok", "account_id": "111"}
    receipt = run(
        adapter.publish(
            credentials,
            caption=CAPTION,
            media_urls=("https://cdn.example.com/a.jpg",),
            link=None,
            schedule_at=T0 + timedelta(hours=2),
        )
    )
    assert receipt.post_id == "111_222"
    assert receipt.scheduled_at == T0 + timedelta(hours=2)
    post = run(adapter.read_post(credentials, "111_222"))
    assert post is not None
    assert post.is_published is False
    assert post.scheduled_at == T0 + timedelta(hours=2)
    candidates = run(
        adapter.find_candidates(
            credentials, caption=CAPTION, since=T0, until=T0 + timedelta(hours=1)
        )
    )
    assert [c.post_id for c in candidates] == ["111_222"]
    with pytest.raises(ProviderNotSubmitted):
        run(adapter.read_post({}, "111_222"))


class _FakeInstagramClient:
    async def publish_post(self, credentials, image_urls, caption):
        return "ig-1"

    async def list_media(self, credentials, *, limit, after):
        return {
            "items": [
                {
                    "id": "ig-1",
                    "caption": CAPTION,
                    "permalink": "https://instagram.com/p/ig-1",
                    "timestamp": "2026-12-12T14:00:00+0000",
                }
            ],
            "next": None,
        }


def test_instagram_adapter_has_no_native_schedule_or_delete():
    adapter = InstagramPublishAdapter(client=_FakeInstagramClient())
    receipt = run(
        adapter.publish(
            {"account_id": "9"},
            caption=CAPTION,
            media_urls=("https://cdn.example.com/a.jpg",),
            link=None,
            schedule_at=None,
        )
    )
    assert receipt.post_id == "ig-1"
    with pytest.raises(ProviderRejected):
        run(
            adapter.publish(
                {"account_id": "9"},
                caption=CAPTION,
                media_urls=("https://cdn.example.com/a.jpg",),
                link=None,
                schedule_at=T0 + timedelta(hours=2),
            )
        )
    with pytest.raises(ProviderRejected):
        run(adapter.delete_post({"account_id": "9"}, "ig-1"))
    post = run(adapter.read_post({"account_id": "9"}, "ig-1"))
    assert post is not None and post.is_published is True


# ------------------------------------------------------------ static pins --

_BACKEND = pathlib.Path(__file__).resolve().parent.parent


def test_migration_revision_rls_and_offboarding_manifest():
    migration = (
        _BACKEND / "migrations/versions/fe2026121206_marketing_publish_gate.py"
    ).read_text()
    assert 'revision: str = "fe2026121206"' in migration
    assert 'down_revision: str | None = "fe2026121205"' in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "tenant_isolation" in migration
    assert "uq_marketing_publish_active_content" in migration
    for status in PublishStatus:
        assert status.value in migration
    offboarding = (_BACKEND / "app/modules/identity/services/offboarding.py").read_text()
    assert '("public.marketing_publish_records", "delete")' in offboarding
    assert '("public.marketing_publish_events", "delete")' in offboarding


def test_gate_is_the_only_marketing_caller_of_platform_adapters():
    marketing = _BACKEND / "app/modules/marketing"
    offenders = []
    for path in marketing.rglob("*.py"):
        if "publishing/adapters.py" in str(path):
            continue
        text = path.read_text()
        if ".publish_post(" in text or "facebook_pages" in text or "instagram_adapter" in text:
            offenders.append(str(path.relative_to(marketing)))
    assert offenders == []


def test_flag_defaults_off_in_settings():
    config = (_BACKEND / "app/core/config.py").read_text()
    assert 'marketing_publish_gate: str = "off"' in config


# ------------------------------------------------------------- DB-backed --


async def test_db_store_gate_round_trip(tenant_ctx) -> None:
    """Real Postgres: record + events + effect ledger through the gate.

    Checkpoint is a flush here because the fixture owns the outer
    transaction (rolled back); the worker composition commits.
    """
    from app.modules.marketing.publishing.effects import DbEffectRecorder
    from app.modules.marketing.publishing.store import DbPublishStore

    session = tenant_ctx.session
    tenant_id = tenant_ctx.tenant_id
    adapter = FakeAdapter()
    facts_provider = FakeFacts()

    async def checkpoint() -> None:
        await session.flush()

    gate = PublishGate(
        DbPublishStore(session),
        {"facebook": adapter, "instagram": adapter},
        facts_provider,
        DbEffectRecorder(session),
        mode=PublishGateMode.ON,
        checkpoint=checkpoint,
    )
    publish_intent = intent()
    object.__setattr__(publish_intent, "tenant_id", tenant_id)
    # approved_by is an FK to users: the intent factory's random UUID
    # violates it on real Postgres (and was masked as a conflict).
    object.__setattr__(publish_intent, "approved_by", tenant_ctx.user.id)
    record = await gate.schedule(publish_intent, now=T0)
    again = await gate.schedule(publish_intent, now=T0)
    assert again.id == record.id

    done = await gate.process(tenant_id, record.id, now=record.scheduled_at)
    assert done.status is PublishStatus.VERIFIED
    assert done.effect_id is not None
    events = await DbPublishStore(session).list_events(tenant_id, record.id)
    assert [e.event_type for e in events] == [
        "scheduled",
        "gate_pending",
        "publishing",
        "published",
        "verified",
    ]
    # Tenant isolation: another tenant reads nothing.
    assert await DbPublishStore(session).get(OTHER_TENANT, record.id) is None


async def test_db_probe_found_verify_mismatch_keeps_completed_effect(tenant_ctx) -> None:
    """COMPLETED -> AMBIGUOUS edge: probe-found reconciles the effect
    to COMPLETED, then verify read-back contradicts the post and the
    record returns to AMBIGUOUS. The ledger row must stay COMPLETED
    (that edge is illegal and the audit row is frozen), the gate must
    not raise mid-transition, and the next probe finding the post
    again must reconcile idempotently and verify."""
    from app.modules.effects.service import EffectService
    from app.modules.marketing.publishing.effects import DbEffectRecorder
    from app.modules.marketing.publishing.store import DbPublishStore

    session = tenant_ctx.session
    tenant_id = tenant_ctx.tenant_id

    class MismatchOnceAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.mismatch_next_read = True

        async def read_post(self, credentials, post_id):
            post = await super().read_post(credentials, post_id)
            if post is not None and self.mismatch_next_read:
                self.mismatch_next_read = False
                return ProviderPost(
                    post_id=post.post_id,
                    caption="نص مختلف عن المعتمد",
                    permalink=post.permalink,
                    published_at=post.published_at,
                )
            return post

    adapter = MismatchOnceAdapter()
    adapter.outcomes = [ProviderOutcomeUnknown("read timeout after submit")]

    async def checkpoint() -> None:
        await session.flush()

    gate = PublishGate(
        DbPublishStore(session),
        {"facebook": adapter, "instagram": adapter},
        FakeFacts(),
        DbEffectRecorder(session),
        mode=PublishGateMode.ON,
        checkpoint=checkpoint,
    )
    publish_intent = intent()
    object.__setattr__(publish_intent, "tenant_id", tenant_id)
    object.__setattr__(publish_intent, "approved_by", tenant_ctx.user.id)
    record = await gate.schedule(publish_intent, now=T0)

    ambiguous = await gate.process(tenant_id, record.id, now=record.scheduled_at)
    assert ambiguous.status is PublishStatus.AMBIGUOUS
    assert ambiguous.effect_id is not None
    effect = await EffectService.get(session, tenant_id, ambiguous.effect_id)
    assert effect.status == "AMBIGUOUS"

    # Meta had in fact accepted it; probe finds it, reconcile
    # completes the effect, verify read-back then contradicts it.
    adapter.posts["post-x"] = ProviderPost(
        post_id="post-x",
        caption=CAPTION,
        permalink="https://example.com/post-x",
        published_at=record.scheduled_at,
    )
    assert ambiguous.next_action_at is not None
    bounced = await gate.process(tenant_id, record.id, now=ambiguous.next_action_at)
    assert bounced.status is PublishStatus.AMBIGUOUS
    effect = await EffectService.get(session, tenant_id, ambiguous.effect_id)
    assert effect.status == "COMPLETED"

    # Next probe finds the same post again: reconcile is idempotent
    # on the COMPLETED effect and verify now agrees.
    assert bounced.next_action_at is not None
    done = await gate.process(tenant_id, record.id, now=bounced.next_action_at)
    assert done.status is PublishStatus.VERIFIED
    assert done.provider_post_id == "post-x"
    effect = await EffectService.get(session, tenant_id, ambiguous.effect_id)
    assert effect.status == "COMPLETED"
    assert len(adapter.publish_calls) == 1


def test_duplicate_active_content_with_new_key_is_refused():
    h = Harness()
    h.schedule(intent(key="first"))
    with pytest.raises(IdempotencyConflictError):
        h.schedule(intent(key="second"))
    # A different approved time is a legitimate repost.
    later = h.schedule(intent(key="third", scheduled_at=T0 + timedelta(hours=5)), now=T0)
    assert later.status is PublishStatus.SCHEDULED


def test_facebook_pre_live_drift_is_caught_by_the_sweep():
    h = Harness()
    record = h.schedule(intent(platform="facebook"))
    submitted = h.process(record, record.scheduled_at - timedelta(minutes=30))
    assert submitted.is_native_scheduled
    # The sweep wakes before the post goes live, not only at T.
    assert submitted.next_action_at is not None
    assert submitted.next_action_at < record.scheduled_at
    h.facts.state = CurrentState(
        facts=facts(available=False, quantity=0), account=h.facts.state.account
    )
    results = run(h.gate.run_due(TENANT, now=submitted.next_action_at))
    assert [r.status for r in results] == [PublishStatus.BLOCKED]
    assert h.adapter.delete_calls == [submitted.provider_post_id]


def test_kill_switch_cannot_be_bypassed_with_an_explicit_raw(monkeypatch):
    """M-E4: publish_gate_mode(raw=...) consulted the v2 kill switch
    only when raw was None, so an explicit raw resurrected a killed
    surface. Same shape in v2_flags.resolve_mode and the workspace
    control_mode — all three now consult the switch always; only an
    explicit kill_switch= states it outright (tests/drills)."""
    from types import SimpleNamespace

    import app.core.config as config
    from app.core.v2_flags import resolve_mode
    from app.modules.marketing.workspace_service import control_mode

    killed = SimpleNamespace(
        ai_v2_kill_switch=True,
        marketing_publish_gate="on",
        marketing_brand_workspace="on",
    )
    monkeypatch.setattr(config, "get_settings", lambda: killed)
    assert publish_gate_mode("on") is PublishGateMode.OFF
    assert publish_gate_mode() is PublishGateMode.OFF
    assert resolve_mode("ai_v2_read_kernel", "shadow") == "off"
    assert control_mode("on") == "off"
    assert control_mode() == "off"
    # The explicit override still parses raw (a drill stating the
    # switch state outright is not a bypass).
    assert publish_gate_mode("on", kill_switch=False) is PublishGateMode.ON
    assert resolve_mode("ai_v2_read_kernel", "shadow", kill_switch=False) == "shadow"
    assert control_mode("on", kill_switch=False) == "on"

"""The Publish Gate: the ONLY caller of platform publish adapters
for marketing content.

Flow per record (durable at every step, checkpoint-committed before
any external call):

    schedule (idempotent, hash-bound approval)
      -> SCHEDULED --(due)--> GATE_PENDING --fact re-check-->
           BLOCKED (drift: price/stock/offer/account/pause/window)
           PUBLISHING (claim persisted + committed, effect EXECUTING)
             -> PUBLISHED (receipt) -> read-back -> VERIFIED
             -> FAILED (proven rejection)
             -> BLOCKED (proven not submitted)
             -> AMBIGUOUS (timeout after submit / stale claim)
                  -> probe (kernel UNKNOWN machine) -> PUBLISHED
                  -> escalated AMBIGUOUS (operator decides; no retry)

Facebook uses Meta's native scheduling, submitted by the gate inside
the last hour before the approved time after a fresh fact re-check,
then re-checked again before it goes live (a drift deletes the
scheduled post at Meta and blocks). Instagram has no native
scheduling, so the internal scheduler (``run_due`` sweep) submits at
the approved time. ``next_action_at`` drives every sweep; there is
no second scheduler engine — the worker registers one recurring job
behind the flag, per tenant, like the v2 expiry sweeps.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.ai.kernel import contract as kernel_contract
from app.modules.ai.kernel import unknown as kernel_unknown
from app.modules.marketing.publishing.contracts import (
    BLOCKED_RECHECK_INTERVAL,
    CLAIM_LEASE,
    DEFAULT_WINDOW,
    FACEBOOK_NATIVE_MAX_LEAD,
    FACEBOOK_NATIVE_MIN_LEAD,
    FACEBOOK_NATIVE_SUBMIT_LEAD,
    MAX_ATTEMPTS,
    PLATFORMS,
    VERIFY_RETRY_INTERVAL,
    ApprovalMismatchError,
    CurrentState,
    FactProvider,
    FactsUnavailableError,
    GateDisabledError,
    PlatformAdapter,
    ProviderNotSubmitted,
    ProviderOutcomeUnknown,
    ProviderPost,
    ProviderRejected,
    PublishIntent,
    PublishRecord,
    approval_hash,
    content_hash,
    recheck_facts,
    request_fingerprint,
)
from app.modules.marketing.publishing.effects import EffectRecorder
from app.modules.marketing.publishing.platform_specs import validate_format
from app.modules.marketing.publishing.flags import PublishGateMode, publish_gate_mode
from app.modules.marketing.publishing.states import (
    EXPIRABLE_STATUSES,
    PublishStatus,
    assert_transition,
)
from app.modules.marketing.publishing.store import ConcurrentUpdateError, PublishStore

logger = logging.getLogger(__name__)

# Platform shape limits live in platform_specs (one table for spec
# compile + gate); the gateway clients re-validate at submit.

# The reconciliation probe. Meta publish has no provider idempotency
# key, so a not-found probe can NEVER prove the post did not land
# (kernel contract: external systems without provider idempotency
# cannot claim conclusive_not_found). Found resolves; not-found and
# inconclusive keep probing with backoff, then escalate to a human.
# Nobody auto-retries an AMBIGUOUS publish.
PUBLISH_PROBE = kernel_contract.ProbeSpec(
    kind=kernel_contract.ProbeKind.READ_BACK_STATE,
    description=(
        "list the account's recent published (and, on Facebook, scheduled) "
        "posts and match the approved caption inside the submit window"
    ),
    conclusive_not_found=False,
    max_attempts=8,
    initial_backoff_seconds=60,
    max_backoff_seconds=3600,
    deadline_seconds=24 * 3600,
)


async def _noop_checkpoint() -> None:
    return None


class PublishGate:
    def __init__(
        self,
        store: PublishStore,
        adapters: dict[str, PlatformAdapter],
        facts: FactProvider,
        effects: EffectRecorder,
        *,
        mode: PublishGateMode | None = None,
        checkpoint: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._store = store
        self._adapters = adapters
        self._facts = facts
        self._effects = effects
        self._mode_override = mode
        # Commits the claim transaction (and re-binds the tenant GUC).
        # Required in ON mode: without a durable PUBLISHING claim
        # before the adapter call, a crash could roll the claim back
        # and a later sweep would publish a second copy.
        self._checkpoint = checkpoint

    # ------------------------------------------------------------ mode --

    def mode(self) -> PublishGateMode:
        if self._mode_override is not None:
            return self._mode_override
        return publish_gate_mode()

    def _require_enabled(self) -> PublishGateMode:
        mode = self.mode()
        if mode is PublishGateMode.OFF:
            raise GateDisabledError("marketing publish gate is off (MARKETING_PUBLISH_GATE=off)")
        return mode

    # -------------------------------------------------------- schedule --

    async def schedule(
        self, intent: PublishIntent, *, now: datetime | None = None
    ) -> PublishRecord:
        """Record one approved post. Idempotent on the intent's key."""
        self._require_enabled()
        now = now or datetime.now(UTC)
        self._validate_intent(intent, now)
        record = PublishRecord(
            id=uuid.uuid4(),
            tenant_id=intent.tenant_id,
            platform=intent.platform,
            account_id=intent.account_id,
            idempotency_key=intent.idempotency_key,
            request_fingerprint=request_fingerprint(intent),
            content_hash=content_hash(
                platform=intent.platform,
                account_id=intent.account_id,
                caption=intent.caption,
                media_urls=intent.media_urls,
                link=intent.link,
                media_format=intent.media_format,
            ),
            media_format=intent.media_format,
            caption=intent.caption.strip(),
            media_urls=tuple(intent.media_urls),
            link=intent.link,
            approved_facts=intent.facts,
            approval_hash=intent.approval_hash,
            scheduled_at=intent.scheduled_at,
            expires_at=intent.expires_at or intent.scheduled_at + DEFAULT_WINDOW,
            approved_by=intent.approved_by,
            approved_at=intent.approved_at,
            task_id=intent.task_id,
            next_action_at=self._due_at(intent.platform, intent.scheduled_at),
            created_at=now,
            updated_at=now,
        )
        created = await self._store.create(record)
        if created.id == record.id:
            await self._store.append_event(
                created,
                "scheduled",
                from_status=None,
                to_status=PublishStatus.SCHEDULED,
                payload={"platform": created.platform, "scheduled_at": _iso(created.scheduled_at)},
            )
        return created

    def _validate_intent(self, intent: PublishIntent, now: datetime) -> None:
        if intent.platform not in PLATFORMS:
            raise ValidationError(f"platform must be one of {sorted(PLATFORMS)}")
        # One shape check for every format: feed/carousel need a
        # caption (it is also the reconciliation probe match key);
        # a story must NOT carry one — Instagram has no caption
        # field there, and inventing one would promise unseen text.
        reasons = validate_format(
            platform=intent.platform,
            media_format=intent.media_format,
            caption=intent.caption,
            media_urls=intent.media_urls,
            link=intent.link,
        )
        if reasons:
            raise ValidationError(
                f"{intent.platform}/{intent.media_format} violates platform "
                f"spec: {', '.join(reasons)}"
            )
        if not intent.idempotency_key.strip():
            raise ValidationError("idempotency_key is required")
        if intent.scheduled_at.tzinfo is None:
            raise ValidationError("scheduled_at must be timezone-aware")
        expires = intent.expires_at or intent.scheduled_at + DEFAULT_WINDOW
        if expires <= intent.scheduled_at:
            raise ValidationError("expires_at must be after scheduled_at")
        if expires <= now:
            raise ValidationError("the approved publish window has already passed")
        expected = approval_hash(
            platform=intent.platform,
            account_id=intent.account_id,
            caption=intent.caption,
            media_urls=intent.media_urls,
            link=intent.link,
            scheduled_at=intent.scheduled_at,
            facts=intent.facts,
            media_format=intent.media_format,
        )
        if expected != intent.approval_hash:
            raise ApprovalMismatchError(
                "approval hash does not cover this content, facts, account and schedule"
            )

    @staticmethod
    def _due_at(platform: str, scheduled_at: datetime) -> datetime:
        """When the sweep should first act on a SCHEDULED record."""
        if platform == "facebook":
            # Submit into Meta's native schedule inside the last hour.
            return scheduled_at - FACEBOOK_NATIVE_SUBMIT_LEAD
        return scheduled_at

    # ----------------------------------------------------------- reads --

    async def get(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> PublishRecord:
        record = await self._store.get(tenant_id, record_id)
        if record is None:
            raise NotFoundError("publish record not found")
        return record

    # ---------------------------------------------------------- cancel --

    async def cancel(
        self, tenant_id: uuid.UUID, record_id: uuid.UUID, *, now: datetime | None = None
    ) -> PublishRecord:
        """Cancel before the post is live. A live/unknown post cannot
        be honestly cancelled from here — that is a platform delete
        decision, not a state flip."""
        now = now or datetime.now(UTC)
        record = await self.get(tenant_id, record_id)
        if record.status in (PublishStatus.SCHEDULED, PublishStatus.BLOCKED):
            cancelled = await self._transition(
                record, PublishStatus.CANCELLED, "cancelled", now, next_action_at=None
            )
            if cancelled.effect_id is not None:
                await self._effects.mark_failed(cancelled, reason="cancelled before publish")
            return cancelled
        if record.status is PublishStatus.VERIFIED and record.is_native_scheduled:
            if self.mode() is not PublishGateMode.ON:
                # OFF/SHADOW must never call a platform adapter (the
                # flag contract). The scheduled post still exists at
                # Meta, so claiming "cancelled" would be a lie: refuse
                # honestly until the gate is on or an operator deletes
                # it at the platform.
                raise ConflictError(
                    "publish gate is not on; cannot delete the native-scheduled "
                    "post at the platform from here"
                )
            current = await self._current_state(record)
            adapter = self._adapter(record)
            await adapter.delete_post(current.account.credentials, record.provider_post_id or "")
            cancelled = await self._transition(
                record,
                PublishStatus.CANCELLED,
                "cancelled_native_scheduled",
                now,
                next_action_at=None,
            )
            if cancelled.effect_id is not None:
                await self._effects.mark_failed(
                    cancelled, reason="native-scheduled post cancelled before going live"
                )
            return cancelled
        raise ConflictError(f"a {record.status.value} publish cannot be cancelled through the gate")

    async def retry_failed(
        self, tenant_id: uuid.UUID, record_id: uuid.UUID, *, now: datetime | None = None
    ) -> PublishRecord:
        """Explicit retry of a proven-not-applied failure only."""
        now = now or datetime.now(UTC)
        self._require_enabled()
        record = await self.get(tenant_id, record_id)
        if record.status is not PublishStatus.FAILED:
            raise ConflictError(f"only a failed publish can be retried (now {record.status.value})")
        if not record.failure_proven_not_applied:
            raise ConflictError("failure was not proven not-applied; reconcile, never retry")
        if record.attempts >= MAX_ATTEMPTS:
            raise ConflictError(f"publish already attempted {record.attempts} times")
        if now > record.expires_at:
            raise ConflictError("the approved publish window has passed; re-approve")
        return await self._transition(
            record,
            PublishStatus.SCHEDULED,
            "retry_scheduled",
            now,
            provider_post_id=None,
            provider_permalink=None,
            provider_scheduled_at=None,
            submitted_at=None,
            failure_reason=None,
            failure_proven_not_applied=False,
            next_action_at=min(now, self._due_at(record.platform, record.scheduled_at)),
        )

    async def resolve_ambiguous(
        self,
        tenant_id: uuid.UUID,
        record_id: uuid.UUID,
        *,
        found_post_id: str | None,
        evidence: str,
        now: datetime | None = None,
    ) -> PublishRecord:
        """Operator resolution of an escalated AMBIGUOUS record.

        ``found_post_id`` set = the post exists at the platform;
        ``None`` = the operator attests it does not. Either way the
        evidence note is recorded — this is the human decision the
        kernel UNKNOWN machine escalates to, never a guess.
        """
        now = now or datetime.now(UTC)
        if not evidence.strip():
            raise ValidationError("operator resolution needs an evidence note")
        record = await self.get(tenant_id, record_id)
        if record.status is not PublishStatus.AMBIGUOUS:
            raise ConflictError(
                f"only an ambiguous publish can be resolved ({record.status.value})"
            )
        if found_post_id:
            record = await self._transition(
                record,
                PublishStatus.PUBLISHED,
                "ambiguous_resolved_found",
                now,
                provider_post_id=found_post_id,
                published_at=record.published_at or now,
                next_action_at=now,
                payload={"evidence": evidence},
            )
            await self._effects.reconcile_completed(record)
            return record
        record = await self._transition(
            record,
            PublishStatus.FAILED,
            "ambiguous_resolved_not_applied",
            now,
            failure_reason=f"operator attested not applied: {evidence}",
            failure_proven_not_applied=True,
            next_action_at=None,
            payload={"evidence": evidence},
        )
        await self._effects.reconcile_failed(record, reason=record.failure_reason or evidence)
        return record

    # --------------------------------------------------------- process --

    async def run_due(
        self, tenant_id: uuid.UUID, *, now: datetime | None = None, limit: int = 50
    ) -> list[PublishRecord]:
        """Internal scheduler sweep for one tenant (the IG scheduler,
        the FB native-submit/pre-live checks, probes and verifies).

        One record failing never stops the sweep; a concurrent worker
        winning a claim is a skip, not an error.
        """
        mode = self.mode()
        if mode is PublishGateMode.OFF:
            return []
        now = now or datetime.now(UTC)
        due = await self._store.list_due(tenant_id, now=now, limit=max(1, min(limit, 200)))
        results: list[PublishRecord] = []
        for record in due:
            try:
                results.append(await self.process(tenant_id, record.id, now=now))
            except ConcurrentUpdateError:
                logger.info("marketing.publish claim lost record=%s", record.id)
            except Exception:  # noqa: BLE001 - one bad record must not stop the sweep
                logger.exception("marketing.publish sweep failed record=%s", record.id)
        return results

    async def process(
        self, tenant_id: uuid.UUID, record_id: uuid.UUID, *, now: datetime | None = None
    ) -> PublishRecord:
        """Advance one record by exactly the step its state calls for."""
        mode = self.mode()
        if mode is PublishGateMode.OFF:
            raise GateDisabledError("marketing publish gate is off (MARKETING_PUBLISH_GATE=off)")
        now = now or datetime.now(UTC)
        record = await self.get(tenant_id, record_id)

        if mode is PublishGateMode.SHADOW and record.status not in (
            PublishStatus.SCHEDULED,
            PublishStatus.BLOCKED,
            PublishStatus.GATE_PENDING,
        ):
            # Shadow runs the fact re-check only; it never calls a
            # platform adapter — not even read-back/probe/delete paths
            # for records submitted before a flip to shadow.
            return record
        if record.status in EXPIRABLE_STATUSES and now > record.expires_at:
            expired = await self._transition(
                record, PublishStatus.EXPIRED, "expired", now, next_action_at=None
            )
            if expired.effect_id is not None:
                await self._effects.mark_failed(expired, reason="publish window expired")
            return expired
        if record.status in (
            PublishStatus.SCHEDULED,
            PublishStatus.BLOCKED,
            PublishStatus.GATE_PENDING,
        ):
            return await self._gate_check_and_maybe_publish(record, mode=mode, now=now)
        if record.status is PublishStatus.PUBLISHING:
            return await self._recover_stale_claim(record, now=now)
        if record.status is PublishStatus.AMBIGUOUS:
            return await self._probe(record, now=now)
        if record.status is PublishStatus.PUBLISHED:
            return await self._verify(record, now=now)
        if record.status is PublishStatus.VERIFIED and record.is_native_scheduled:
            return await self._pre_live_check(record, now=now)
        return record  # terminal: nothing to do

    async def _gate_check_and_maybe_publish(
        self, record: PublishRecord, *, mode: PublishGateMode, now: datetime
    ) -> PublishRecord:
        due_at = self._due_at(record.platform, record.scheduled_at)
        if record.status is PublishStatus.SCHEDULED and now < due_at:
            return record  # not due; sweep claimed it early
        if record.status is not PublishStatus.GATE_PENDING:
            record = await self._transition(
                record, PublishStatus.GATE_PENDING, "gate_pending", now, next_action_at=now
            )
        try:
            current = await self._current_state(record)
        except FactsUnavailableError as exc:
            return await self._block(record, ("facts_unavailable",), now, detail=str(exc))
        check = recheck_facts(
            approved_facts=record.approved_facts,
            current=current,
            expected_account_id=record.account_id,
            expected_approval_hash=record.approval_hash,
            platform=record.platform,
            caption=record.caption,
            media_urls=record.media_urls,
            link=record.link,
            scheduled_at=record.scheduled_at,
            expires_at=record.expires_at,
            now=now,
            media_format=record.media_format,
        )
        if not check.passed:
            return await self._block(record, check.reasons, now)

        # Facts match the approval. Decide submit timing per platform.
        schedule_at: datetime | None = None
        if record.platform == "facebook":
            lead = record.scheduled_at - now
            if lead >= FACEBOOK_NATIVE_MIN_LEAD:
                if lead > FACEBOOK_NATIVE_MAX_LEAD:
                    return await self._defer(record, due_at, now, "outside_native_window")
                schedule_at = record.scheduled_at  # native scheduling at Meta
            elif lead > timedelta(0):
                # Too close for Meta's native minimum, not yet due:
                # wait and publish immediately at the approved time.
                return await self._defer(record, record.scheduled_at, now, "awaiting_due_time")
        elif now < record.scheduled_at:
            return await self._defer(record, record.scheduled_at, now, "awaiting_due_time")

        if mode is PublishGateMode.SHADOW:
            record = await self._save(
                replace(record, last_checked_at=now, blocked_reasons=(), next_action_at=due_at)
            )
            await self._store.append_event(
                record,
                "shadow_would_publish",
                from_status=PublishStatus.GATE_PENDING,
                to_status=PublishStatus.GATE_PENDING,
                payload={"schedule_at": _iso(schedule_at) if schedule_at else None},
            )
            return await self._transition(
                record,
                PublishStatus.SCHEDULED,
                "shadow_deferred",
                now,
                next_action_at=now + BLOCKED_RECHECK_INTERVAL,
            )
        return await self._submit(record, current, schedule_at=schedule_at, now=now)

    async def _submit(
        self,
        record: PublishRecord,
        current: CurrentState,
        *,
        schedule_at: datetime | None,
        now: datetime,
    ) -> PublishRecord:
        if self._checkpoint is None:
            raise GateDisabledError(
                "publish gate ON requires a checkpoint commit before submit; "
                "refusing to publish on an uncommitted claim"
            )
        if record.effect_id is None:
            effect_id = await self._effects.record_intent(record)
            record = await self._save(replace(record, effect_id=effect_id))
        record = await self._transition(
            record,
            PublishStatus.PUBLISHING,
            "publishing",
            now,
            attempts=record.attempts + 1,
            submitted_at=now,
            blocked_reasons=(),
            next_action_at=now + CLAIM_LEASE,
            payload={"schedule_at": _iso(schedule_at) if schedule_at else None},
        )
        await self._effects.mark_executing(record)
        # Durable claim BEFORE the external call. A crash after this
        # point leaves PUBLISHING, which recovers to AMBIGUOUS+probe —
        # never to a silent second submit.
        await self._checkpoint()
        adapter = self._adapter(record)
        try:
            receipt = await adapter.publish(
                current.account.credentials,
                caption=record.caption,
                media_urls=record.media_urls,
                link=record.link,
                schedule_at=schedule_at,
                media_format=record.media_format,
            )
        except ProviderRejected as exc:
            record = await self._transition(
                record,
                PublishStatus.FAILED,
                "publish_rejected",
                now,
                failure_reason=exc.reason,
                failure_proven_not_applied=True,
                next_action_at=None,
                payload={"provider_code": exc.provider_code},
            )
            await self._effects.mark_failed(record, reason=exc.reason)
            await self._checkpoint()
            return record
        except ProviderNotSubmitted as exc:
            record = await self._block(record, ("provider_not_submitted",), now, detail=exc.reason)
            await self._checkpoint()
            return record
        except ProviderOutcomeUnknown as exc:
            return await self._mark_ambiguous(record, exc.reason, now)
        record = await self._transition(
            record,
            PublishStatus.PUBLISHED,
            "published",
            now,
            provider_post_id=receipt.post_id,
            provider_permalink=receipt.permalink,
            provider_scheduled_at=receipt.scheduled_at,
            published_at=None if receipt.scheduled_at else now,
            next_action_at=now,
        )
        await self._checkpoint()
        return await self._verify(record, now=now)

    async def _mark_ambiguous(
        self, record: PublishRecord, reason: str, now: datetime
    ) -> PublishRecord:
        record = await self._transition(
            record,
            PublishStatus.AMBIGUOUS,
            "ambiguous",
            now,
            failure_reason=reason,
            failure_proven_not_applied=False,
            probe_attempts=0,
            escalated=False,
            next_action_at=now + timedelta(seconds=PUBLISH_PROBE.initial_backoff_seconds),
            payload={"reason": reason},
        )
        await self._effects.mark_ambiguous(record, reason=reason)
        await self._checkpoint()
        logger.warning("marketing.publish ambiguous record=%s reason=%s", record.id, reason)
        return record

    async def _recover_stale_claim(self, record: PublishRecord, *, now: datetime) -> PublishRecord:
        if record.next_action_at is not None and now < record.next_action_at:
            return record  # claim still inside its lease; owner may be working
        return await self._mark_ambiguous(
            record, "stale publishing claim: worker died after claim, outcome unproven", now
        )

    # ----------------------------------------------------------- probe --

    async def _probe(self, record: PublishRecord, *, now: datetime) -> PublishRecord:
        """One reconciliation probe through the kernel UNKNOWN machine."""
        try:
            current = await self._current_state(record)
        except FactsUnavailableError:
            return await self._save(replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL))
        adapter = self._adapter(record)
        if record.media_format == "story":
            # A story has no caption, so caption-matching candidates
            # would be attribution by guesswork. Probe stays
            # inconclusive and escalates to a human — never a retry.
            candidates = []
            outcome = kernel_unknown.ProbeOutcome.INCONCLUSIVE
            attempts = record.probe_attempts + 1
            elapsed = int((now - (record.submitted_at or now)).total_seconds())
            resolution = kernel_unknown.resolve(
                PUBLISH_PROBE, outcome, attempt=attempts, elapsed_seconds=elapsed
            )
            escalated = (
                record.escalated
                or resolution.state is kernel_unknown.ResolutionState.ESCALATED
            )
            delay = resolution.next_probe_delay_seconds
            record = await self._save(
                replace(
                    record,
                    probe_attempts=attempts,
                    escalated=escalated,
                    last_checked_at=now,
                    next_action_at=now + timedelta(seconds=delay) if delay else None,
                )
            )
            await self._store.append_event(
                record,
                "probe_escalated" if escalated and delay is None else "probe_inconclusive",
                from_status=PublishStatus.AMBIGUOUS,
                to_status=PublishStatus.AMBIGUOUS,
                payload={
                    "outcome": outcome.value,
                    "attempt": attempts,
                    "escalated": escalated,
                    "reason": "story_has_no_caption_probe_key",
                },
            )
            await self._checkpoint_or_noop()
            return record
        since = (record.submitted_at or record.scheduled_at) - timedelta(minutes=5)
        try:
            candidates = await adapter.find_candidates(
                current.account.credentials, caption=record.caption, since=since, until=now
            )
        except (ProviderNotSubmitted, ProviderOutcomeUnknown, ProviderRejected):
            candidates = []
            outcome = kernel_unknown.ProbeOutcome.INCONCLUSIVE
        else:
            fresh = []
            for candidate in candidates:
                owner = await self._store.find_by_provider_post(
                    record.tenant_id, record.platform, candidate.post_id
                )
                if owner is None or owner.id == record.id:
                    fresh.append(candidate)
            if len(fresh) == 1:
                return await self._probe_found(record, fresh[0], now)
            # Zero matches proves nothing (no provider idempotency);
            # several matches cannot be attributed honestly.
            outcome = (
                kernel_unknown.ProbeOutcome.NOT_FOUND
                if not fresh
                else kernel_unknown.ProbeOutcome.INCONCLUSIVE
            )

        attempts = record.probe_attempts + 1
        elapsed = int((now - (record.submitted_at or now)).total_seconds())
        resolution = kernel_unknown.resolve(
            PUBLISH_PROBE, outcome, attempt=attempts, elapsed_seconds=elapsed
        )
        escalated = record.escalated or resolution.state is kernel_unknown.ResolutionState.ESCALATED
        delay = resolution.next_probe_delay_seconds
        record = await self._save(
            replace(
                record,
                probe_attempts=attempts,
                escalated=escalated,
                last_checked_at=now,
                next_action_at=now + timedelta(seconds=delay) if delay else None,
            )
        )
        await self._store.append_event(
            record,
            "probe_escalated" if escalated and delay is None else "probe_inconclusive",
            from_status=PublishStatus.AMBIGUOUS,
            to_status=PublishStatus.AMBIGUOUS,
            payload={"outcome": outcome.value, "attempt": attempts, "escalated": escalated},
        )
        await self._checkpoint_or_noop()
        if escalated:
            logger.warning("marketing.publish ambiguous escalated record=%s", record.id)
        return record

    async def _probe_found(
        self, record: PublishRecord, post: ProviderPost, now: datetime
    ) -> PublishRecord:
        record = await self._transition(
            record,
            PublishStatus.PUBLISHED,
            "probe_found",
            now,
            provider_post_id=post.post_id,
            provider_permalink=post.permalink,
            provider_scheduled_at=post.scheduled_at,
            published_at=post.published_at or (None if post.scheduled_at else now),
            failure_reason=None,
            next_action_at=now,
        )
        await self._effects.reconcile_completed(record)
        await self._checkpoint_or_noop()
        return await self._verify(record, now=now)

    # ---------------------------------------------------------- verify --

    async def _verify(self, record: PublishRecord, *, now: datetime) -> PublishRecord:
        """Read the actual post back; a receipt alone is not proof."""
        if not record.provider_post_id:
            return await self._mark_ambiguous(record, "published without a provider post id", now)
        try:
            current = await self._current_state(record)
            post = await self._adapter(record).read_post(
                current.account.credentials, record.provider_post_id
            )
        except FactsUnavailableError:
            return await self._save(replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL))
        except (ProviderNotSubmitted, ProviderOutcomeUnknown, ProviderRejected):
            return await self._save(replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL))

        if post is None:
            # Accepted a moment ago, not readable yet (eventual
            # consistency) or deleted. Retry verify; never re-publish.
            record = await self._save(
                replace(
                    record,
                    last_checked_at=now,
                    next_action_at=now + VERIFY_RETRY_INTERVAL,
                )
            )
            await self._store.append_event(
                record,
                "verify_not_found_yet",
                from_status=PublishStatus.PUBLISHED,
                to_status=PublishStatus.PUBLISHED,
                payload={"provider_post_id": record.provider_post_id},
            )
            return record
        if record.media_format != "story" and (post.caption or "").strip() != (
            record.caption.strip()
        ):
            return await self._mark_ambiguous(
                record, "read-back caption does not match the approved caption", now
            )
        native = post.scheduled_at is not None and not post.is_published
        record = await self._transition(
            record,
            PublishStatus.VERIFIED,
            "verified_scheduled" if native else "verified",
            now,
            provider_permalink=post.permalink or record.provider_permalink,
            provider_scheduled_at=post.scheduled_at or record.provider_scheduled_at,
            published_at=record.published_at or post.published_at,
            verified_at=now,
            live_verified_at=None if native else now,
            next_action_at=(
                min(post.scheduled_at, now + BLOCKED_RECHECK_INTERVAL) if native else None
            ),
        )
        if not native:
            # Native-scheduled: the effect completes when the post is
            # verified live, not when Meta accepts the schedule.
            await self._effects.mark_completed(record)
        await self._checkpoint_or_noop()
        return record

    async def _pre_live_check(self, record: PublishRecord, *, now: datetime) -> PublishRecord:
        """Facebook native-scheduled, verified as scheduled, not live.

        Facts are re-checked until it goes live: a drift deletes the
        scheduled post at Meta and blocks; after the approved time the
        live post is read back and ``live_verified_at`` is stamped.
        """
        try:
            current = await self._current_state(record)
        except FactsUnavailableError:
            return await self._save(replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL))
        adapter = self._adapter(record)
        if now >= record.scheduled_at:
            try:
                post = await adapter.read_post(
                    current.account.credentials, record.provider_post_id or ""
                )
            except (ProviderNotSubmitted, ProviderOutcomeUnknown, ProviderRejected):
                post = None
            if post is not None and post.is_published:
                record = await self._save(
                    replace(
                        record,
                        live_verified_at=now,
                        published_at=post.published_at or record.scheduled_at,
                        provider_permalink=post.permalink or record.provider_permalink,
                        provider_scheduled_at=record.provider_scheduled_at,
                        next_action_at=None,
                        last_checked_at=now,
                    )
                )
                await self._effects.mark_completed(record)
                await self._store.append_event(
                    record,
                    "verified_live",
                    from_status=PublishStatus.VERIFIED,
                    to_status=PublishStatus.VERIFIED,
                    payload={"provider_post_id": record.provider_post_id},
                )
                await self._checkpoint_or_noop()
                return record
            return await self._save(replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL))

        check = recheck_facts(
            approved_facts=record.approved_facts,
            current=current,
            expected_account_id=record.account_id,
            expected_approval_hash=record.approval_hash,
            platform=record.platform,
            caption=record.caption,
            media_urls=record.media_urls,
            link=record.link,
            scheduled_at=record.scheduled_at,
            expires_at=record.expires_at,
            now=now,
            media_format=record.media_format,
        )
        if check.passed:
            return await self._save(
                replace(
                    record,
                    last_checked_at=now,
                    next_action_at=min(record.scheduled_at, now + BLOCKED_RECHECK_INTERVAL),
                )
            )
        # Drift before going live: delete at Meta first, then block.
        # If the delete outcome is unknown the post may still go live,
        # so the record stays VERIFIED and the sweep retries the
        # delete — it never claims blocked while Meta may publish.
        try:
            await adapter.delete_post(current.account.credentials, record.provider_post_id or "")
        except ProviderOutcomeUnknown:
            return await self._save(replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL))
        except ProviderNotSubmitted:
            return await self._save(replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL))
        except ProviderRejected as exc:
            # Meta refused the delete (permission, already gone, ...).
            # The post may still go live, so stay VERIFIED, record the
            # refusal, and retry — never claim blocked dishonestly.
            record = await self._save(
                replace(record, next_action_at=now + VERIFY_RETRY_INTERVAL, last_checked_at=now)
            )
            await self._store.append_event(
                record,
                "pre_live_delete_rejected",
                from_status=PublishStatus.VERIFIED,
                to_status=PublishStatus.VERIFIED,
                payload={"reason": exc.reason, "reasons": list(check.reasons)},
            )
            return record
        return await self._block(record, check.reasons, now)

    # --------------------------------------------------------- helpers --

    def _adapter(self, record: PublishRecord) -> PlatformAdapter:
        adapter = self._adapters.get(record.platform)
        if adapter is None:
            raise GateDisabledError(f"no publish adapter wired for {record.platform}")
        return adapter

    async def _current_state(self, record: PublishRecord) -> CurrentState:
        return await self._facts.current_state(record)

    async def _checkpoint_or_noop(self) -> None:
        if self._checkpoint is not None:
            await self._checkpoint()

    async def _save(self, record: PublishRecord) -> PublishRecord:
        return await self._store.save(record, expected_version=record.version)

    async def _transition(
        self,
        record: PublishRecord,
        target: PublishStatus,
        event_type: str,
        now: datetime,
        *,
        payload: dict[str, Any] | None = None,
        **changes: Any,
    ) -> PublishRecord:
        assert_transition(record.status, target)
        saved = await self._save(replace(record, status=target, updated_at=now, **changes))
        await self._store.append_event(
            saved,
            event_type,
            from_status=record.status,
            to_status=target,
            payload=payload or {},
        )
        return saved

    async def _block(
        self,
        record: PublishRecord,
        reasons: tuple[str, ...],
        now: datetime,
        *,
        detail: str | None = None,
    ) -> PublishRecord:
        next_action = min(now + BLOCKED_RECHECK_INTERVAL, record.expires_at)
        return await self._transition(
            record,
            PublishStatus.BLOCKED,
            "blocked",
            now,
            blocked_reasons=reasons,
            last_checked_at=now,
            next_action_at=next_action,
            payload={"reasons": list(reasons), "detail": detail},
        )

    async def _defer(
        self, record: PublishRecord, when: datetime, now: datetime, reason: str
    ) -> PublishRecord:
        return await self._transition(
            record,
            PublishStatus.SCHEDULED,
            "deferred",
            now,
            last_checked_at=now,
            blocked_reasons=(),
            next_action_at=when,
            payload={"reason": reason, "next_action_at": _iso(when)},
        )


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value else None

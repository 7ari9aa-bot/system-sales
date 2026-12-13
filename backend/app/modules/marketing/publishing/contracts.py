"""Publish Gate contracts: content, facts, approval hash, provider boundary.

The gate never trusts the approval-time snapshot at publish time. An
approval is bound by hash to the exact content + facts + account +
schedule the merchant approved; immediately before submit the gate
re-reads the current facts through :class:`FactProvider` and re-checks
every field. Any drift blocks the publish — the merchant re-approves,
the gate never silently publishes a different price/offer/account.

Provider outcomes are classified at the adapter boundary into three
honest kinds, never guessed from prose:

- :class:`ProviderRejected` — proven not applied (Meta answered with
  a refusal). Safe to mark FAILED.
- :class:`ProviderNotSubmitted` — proven the publish call never
  reached Meta (missing credentials, circuit breaker open, connect
  failure, container still processing). Safe to BLOCK and retry later.
- :class:`ProviderOutcomeUnknown` — the request may have been
  accepted (read timeout, dropped connection, 5xx, unparseable 2xx).
  This is the kernel UNKNOWN case: AMBIGUOUS + probe, never retry.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from app.modules.marketing.publishing.states import PublishStatus

PLATFORMS: frozenset[str] = frozenset({"facebook", "instagram"})

# Meta's own bounds for a native Facebook scheduled post (Pages API):
# between 10 minutes and 30 days after the request. The gate submits
# inside the last hour before the approved time, so the fact re-check
# is fresh and the drift window at Meta stays small; a fact change
# after submit is caught by the pre-live re-check sweep, which deletes
# the scheduled post and blocks.
FACEBOOK_NATIVE_MIN_LEAD = timedelta(minutes=10)
FACEBOOK_NATIVE_MAX_LEAD = timedelta(days=30)
FACEBOOK_NATIVE_SUBMIT_LEAD = timedelta(minutes=60)

# Instagram has no native scheduling: the internal scheduler submits
# at the approved time. A publish may still go out late inside the
# approved window (worker downtime), never after ``expires_at``.
DEFAULT_WINDOW = timedelta(hours=6)

MAX_ATTEMPTS = 3
# A PUBLISHING claim older than this with no outcome is a dead worker:
# the submit may or may not have landed, so it becomes AMBIGUOUS.
CLAIM_LEASE = timedelta(minutes=5)
BLOCKED_RECHECK_INTERVAL = timedelta(minutes=15)
VERIFY_RETRY_INTERVAL = timedelta(minutes=5)


class PublishGateError(ValueError):
    """Base for gate refusals that change nothing."""


class GateDisabledError(PublishGateError):
    """The publish gate flag is off; nothing was scheduled or sent."""


class IdempotencyConflictError(PublishGateError):
    """Same idempotency key, different intent. Never a silent second post."""


class ApprovalMismatchError(PublishGateError):
    """The approval hash does not cover this exact content/facts/schedule."""


class FactsUnavailableError(PublishGateError):
    """Current facts could not be read; the gate fails closed (BLOCKED)."""


class ProviderRejected(Exception):
    """Meta refused the publish; proven not applied."""

    def __init__(self, reason: str, *, provider_code: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.provider_code = provider_code


class ProviderNotSubmitted(Exception):
    """Proven the publish never reached Meta; safe to retry later."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ProviderOutcomeUnknown(Exception):
    """Submitted, outcome unproven. AMBIGUOUS + probe, never retry."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class FactSnapshot:
    """The commercial facts a post claims, as approved / as current.

    Money is a decimal string (``"450.00"``), never a float, so the
    approval hash is exact. ``quantity`` is None when the store does
    not track a count for the promoted item; ``available`` is the
    sellable truth either way.
    """

    product_refs: tuple[str, ...]
    price: str | None
    currency: str | None
    available: bool
    quantity: int | None = None
    offer_id: str | None = None
    offer_ends_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_refs": list(self.product_refs),
            "price": self.price,
            "currency": self.currency,
            "available": self.available,
            "quantity": self.quantity,
            "offer_id": self.offer_id,
            "offer_ends_at": self.offer_ends_at.isoformat() if self.offer_ends_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FactSnapshot:
        ends = data.get("offer_ends_at")
        return cls(
            product_refs=tuple(data.get("product_refs") or ()),
            price=data.get("price"),
            currency=data.get("currency"),
            available=bool(data.get("available")),
            quantity=data.get("quantity"),
            offer_id=data.get("offer_id"),
            offer_ends_at=datetime.fromisoformat(ends) if ends else None,
        )


@dataclass(frozen=True)
class AccountSnapshot:
    """The connected platform account, as it stands right now.

    ``credentials`` is the channel config the existing adapters already
    consume. It is carried in memory only: never persisted on the
    publish record, never logged, never part of the approval hash.
    """

    account_id: str
    connected: bool
    can_publish: bool
    paused: bool = False
    credentials: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class CurrentState:
    facts: FactSnapshot
    account: AccountSnapshot


@dataclass(frozen=True)
class PublishIntent:
    """One approved post, exactly as the merchant approved it."""

    tenant_id: uuid.UUID
    platform: str
    account_id: str
    caption: str
    media_urls: tuple[str, ...]
    facts: FactSnapshot
    approval_hash: str
    scheduled_at: datetime
    idempotency_key: str
    link: str | None = None
    expires_at: datetime | None = None
    approved_by: uuid.UUID | None = None
    approved_at: datetime | None = None
    task_id: uuid.UUID | None = None
    # feed | carousel | story — part of the approval: approving a
    # feed post never authorises publishing it as a story.
    media_format: str = "feed"


@dataclass(frozen=True)
class ProviderPost:
    """A post as read back from the platform (verify / probe)."""

    post_id: str
    caption: str | None
    permalink: str | None = None
    published_at: datetime | None = None
    scheduled_at: datetime | None = None
    is_published: bool = True


@dataclass(frozen=True)
class ProviderReceipt:
    post_id: str
    permalink: str | None = None
    scheduled_at: datetime | None = None  # set for Facebook native scheduling


class PlatformAdapter(Protocol):
    """The only surface the gate uses to talk to a platform.

    Implementations wrap the existing channel clients
    (``conversations.gateway``); tests inject a fake at this boundary.
    ``publish`` raises the three classified provider exceptions above.
    """

    async def publish(
        self,
        credentials: dict[str, Any],
        *,
        caption: str,
        media_urls: tuple[str, ...],
        link: str | None,
        schedule_at: datetime | None,
        media_format: str = "feed",
    ) -> ProviderReceipt: ...

    async def read_post(self, credentials: dict[str, Any], post_id: str) -> ProviderPost | None: ...

    async def find_candidates(
        self,
        credentials: dict[str, Any],
        *,
        caption: str,
        since: datetime,
        until: datetime,
    ) -> list[ProviderPost]: ...

    async def delete_post(self, credentials: dict[str, Any], post_id: str) -> None: ...


class FactProvider(Protocol):
    """Reads current commercial facts + account state for a record.

    The composition root wires this to catalog/pricing/inventory and
    the channel connection; until then the worker wires a fail-closed
    provider, so a flag flip alone can never publish on stale facts.
    """

    async def current_state(self, record: PublishRecord) -> CurrentState: ...


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(
    *,
    platform: str,
    account_id: str,
    caption: str,
    media_urls: tuple[str, ...],
    link: str | None,
    media_format: str = "feed",
) -> str:
    """Fingerprint of what the audience will see (dedupe + probe match).

    Media order is preserved: carousel slide order is content.
    """
    payload = {
        "platform": platform,
        "account_id": account_id,
        "caption": caption.strip(),
        "media_urls": list(media_urls),
        "link": link,
        "media_format": media_format,
    }
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


def approval_hash(
    *,
    platform: str,
    account_id: str,
    caption: str,
    media_urls: tuple[str, ...],
    link: str | None,
    scheduled_at: datetime,
    facts: FactSnapshot,
    media_format: str = "feed",
) -> str:
    """Hash binding the merchant's approval to content+facts+account+time.

    ``quantity`` and ``offer_ends_at`` are excluded: stock draining
    from 100 to 90 (still available) and an offer being extended are
    not a different claim than the one approved. Availability and
    offer expiry are still re-checked as fields.
    """
    hashed_facts = facts.to_dict()
    hashed_facts.pop("quantity")
    hashed_facts.pop("offer_ends_at")
    payload = {
        "platform": platform,
        "account_id": account_id,
        "caption": caption.strip(),
        "media_urls": list(media_urls),
        "link": link,
        "media_format": media_format,
        "scheduled_at": scheduled_at.astimezone(UTC).isoformat(),
        "facts": hashed_facts,
    }
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


def request_fingerprint(intent: PublishIntent) -> str:
    """Same idempotency key + different fingerprint = conflict."""
    payload = {
        "platform": intent.platform,
        "account_id": intent.account_id,
        "caption": intent.caption.strip(),
        "media_urls": list(intent.media_urls),
        "link": intent.link,
        "media_format": intent.media_format,
        "scheduled_at": intent.scheduled_at.astimezone(UTC).isoformat(),
        "expires_at": intent.expires_at.astimezone(UTC).isoformat() if intent.expires_at else None,
        "approval_hash": intent.approval_hash,
        "facts": intent.facts.to_dict(),
    }
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


@dataclass(frozen=True)
class GateCheck:
    """Result of the pre-publish fact re-check. Empty reasons = pass."""

    reasons: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.reasons


def recheck_facts(
    *,
    approved_facts: FactSnapshot,
    current: CurrentState,
    expected_account_id: str,
    expected_approval_hash: str,
    platform: str,
    caption: str,
    media_urls: tuple[str, ...],
    link: str | None,
    scheduled_at: datetime,
    expires_at: datetime,
    now: datetime,
    media_format: str = "feed",
) -> GateCheck:
    """Compare current facts/account/window against the approval.

    Every drift is named; the gate blocks on any of them. The approval
    hash is recomputed from CURRENT facts over the stored content, so
    a fact the field checks somehow miss still cannot slip through.
    """
    reasons: list[str] = []
    facts, account = current.facts, current.account

    if not account.connected:
        reasons.append("account_disconnected")
    elif account.account_id != expected_account_id:
        reasons.append("account_changed")
    elif not account.can_publish:
        reasons.append("permission_missing")
    if account.paused:
        reasons.append("paused")

    if facts.price != approved_facts.price or facts.currency != approved_facts.currency:
        reasons.append("price_changed")
    if not facts.available:
        reasons.append("out_of_stock")
    elif facts.available != approved_facts.available:
        reasons.append("availability_changed")
    if approved_facts.quantity is not None and facts.quantity is not None and facts.quantity <= 0:
        reasons.append("out_of_stock")
    if facts.offer_id != approved_facts.offer_id:
        reasons.append("offer_changed")
    if approved_facts.offer_ends_at is not None and now > approved_facts.offer_ends_at:
        reasons.append("offer_expired")
    if facts.offer_ends_at is not None and now > facts.offer_ends_at:
        reasons.append("offer_expired")
    if facts.product_refs != approved_facts.product_refs:
        reasons.append("product_changed")

    if now > expires_at:
        reasons.append("window_missed")

    recomputed = approval_hash(
        platform=platform,
        account_id=expected_account_id,
        caption=caption,
        media_urls=media_urls,
        link=link,
        scheduled_at=scheduled_at,
        facts=facts,
        media_format=media_format,
    )
    if recomputed != expected_approval_hash and not reasons:
        # A drift no field check named (e.g. quantity-only change the
        # approval covered). Still a block, honestly labelled.
        reasons.append("approval_hash_mismatch")

    return GateCheck(reasons=tuple(dict.fromkeys(reasons)))


@dataclass
class PublishRecord:
    """The durable publish record (domain form; ORM mapping in store)."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    platform: str
    account_id: str
    idempotency_key: str
    request_fingerprint: str
    content_hash: str
    caption: str
    media_urls: tuple[str, ...]
    link: str | None
    approved_facts: FactSnapshot
    approval_hash: str
    scheduled_at: datetime
    expires_at: datetime
    status: PublishStatus = PublishStatus.SCHEDULED
    approved_by: uuid.UUID | None = None
    approved_at: datetime | None = None
    task_id: uuid.UUID | None = None
    effect_id: uuid.UUID | None = None
    provider_post_id: str | None = None
    provider_permalink: str | None = None
    provider_scheduled_at: datetime | None = None
    submitted_at: datetime | None = None
    published_at: datetime | None = None
    verified_at: datetime | None = None
    live_verified_at: datetime | None = None
    attempts: int = 0
    probe_attempts: int = 0
    escalated: bool = False
    blocked_reasons: tuple[str, ...] = ()
    failure_reason: str | None = None
    failure_proven_not_applied: bool = False
    last_checked_at: datetime | None = None
    next_action_at: datetime | None = None
    version: int = 1
    media_format: str = "feed"
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def is_native_scheduled(self) -> bool:
        """Accepted by Meta as a scheduled post, not yet live."""
        return self.provider_scheduled_at is not None and self.live_verified_at is None


@dataclass(frozen=True)
class PublishEvent:
    """Append-only audit event for one record transition/observation."""

    record_id: uuid.UUID
    tenant_id: uuid.UUID
    seq: int
    event_type: str
    from_status: PublishStatus | None
    to_status: PublishStatus | None
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None

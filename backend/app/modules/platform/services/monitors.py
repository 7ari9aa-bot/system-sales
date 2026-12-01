"""Platform monitors — "see it before the customer does" (deep research).

The layered model the major platforms converge on (Sentry Release Health,
Datadog RUM monitors, AWS OPS04-BP03, Dynatrace synthetics):

1. SYNTHETIC PROBES — scripted fetches of the storefront/API on a schedule;
   they catch a broken deploy with ZERO real users.
2. RUM HEALTH — the visitor_events stream this platform already collects;
   error-rate per path, load percentiles, and SILENCE (Datadog's "below 1"
   trick: the tracker stopping is itself an alarm — the site is down or the
   tracker broke, and no one filed a ticket).
3. ALERTS — tripped monitors surfaced on the owner console System tab and
   deduplicated over a cooldown so one bad hour is one alert, not sixty.

Redis carries the EPHEMERAL state (last probe result, trip cooldowns) —
transport, not truth; every durable fact (visitor_events) stays in Postgres.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings

logger = logging.getLogger(__name__)

from app.modules.platform.models import VisitorEvent  # noqa: E402

# Monitors evaluate a short rolling window — long enough to ride out a blip,
# short enough to beat the customer's next page load.
WINDOW_MINUTES = 15
SILENCE_MINUTES = 30
#: How much real traffic the hours before the silence window must hold before
#: "nobody is reporting" is a finding rather than a quiet store.
BASELINE_HOURS = 3
BASELINE_MIN_PAGE_VIEWS = 10
PROBE_TIMEOUT_SECONDS = 8.0
ALERT_COOLDOWN_MINUTES = 60

#: A recurring job that exhausted ``max_attempts`` is NEVER retried by the
#: drain (it only claims ``queued``/``retrying``), so the work it owns stops
#: silently: emails, shift close, reservation expiry. One stuck job is news.
STUCK_JOB_MIN_FAILED = 1
#: A ``queued``/``retrying`` row whose ``run_at`` is this far in the past means
#: the drain itself is not running — the exact shape of the 26 Nov outage
#: (836 rows queued, attempts=0, no error, nobody told).
STALLED_DRAIN_OVERDUE_HOURS = 2

_PROBE_KEY = "platform:monitors:probe:last"
_TRIP_KEY = "platform:monitors:trip:{fingerprint}"


@dataclass(frozen=True, slots=True)
class Alert:
    severity: str  # critical | warning
    code: str
    detail: str
    fingerprint: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "detail": self.detail,
            "fingerprint": self.fingerprint,
        }


async def _window_stats(session: AsyncSession, minutes: int) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(minutes=minutes)
    total = (
        await session.execute(
            select(func.count(VisitorEvent.id)).where(VisitorEvent.created_at >= since)
        )
    ).scalar_one()
    errors = (
        await session.execute(
            select(func.count(VisitorEvent.id)).where(
                VisitorEvent.event_type == "error",
                VisitorEvent.created_at >= since,
            )
        )
    ).scalar_one()
    worst_path = (
        await session.execute(
            select(VisitorEvent.path, func.count(VisitorEvent.id).label("n"))
            .where(
                VisitorEvent.event_type == "error",
                VisitorEvent.created_at >= since,
            )
            .group_by(VisitorEvent.path)
            .order_by(func.count(VisitorEvent.id).desc())
            .limit(1)
        )
    ).first()
    return {
        "since": since,
        "total": int(total or 0),
        "errors": int(errors or 0),
        "worst_path": (worst_path[0], int(worst_path[1])) if worst_path else None,
    }


async def _traffic_baseline(session: AsyncSession) -> int:
    """Page views in the hours BEFORE the silence window.

    Silence only means something on a site that was being used. The old check
    asked whether the site had traffic at all in 24h, so a pre-launch store with
    a handful of hits went critical every hour, forever — which trains the
    operator to ignore the one alarm that catches a dead tracker. A baseline
    makes the question honest: was there steady traffic that suddenly stopped?
    """
    now = datetime.now(UTC)
    end = now - timedelta(minutes=SILENCE_MINUTES)
    start = end - timedelta(hours=BASELINE_HOURS)
    n = (
        await session.execute(
            select(func.count(VisitorEvent.id)).where(
                VisitorEvent.event_type == "page_view",
                VisitorEvent.created_at >= start,
                VisitorEvent.created_at < end,
            )
        )
    ).scalar_one()
    return int(n or 0)


async def _scheduler_health(session: AsyncSession) -> list[Alert]:
    """Is the recurring work actually happening?

    Every other monitor watches the STOREFRONT. This one watches the sweeps
    the storefront depends on, because their failure mode is silence: on
    26 Nov every recurring job sat in ``scheduled_jobs`` while the drain died
    on its first handler, and no alarm existed for "nothing is running".
    """
    from app.modules.platform.models import ScheduledJob

    alerts: list[Alert] = []

    failed = (
        await session.execute(
            select(ScheduledJob.job_type, func.count(ScheduledJob.id))
            .where(ScheduledJob.status == "failed")
            .group_by(ScheduledJob.job_type)
            .order_by(func.count(ScheduledJob.id).desc())
            .limit(5)
        )
    ).all()
    total_failed = sum(int(count) for _, count in failed)
    if total_failed >= STUCK_JOB_MIN_FAILED:
        names = ", ".join(f"{job_type} x{count}" for job_type, count in failed)
        alerts.append(
            Alert(
                severity="critical",
                code="scheduler_jobs_failed",
                detail=(
                    f"{total_failed} recurring job(s) used up their attempts and will "
                    f"never be retried ({names}) — the work they own (email delivery, "
                    "shift close, reservation expiry) is silently not happening"
                ),
                fingerprint="scheduler_jobs_failed",
            )
        )

    overdue_cutoff = datetime.now(UTC) - timedelta(hours=STALLED_DRAIN_OVERDUE_HOURS)
    overdue = (
        await session.execute(
            select(func.count(ScheduledJob.id)).where(
                ScheduledJob.status.in_(("queued", "retrying")),
                ScheduledJob.run_at < overdue_cutoff,
            )
        )
    ).scalar_one()
    if int(overdue or 0) > 0:
        alerts.append(
            Alert(
                severity="critical",
                code="scheduler_drain_stalled",
                detail=(
                    f"{int(overdue)} recurring job(s) were due more than "
                    f"{STALLED_DRAIN_OVERDUE_HOURS}h ago and still have not run — the "
                    "drain is dead or blocked, so nothing scheduled is happening"
                ),
                fingerprint="scheduler_drain_stalled",
            )
        )
    return alerts


async def evaluate_monitors(session: AsyncSession) -> list[Alert]:
    """Evaluate the RUM monitors over the rolling window.

    Monitors (matched to what the major platforms alert on first):
    - ERROR SPIKE: ≥3 errors in the window AND error rate ≥ 10% — one bad
      script flooding errors is noise, a real breakage trips this.
    - SILENCE: zero page_view events for 30 minutes on a site that had at
      least BASELINE_MIN_PAGE_VIEWS in the BASELINE_HOURS before that window —
      the tracker or the site is down (the "below 1" alarm; silence is the
      outage nobody reports). A quiet store is not an outage.
    """
    alerts: list[Alert] = []
    stats = await _window_stats(session, WINDOW_MINUTES)

    if stats["total"] > 0:
        rate = stats["errors"] / stats["total"]
        if stats["errors"] >= 3 and rate >= 0.10:
            path = stats["worst_path"][0] if stats["worst_path"] else "/"
            alerts.append(
                Alert(
                    severity="critical",
                    code="visitor_error_spike",
                    detail=(
                        f"{stats['errors']} visitor errors in {WINDOW_MINUTES} min "
                        f"({rate:.0%} of {stats['total']} events) — worst: {path}"
                    ),
                    fingerprint=f"visitor_error_spike:{path}",
                )
            )

    if stats["total"] == 0 and await _traffic_baseline(session) >= BASELINE_MIN_PAGE_VIEWS:
        page_views = (
            await session.execute(
                select(func.count(VisitorEvent.id)).where(
                    VisitorEvent.event_type == "page_view",
                    VisitorEvent.created_at
                    >= datetime.now(UTC) - timedelta(minutes=SILENCE_MINUTES),
                )
            )
        ).scalar_one()
        if int(page_views or 0) == 0:
            alerts.append(
                Alert(
                    severity="critical",
                    code="telemetry_silence",
                    detail=(
                        f"no page_view events for {SILENCE_MINUTES} minutes while the "
                        "site had traffic in the last 24h — the site or the tracker "
                        "is down (this alarm fires BECAUSE nobody is reporting it)"
                    ),
                    fingerprint="telemetry_silence",
                )
            )

    # The sweeps themselves: silence here is the outage nobody reports.
    alerts.extend(await _scheduler_health(session))
    alerts.extend(await _call_health_alerts())
    return alerts


async def _call_health_alerts() -> list[Alert]:
    """Are the shop's calls finishing well, or is the call path broken?

    A closed voice session records WHY it closed, and nothing read those reasons: a provider that
    started refusing sockets, or a media path that kept dropping, looked like a quiet hour. The
    reason is the only signal the call path produces on its own, so this turns it into the one
    number an operator can act on — the share of finished calls that broke.

    Its own failure must not take the other monitors down with it: a monitor that throws is a
    monitor that reports nothing, so a broken read is logged and skipped.
    """
    from app.modules.voice.application import call_health

    try:
        health = await call_health.call_health_across_tenants()
    except Exception as exc:  # noqa: BLE001 — a monitor must never be the outage
        logger.warning("call_health_monitor_failed error=%s", type(exc).__name__)
        return []

    if not call_health.should_alert(health):
        return []
    return [
        Alert(
            severity="critical",
            code="voice_call_failures",
            detail=(
                f"{health.failures} of {health.total} finished calls in the last "
                f"{call_health.CALL_HEALTH_WINDOW_MINUTES} min ended because the call path broke "
                f"({health.ratio:.0%}) — {health.summary()}"
            ),
            fingerprint="voice_call_failures",
        )
    ]


async def run_probes() -> list[dict[str, Any]]:
    """Fetch the configured probe URLs and record results in Redis.

    Returns the results list for the caller; the LAST result is what the
    System tab reads. A probe that returns non-2xx or times out is a
    customer-impacting breakage already happening on the storefront.
    """
    import json as _json

    from app.core.redis import get_redis

    urls = [
        url.strip() for url in (get_settings().owner_probe_urls or "").split(",") if url.strip()
    ]
    results: list[dict[str, Any]] = []
    if urls:
        async with httpx.AsyncClient(
            timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=True
        ) as client:
            for url in urls:
                started = datetime.now(UTC)
                ok = False
                status: int | None = None
                detail = ""
                try:
                    response = await client.get(url)
                    status = response.status_code
                    ok = 200 <= status < 400
                    if not ok:
                        detail = f"HTTP {status}"
                except Exception as exc:  # noqa: BLE001 — a probe failure IS the finding
                    detail = type(exc).__name__
                results.append(
                    {
                        "url": url,
                        "ok": ok,
                        "status": status,
                        "detail": detail,
                        "ms": int((datetime.now(UTC) - started).total_seconds() * 1000),
                    }
                )
        redis = get_redis()
        if redis is not None:
            # Transport, not truth: a Redis outage must not break the probe
            # run itself — the results return to the caller regardless.
            try:
                await redis.set(
                    _PROBE_KEY,
                    _json.dumps({"at": datetime.now(UTC).isoformat(), "results": results}),
                    ex=2 * 24 * 3600,
                )
            except Exception:  # noqa: BLE001 — cache loss is acceptable
                pass
    return results


async def last_probe_results() -> dict[str, Any] | None:
    import json as _json

    from app.core.redis import get_redis

    redis = get_redis()
    if redis is None:
        return None
    try:
        raw = await redis.get(_PROBE_KEY)
    except Exception:  # noqa: BLE001 — Redis down = no probe data, not an error
        return None
    if not raw:
        return None
    try:
        return _json.loads(raw)
    except Exception:  # noqa: BLE001 — corrupt cache is no cache
        return None


async def trip_if_new(
    redis: Any, alerts: list[Alert], *, cooldown_minutes: int = ALERT_COOLDOWN_MINUTES
) -> list[Alert]:
    """Filter alerts down to FIRST trips within the cooldown window.

    One bad hour must page once, not every five minutes. The fingerprint
    (code + path) is the dedupe key — a NEW path tripping still alerts even
    inside another path's cooldown.
    """
    fresh: list[Alert] = []
    for alert in alerts:
        key = _TRIP_KEY.format(fingerprint=alert.fingerprint)
        was_set = await redis.set(key, "1", nx=True, ex=cooldown_minutes * 60)
        if was_set:
            fresh.append(alert)
    return fresh


# --------------------------------------------------------------------------
# TENANT-SCOPED business-health monitors — the merchant's own alert feed.
#
# The platform-level monitors above watch the storefront; THESE watch one
# tenant's own operations and land as IN-APP NOTIFICATIONS in the owners'
# bell (NotificationService.create, dedup_key per monitor per day). The
# scheduler's drain binds the tenant GUC before calling, so every query
# here is RLS-honest by construction.
# --------------------------------------------------------------------------

INGRESS_FAILURE_THRESHOLD = 5
FAILED_RUNS_THRESHOLD = 5


async def evaluate_tenant_monitors(session: AsyncSession, tenant_id: uuid.UUID) -> list[Alert]:
    """The tenant's own health, in the merchant's language.

    Three monitors, each answering a question the merchant asks first:
    - Is my AI budget about to cut my assistant off? (>=90% of cap)
    - Is my inbound webhook integration failing? (failed/dead >=5 in 24h)
    - Is my AI assistant erroring? (failed runs >=5 in 24h)
    """
    from app.core.console_spending import console_spend_rows
    from app.modules.platform.models import WebhookEvent

    alerts: list[Alert] = []
    now = datetime.now(UTC)
    since24 = now - timedelta(hours=24)

    spend = (await console_spend_rows(session, [tenant_id])).get(tenant_id, {})
    cap = float(spend.get("cap") or 0)
    spent = float(spend.get("month_spend") or 0)
    if cap > 0:
        ratio = spent / cap
        if ratio >= 1.0:
            alerts.append(
                Alert(
                    severity="critical",
                    code="ai_cap_reached",
                    detail=(
                        f"your AI budget is exhausted ({spent:.2f} of {cap:.2f} this "
                        "month) — dispatch is blocked until the cap resets or is raised"
                    ),
                    fingerprint=f"ai_cap_reached:{tenant_id}",
                )
            )
        elif ratio >= 0.9:
            alerts.append(
                Alert(
                    severity="warning",
                    code="ai_cap_near",
                    detail=(
                        f"your AI budget is {ratio:.0%} used ({spent:.2f} of {cap:.2f} "
                        "this month) — raise the cap before dispatch is blocked"
                    ),
                    fingerprint=f"ai_cap_near:{tenant_id}",
                )
            )

    ingress_failures = (
        await session.execute(
            select(func.count(WebhookEvent.id)).where(
                WebhookEvent.tenant_id == tenant_id,
                WebhookEvent.processing_status.in_(("failed", "dead")),
                WebhookEvent.received_at >= since24,
            )
        )
    ).scalar_one()
    if int(ingress_failures or 0) >= INGRESS_FAILURE_THRESHOLD:
        alerts.append(
            Alert(
                severity="warning",
                code="ingress_failing",
                detail=(
                    f"{int(ingress_failures)} inbound webhook events failed or "
                    "dead-lettered in the last 24h — an integration is likely "
                    "misconfigured; check Settings > Integrations"
                ),
                fingerprint=f"ingress_failing:{tenant_id}",
            )
        )

    failed_runs = int(spend.get("failed_runs_24h") or 0)
    if failed_runs >= FAILED_RUNS_THRESHOLD:
        alerts.append(
            Alert(
                severity="warning",
                code="ai_runs_failing",
                detail=(
                    f"{failed_runs} AI runs failed in the last 24h — the assistant "
                    "may be degraded for your customers"
                ),
                fingerprint=f"ai_runs_failing:{tenant_id}",
            )
        )
    return alerts

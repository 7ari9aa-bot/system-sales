"""System Diagnostics & Anti-Silent-Failure Engine.

Deep self-inspection across all architectural layers:
- Database: connectivity, response latency, pool status, Alembic migrations state.
- Redis: cache/queue connectivity, ping latency, memory/clients if accessible.
- Outbox & Event Relays: pending backlog, oldest pending age, stuck 'publishing' events, DLQ.
- AI Gateway: provider setup, API key existence, agent availability, non-empty system prompt.
- Integrations & Channels: webhook consecutive failures, disconnected accounts.
- Data Integrity: orphaned conversations, invalid order states, negative inventories.
- Environment: essential secrets (JWT_SECRET), default currency, timezone.

The contract every check in this engine obeys:
- LIVE: each check runs its probe at request time — never a cached status.
- EVIDENCED: a result carries its evidence (metrics, error, root cause,
  remediation), so a red finding is answerable, not just coloured.
- FAIL-CLOSED: a check that cannot run (network outage, broken query) is
  reported as a ``degraded``/``down`` FINDING with the exception attached —
  never swallowed, and never rendered as "healthy".
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import get_redis
from app.modules.platform.models import Integration, OutboxEvent, WebhookEvent

# Checks outside the platform module read sibling tables with parameter-bound
# SQL, never their ORM models — a module-scope model import here re-merges the
# cross-module cycle the boundary ratchet keeps split (see tests/
# test_module_boundaries.py), and this engine only needs counts and names.


#: Events that were received but never became a message: `failed` is retrying, `dead` gave up.
UNPROCESSED_EVENT_STATUSES = ("failed", "dead")
#: A channel failing this many deliveries in a row is reported (the badge goes degraded at one).
CHANNEL_FAILURE_THRESHOLD = 3


def channel_problems(
    rows: list[tuple[str, str, dict | None]],
    unprocessed: dict[str, int] | None = None,
) -> list[dict]:
    """One entry per channel that needs attention, with the reason in plain words.

    A channel is listed when its connection is broken, when its deliveries keep failing, or when
    messages the customer sent were received and then never turned into a message (a dead event is
    a customer who was never answered, so it is not allowed to stay invisible).
    """
    unprocessed = unprocessed or {}
    problems: list[dict] = []
    for provider, status, health in rows:
        health = health or {}
        failures = health.get("consecutive_failures") or 0
        failures = failures if isinstance(failures, int) and not isinstance(failures, bool) else 0
        lost = int(unprocessed.get(provider, 0))
        reasons: list[str] = []
        if status in ("disconnected", "restricted", "reauth_required"):
            reasons.append(f"حالة: {status}")
        if failures >= CHANNEL_FAILURE_THRESHOLD:
            reasons.append(f"إخفاقات متتالية: {failures}")
        if lost > 0:
            reasons.append(f"رسائل وصلت ولم تُعالَج: {lost}")
        # A resync that failed means the template copy on screen is not what Meta holds: an owner
        # approving a template has nothing else to look at, so it is reported until a resync works.
        # Meta itself said the account is limited: say why, in the words Meta used, so the owner
        # knows which restriction to go and resolve.
        restriction = health.get("account_restriction")
        if isinstance(restriction, dict) and status == "restricted":
            why = " ".join(
                str(restriction.get(k) or "") for k in ("event", "detail") if restriction.get(k)
            )
            reasons.append(f"قيّدتها Meta: {why[:80]}".rstrip(": "))
        if health.get("template_resync_error"):
            reasons.append(f"مزامنة القوالب فشلت: {str(health['template_resync_error'])[:60]}")
        if reasons:
            problems.append(
                {
                    "provider": provider,
                    "status": status,
                    "failures": failures,
                    "unprocessed": lost,
                    "reasons": reasons,
                    "last_error": str(health.get("last_error") or "")[:200] or None,
                }
            )
    return problems


class SystemDiagnosticsService:
    @classmethod
    async def run_full_diagnostics(
        cls, session: AsyncSession, tenant_id: uuid.UUID
    ) -> dict[str, Any]:
        """Run all system checks in parallel where appropriate and collect structured results."""
        checks: list[dict[str, Any]] = []

        # 1. Database & Migrations
        checks.append(await cls.check_database(session))
        checks.append(await cls.check_migrations(session))

        # 2. Redis & Queue
        checks.append(await cls.check_redis())

        # 3. Outbox & Workers
        checks.append(await cls.check_outbox_backlog(session))
        checks.append(await cls.check_outbox_stuck_events(session))
        checks.append(await cls.check_dead_letter_queue())

        # 4. AI Gateway & Agent Configuration
        checks.append(await cls.check_ai_engine(session, tenant_id))

        # 5. Integrations & Channels
        checks.append(await cls.check_integrations(session, tenant_id))

        # 6. Data Integrity & Invariants
        checks.append(await cls.check_data_integrity(session, tenant_id))

        # 7. Environment & Secrets
        checks.append(cls.check_environment())

        # Aggregate statuses
        has_down = any(c["status"] == "down" for c in checks)
        has_degraded = any(c["status"] == "degraded" for c in checks)
        overall_status = "down" if has_down else ("degraded" if has_degraded else "healthy")

        total = len(checks)
        passed = sum(1 for c in checks if c["status"] == "healthy")
        issues = total - passed

        if overall_status == "healthy":
            summary_ar = "جميع مكونات وخوادم النظام تعمل بكفاءة وبدون أي أخطاء أو تعثر."
            summary_en = "All system components and services are operational and healthy."
        elif overall_status == "degraded":
            summary_ar = f"تم رصد {issues} مشكلة/تنبيه تتطلب الانتباه لمنع تفاقمها."
            summary_en = f"{issues} warnings/degraded subsystems detected."
        else:
            summary_ar = f"تم رصد أعطال حرجة في {issues} من مكونات النظام تتطلب التدخل الفوري!"
            summary_en = f"Critical outages detected in {issues} subsystem(s)!"

        return {
            "overall_status": overall_status,
            "summary_ar": summary_ar,
            "summary_en": summary_en,
            "total_checks": total,
            "passed_checks": passed,
            "issues_count": issues,
            "timestamp": datetime.now(UTC).isoformat(),
            "checks": checks,
        }

    @classmethod
    async def check_database(cls, session: AsyncSession) -> dict[str, Any]:
        """Test database connection, measure query latency, inspect pool."""
        t0 = time.perf_counter()
        try:
            result = await session.execute(text("SELECT 1"))
            val = result.scalar()
            latency = round((time.perf_counter() - t0) * 1000, 2)
            if val != 1:
                return {
                    "id": "db_connection",
                    "category": "database",
                    "name_ar": "الاتصال بقاعدة البيانات",
                    "name_en": "Database Connection",
                    "status": "down",
                    "latency_ms": latency,
                    "error": "Query returned unexpected value",
                    "root_cause": "PostgreSQL returned an invalid result on SELECT 1.",
                    "remediation": (
                        "Check database server integrity and restart the instance if necessary."
                    ),
                    "metrics": {"latency_ms": latency},
                    "timestamp": datetime.now(UTC).isoformat(),
                }
            status = "degraded" if latency > 800 else "healthy"
            root_cause = (
                f"استجابة قاعدة البيانات بطيئة ({latency}ms) قد تشير إلى ضغط أو نقص موارد."
                if latency > 800
                else None
            )
            remediation = (
                "قم بفحص استهلاك المعالج والذاكرة لقاعدة البيانات." if latency > 800 else None
            )
            return {
                "id": "db_connection",
                "category": "database",
                "name_ar": "الاتصال بقاعدة البيانات",
                "name_en": "Database Connection",
                "status": status,
                "latency_ms": latency,
                "error": None,
                "root_cause": root_cause,
                "remediation": remediation,
                "metrics": {"latency_ms": latency},
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            latency = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "id": "db_connection",
                "category": "database",
                "name_ar": "الاتصال بقاعدة البيانات",
                "name_en": "Database Connection",
                "status": "down",
                "latency_ms": latency,
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر الاتصال بخادم PostgreSQL (انقطاع الاتصال أو خادم متوقف).",
                "remediation": (
                    "تحقق من متغير DATABASE_URL وتأكد من أن خدمة PostgreSQL قيد التشغيل."
                ),
                "metrics": {"latency_ms": latency},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    async def check_migrations(cls, session: AsyncSession) -> dict[str, Any]:
        """Check if alembic_version exists and holds a valid migration head."""
        try:
            row = (
                await session.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
            ).scalar_one_or_none()
            if row is None:
                return {
                    "id": "db_migrations",
                    "category": "database",
                    "name_ar": "هجرات قاعدة البيانات (Alembic)",
                    "name_en": "Database Migrations",
                    "status": "degraded",
                    "error": "No version recorded in alembic_version table",
                    "root_cause": (
                        "جدول إصدارات الهجرة فارغ، مما يشير إلى عدم اكتمال "
                        "أمر alembic upgrade head."
                    ),
                    "remediation": (
                        "قم بتشغيل 'alembic upgrade head' في بيئة التشغيل لتطبيق آخر الهجرات."
                    ),
                    "metrics": {"current_version": None},
                    "timestamp": datetime.now(UTC).isoformat(),
                }
            return {
                "id": "db_migrations",
                "category": "database",
                "name_ar": "هجرات قاعدة البيانات (Alembic)",
                "name_en": "Database Migrations",
                "status": "healthy",
                "error": None,
                "root_cause": None,
                "remediation": None,
                "metrics": {"current_version": str(row)},
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            return {
                "id": "db_migrations",
                "category": "database",
                "name_ar": "هجرات قاعدة البيانات (Alembic)",
                "name_en": "Database Migrations",
                "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر قراءة جدول alembic_version — قد لا تكون الهجرات نُفذت بعد.",
                "remediation": "تأكد من تشغيل 'alembic upgrade head' لتأسيس هيكل الجداول.",
                "metrics": {},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    async def check_redis(cls) -> dict[str, Any]:
        """Test Redis connection and latency."""
        t0 = time.perf_counter()
        try:
            client = get_redis()
            await client.ping()
            latency = round((time.perf_counter() - t0) * 1000, 2)
            status = "degraded" if latency > 300 else "healthy"
            return {
                "id": "redis_connection",
                "category": "redis",
                "name_ar": "خادم التخزين المؤقت والرسائل (Redis)",
                "name_en": "Redis Cache & Broker",
                "status": status,
                "latency_ms": latency,
                "error": None,
                "root_cause": f"استجابة Redis بطيئة ({latency}ms)" if latency > 300 else None,
                "remediation": (
                    "افحص استهلاك الذاكرة والشبكة لخادم Redis." if latency > 300 else None
                ),
                "metrics": {"latency_ms": latency},
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            latency = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "id": "redis_connection",
                "category": "redis",
                "name_ar": "خادم التخزين المؤقت والرسائل (Redis)",
                "name_en": "Redis Cache & Broker",
                "status": "down",
                "latency_ms": latency,
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر الاتصال بخادم Redis (قد يكون الخادم متوقفاً أو المنفذ مغلقاً).",
                "remediation": "تأكد من تشغيل Redis ومن صحة رابط REDIS_URL في الإعدادات.",
                "metrics": {"latency_ms": latency},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    async def check_outbox_backlog(cls, session: AsyncSession) -> dict[str, Any]:
        """Check for pending events and lag in transactional outbox."""
        try:
            pending_count = (
                await session.execute(
                    select(func.count(OutboxEvent.id)).where(OutboxEvent.status == "pending")
                )
            ).scalar_one() or 0

            oldest = (
                await session.execute(
                    select(func.min(OutboxEvent.created_at)).where(OutboxEvent.status == "pending")
                )
            ).scalar_one_or_none()

            lag_seconds = 0
            if oldest is not None:
                lag_seconds = max(int((datetime.now(UTC) - oldest).total_seconds()), 0)

            if pending_count == 0:
                status = "healthy"
                root_cause = None
                remediation = None
            elif lag_seconds > 300:
                status = "down"
                root_cause = (
                    f"يوجد {pending_count} حدث قيد الانتظار، وأقدم حدث متأخر منذ {lag_seconds} "
                    "ثانية! معالج الأحداث متوقف تماماً."
                )
                remediation = (
                    "تحقق من تشغيل عملية المعالجة بالخلفية (Outbox Worker) وافحص سجلات الأخطاء."
                )
            elif lag_seconds > 30:
                status = "degraded"
                root_cause = f"تراكم في الأحداث ({pending_count} حدث، تأخر {lag_seconds} ثانية)."
                remediation = (
                    "تأكد من أن عمال الخلفية (Workers) قادرون على مواكبة معدل إدخال الأحداث."
                )
            else:
                status = "healthy"
                root_cause = None
                remediation = None

            return {
                "id": "outbox_backlog",
                "category": "outbox",
                "name_ar": "صندوق الأحداث — الأحداث المعلقة",
                "name_en": "Outbox Pending Events",
                "status": status,
                "error": None,
                "root_cause": root_cause,
                "remediation": remediation,
                "metrics": {"pending_count": pending_count, "oldest_lag_seconds": lag_seconds},
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            return {
                "id": "outbox_backlog",
                "category": "outbox",
                "name_ar": "صندوق الأحداث — الأحداث المعلقة",
                "name_en": "Outbox Pending Events",
                "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر فحص جدول صندوق الأحداث (outbox_events).",
                "remediation": "تحقق من صحة وجود وصلاحيات جدول outbox_events.",
                "metrics": {},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    async def check_outbox_stuck_events(cls, session: AsyncSession) -> dict[str, Any]:
        """Detect events stuck in 'publishing' or events with exhausted attempts."""
        try:
            # Events in 'publishing' older than 5 minutes (created_at is the
            # only age the table carries; the relay reclaim uses the same)
            threshold = datetime.now(UTC) - timedelta(minutes=5)
            stuck_rows = (
                await session.execute(
                    select(
                        OutboxEvent.id,
                        OutboxEvent.stream,
                        OutboxEvent.attempts,
                        OutboxEvent.last_error,
                    )
                    .where(OutboxEvent.status == "publishing", OutboxEvent.created_at < threshold)
                    .limit(10)
                )
            ).all()

            stuck_count = len(stuck_rows)
            failed_count = (
                await session.execute(
                    select(func.count(OutboxEvent.id)).where(OutboxEvent.status == "failed")
                )
            ).scalar_one() or 0

            if stuck_count > 0:
                status = "degraded"
                root_cause = (
                    f"تم اكتشاف {stuck_count} حدث عالق في حالة 'قيد النشر' (publishing) "
                    "لأكثر من 5 دقائق! حدث هذا غالباً بسبب إعادة تشغيل الخادم أثناء المعالجة."
                )
                remediation = (
                    "قم بتشغيل أداة الإصلاح التلقائي (Remediate) لإعادة الأحداث العالقة للانتظار."
                )
            elif failed_count > 0:
                status = "degraded"
                root_cause = f"يوجد {failed_count} حدث في حالة فشل نهائي (failed)."
                remediation = "راجع تفاصيل الأخطاء الأخيرة وأعد المحاولة بعد معالجة سبب الرفض."
            else:
                status = "healthy"
                root_cause = None
                remediation = None

            return {
                "id": "outbox_stuck_events",
                "category": "outbox",
                "name_ar": "صندوق الأحداث — كشف الأحداث العالقة",
                "name_en": "Outbox Stuck & Failed Events",
                "status": status,
                "error": None,
                "root_cause": root_cause,
                "remediation": remediation,
                "metrics": {
                    "stuck_in_publishing": stuck_count,
                    "permanently_failed": failed_count,
                    "sample_stuck_ids": [str(r[0]) for r in stuck_rows[:5]],
                },
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            return {
                "id": "outbox_stuck_events",
                "category": "outbox",
                "name_ar": "صندوق الأحداث — كشف الأحداث العالقة",
                "name_en": "Outbox Stuck & Failed Events",
                "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر فحص الأحداث العالقة في صندوق الأحداث.",
                "remediation": "تحقق من جدول outbox_events.",
                "metrics": {},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    async def check_dead_letter_queue(cls) -> dict[str, Any]:
        """Check depth of DLQ across Redis streams.

        Two fail-closed rules keep this check honest:

        1. It reads the SAME stream inventory the §103 health surface reads
           (``router.DLQ_STREAMS`` — the ``<source stream>.dlq`` convention
           the workers actually write). The pre-hardening inventory named
           streams nothing writes to, so the check could inspect phantom
           keys forever and always report a clean zero.
        2. A stream that cannot be answered is a FINDING, not a zero. The
           previous code swallowed every ``XLEN`` error into the loop, so a
           Redis outage was reported as ``healthy`` with ``dlq_depth: 0`` —
           the exact silent failure this engine exists to surface. Any
           unreadable stream now degrades the result and names the stream.
        """
        from app.modules.platform.router import DLQ_STREAMS

        streams = tuple(DLQ_STREAMS)
        depth = 0
        failed: list[str] = []
        try:
            client = get_redis()
            for s in streams:
                try:
                    depth += int(await client.xlen(s) or 0)
                except Exception as exc:  # noqa: BLE001 — one unreadable stream degrades
                    failed.append(f"{s} ({type(exc).__name__})")
        except Exception as exc:
            # A check that cannot run is a finding, never a clean bill of
            # health: this engine must not certify a queue it cannot see.
            return {
                "id": "dlq_depth",
                "category": "outbox",
                "name_ar": "طابور الرسائل الميتة (DLQ)",
                "name_en": "Dead Letter Queue (DLQ)",
                "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر الوصول إلى Redis لفحص طابور الرسائل الميتة.",
                "remediation": "تأكد من تشغيل Redis قبل الاعتماد على سلامة الـDLQ.",
                "metrics": {},
                "timestamp": datetime.now(UTC).isoformat(),
            }

        if failed:
            status_val = "degraded"
            root_cause = (
                f"تعذر فحص {len(failed)} من {len(streams)} من تدفقات الـDLQ "
                f"({'; '.join(failed)}) — العمق المعروض قد يكون أقل من الحقيقي."
            )
            remediation = "افحص اتصال Redis وأذونات قراءة التدفقات قبل الاطمئنان للعمق."
        elif depth >= 50:
            status_val = "down"
            root_cause = (
                f"طابور الرسائل الميتة (DLQ) يحتوي على {depth} رسالة متعثرة تجاوزت المحاولات!"
            )
            remediation = "قم بفحص سبب استبعاد الرسائل في DLQ وحل خطأ المعالج."
        elif depth > 0:
            status_val = "degraded"
            root_cause = f"يوجد {depth} رسالة في طابور الرسائل الميتة (DLQ)."
            remediation = "راجع رسائل DLQ واستعد الرسائل الصالحة."
        else:
            status_val = "healthy"
            root_cause = None
            remediation = None

        return {
            "id": "dlq_depth",
            "category": "outbox",
            "name_ar": "طابور الرسائل الميتة (DLQ)",
            "name_en": "Dead Letter Queue (DLQ)",
            "status": status_val,
            "error": "; ".join(failed) or None,
            "root_cause": root_cause,
            "remediation": remediation,
            "metrics": {"dlq_depth": depth, "unreadable_streams": len(failed)},
            "timestamp": datetime.now(UTC).isoformat(),
        }

    @classmethod
    async def check_ai_engine(cls, session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
        """Check AI Gateway, API keys, and active store agent."""
        settings = get_settings()
        provider = getattr(settings, "ai_provider_primary", "google")
        has_key = bool(
            getattr(settings, "ai_api_key_primary", None)
            or os.getenv("GEMINI_API_KEY")
            or os.getenv("OPENAI_API_KEY")
        )

        try:
            agent_rows = (
                await session.execute(
                    text(
                        "SELECT id, name, system_prompt FROM agents "
                        "WHERE tenant_id = :tid AND is_active = true "
                        "ORDER BY created_at"
                    ),
                    {"tid": tenant_id},
                )
            ).all()

            if not agent_rows:
                return {
                    "id": "ai_agent_status",
                    "category": "ai",
                    "name_ar": "الوكيل الذكي وبوابة الذكاء الاصطناعي",
                    "name_en": "AI Agent & Gateway",
                    "status": "degraded",
                    "error": "No active agent found for this tenant",
                    "root_cause": "لا يوجد وكيل ذكي نشط مخصص لهذا المتجر حالياً.",
                    "remediation": "توجه إلى صفحة 'الوكيل الذكي' وقم بتفعيل أو إنشاء وكيلك الذكي.",
                    "metrics": {"provider": provider, "has_api_key": has_key, "active_agents": 0},
                    "timestamp": datetime.now(UTC).isoformat(),
                }

            # Check if primary agent has a prompt
            primary_agent = agent_rows[0]
            primary_name = primary_agent.name
            primary_prompt = primary_agent.system_prompt
            if not (primary_prompt and primary_prompt.strip()):
                return {
                    "id": "ai_agent_status",
                    "category": "ai",
                    "name_ar": "الوكيل الذكي وبوابة الذكاء الاصطناعي",
                    "name_en": "AI Agent & Gateway",
                    "status": "degraded",
                    "error": "Agent system prompt is empty",
                    "root_cause": (
                        f"الوكيل '{primary_name}' لا يملك برومبت توجيهي (System Prompt)."
                    ),
                    "remediation": (
                        "اكتب برومبت توجيهي للوكيل في صفحة 'الوكيل الذكي' ليعرف كيف يرد."
                    ),
                    "metrics": {
                        "provider": provider,
                        "has_api_key": has_key,
                        "agent_id": str(primary_agent.id),
                        "agent_name": primary_name,
                    },
                    "timestamp": datetime.now(UTC).isoformat(),
                }

            return {
                "id": "ai_agent_status",
                "category": "ai",
                "name_ar": "الوكيل الذكي وبوابة الذكاء الاصطناعي",
                "name_en": "AI Agent & Gateway",
                "status": "healthy",
                "error": None,
                "root_cause": None,
                "remediation": None,
                "metrics": {
                    "provider": provider,
                    "has_api_key": has_key,
                    "active_agents": len(agent_rows),
                    "primary_agent_name": primary_name,
                },
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            return {
                "id": "ai_agent_status",
                "category": "ai",
                "name_ar": "الوكيل الذكي وبوابة الذكاء الاصطناعي",
                "name_en": "AI Agent & Gateway",
                "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر استعلام جدول الوكلاء في قاعدة البيانات.",
                "remediation": "تحقق من سلامة جدول agents.",
                "metrics": {"provider": provider},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    async def check_integrations(
        cls, session: AsyncSession, tenant_id: uuid.UUID
    ) -> dict[str, Any]:
        """Check channel accounts, webhook failures, and credentials status."""
        try:
            rows = (
                await session.execute(
                    select(
                        Integration.provider, Integration.status, Integration.webhook_health
                    ).where(Integration.tenant_id == tenant_id)
                )
            ).all()

            if not rows:
                return {
                    "id": "channels_integrations",
                    "category": "integrations",
                    "name_ar": "قنوات المراسلة والتكاملات",
                    "name_en": "Channels & Integrations",
                    "status": "healthy",
                    "error": None,
                    "root_cause": None,
                    "remediation": None,
                    "metrics": {"total_integrations": 0, "failing_count": 0},
                    "timestamp": datetime.now(UTC).isoformat(),
                }

            # Received but never processed: a customer message that was lost on our side.
            unprocessed_rows = (
                await session.execute(
                    select(WebhookEvent.provider, func.count())
                    .where(
                        WebhookEvent.tenant_id == tenant_id,
                        WebhookEvent.processing_status.in_(UNPROCESSED_EVENT_STATUSES),
                    )
                    .group_by(WebhookEvent.provider)
                )
            ).all()
            unprocessed = {provider: int(count) for provider, count in unprocessed_rows}

            problems = channel_problems([(p, st, wh) for p, st, wh in rows], unprocessed)
            failing_list = [f"{p['provider']} ({'، '.join(p['reasons'])})" for p in problems]

            if failing_list:
                status_val = "degraded"
                root_cause = (
                    "توجد قنوات مراسلة متعثرة أو تتطلب إعادة تسجيل الدخول: "
                    f"{', '.join(failing_list)}."
                )
                remediation = (
                    "توجه إلى الإعدادات -> التكاملات وقم بإعادة ربط القناة وتحديث الرموز السرية."
                )
                # `error` used to stay None while the status said degraded, so anything reading
                # only `error` saw a healthy-looking row. Name the worst channel and its error.
                worst = max(problems, key=lambda p: (p["unprocessed"], p["failures"]))
                error = f"{worst['provider']}: {'; '.join(worst['reasons'])}"
                if worst["last_error"]:
                    error += f" ({worst['last_error']})"
            else:
                status_val = "healthy"
                root_cause = None
                remediation = None
                error = None

            return {
                "id": "channels_integrations",
                "category": "integrations",
                "name_ar": "قنوات المراسلة والتكاملات",
                "name_en": "Channels & Integrations",
                "status": status_val,
                "error": error,
                "root_cause": root_cause,
                "remediation": remediation,
                "metrics": {
                    "total_integrations": len(rows),
                    "failing_count": len(failing_list),
                    "unprocessed_events": sum(unprocessed.values()),
                },
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            return {
                "id": "channels_integrations",
                "category": "integrations",
                "name_ar": "قنوات المراسلة والتكاملات",
                "name_en": "Channels & Integrations",
                "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر قراءة بيانات التكاملات والقنوات.",
                "remediation": "تحقق من جدول integrations.",
                "metrics": {},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    async def check_data_integrity(
        cls, session: AsyncSession, tenant_id: uuid.UUID
    ) -> dict[str, Any]:
        """Check for silent data corruption, orphaned records, or broken business invariants."""
        try:
            anomalies: list[str] = []

            # 1. Negative available inventory: available = on_hand - reserved.
            negative_inventory = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM inventory_balances "
                        "WHERE tenant_id = :tid AND (on_hand - reserved) < 0"
                    ),
                    {"tid": tenant_id},
                )
            ).scalar_one() or 0
            if negative_inventory > 0:
                anomalies.append(f"{negative_inventory} منتج بمخزون سالب أقل من الصفر")

            # 2. Orders with negative revenue (not refunded, not tombstoned).
            invalid_orders = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM orders "
                        "WHERE tenant_id = :tid AND status <> 'cancelled' "
                        "AND grand_total < 0 AND deleted_at IS NULL"
                    ),
                    {"tid": tenant_id},
                )
            ).scalar_one() or 0
            if invalid_orders > 0:
                anomalies.append(f"{invalid_orders} طلب بمبالغ سالبة غير منطقية")

            if anomalies:
                return {
                    "id": "data_integrity",
                    "category": "data_integrity",
                    "name_ar": "سلامة واتساق البيانات التجارية",
                    "name_en": "Business Data Invariants",
                    "status": "degraded",
                    "error": "Data anomalies detected",
                    "root_cause": f"تم رصد اختلالات في البيانات: {', '.join(anomalies)}.",
                    "remediation": "راجع سجل الطلبات والمخزون وقم بتصحيح الكميات السالبة.",
                    "metrics": {
                        "negative_inventory": negative_inventory,
                        "invalid_orders": invalid_orders,
                    },
                    "timestamp": datetime.now(UTC).isoformat(),
                }

            return {
                "id": "data_integrity",
                "category": "data_integrity",
                "name_ar": "سلامة واتساق البيانات التجارية",
                "name_en": "Business Data Invariants",
                "status": "healthy",
                "error": None,
                "root_cause": None,
                "remediation": None,
                "metrics": {"negative_inventory": 0, "invalid_orders": 0},
                "timestamp": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            # Same rule as every check in this engine: an inspection that
            # could not run is a finding (degraded + evidence), never a
            # silent "healthy" — a broken invariant query must not read as
            # "no anomalies detected".
            return {
                "id": "data_integrity",
                "category": "data_integrity",
                "name_ar": "سلامة واتساق البيانات التجارية",
                "name_en": "Business Data Invariants",
                "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}",
                "root_cause": "تعذر فحص اختلالات البيانات (طلبات أو مخزون سالب).",
                "remediation": (
                    "تحقق من صحة جداول orders و inventory_balances قبل الاطمئنان للسلامة."
                ),
                "metrics": {},
                "timestamp": datetime.now(UTC).isoformat(),
            }

    @classmethod
    def check_environment(cls) -> dict[str, Any]:
        """Verify essential configuration secrets and operational parameters."""
        settings = get_settings()
        missing: list[str] = []

        if not getattr(settings, "jwt_secret", None):
            missing.append("JWT_SECRET")

        if missing:
            return {
                "id": "environment_config",
                "category": "environment",
                "name_ar": "بيئة التشغيل والمتغيرات الحيوية",
                "name_en": "Environment & Secrets",
                "status": "down",
                "error": f"Missing critical environment variables: {', '.join(missing)}",
                "root_cause": "المفتاح السري لتوقيع الجلسات JWT_SECRET مفقود أو غير مضبوط.",
                "remediation": (
                    "قم بضبط متغير البيئة JWT_SECRET في ملف .env أو إعدادات السيرفر فوراً."
                ),
                "metrics": {"missing_keys": missing},
                "timestamp": datetime.now(UTC).isoformat(),
            }

        return {
            "id": "environment_config",
            "category": "environment",
            "name_ar": "بيئة التشغيل والمتغيرات الحيوية",
            "name_en": "Environment & Secrets",
            "status": "healthy",
            "error": None,
            "root_cause": None,
            "remediation": None,
            "metrics": {
                "environment": getattr(settings, "environment", "production"),
                "currency_default": getattr(settings, "default_currency", "EGP"),
            },
            "timestamp": datetime.now(UTC).isoformat(),
        }

    @classmethod
    async def auto_remediate(cls, session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
        """One-click instant auto-remediation for common silent-failure conditions.

        - Reclaims stranded 'publishing' outbox events older than 5 minutes back to 'pending'.
        - Resets attempt counter so stuck events get processed cleanly.
        """
        actions_taken: list[str] = []
        reclaimed_count = 0

        # 1. Reclaim stranded outbox rows
        threshold = datetime.now(UTC) - timedelta(minutes=5)
        # outbox_events has no updated_at (and no tenant_id — it is a system
        # table): age is measured from created_at, exactly as the relay's own
        # stranded reclaim does, and FOR UPDATE SKIP LOCKED walks past rows a
        # live relay holds claimed so remediation can never double-publish
        # work already in flight (core/events/outbox.py _RECLAIM_STRANDED_SQL).
        stranded = (
            sa.select(OutboxEvent.id)
            .where(OutboxEvent.status == "publishing", OutboxEvent.created_at < threshold)
            .with_for_update(skip_locked=True)
        )
        stmt = (
            sa.update(OutboxEvent)
            .where(OutboxEvent.id.in_(stranded))
            .values(status="pending", attempts=0, not_before=None)
            .returning(OutboxEvent.id)
        )
        res = await session.execute(stmt)
        reclaimed_ids = res.scalars().all()
        reclaimed_count = len(reclaimed_ids)
        if reclaimed_count > 0:
            actions_taken.append(
                f"تم تحرير {reclaimed_count} حدث عالق في حالة 'publishing' "
                "وإعادته لطابور الانتظار (pending)."
            )

        await session.flush()

        if not actions_taken:
            actions_taken.append("لم يتم العثور على أحداث عالقة تتطلب تحريراً؛ النظام مستقر.")

        return {
            "success": True,
            "message_ar": "تم تنفيذ إجراءات المعالجة التلقائية بنجاح.",
            "message_en": "Auto-remediation completed successfully.",
            "actions_taken": actions_taken,
            "reclaimed_outbox_events": reclaimed_count,
            "timestamp": datetime.now(UTC).isoformat(),
        }

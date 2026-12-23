"""FastAPI application factory.

All domain routes are versioned under ``/api/v1`` (breaking W1 contract);
operational probes (/healthz, /readyz) stay at the root for load balancers.
"""

from __future__ import annotations

import asyncio
import hmac
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.activity_setup import router as activity_setup_router
from app.core.config import get_settings
from app.core.context import actor_kind_contextvar, credentials_audit_contextvar
from app.core.db import engine
from app.core.dead_stock_report import router as dead_stock_router
from app.core.errors import (
    DomainError,
    PermissionDeniedError,
    ValidationError,
    build_error_body,
    build_error_envelope,
    correlation_id_contextvar,
    error_headers,
    request_id_contextvar,
    retryable_for_status,
)
from app.core.idempotency import IdempotencyMiddleware
from app.core.metrics import metrics_router
from app.core.middleware import (
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.observability import (
    RequestLoggingMiddleware,
    configure_logging,
    get_logger,
)
from app.core.profit_report import router as profit_report_router
from app.core.redis import close_redis, get_redis
from app.core.reorder_report import router as reorder_router
from app.core.routing import CommitBeforeResponseMiddleware, CommitBeforeResponseRoute
from app.core.season_markdown import router as season_markdown_router
from app.core.sell_through_report import router as sell_through_router
from app.core.shop_type import router as shop_type_router
from app.core.stock_age_report import router as stock_age_router
from app.modules.activity.router import router as activity_router
from app.modules.ai.marketing_control_tool import set_marketing_control_executor
from app.modules.ai.router import router as ai_router
from app.modules.analytics.router import router as analytics_module_router
from app.modules.applications.router import router as applications_router
from app.modules.automation.router import router as automation_router
from app.modules.billing.markets import router as public_markets_router
from app.modules.billing.router import (
    billing_router,
    webhooks_router,
)
from app.modules.catalog.router import router as catalog_router
from app.modules.catalog.website_platform import router as website_platform_catalog_router
from app.modules.conversations.router import (
    public_router as conversations_public_router,
)
from app.modules.conversations.router import (
    router as conversations_router,
)
from app.modules.conversations.router import (
    templates_router as conversations_templates_router,
)
from app.modules.conversations.router import (
    webhook_router as conversations_webhook_router,
)
from app.modules.customer_accounts.router import router as customer_accounts_router
from app.modules.customers.router import platform_router as platform_router
from app.modules.customers.router import router as customers_router
from app.modules.effects.router import router as effects_router
from app.modules.einvoice.router import router as einvoice_router
from app.modules.einvoice.router import router_devices as einvoice_devices_router
from app.modules.einvoice.router import router_merchant as einvoice_merchant_router
from app.modules.expenses.router import router as expenses_router
from app.modules.identity.router import hierarchy_router as identity_hierarchy_router
from app.modules.identity.router import roles_router as identity_roles_router
from app.modules.identity.router import router as identity_router
from app.modules.identity.router import teams_router as identity_teams_router
from app.modules.identity.router import tenants_router as identity_tenants_router
from app.modules.identity.router import users_router as identity_users_router
from app.modules.identity.router import workspaces_router as identity_workspaces_router
from app.modules.identity.routers.apps import router as apps_router
from app.modules.identity.routers.google import router as google_auth_router
from app.modules.imports.router import router as imports_router
from app.modules.inventory.router import router as inventory_router
from app.modules.marketing.router import (
    analytics_router,
)
from app.modules.marketing.router import (
    router as marketing_router,
)
from app.modules.marketing.workspace_service import assistant_control_executor
from app.modules.notifications.router import me_router as notifications_me_router
from app.modules.notifications.router import router as notifications_router
from app.modules.operations.router import (
    router as operations_router,
)
from app.modules.operations.router import (
    search_router as operations_search_router,
)
from app.modules.operations.router import (
    sla_router as operations_sla_router,
)
from app.modules.orders.draft_carts import public_router as draft_cart_public_router
from app.modules.orders.router import router as orders_router
from app.modules.orders.website_orders import router as website_orders_router
from app.modules.platform.impersonation import router as platform_impersonation_router
from app.modules.platform.router import router as platform_module_router
from app.modules.platform.routers.channels import router as channel_status_router
from app.modules.platform.routers.contact_intake import router as public_contact_intake_router
from app.modules.platform.routers.owner import router as owner_console_router
from app.modules.platform.routers.sites_platform import router as sites_platform_router
from app.modules.platform.routers.telemetry import router as public_telemetry_router
from app.modules.pos.router import router as pos_router
from app.modules.pricing.router import router as pricing_router
from app.modules.privacy.router import public_router as privacy_public_router
from app.modules.privacy.router import router as privacy_router
from app.modules.purchasing.router import router as purchasing_router
from app.modules.realtime.router import router as realtime_router
from app.modules.segments.router import router as segments_router
from app.modules.settings.packs.router import router as apps_verticals_router
from app.modules.settings.router import router as settings_router
from app.modules.taxation.router import router as taxation_router
from app.modules.voice.routers.sessions import router as voice_sessions_router
from app.modules.voice.routers.visual import router as voice_visual_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # G-06: a secure environment must never serve secrets from process memory
    # (EnvSecretStore is per-process os.environ — unshared across workers and
    # lost on restart). get_secret_store() resolves DatabaseSecretStore there
    # by default; this catches a mistaken set_secret_store() override at boot
    # rather than at first secret read.
    from app.core.boot import run_boot_reconciler
    from app.core.secrets import EnvSecretStore, get_secret_store

    # One line naming the build, before anything that can fail: a boot
    # crash-loop log must still say WHICH commit is crash-looping.
    _settings = get_settings()
    get_logger("app.startup").info(
        "startup environment=%s version=%s",
        _settings.environment,
        _settings.resolved_build_sha or "unknown",
    )

    if get_settings().is_secure_environment and isinstance(get_secret_store(), EnvSecretStore):
        raise RuntimeError(
            "secure environment resolved EnvSecretStore — secret values would be "
            "process-local and lost on restart; refusing to boot"
        )

    # Invariant 13: Boot Reconciler validates RLS ENABLE + FORCE on all tenant tables
    # dedicated engine inside: no shared-pool residue across loops
    await run_boot_reconciler()

    # P0-4: refuse to serve on a stale schema. The api owns migrations, but a
    # rollback or a skipped pre-deploy would otherwise serve code whose SQL
    # names tables the database does not have — the same skew that crashed the
    # worker pools on `agent_deployments`.
    from app.core.schema_guard import assert_schema_current

    await assert_schema_current(engine)

    # Agent Registry: discover and register all agent kinds at startup
    from app.modules.ai.core.registry import discover_agents, validate_registry

    discover_agents()
    validate_registry()

    # Multimodal readiness (voice-in, customer photos): every one of these
    # features fails CLOSED on a missing credential, and a closed gate with no
    # signpost is indistinguishable from "the model is bad". Say exactly what
    # is off and which env var turns it on — at WARNING, so a normal log scan
    # catches it (the ADR-062 scan gate's behavior itself is unchanged).
    from app.modules.ai.readiness import multimodal_readiness

    _, multimodal_warnings = multimodal_readiness(get_settings())
    for _warning in multimodal_warnings:
        get_logger("ai.readiness").warning("multimodal_readiness %s", _warning)

    # Shared outbound HTTP client: routers that call providers (Messenger
    # profile settings) read request.app.state.http. It was never installed,
    # so those routes always failed with "outbound HTTP client is not
    # available" in production (2026-12-09) while tests mocked _http.
    app.state.http = httpx.AsyncClient(timeout=30.0)
    try:
        yield
    finally:
        await app.state.http.aclose()
        await engine.dispose()
        await close_redis()


class _RequestIDMiddleware:
    """Publishes the request id into a contextvar for the error contract.

    Honors an incoming ``x-request-id`` (or generates one); the same id is
    echoed by the unified error body's ``request_id`` field.

    It also echoes it on the RESPONSE, by wrapping ``send`` — because the id a
    client is told is the id it must report, on every status. Doing it here
    rather than in the logging middleware is the point: the 413 (body cap) and
    429 (rate limiter) bodies are written by layers OUTSIDE
    ``RequestLoggingMiddleware``, so a header set there never reached them, and
    the two middlewares each minted its own id, so even where both ran they
    named different requests (P5).

    The value is published in three places on purpose:
    * the contextvar — what error bodies read, and what a route/worker sees;
    * ``scope["state"]`` — what the 500 handler reads, since it runs in
      ``ServerErrorMiddleware``, ABOVE this middleware, by which time the
      contextvar token has already been reset by the ``finally`` below;
    * the response header — what the client gets back.
    """

    def __init__(self, app) -> None:  # ASGI app signature
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # ASGI signature
        if scope["type"] != "http":  # pragma: no cover — lifespan etc.
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        request_id = _trusted_trace_id(headers.get("x-request-id")) or uuid.uuid4().hex[:16]
        # §65: correlation_id links HTTP requests to domain events. Honored
        # from x-correlation-id (for cross-service tracing) or generated fresh.
        # Passed to add_outbox_event so every event traces back to its cause.
        correlation_id = _trusted_trace_id(headers.get("x-correlation-id")) or uuid.uuid4().hex[:16]
        # Readable from the 500 handler, which runs after the reset below.
        scope.setdefault("state", {})["request_id"] = request_id
        req_token = request_id_contextvar.set(request_id)
        cor_token = correlation_id_contextvar.set(correlation_id)
        # §66: actor kind for the audit source column — an internal service
        # token marks a trusted service request "automation", everything else
        # is a "human" request. Workers set their own kind outside HTTP. This
        # is a label for audit lineage, NOT an auth check (that lives in deps).
        service_token = get_settings().service_token_internal
        actor_kind = "automation" if _presents_service_token(headers, service_token) else "human"
        kind_token = actor_kind_contextvar.set(actor_kind)
        # §68: fresh per-request batch set for credential-read auditing.
        audit_token = credentials_audit_contextvar.set(set())
        echo = request_id.encode("latin-1")

        async def send_with_request_id(message) -> None:
            if message.get("type") == "http.response.start":
                response_headers = list(message.get("headers", []))
                if not any(key.lower() == b"x-request-id" for key, _ in response_headers):
                    response_headers.append((b"x-request-id", echo))
                message = {**message, "headers": response_headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_id_contextvar.reset(req_token)
            correlation_id_contextvar.reset(cor_token)
            actor_kind_contextvar.reset(kind_token)
            credentials_audit_contextvar.reset(audit_token)


# §66: audit_logs.request_id / correlation_id are String(64); client-supplied
# ids must fit that shape or they break the INSERT and pollute the trail.
_TRACE_ID_MAX = 64
_TRACE_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _trusted_trace_id(raw: str | None) -> str | None:
    """Return a client-supplied request/correlation id only if it is plausible.

    Anything else (too long, weird charset, empty) is ignored — the caller
    falls back to a freshly generated id. Honoring arbitrary client content in
    durable lineage columns is not free: it is a stored-value attack surface.
    """
    if raw and _TRACE_ID_RE.fullmatch(raw):
        return raw
    return None


def _presents_service_token(headers: dict[str, str], service_token: str | None) -> bool:
    """True when Authorization carries the internal service token (§66 label).

    Constant-time digest comparison on the token itself (m11: a lowercase
    string compare both leaked timing and case-collapsed the credential);
    only the ``Bearer`` scheme keyword is case-insensitive, per RFC 9110.
    """
    if not service_token:
        return False
    authorization = headers.get("authorization", "")
    scheme, _, presented = authorization.partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(presented, service_token)


def _error_request_id(request: Request) -> str | None:
    """The correlation id of THIS request, from whichever copy is still live.

    ``scope["state"]`` is written by :class:`_RequestIDMiddleware` and outlives
    its contextvar token, so the 500 handler — which runs above that middleware
    — can still name the request. Outside a request, ``None``.
    """
    return getattr(request.state, "request_id", None) or request_id_contextvar.get()


# رسائل التحقق بتتولد إنجليزي من FastAPI/pydantic، والمستخدم عربي. السطر البشري بيتترجم
# للفصحى، بينما ``detail`` المنظّم يفضل زي ما هو إنجليزي للأجهزة والاختبارات.
_ARABIC_VALIDATION: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Field required$"), "حقل مطلوب"),
    (
        re.compile(r"^String should have at least (\d+) characters?$"),
        "يجب ألا يقل النص عن {0} أحرف",
    ),
    (
        re.compile(r"^String should have at most (\d+) characters?$"),
        "يجب ألا يزيد النص عن {0} حرفًا",
    ),
    (re.compile(r"^Input should be a valid integer.*$"), "يجب أن يكون عددًا صحيحًا"),
    (re.compile(r"^Input should be a valid number.*$"), "يجب أن يكون رقمًا"),
    (re.compile(r"^Input should be a valid boolean.*$"), "يجب أن يكون قيمة منطقية (نعم أو لا)"),
    (re.compile(r"^Input should be a valid UUID.*$"), "يجب أن يكون معرّفًا صحيحًا"),
    (re.compile(r"^Input should be a valid date.*$"), "يجب أن يكون تاريخًا صحيحًا"),
    (re.compile(r"^Input should be a valid datetime.*$"), "يجب أن يكون تاريخًا ووقتًا صحيحين"),
    (re.compile(r"^Input should be a valid string.*$"), "يجب أن يكون نصًا"),
    (re.compile(r"^Input should be .*$"), "قيمة غير مقبولة"),
    (re.compile(r"^Value error, (.*)$"), "{0}"),
)

_LOCATION_LABELS = {"body": "حقل", "query": "الوسيط", "path": "المسار", "header": "الترويسة"}

# Owner-facing Arabic names for API fields. The structured ``detail`` keeps
# the English field name for machines; the human line must never show it
# ("حقل email: قيمة غير مقبولة" told an owner nothing). Unknown fields fall
# back to a plain "الحقل" rather than leaking the raw name.
_FIELD_LABELS_AR = {
    "email": "البريد الإلكتروني",
    "name": "الاسم",
    "full_name": "الاسم الكامل",
    "phone": "رقم التليفون",
    "password": "كلمة السر",
    "current_password": "كلمة السر الحالية",
    "new_password": "كلمة السر الجديدة",
    "code": "الكود",
    "pin": "الرقم السري",
    "current_pin": "الرقم السري الحالي",
    "role_code": "الدور",
    "currency": "العملة",
    "timezone": "المنطقة الزمنية",
    "address": "العنوان",
    "city": "المدينة",
    "website": "الموقع الإلكتروني",
    "hours": "ساعات العمل",
    "open": "وقت الفتح",
    "close": "وقت الإغلاق",
    "closed": "مغلق",
    "is_active": "حالة التشغيل",
    "amount": "المبلغ",
    "price": "السعر",
    "quantity": "الكمية",
    "limit": "الحد الأقصى للنتائج",
    "category_id": "الفئة",
    "business_date": "تاريخ العمل",
    "date": "التاريخ",
    "title": "العنوان",
    "content": "النص",
    "key": "الإعداد",
    "value": "القيمة",
    "settings": "الإعدادات",
    "scope": "النطاق",
    "sat": "يوم السبت",
    "sun": "يوم الأحد",
    "mon": "يوم الاثنين",
    "tue": "يوم الثلاثاء",
    "wed": "يوم الأربعاء",
    "thu": "يوم الخميس",
    "fri": "يوم الجمعة",
    "body": "نص الرسالة",
    "since": "تاريخ البداية",
    "until": "تاريخ النهاية",
}


def _arabic_validation_message(msg: str) -> str:
    """رسالة pydantic الإنجليزية ← جملة عربية فصيحة، بلا فقدان السبب."""
    text = msg.strip()
    for pattern, arabic in _ARABIC_VALIDATION:
        match = pattern.match(text)
        if match:
            return arabic.format(*match.groups()) if match.groups() else arabic
    return text if re.search(r"[\u0600-\u06FF]", text) else "قيمة غير مقبولة"


def _arabic_location(loc: str) -> str:
    """``body.email`` ← «حقل البريد الإلكتروني»؛ ``body.hours.sat`` ←
    «حقل ساعات العمل — يوم السبت». No raw English field name reaches the
    owner; unknown fields read as a plain «الحقل»."""
    head, _, rest = loc.partition(".")
    if head not in _LOCATION_LABELS or not rest:
        return "الحقل"
    parts = [_FIELD_LABELS_AR.get(part, "الحقل") for part in rest.split(".") if part]
    # De-duplicate consecutive fallbacks (body.foo.bar -> one «الحقل»).
    deduped = [p for i, p in enumerate(parts) if i == 0 or p != parts[i - 1] or p != "الحقل"]
    return f"{_LOCATION_LABELS[head]} {' — '.join(deduped)}"


def _field_error_message(detail: object) -> str:
    """One readable Arabic sentence out of FastAPI's field-error list.

    A 422 that only says "422" sends the caller back to the docs. The full
    structured list still rides along under ``detail``; this is the human line
    the envelope promises, built the same way for a ``RequestValidationError``
    and for a route that raises ``HTTPException`` with a field list of its own
    (``app/modules/analytics/router.py``), so one code reads both the same way.
    """
    if isinstance(detail, str) and detail:
        # A route that raises ``HTTPException("…")`` with a written English line is translated
        # here, so a person never reads English from a 4xx: the code and the structured
        # ``detail`` keep the original text for machines and logs.
        from app.core.user_messages import arabic_for

        return arabic_for(detail) or detail
    if isinstance(detail, dict) and detail.get("message_ar"):
        # A route that already wrote the merchant Arabic line (marketing
        # screens) — that line is the envelope message, not a generic.
        return str(detail["message_ar"])
    if isinstance(detail, list):
        parts: list[str] = []
        for item in detail:
            if not isinstance(item, dict):
                continue
            loc = ".".join(str(p) for p in item.get("loc", ()) if p)
            msg = _arabic_validation_message(str(item.get("msg", "")))
            parts.append(f"{_arabic_location(loc)}: {msg}" if loc else msg)
        joined = "؛ ".join(part for part in parts if part)
        if joined:
            return joined
    return "تعذّرت معالجة الطلب"


# Machine-readable codes for the statuses the FRAMEWORK raises (a route that
# answers 404/405/…, an unmatched path). Domain errors carry their own code,
# from ``app.core.errors``; these are the same names wherever both exist, so a
# client switches on ``error.code`` and not on which layer answered.
_HTTP_ERROR_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "permission_denied",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limit_exceeded",
    500: "internal_error",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}


def _exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content=build_error_body(exc, request_id=request_id_contextvar.get()),
            headers=error_headers(exc) or None,
        )

    @app.exception_handler(PermissionError)
    async def permission_error_handler(_: Request, exc: PermissionError) -> JSONResponse:
        error = PermissionDeniedError(str(exc))
        return JSONResponse(
            status_code=error.http_status,
            content=build_error_body(error, request_id=request_id_contextvar.get()),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        """FastAPI's default 422 body is ``{"detail": [...]}`` — no code, no
        ``retryable``, no correlation id. Same information, in the contract."""
        fields = jsonable_encoder(exc.errors())
        body = build_error_envelope(
            ValidationError.code,
            _field_error_message(fields),
            request_id=request_id_contextvar.get(),
        )
        # Accepted legacy key, not a second shape: ``frontend/src/lib/api.ts``
        # falls back to ``body.detail``, and the structured per-field list is
        # only representable outside the four contract keys as this extra.
        body["detail"] = fields
        return JSONResponse(status_code=422, content=body, headers=getattr(exc, "headers", None))

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        """Every ``HTTPException`` — including Starlette's own 404 for an
        unmatched path and 405 for a wrong method — in the contract shape.

        The status is the one the framework chose, unchanged; only the body is
        normalised.
        """
        detail = jsonable_encoder(exc.detail)
        body = build_error_envelope(
            _HTTP_ERROR_CODES.get(exc.status_code, f"http_{exc.status_code}"),
            _field_error_message(detail),
            retryable=retryable_for_status(exc.status_code),
            request_id=request_id_contextvar.get(),
        )
        # ``detail`` kept verbatim for the same reason as above: it is what a
        # ``{"detail": ...}`` reader (and the analytics 422 field list) expects.
        body["detail"] = detail
        return JSONResponse(
            status_code=exc.status_code,
            content=body,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """The 500 a client can actually parse (and an operator can grep).

        Starlette's default answered ``text/plain`` "Internal Server Error"
        with no correlation id at all — the one failure where the id is the
        whole point, since the log line is found by it. The exception text is
        deliberately NOT echoed: an unhandled error may carry a DSN, a token or
        a row value.
        """
        request_id = _error_request_id(request)
        get_logger("http").error(
            "unhandled_error",
            method=request.method,
            path=request.url.path,
            error=exc.__class__.__name__,
            request_id=request_id,
            exc_info=exc,
        )
        # M6: tell the operator, in the background. The route TEMPLATE (never the URL, which can
        # carry ids) and the exception class name are all that leave the process.
        from app.core.ops_alerts import fire_and_forget

        route = getattr(request.scope.get("route"), "path", None) or "unmatched"
        fire_and_forget(
            "unhandled 500",
            f"{request.method} {route}",
            detail=exc.__class__.__name__,
            request_id=request_id or "",
        )
        body = build_error_envelope(
            "internal_error",
            "Internal server error",
            retryable=True,
            request_id=request_id,
        )
        # This response is written by ServerErrorMiddleware, ABOVE every other
        # middleware, so nothing else can add the correlation header.
        headers = {"X-Request-ID": request_id} if request_id else None
        return JSONResponse(status_code=500, content=body, headers=headers)


async def _readyz_check(coro, *, timeout: float) -> str:
    """One /readyz dependency check, bounded (Review-2 LOW-1)."""
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 — a probe reports, never raises
        return f"down: {exc.__class__.__name__}"


def create_app() -> FastAPI:
    settings = get_settings()
    # Production exposes NO schema surface: /docs was already off, but
    # /openapi.json stayed readable and published the entire API surface
    # (every route, parameter and model) to anonymous callers.
    _expose_schema = settings.environment != "production"
    app = FastAPI(
        title="Sales OS Core API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if _expose_schema else None,
        openapi_url="/openapi.json" if _expose_schema else None,
        redoc_url=None,
    )

    configure_logging()
    _exception_handlers(app)
    # Starlette builds the stack so the LAST added middleware is the OUTERMOST.
    # Order below therefore reads inner -> outer:
    #   Idempotency -> RequestLogging -> RateLimit -> BodySize -> RequestID
    #   -> CORS -> SecurityHeaders
    # Idempotency is INNERMOST on purpose: the body cap must reject an oversized
    # body before the idempotency layer buffers it to hash it, and a replayed
    # response still passes back out through CORS and SecurityHeaders. CORS must
    # sit OUTSIDE both the rate limiter and the body cap, or their 429/413
    # responses reach the browser without Access-Control-Allow-Origin (an
    # opaque CORS failure instead of a readable error) — and preflight OPTIONS
    # must short-circuit before they consume the rate budget (P6). RequestID
    # sits OUTSIDE the body cap so its 413 (emitted before any route runs) still
    # carries the request id the unified error contract promises.
    # INNERMOST, closest to the router: it must see the session ``get_db`` published and commit
    # before the first byte of the body leaves the process. See the class docstring for why the
    # route-class form alone reached no endpoint.
    app.add_middleware(CommitBeforeResponseMiddleware)
    app.add_middleware(IdempotencyMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(_RequestIDMiddleware)
    # The method/header lists are the ones the FIRST-PARTY frontend actually
    # sends (api.js: Content-Type + Bearer Authorization; AI page: If-Match
    # for ETag optimistic concurrency). Wildcards would let a compromised
    # origin probe verb/header combinations the app never uses.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
        # Credentials make the HttpOnly-cookie path usable cross-origin
        # (S3-SEC-9); origins stay an explicit allowlist, never "*".
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        # The headers the first-party frontend actually sends (api.js
        # double-submit + scope headers, the POS manager-PIN grant, raw
        # media uploads): a cross-origin deployment's preflight must not
        # refuse the app's own calls.
        allow_headers=[
            "Authorization",
            "Content-Type",
            "If-Match",
            "X-CSRF-Token",
            "X-Tenant-Id",
            "X-Workspace-Id",
            "X-Location-Id",
            "Idempotency-Key",
            "X-Manager-PIN-Grant",
            "X-Filename",
            "X-Title",
            "X-Description",
            "X-As-Sticker",
            "X-Schedule-At",
        ],
    )
    app.add_middleware(SecurityHeadersMiddleware)

    # Composition root: inject marketing's Control API into the main
    # assistant tool (ai never imports marketing; flag gates offering).
    set_marketing_control_executor(assistant_control_executor)
    # CommitBeforeResponseRoute: a write is durable before the client is told it succeeded.
    api_v1 = APIRouter(prefix="/api/v1", route_class=CommitBeforeResponseRoute)
    for router in (
        identity_router,
        apps_router,
        google_auth_router,
        identity_users_router,
        identity_tenants_router,
        identity_workspaces_router,
        identity_hierarchy_router,
        identity_roles_router,
        identity_teams_router,
        conversations_router,
        conversations_templates_router,
        conversations_public_router,
        conversations_webhook_router,
        einvoice_router,
        einvoice_merchant_router,
        einvoice_devices_router,
        catalog_router,
        website_platform_catalog_router,
        website_orders_router,
        draft_cart_public_router,
        inventory_router,
        orders_router,
        customers_router,
        platform_router,
        billing_router,
        webhooks_router,
        marketing_router,
        analytics_router,
        ai_router,
        operations_router,
        operations_search_router,
        operations_sla_router,
        realtime_router,
        notifications_router,
        notifications_me_router,
        privacy_router,
        privacy_public_router,
        platform_module_router,
        platform_impersonation_router,
        owner_console_router,
        sites_platform_router,
        channel_status_router,
        public_telemetry_router,
        public_contact_intake_router,
        public_markets_router,
        segments_router,
        automation_router,
        analytics_module_router,
        effects_router,
        pos_router,
        activity_router,
        expenses_router,
        imports_router,
        purchasing_router,
        pricing_router,
        settings_router,
        taxation_router,
        customer_accounts_router,
        shop_type_router,
        activity_setup_router,
        profit_report_router,
        sell_through_router,
        dead_stock_router,
        stock_age_router,
        reorder_router,
        season_markdown_router,
        voice_sessions_router,
        voice_visual_router,
        applications_router,
        apps_verticals_router,
    ):
        api_v1.include_router(router)
    app.include_router(api_v1)

    # O10: /metrics rides at the ROOT beside the probes, not under /api/v1 — a
    # Prometheus scraper has no tenant JWT to present, and the route carries its
    # own admission (internal service token wherever SECURE_ENVIRONMENT is on).
    app.include_router(metrics_router)
    app.include_router(public_markets_router)

    @app.get("/healthz", tags=["ops"])
    async def healthz() -> dict[str, str]:
        # Review-3 F12: build identity, so "what is deployed?" is answerable
        # from the probe. Resolved from BUILD_SHA / the platform's injected
        # commit SHA (see Settings.resolved_build_sha); "unknown" only when
        # no source names one — reported as such, never invented.
        return {
            "status": "ok",
            "environment": settings.environment,
            "version": settings.resolved_build_sha or "unknown",
        }

    @app.get("/readyz", tags=["ops"])
    async def readyz() -> JSONResponse:
        # Review-2 LOW-1: each check is time-bounded (a hung connect must
        # not hang the probe). Semantics unchanged — database AND redis
        # required; whether Redis-down should still mean unready (the API
        # is fail-open for cache) is an operator decision, not guessed here.
        timeout = get_settings().readyz_timeout_seconds

        async def _database() -> str:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return "ok"

        async def _redis() -> str:
            await get_redis().ping()
            return "ok"

        checks = {
            "database": await _readyz_check(_database(), timeout=timeout),
            "redis": await _readyz_check(_redis(), timeout=timeout),
        }
        ready = all(value == "ok" for value in checks.values())
        return JSONResponse(
            status_code=200 if ready else 503,
            content={
                "ready": ready,
                "checks": checks,
                "version": settings.resolved_build_sha or "unknown",
            },
        )

    return app


app = create_app()

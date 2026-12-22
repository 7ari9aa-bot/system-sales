"""§115 CROSS-TENANT ACCESS / IDOR / BROKEN AUTHORIZATION — the access matrix.

The spec's one hard security line, applied across the resource surface: a token
minted for tenant A must never read or mutate tenant B's rows — not through a
path id, not through a list filter or a search term, not through a bulk merge or
CSV import, not through the §151 workspace/location hierarchy, and not through
the §147 break-glass plane.

Two layers, because "a test exists" is not "the guarantee holds":

* LAYER 1 — STRUCTURAL (no database, runs everywhere): every route that is not a
  deliberately-public entry point must resolve its tenant through
  `get_tenant_ctx`, which verifies MEMBERSHIP and binds the RLS GUC. A single
  resource route that dropped that dependency would be readable by any bearer
  token across the fleet; this test fails the moment one appears. It enumerates
  routes from the live router graph, so new routes are covered automatically.

* LAYER 2 — BEHAVIOURAL (DB-backed; skips loudly without DATABASE_URL_APP_ADMIN,
  the venue CI provides): seed a real row in a second tenant B and drive the REAL
  service functions the routes delegate to, while the session is bound to tenant
  A. Each must come back not-found / refused / empty for B's data and healthy for
  A's own. The explicit `tenant_id` filter plus RLS is the pair that makes this
  hold; the assertion is what proves neither can be removed unnoticed.

Run locally: Layer 1 only (Layer 2 skips). In CI: both, on real PostgreSQL as the
non-BYPASSRLS `sales_app` role — see tests/conftest.py, the ROLE is the point: a
BYPASSRLS role would make every isolation assertion here vacuous.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.routing import APIRoute, _IncludedRouter
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.core.errors import NotFoundError, PermissionDeniedError
from app.core.security import hash_password
from app.modules.catalog.external.csv_import import CSVImportService
from app.modules.conversations.service import ConversationService
from app.modules.customers.models import Customer
from app.modules.customers.service import CustomerService, IdentityMergeService
from app.modules.identity.deps import AuthedUser, resolve_scope
from app.modules.identity.models import Location, Role, TenantUser, User, Workspace
from app.modules.orders.models import Order
from app.modules.orders.service import OrderService
from app.modules.platform.router import _require_platform_admin

# ---------------------------------------------------------------------------
# Deliberately-public surfaces: everything here resolves tenancy by some other
# contract (a bearer login, a signed webhook, a visitor token, an SSE ticket)
# and is covered by dedicated suites. They are enumerated so an ACCIDENTAL
# addition to the resource surface can never hide inside "public".
# ---------------------------------------------------------------------------
_ALLOWED_PUBLIC_ROUTES: frozenset[str] = frozenset(
    {
        # Public by design and proven so by its handler: GET /public/geo reads the visitor's
        # country from an edge header (x-vercel-ip-country / cf-ipcountry) and returns it, or
        # null. No database, no session, no tenant — the storefront uses it to pick a market
        # instead of showing a country picker. See platform/routers/telemetry.py.
        "GET /api/v1/public/geo",
        # Public by design and proven so by its handler: POST /public/contact-leads is the
        # contact-sales/support form intake — no auth, Turnstile-verified like the auth
        # routes, and the anonymous write bucket in the rate-limit middleware caps one IP
        # from filling the table. It writes only a contact_leads row (no tenant data is
        # read or named) and returns only the new row id. See
        # platform/routers/contact_intake.py. Covered by tests/test_contact_intake.py.
        # The route predates this allow-list entry: it landed without bumping the list.
        "POST /api/v1/public/contact-leads",
        # The draft-cart checkout link (orders/draft_carts.py): the customer
        # has no account, so tenancy is resolved by the link token itself —
        # only its SHA-256 hash is stored, the SECURITY DEFINER resolver
        # answers tenant-id-or-null and nothing else, then the session is
        # tenant-bound and RLS + the retail.core storefront gate govern
        # every read/write. One basket per token; unknown token is a 404.
        # Covered by tests/test_website_catalog_bopis_draft.py.
        "GET /api/v1/public/draft-carts/{token}",
        "POST /api/v1/public/draft-carts/{token}/checkout",
        "POST /api/v1/auth/register",
        "POST /api/v1/auth/login",
        "POST /api/v1/auth/refresh",
        "POST /api/v1/auth/logout",
        "GET /api/v1/auth/me",
        "POST /api/v1/auth/switch-tenant",
        # Account-global, not tenant-global: a person may belong to several shops, and
        # "every device signed in to this account" spans all of them. Each route filters
        # by the caller's own user id (SignedInDeviceService) or re-verifies the current
        # password, and refresh_tokens is possession-scoped by policy (the token hash is
        # the credential, USING(true) on purpose), so no tenant GUC is needed to read it.
        # Covered by tests/test_signed_in_devices.py.
        "GET /api/v1/auth/sessions",
        "POST /api/v1/auth/sessions/revoke-others",
        "POST /api/v1/auth/sessions/revoke-all",
        "POST /api/v1/auth/sessions/{session_id}/revoke",
        "POST /api/v1/auth/password/change",
        # Account-global, not tenant-global: an address belongs to the person, not to
        # one shop. `request` filters by the caller's own user id and re-verifies the
        # current password before it mails anything; `confirm` holds an opaque token
        # that IS the credential and reaches no tenant row. The dual confirmation and
        # the sign-out of other devices are covered by tests/test_email_change.py.
        "POST /api/v1/auth/email-change/request",
        "POST /api/v1/auth/email-change/confirm",
        "POST /api/v1/auth/mfa/verify",
        "POST /api/v1/auth/mfa/enroll",
        "POST /api/v1/auth/mfa/confirm",
        "POST /api/v1/auth/mfa/disable",
        "POST /api/v1/invitations/accept",
        # Meta's data-deletion callback (privacy/router.py public_router): Meta posts it with no
        # user session, the signed_request IS the credential (HMAC-SHA256 under the app secret,
        # fails closed without one), and the status page answers only for codes the callback
        # itself issued. Covered by tests/test_meta_data_deletion_callback.py.
        # Polar subscription webhook (billing/router.py): Polar posts with no
        # user session; the Standard Webhooks signature is the credential
        # (fails closed without POLAR_WEBHOOK_SECRET) and the tenant is
        # resolved from the signed payload's external_customer_id, never
        # from caller-supplied headers. Covered by
        # tests/test_billing_polar_payments.py.
        "POST /api/v1/billing/webhooks/polar",
        "POST /api/v1/webhooks/meta/data-deletion",
        "GET /api/v1/webhooks/meta/data-deletion/status/{confirmation_code}",
        # account-global recovery (docs/ACCOUNT_RECOVERY.md): password reset
        # runs BEFORE any tenant scope exists; the token row is account-scoped
        # and inaccessible to Supabase public roles by migration.
        "POST /api/v1/auth/password-reset/request",
        "POST /api/v1/auth/password-reset/confirm",
        # Email verification rides the same account-global contract as the
        # password-reset pair above: the emailed token IS the credential
        # (fd2026100411 rows are possession-scoped), and the resend endpoint
        # answers a uniform neutral 202 for every address, so neither route
        # reads tenant-scoped data or binds a GUC.
        # Public price list for the marketing site (billing/markets.py): read-only, same for every
        # visitor, keyed by country, and it touches no tenant-scoped table, so no tenant is bound.
        "GET /api/v1/public/markets/{country}",
        "POST /api/v1/auth/verify-email",
        "POST /api/v1/auth/resend-verification",
        # Website Platform bridge (modules/catalog/website_platform.py): the
        # caller is the EXTERNAL website builder, not a browser session —
        # tenancy resolves from the X-Website-Platform-Key header contract
        # (_resolve_tenant_key), which binds the tenant and is covered by the
        # website-bridge suite. Declared here so the matrix sees the
        # alternative resolver instead of flagging it as unguarded.
        "GET /api/v1/website-platform/catalog/products",
        # The same external caller PLACING an order (modules/orders/website_orders.py). Unlike the
        # catalog read this WRITES, so the guarantees are pinned by
        # tests/test_website_bridge_orders.py:
        # the tenant comes only from the per-tenant key (bind_tenant runs before any read or
        # write), prices are Fihrist's and never the caller's (extra="forbid"), stock is
        # reserved in the same transaction, and a retried external_ref cannot book twice (a
        # unique index, proven by the parallel-retry test).
        "POST /api/v1/website-platform/orders",
        # Anonymous WEBSITE telemetry (modules/platform/routers/telemetry.py):
        # the caller is an unauthenticated VISITOR's browser before any
        # tenant/account exists. The write is platform-level (visitor_events
        # has no tenant column), field-capped, IP stored only as a salted
        # hash, and the event-type/id allowlist refuses everything else.
        "POST /api/v1/public/telemetry",
        # SEC-1: mints a 5-minute stream-scoped credential from the caller's
        # OWN authed identity — reads no tenant-scoped row, binds no GUC.
        "POST /api/v1/realtime/stream-token",
        # Standalone workspace creation (fe2026120315): a workspace precedes
        # any store — the caller may belong to no tenant yet — so there is no
        # tenant context to resolve. Authenticated by get_current_user, and the
        # caller becomes the new workspace's owner (owner grant written by the
        # service). The Slack/Shopify shape: workspace creation is org-level,
        # not store-scoped.
        "POST /api/v1/hierarchy/workspaces/standalone",
        # Owner-console impersonation bridge (modules/platform/impersonation.py):
        # the caller is the OWNER CONSOLE (server-to-server), gated by the
        # shared platform token — NOT a browser session, so get_tenant_ctx is
        # deliberately absent. Tenancy comes from the one-time two-minute
        # ticket claims and is re-verified against tenant_users at redeem
        # time; both hops write audit_logs rows.
        "GET /api/v1/platform/agent-catalog",
        # Owner-console AGENT CATALOG (modules/platform/routers/agent_catalog.py):
        # the caller is the OWNER CONSOLE (server-to-server), gated by the same
        # shared platform token as impersonation. It reads CODE truth only —
        # agent kinds and tool descriptions from the live registry — no tenant
        # rows exist on this surface, so get_tenant_ctx is deliberately absent.
        "POST /api/v1/platform/impersonation/tickets",
        "GET /api/v1/platform/impersonation/redeem",
        "POST /api/v1/platform/impersonation/redeem/confirm",
        # public webchat visitor ingress (widget public key + visitor token)
        "POST /api/v1/webchat/{public_key}/messages",
        "GET /api/v1/webchat/{public_key}/messages",
        # provider webhook entrypoints (signature-verified inside the handler)
        "GET /api/v1/webhooks/{channel}",
        "POST /api/v1/webhooks/{channel}",
        # The one callback for a Facebook Page's Messenger and Facebook events (meta_page_events):
        # Meta posts it with no session, the X-Hub-Signature-256 HMAC under the app secret is the
        # credential (fails closed without one) and the GET answers only the verify-token
        # handshake. Covered by tests/test_meta_page_router.py.
        "GET /api/v1/webhooks/meta/page",
        "POST /api/v1/webhooks/meta/page",
        # ETA e-receipt authority callbacks (modules/einvoice/providers/eta/callbacks.py): the
        # authority calls with the per-till callback key (never a user token). The handler
        # resolves the store from the key's hash through a SECURITY DEFINER lookup, then binds
        # the tenant before touching a row; unknown or revoked keys are 401 and change nothing
        # (tests/test_eta_callbacks_http.py, incl. cross-store isolation).
        "PUT /api/v1/einvoice/eta/notifications/receipts",
        "PUT /api/v1/einvoice/eta/notifications/general",
        # Meta OAuth callback: PUBLIC by design — the 10-minute server-signed
        # oauth_state JWT minted to a settings:write holder is the
        # authorization, and the route only ever redirects back to the
        # frontend with an outcome marker (it reads no tenant data).
        "GET /api/v1/integrations/meta/oauth/callback",
        # Google sign-in (modules/identity/routers/google.py): the visitor has no
        # session yet, so there is no tenant to resolve. /authorize only redirects
        # to Google with a signed, 10-minute state; /callback verifies that state,
        # takes the address only from Google's token-exchanged profile, and signs
        # in through AuthService.login_with_google (which resolves the workspace
        # and applies the suspended-workspace and MFA gates like a password login).
        "GET /api/v1/auth/google/authorize",
        "GET /api/v1/auth/google/callback",
        # SSE streams carry their own ticket auth in-body
        "GET /api/v1/conversations/stream",
        "GET /api/v1/realtime/events",
        # Apps system (identity/routers/apps.py): account-global, not
        # tenant-global — creating/switching an app precedes tenant scope;
        # switch verifies the app is among the caller's own (apps_for_user)
        # before minting, create makes the caller owner of the new app.
        "POST /api/v1/apps",
        "POST /api/v1/apps/{app_id}/switch",
        # Public catalogue reads for the signup wizard: plan prices and
        # vertical cards, same for every visitor, no tenant rows.
        "GET /api/v1/apps/plan-preview",
        "GET /api/v1/apps/verticals",
        # Invitation preview: the invitation token in the body IS the
        # credential (same contract as /invitations/accept above).
        "POST /api/v1/invitations/preview",
        # Account-global like email-change request/confirm above.
        "POST /api/v1/auth/email-change/resend",
        # Platform-admin observability summary: gated by
        # require_platform_admin, aggregates only, no tenant rows.
        "GET /api/v1/public/observability/summary",
        # load-balancer probes
        "GET /healthz",
        "GET /readyz",
        # §O10 Prometheus exposition. It carries no tenant context and a scraper
        # has no JWT to present, so it sits at the root beside the probes and
        # admits itself a different way: a constant-time internal service token
        # wherever SECURE_ENVIRONMENT is on, 503 if that token is not configured.
        # What makes this safe to declare is the closed `stream` label set in
        # app/core/metrics.py — an open label there would publish tenant ids.
        "GET /metrics",
    }
)

#: Routes mounted on the app itself rather than under the `/api/v1` router. The
#: prefix below is derived from membership here, NOT from a guess about the path:
#: a heuristic that assumes "everything except the two probes is versioned" turns
#: a new root route into a phantom `/api/v1/...` and reports the wrong URL in a
#: security failure.
_ROOT_MOUNTED: frozenset[str] = frozenset(
    {
        "/",
        "/healthz",
        "/readyz",
        "/metrics",
    }
)


def _walk_routes(app):  # noqa: ANN001, ANN201
    """Flatten FastAPI's lazily-included routers into concrete APIRoutes."""
    collected: list[APIRoute] = []

    def walk(routes) -> None:  # noqa: ANN001
        for r in routes:
            if isinstance(r, _IncludedRouter):
                walk(r.original_router.routes)
            elif isinstance(r, APIRoute):
                collected.append(r)

    walk(app.routes)
    return collected


def _dep_names(route: APIRoute) -> set[str]:
    names: set[str] = set()

    def collect(dependant) -> None:  # noqa: ANN001
        for sub in dependant.dependencies:
            names.add(getattr(sub.call, "__name__", ""))
            collect(sub)

    collect(route.dependant)
    return names


def _resource_routes():  # noqa: ANN201
    from app.main import create_app

    app = create_app()
    out: list[tuple[str, APIRoute]] = []
    for route in _walk_routes(app):
        prefix = "" if route.path in _ROOT_MOUNTED else "/api/v1"
        for method in sorted(m for m in route.methods if m != "HEAD"):
            out.append((f"{method} {prefix}{route.path}", route))
    return out


# ============================================================ LAYER 1: structure


def test_every_resource_route_resolves_tenant_or_is_declared_public() -> None:
    """No tenant data route may be reachable without `get_tenant_ctx`.

    get_tenant_ctx is the only code path that proves the caller is a MEMBER of
    the tenant the token names and binds the RLS GUC. A resource route missing it
    is a fleet-wide read for any authenticated bearer — the IDOR class §115 names.
    """
    offenders: list[str] = []
    for key, route in _resource_routes():
        if key in _ALLOWED_PUBLIC_ROUTES:
            continue
        dep_names = _dep_names(route)
        if "get_tenant_ctx" not in dep_names:
            offenders.append(f"{key}  deps={sorted(dep_names)}")
    assert not offenders, (
        "resource routes reachable without get_tenant_ctx (no membership check, "
        "no RLS binding):\n" + "\n".join(sorted(offenders))
    )


def test_allowed_public_list_is_still_exact() -> None:
    """The public allow-list is a fence, not a wish: every entry must still be a
    real route, so the list cannot silently accrete stale or over-broad entries."""
    live = {key for key, _r in _resource_routes()}
    stale = _ALLOWED_PUBLIC_ROUTES - live
    assert not stale, f"_ALLOWED_PUBLIC_ROUTES names routes that no longer exist: {stale}"


# ============================================================ LAYER 2: behaviour


async def _seed_foreign_tenant(db: AsyncSession, *, tag: str) -> uuid.UUID:
    """Create tenant B (+ owner + membership), bound to B, and return its id.

    Replays the tests/conftest.py::tenant_ctx bootstrap: create the user, set the
    user GUC so the tenant_users self-access policy admits the membership row,
    then bind tenant B so its rows are writable. The caller re-binds to A after
    seeding B's data.
    """
    owner = User(
        email=f"b-owner-{uuid.uuid4().hex[:10]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name="Tenant B Owner",
    )
    from tests._tenant_factory import make_tenant_row

    db.add(owner)
    await db.flush()
    # fe2026120315: tenants.workspace_id is NOT NULL — the factory
    # provisions the workspace first, owned by this user.
    tenant_b = await make_tenant_row(
        db, slug=f"b-{tag}-{uuid.uuid4().hex[:8]}", name="Tenant B", owner_user_id=owner.id
    )
    await db.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(owner.id)})
    owner_role_id = (await db.execute(select(Role.id).where(Role.code == "owner"))).scalar_one()
    db.add(TenantUser(tenant_id=tenant_b.id, user_id=owner.id, role_id=owner_role_id))
    await db.flush()
    await bind_tenant(db, tenant_b.id)
    return tenant_b.id


async def _customer_in(db: AsyncSession, tenant_id, name: str) -> Customer:  # noqa: ANN001
    customer = Customer(tenant_id=tenant_id, name=name)
    db.add(customer)
    await db.flush()
    return customer


async def _order_in(db: AsyncSession, tenant_id, customer_id) -> Order:  # noqa: ANN001
    order = Order(
        tenant_id=tenant_id,
        number=f"MAT-{uuid.uuid4().hex[:6]}",
        customer_id=customer_id,
        status="pending",
        currency="EGP",
        grand_total=Decimal("10.00"),
        subtotal=Decimal("10.00"),
        discount_total=Decimal("0"),
        shipping_total=Decimal("0"),
        tax_total=Decimal("0"),
        placed_at=datetime.now(UTC),
    )
    db.add(order)
    await db.flush()
    return order


@pytest.mark.parametrize("resource", ["customer", "order", "conversation"])
async def test_foreign_row_is_not_readable_by_path_id(
    db,
    tenant_ctx,
    resource,  # noqa: ANN001
) -> None:
    """Tenant A reading B's row by its primary-key id: not-found, never a leak."""
    tenant_b = await _seed_foreign_tenant(db, tag=f"id-{resource}")
    if resource == "customer":
        row = await _customer_in(db, tenant_b, "B Customer")
    elif resource == "order":
        cust = await _customer_in(db, tenant_b, "B Owner Cust")
        row = await _order_in(db, tenant_b, cust.id)
    else:  # conversation
        cust = await _customer_in(db, tenant_b, "B Conv Cust")
        row = await ConversationService.get_or_create(
            db, tenant_b, customer_id=cust.id, channel="webchat"
        )
    row_id = row.id

    await bind_tenant(db, tenant_ctx.tenant_id)
    if resource == "customer":
        with pytest.raises(NotFoundError):
            await CustomerService.get(db, tenant_ctx.tenant_id, row_id)
    elif resource == "order":
        with pytest.raises(NotFoundError):
            await OrderService.get(db, tenant_ctx.tenant_id, row_id)
    else:
        with pytest.raises(NotFoundError):
            await ConversationService.get(db, tenant_ctx.tenant_id, row_id)


async def test_foreign_row_is_not_mutable_by_path_id(db, tenant_ctx) -> None:  # noqa: ANN001
    """Read-only isolation is worthless if the WRITE door is open: block/archive
    must refuse a foreign row exactly as the read does."""
    tenant_b = await _seed_foreign_tenant(db, tag="mut")
    victim = await _customer_in(db, tenant_b, "Victim")
    await bind_tenant(db, tenant_ctx.tenant_id)
    with pytest.raises(NotFoundError):
        await CustomerService.set_blocked(db, tenant_ctx.tenant_id, victim.id, blocked=True)
    with pytest.raises(NotFoundError):
        await CustomerService.archive(
            db, tenant_ctx.tenant_id, victim.id, deleted_by=tenant_ctx.user.id
        )


async def test_list_and_search_never_leak_foreign_rows(db, tenant_ctx) -> None:  # noqa: ANN001
    """List filters and free-text search are scoped by tenant, not just by page."""
    secret = f"ZZSECRETONLY {uuid.uuid4().hex[:6]}"
    tenant_b = await _seed_foreign_tenant(db, tag="list")
    await _customer_in(db, tenant_b, secret)
    # _seed_foreign_tenant left the GUC bound to B; A's own row can only be
    # minted once the session is bound to A again (RLS WITH CHECK refuses the
    # write otherwise — seen in CI as InsufficientPrivilegeError).
    await bind_tenant(db, tenant_ctx.tenant_id)
    await _customer_in(db, tenant_ctx.tenant_id, "Alpha Ownco")  # one of A's own

    listing = await CustomerService.list_customers(db, tenant_ctx.tenant_id, limit=200)
    assert all(c.name != secret for c in listing), "foreign customer surfaced in list"
    assert any(c.name == "Alpha Ownco" for c in listing)

    hits = await CustomerService.list_customers(db, tenant_ctx.tenant_id, search=secret, limit=200)
    assert hits == [], f"cross-tenant search leaked {len(hits)} rows"

    # the SAME search does find it when bound to B (proves the row is real)
    await bind_tenant(db, tenant_b)
    b_hits = await CustomerService.list_customers(db, tenant_b, search=secret, limit=200)
    assert len(b_hits) == 1


async def test_identity_merge_cannot_cross_tenants(db, tenant_ctx) -> None:  # noqa: ANN001
    """POST /customers/merge with B's ids while acting as A must refuse — a merge
    rewrites history, so BOTH rows must be visible to the caller first."""
    tenant_b = await _seed_foreign_tenant(db, tag="merge")
    b_source = await _customer_in(db, tenant_b, "B source")
    # _seed_foreign_tenant left the GUC bound to B; A's canonical row can only
    # be minted once the session is bound to A again (RLS WITH CHECK refuses
    # the write otherwise — seen in CI as InsufficientPrivilegeError).
    await bind_tenant(db, tenant_ctx.tenant_id)
    a_only = await _customer_in(db, tenant_ctx.tenant_id, "A canonical")

    with pytest.raises(NotFoundError):
        await IdentityMergeService.merge(
            db,
            tenant_ctx.tenant_id,
            canonical_customer_id=a_only.id,
            merged_away_customer_id=b_source.id,
            performed_by_user_id=tenant_ctx.user.id,
        )


async def test_csv_import_lands_only_in_the_callers_tenant(db, tenant_ctx) -> None:  # noqa: ANN001
    """Bulk import is scoped by the caller's tenant_id, never by a column the CSV
    could smuggle. A row imported as A is invisible to a foreign tenant B."""
    marker = f"IMPORTED {uuid.uuid4().hex[:8]}"
    csv = f"name,phone\n{marker},+201000000001\n"
    await bind_tenant(db, tenant_ctx.tenant_id)
    report = await CSVImportService.import_customers(
        db, tenant_ctx.tenant_id, raw_csv=csv, customer_service=CustomerService
    )
    assert report.imported >= 1
    a_hits = await CustomerService.list_customers(db, tenant_ctx.tenant_id, search=marker, limit=10)
    assert len(a_hits) == 1

    tenant_b = await _seed_foreign_tenant(db, tag="import")
    await bind_tenant(db, tenant_b)
    b_hits = await CustomerService.list_customers(db, tenant_b, search=marker, limit=10)
    assert b_hits == []


async def test_workspace_scope_rejects_foreign_hierarchy(db, tenant_ctx) -> None:  # noqa: ANN001
    """§151: resolve_scope fails closed on a workspace owned by another tenant —
    a scope header can never widen a request across tenants."""
    tenant_b = await _seed_foreign_tenant(db, tag="ws")
    ws_b = Workspace(tenant_id=tenant_b, name="B Workspace", slug=f"bws-{uuid.uuid4().hex[:6]}")
    db.add(ws_b)
    await db.flush()
    ws_b_id = ws_b.id

    await bind_tenant(db, tenant_ctx.tenant_id)
    with pytest.raises(PermissionDeniedError):
        await resolve_scope(
            db,
            tenant_id=tenant_ctx.tenant_id,
            user_id=tenant_ctx.user.id,
            workspace_id=ws_b_id,
        )


async def test_location_scope_requires_same_tenant_grant(db, tenant_ctx) -> None:  # noqa: ANN001
    """A location id from tenant B is refused for tenant A at the tenancy check,
    before the location-grant lookup even runs (deps.resolve_scope checks twice)."""
    tenant_b = await _seed_foreign_tenant(db, tag="loc")
    ws_b = Workspace(tenant_id=tenant_b, name="B WS", slug=f"bws-{uuid.uuid4().hex[:6]}")
    db.add(ws_b)
    await db.flush()
    loc_b = Location(
        tenant_id=tenant_b,
        workspace_id=ws_b.id,
        name="B Loc",
        code=f"blc{uuid.uuid4().hex[:6]}",
    )
    db.add(loc_b)
    await db.flush()
    loc_b_id = loc_b.id

    await bind_tenant(db, tenant_ctx.tenant_id)
    with pytest.raises(PermissionDeniedError):
        await resolve_scope(
            db,
            tenant_id=tenant_ctx.tenant_id,
            user_id=tenant_ctx.user.id,
            location_id=loc_b_id,
        )


def test_break_glass_plane_rejects_a_tenant_admin() -> None:
    """§147/§160 (structural, no DB): a tenant owner — full RBAC inside their own
    tenant — is NOT a platform admin and cannot enter the cross-tenant plane.

    The plane is the one door that intentionally spans tenants; this proves it
    opens only on the global claim, never on tenant membership.
    """

    class _Ctx:
        def __init__(self, platform_admin: bool) -> None:
            self.user = AuthedUser(
                id=uuid.uuid4(),
                tenant_id=uuid.uuid4(),
                role_code="owner",
                is_platform_admin=platform_admin,
            )

    with pytest.raises(PermissionDeniedError):
        _require_platform_admin(_Ctx(platform_admin=False))
    # positive control: the gate is the claim, not a blanket denial
    _require_platform_admin(_Ctx(platform_admin=True))

"""Real catalog fact provider for the studio compiler + Publish Gate.

One read model over products / product_variants / inventory_balances,
tenant-filtered in SQL in addition to RLS. Price, compare-at, stock and
availability all come from ONE variant (batch K): the cheapest active
variant that actually has sellable stock (on_hand - quarantined -
reserved across warehouses), falling back to the cheapest active
variant when none is in stock. Before, the cheapest variant's price was
paired with stock summed over every variant, so a post could claim the
price of a sold-out size as "in stock" because another size remained.
``variant_title`` / ``variant_size`` / ``variant_colour`` name that same
variant. An out-of-stock or archived product is unavailable — never
guessed.

``fetch_snapshot`` feeds the studio compiler (late binding);
``PublishFactProvider.current_state`` feeds the gate's pre-publish
re-check. Account/pause state comes from the brand profile + the account
snapshot the approval pinned: a paused brand or a changed account blocks.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing.publishing.contracts import (
    AccountSnapshot,
    CurrentState,
    FactSnapshot,
    FactsUnavailableError,
)
from app.modules.marketing.studio.facts import FactsSnapshot, FactValue

_PRODUCT_SQL = text(
    """
    WITH variant_stock AS (
        SELECT v.id, v.product_id, v.tenant_id, v.title, v.option_values,
               v.price, v.compare_at_price,
               COALESCE(SUM(CASE
                 WHEN b.on_hand - b.quarantined - b.reserved > 0
                 THEN b.on_hand - b.quarantined - b.reserved
                 ELSE 0 END), 0) AS sellable
          FROM product_variants v
          LEFT JOIN inventory_balances b
            ON b.variant_id = v.id AND b.tenant_id = v.tenant_id
         WHERE v.is_active AND v.tenant_id = :tenant_id
           AND v.product_id = :product_id
         GROUP BY v.id, v.product_id, v.tenant_id, v.title, v.option_values,
                  v.price, v.compare_at_price
    ),
    chosen AS (
        SELECT * FROM variant_stock
         ORDER BY (sellable > 0) DESC, price ASC, id ASC
         LIMIT 1
    )
    SELECT p.id, p.title, p.status, p.category_id,
           chosen.id AS variant_id,
           chosen.title AS variant_title,
           chosen.option_values AS variant_option_values,
           chosen.price AS price,
           chosen.compare_at_price AS compare_at_price,
           COALESCE(chosen.sellable, 0) AS sellable
      FROM products p
      LEFT JOIN chosen ON chosen.product_id = p.id AND chosen.tenant_id = p.tenant_id
     WHERE p.tenant_id = :tenant_id AND p.id = :product_id
    """
)

_STORE_SQL = text("SELECT name FROM public.tenants WHERE id = :tenant_id")


async def _product_row(session: AsyncSession, tenant_id: uuid.UUID, product_id: str):
    try:
        pid = uuid.UUID(str(product_id))
    except (ValueError, TypeError):
        return None
    result = await session.execute(
        _PRODUCT_SQL, {"tenant_id": str(tenant_id), "product_id": str(pid)}
    )
    return result.mappings().first()


def _availability(status: str, sellable: int) -> str:
    if status != "active" or sellable <= 0:
        return "out_of_stock"
    if sellable <= 5:
        return "low_stock"
    return "in_stock"


async def _live_offer(session, tenant_id, *, product_id, category_id, now):
    """The best live discount rule that applies to this product, or None.

    The offer read model (team2 P2-4): ``discount_rules`` is where offers
    actually live — active, inside its date window, scoped to the whole
    order, this product's category, or one of its variants. Segment /
    warehouse pins are eligibility the post cannot promise to everyone,
    so a pinned rule is not advertised. Highest priority, then value."""
    today = (now or datetime.now(UTC)).date()
    row = (
        (
            await session.execute(
                text(
                    """
                    SELECT id, kind, value, code, requires_code, ends_on
                      FROM discount_rules
                     WHERE tenant_id = :tenant_id
                       AND status = 'active'
                       AND segment_id IS NULL AND warehouse_id IS NULL
                       AND (starts_on IS NULL OR starts_on <= :today)
                       AND (ends_on IS NULL OR ends_on >= :today)
                       AND (
                         scope = 'order'
                         OR (scope = 'category' AND target_id = CAST(:category_id AS uuid))
                         OR (scope = 'variant' AND target_id IN (
                               SELECT id FROM product_variants
                                WHERE tenant_id = :tenant_id
                                  AND product_id = :product_id
                                  AND is_active))
                       )
                     ORDER BY priority DESC, value DESC
                     LIMIT 1
                    """
                ),
                {
                    "tenant_id": str(tenant_id),
                    "today": today,
                    "category_id": str(category_id) if category_id else None,
                    "product_id": str(product_id),
                },
            )
        )
        .mappings()
        .first()
    )
    return row


def _offer_label(offer, *, price, compare) -> str | None:
    """Catalog-owned offer text composed from the rule's own numbers —
    never the rule's free-text name, which could claim a different
    discount than the value that will actually be charged."""
    if offer is not None:
        value = Decimal(str(offer["value"]))
        if value <= 0:
            return None
        if offer["kind"] == "percent":
            label = f"خصم {value.normalize():f}٪"
        else:
            label = f"خصم {value.normalize():f}"
        if offer["requires_code"] and offer["code"]:
            label = f"{label} بكود {offer['code']}"
        return label
    if price is not None and compare is not None and compare > price > 0:
        pct = int(((Decimal(1) - price / compare) * 100).quantize(Decimal("1")))
        return f"خصم {pct}٪" if pct > 0 else None
    return None


def _axis_value(option_values: dict, axis: str) -> str | None:
    from app.core.apparel_axes import axis_for_key

    for key, value in (option_values or {}).items():
        if axis_for_key(key) == axis and value not in (None, ""):
            return str(value)
    return None


async def fetch_snapshot(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    product_id: str | None,
    fact_keys: tuple[str, ...],
    currency: str = "EGP",
    now: datetime | None = None,
) -> FactsSnapshot:
    """Compiler facts for one product. Missing product = every product
    fact is None (the compiler's policy then blocks/holds honestly)."""
    fetched_at = now or datetime.now(UTC)
    row = await _product_row(session, tenant_id, product_id) if product_id else None
    store = (await session.execute(_STORE_SQL, {"tenant_id": str(tenant_id)})).scalar_one_or_none()
    values: dict[str, FactValue] = {}

    def put(key: str, value, source: str) -> None:
        if key in fact_keys:
            values[key] = FactValue(
                fact_key=key, value=value, fetched_at=fetched_at, source_ref=source
            )

    if row is None:
        for key in fact_keys:
            if key == "store_name":
                put(key, store, "tenants")
            elif key == "currency":
                put(key, currency, "tenant_currency")
            else:
                put(key, None, "products:missing")
        return FactsSnapshot(tenant_id=str(tenant_id), product_id=product_id, values=values)
    sellable = int(row["sellable"] or 0)
    price = Decimal(str(row["price"])) if row["price"] is not None else None
    compare = Decimal(str(row["compare_at_price"])) if row["compare_at_price"] is not None else None
    variant_ref = (
        f"product_variants:{row['variant_id']}" if row["variant_id"] else "product_variants:none"
    )
    put("product_title", row["title"], f"products:{row['id']}")
    put("price", price, variant_ref)
    put("compare_at_price", compare, variant_ref)
    put("variant_title", row["variant_title"], variant_ref)
    option_values = row["variant_option_values"] or {}
    if isinstance(option_values, str):
        import json

        option_values = json.loads(option_values) if option_values else {}
    put("variant_size", _axis_value(option_values, "size"), variant_ref)
    put("variant_colour", _axis_value(option_values, "color"), variant_ref)
    put("currency", currency, "tenant_currency")
    put("availability", _availability(row["status"], sellable), "inventory_balances")
    put("stock_count", sellable, "inventory_balances")
    put("store_name", store, "tenants")
    offer = await _live_offer(
        session,
        tenant_id,
        product_id=row["id"],
        category_id=row["category_id"],
        now=fetched_at,
    )
    put(
        "offer_label",
        _offer_label(offer, price=price, compare=compare),
        f"discount_rules:{offer['id']}" if offer else "product_variants:compare_at",
    )
    return FactsSnapshot(tenant_id=str(tenant_id), product_id=product_id, values=values)


class SnapshotFactsProvider:
    """Sync compiler provider over a pre-fetched snapshot."""

    def __init__(self, snapshot: FactsSnapshot):
        self._snapshot = snapshot

    def fetch(self, *, tenant_id: str, product_id: str | None, fact_keys: tuple[str, ...]):
        return self._snapshot


#: Resolves a connected channel's canonical credentials config (config
#: carrying account_id/page id, merged with the decrypted secrets), or
#: None when not connected. Injected by the composition root
#: (``app.workers.marketing_publish`` passes platform's
#: ``channel_credentials_config``) so marketing never imports platform.
CredentialsResolver = Callable[[AsyncSession, uuid.UUID, str], Awaitable[dict | None]]


class PublishFactProvider:
    """Gate re-check provider: current facts for the approved product refs.

    Raises FactsUnavailableError when the product cannot be read at all —
    the gate blocks instead of publishing on approval-time facts.

    Without a ``credentials_resolver`` the account reads as NOT
    connected (fail closed): a provider nobody wired with credentials
    must never let a post publish. The schedule-only and
    cancel-scheduled/blocked paths construct it that way on purpose —
    they never reach the credentials check.
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        currency: str | None = None,
        credentials_resolver: CredentialsResolver | None = None,
    ):
        self._session = session
        # None = read the tenant's own currency at re-check time. The
        # worker constructs this provider without a request context, so
        # a hard-coded EGP default made every SAR tenant's approval
        # hash mismatch at publish time and blocked the post forever.
        self._currency = currency
        self._credentials_resolver = credentials_resolver

    async def current_state(self, record) -> CurrentState:
        refs = tuple(record.approved_facts.product_refs)
        if not refs:
            raise FactsUnavailableError("publish record carries no product refs")
        offer_ends_at = record.approved_facts.offer_ends_at
        if record.approved_facts.offer_id is not None:
            # Re-read the approved offer from discount_rules: it must
            # still exist, be active and be inside its window, or the
            # post would advertise a discount the till no longer gives.
            today = datetime.now(UTC).date()
            offer = (
                (
                    await self._session.execute(
                        text(
                            "SELECT status, starts_on, ends_on FROM discount_rules "
                            "WHERE tenant_id = :t AND id = CAST(:id AS uuid)"
                        ),
                        {"t": str(record.tenant_id), "id": str(record.approved_facts.offer_id)},
                    )
                )
                .mappings()
                .first()
            )
            if (
                offer is None
                or offer["status"] != "active"
                or (offer["starts_on"] and offer["starts_on"] > today)
                or (offer["ends_on"] and offer["ends_on"] < today)
            ):
                raise FactsUnavailableError(
                    "approved offer is no longer live; refusing to publish "
                    "a discount the shop no longer honours"
                )
            if offer["ends_on"]:
                offer_ends_at = datetime.combine(offer["ends_on"], time.max, tzinfo=UTC)
        rows = []
        for ref in refs:
            row = await _product_row(self._session, record.tenant_id, ref)
            if row is None:
                raise FactsUnavailableError(
                    f"product {ref} not readable for tenant; refusing to publish"
                )
            rows.append(row)
        row = rows[0]
        sellable = min(int(r["sellable"] or 0) for r in rows)
        price = (
            format(Decimal(str(row["price"])).quantize(Decimal("0.01")), "f")
            if row["price"] is not None
            else None
        )
        tenant = await self._tenant_state(record.tenant_id)
        currency = self._currency or tenant["currency"]
        # A suspended/offboarding/deleted (or still-provisioning) tenant
        # must not publish through a schedule made while it was active.
        lifecycle_ok = tenant["lifecycle_state"] in ("trial", "active", "past_due", "grace")
        paused = (await self._brand_paused(record.tenant_id)) or not lifecycle_ok
        channel = await load_channel_account(
            self._session, tenant_id=record.tenant_id, platform=record.platform
        )
        connected = bool(
            channel
            and channel["status"] in ("active", "connected")
            and channel["account_id"] == record.account_id
        )
        credentials: dict = {}
        if connected:
            # Canonical channel credentials: config (which carries
            # account_id/page id) merged with the decrypted secrets,
            # audited by IntegrationCredentialsService. Decrypting the
            # credentials column alone dropped account_id, so the
            # Facebook/Instagram adapters always refused as
            # "not submitted" and no approved post could ever publish.
            # The resolver is injected (see CredentialsResolver); with
            # none wired this fails closed as not-connected.
            merged = (
                await self._credentials_resolver(self._session, record.tenant_id, record.platform)
                if self._credentials_resolver is not None
                else None
            )
            if not merged or str(merged.get("account_id") or "") != record.account_id:
                connected = False
            else:
                credentials = merged
        facts = FactSnapshot(
            product_refs=refs,
            price=price,
            currency=currency,
            available=all(
                _availability(r["status"], int(r["sellable"] or 0)) != "out_of_stock" for r in rows
            ),
            quantity=sellable,
            offer_id=record.approved_facts.offer_id,
            offer_ends_at=offer_ends_at,
        )
        account = AccountSnapshot(
            account_id=record.account_id,
            connected=connected,
            can_publish=connected and not paused,
            paused=paused,
            credentials=credentials,
        )
        return CurrentState(facts=facts, account=account)

    async def _tenant_state(self, tenant_id: uuid.UUID) -> dict:
        result = await self._session.execute(
            text("SELECT currency, lifecycle_state FROM public.tenants WHERE id = :tenant_id"),
            {"tenant_id": str(tenant_id)},
        )
        row = result.mappings().first()
        if row is None:
            raise FactsUnavailableError("tenant not readable; refusing to publish")
        return {
            "currency": row["currency"] or "EGP",
            "lifecycle_state": row["lifecycle_state"] or "",
        }

    async def _brand_paused(self, tenant_id: uuid.UUID) -> bool:
        result = await self._session.execute(
            text(
                "SELECT status FROM public.marketing_brand_profiles "
                "WHERE tenant_id = :tenant_id ORDER BY updated_at DESC LIMIT 1"
            ),
            {"tenant_id": str(tenant_id)},
        )
        status = result.scalar_one_or_none()
        return status == "paused"


async def load_channel_account(
    session: AsyncSession, *, tenant_id: uuid.UUID, platform: str
) -> dict | None:
    """Connected channel account for a platform (no credentials returned
    unless ``with_credentials`` — see PublishFactProvider)."""
    result = await session.execute(
        text(
            "SELECT status, config, credentials FROM public.integrations "
            "WHERE tenant_id = :tenant_id AND provider = :platform "
            "AND kind = 'channel' LIMIT 1"
        ),
        {"tenant_id": str(tenant_id), "platform": platform},
    )
    row = result.mappings().first()
    if row is None:
        return None
    config = row["config"] or {}
    if isinstance(config, str):  # JSON column read as text (sqlite/other drivers)
        import json

        config = json.loads(config) if config else {}
    return {
        "status": row["status"],
        "account_id": str(config.get("account_id") or ""),
        "display_name": (config.get("_connection") or {}).get("display_name"),
        "_credentials_encrypted": row["credentials"] or {},
    }

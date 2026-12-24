"""WhatsApp commerce: catalog sync from FIHRIST products + per-number commerce settings.

The owner flow this serves: connect WhatsApp, paste the Meta Catalog ID (Commerce Manager),
press sync — every active variant becomes a catalog item under its SKU (or `fihrist:{id}`),
with FIHRIST's price and live stock availability. Then the cart/storefront toggles decide
what customers see. A customer's cart then arrives naming those same retailer ids, and the
inbox resolves them back to product names and FIHRIST prices.

Gates are stated, not discovered via Meta errors: catalog writes need `catalog_management`
(not in the Embedded Signup grant), the catalog must be connected to the WABA in WhatsApp
Manager, and items without a public https image/product URL are skipped by name.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.errors import ConflictError, ValidationError
from app.modules.conversations import whatsapp_channel_state as channel_state
from app.modules.conversations.gateway.whatsapp_catalog import (
    WhatsAppCatalogClient,
    catalog_item,
    commerce_blockers,
    skip_reason,
)
from app.modules.conversations.routers._deps import TenantContext, require_permission
from app.modules.conversations.routers.inbox import _channel_config

router = APIRouter(prefix="/whatsapp/commerce", tags=["whatsapp-commerce"])


async def _credentials(ctx: TenantContext) -> dict:
    config = await _channel_config(ctx, "whatsapp")
    if not config:
        raise ConflictError("WhatsApp is not connected")
    return config


class CommerceConfigRequest(BaseModel):
    catalog_id: str | None = Field(default=None, max_length=64)
    shop_url: str | None = Field(default=None, max_length=500)


class CommerceSettingsRequest(BaseModel):
    is_cart_enabled: bool | None = None
    is_catalog_visible: bool | None = None


@router.get("/state")
async def commerce_state(
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """Catalog id, last sync, permission blockers, and Meta's live cart/visibility flags."""
    state = await channel_state.channel_state(ctx.session, ctx.tenant_id)
    settings = None
    if state["connected"]:
        try:
            settings = await WhatsAppCatalogClient().commerce_settings(await _credentials(ctx))
        except Exception:  # Meta unreachable: say unknown, never invent the flags
            settings = None
    return {
        "connected": state["connected"],
        "catalog_id": state["catalog_id"],
        "shop_url": state["shop_url"],
        "last_sync": state["last_sync"],
        "settings": settings,
        "blockers": commerce_blockers(
            granted_scopes=state["granted_scopes"], catalog_id=state["catalog_id"]
        ),
        "payments_enabled": state["payments_enabled"],
        "payments_blocker": (
            None
            if state["payments_enabled"]
            else "حالة الطلب order_status عند ميتا مرتبطة بـWhatsApp Payments، "
            "وهي غير متاحة للأرقام المصرية — تحديثات الطلب تصل كقالب utility"
        ),
    }


@router.put("/config")
async def save_commerce_config(
    body: CommerceConfigRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    await _credentials(ctx)
    fields: dict[str, Any] = {}
    if body.catalog_id is not None:
        catalog_id = body.catalog_id.strip()
        if catalog_id and not catalog_id.isdigit():
            raise ValidationError("catalog_id is the numeric id from Commerce Manager")
        fields["catalog_id"] = catalog_id or None
    if body.shop_url is not None:
        shop_url = body.shop_url.strip()
        if shop_url and not shop_url.startswith("https://"):
            raise ValidationError("shop_url must start with https://")
        fields["shop_url"] = shop_url or None
    saved = await channel_state.save_commerce(ctx.session, ctx.tenant_id, **fields)
    return {"catalog_id": saved.get("catalog_id"), "shop_url": saved.get("shop_url")}


@router.put("/settings")
async def save_commerce_settings(
    body: CommerceSettingsRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Cart/storefront toggles on the number; the answer is Meta's read-back, not our input."""
    credentials = await _credentials(ctx)
    return await WhatsAppCatalogClient().set_commerce_settings(
        credentials,
        is_cart_enabled=body.is_cart_enabled,
        is_catalog_visible=body.is_catalog_visible,
    )


async def _variant_rows(ctx: TenantContext) -> tuple[list[dict], str]:
    """Active variants with price, image and live availability — raw SQL, one pass."""
    tenant = (
        await ctx.session.execute(
            text("SELECT currency FROM tenants WHERE id = :t"), {"t": ctx.tenant_id}
        )
    ).first()
    currency = (tenant[0] if tenant else None) or "EGP"
    rows = (
        await ctx.session.execute(
            text(
                "SELECT v.id, v.sku, v.option_values, v.price, v.compare_at_price, "
                "p.title, p.description, "
                "(SELECT url FROM product_images i WHERE i.tenant_id = :t "
                " AND i.product_id = p.id AND (i.variant_id = v.id OR i.variant_id IS NULL) "
                " ORDER BY (i.variant_id IS NULL), i.position LIMIT 1) AS image_url, "
                "COALESCE((SELECT SUM(on_hand - quarantined - reserved) "
                "FROM inventory_balances b WHERE b.tenant_id = :t AND b.variant_id = v.id), 0) "
                "AS stock "
                "FROM product_variants v JOIN products p ON p.id = v.product_id "
                "WHERE v.tenant_id = :t AND p.tenant_id = :t "
                "AND p.status = 'active' AND v.is_active "
                "ORDER BY p.title, v.sku NULLS LAST"
            ),
            {"t": ctx.tenant_id},
        )
    ).all()
    out = []
    for row in rows:
        options = row[2] or {}
        label = " / ".join(str(v) for v in options.values() if v)
        out.append(
            {
                "variant_id": row[0],
                "sku": row[1],
                "variant_label": label,
                "price": row[3],
                "compare_at_price": row[4],
                "title": row[5],
                "description": row[6],
                "image_url": row[7],
                "stock": int(row[8] or 0),
                "url": None,
            }
        )
    return out, currency


@router.post("/sync")
async def sync_catalog(
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Push every active variant to the Meta catalog; report submitted AND skipped by name."""
    credentials = await _credentials(ctx)
    state = await channel_state.channel_state(ctx.session, ctx.tenant_id)
    blockers = commerce_blockers(
        granted_scopes=state["granted_scopes"], catalog_id=state["catalog_id"]
    )
    if blockers:
        raise ConflictError("؛ ".join(blockers))
    rows, currency = await _variant_rows(ctx)
    requests: list[dict] = []
    skipped: list[dict] = []
    for row in rows:
        item = catalog_item(row, currency=currency, shop_url=state["shop_url"])
        if item is None:
            skipped.append(
                {
                    "name": row["title"],
                    "variant": row["variant_label"],
                    "reason": skip_reason(row, shop_url=state["shop_url"]),
                }
            )
        else:
            requests.append(item)
    result = {"submitted": 0, "handles": []}
    if requests:
        result = await WhatsAppCatalogClient().sync_items(
            credentials, catalog_id=str(state["catalog_id"]), requests=requests
        )
    summary = {
        "at": datetime.now(UTC).isoformat(),
        "submitted": result["submitted"],
        "skipped": len(skipped),
        "handles": result["handles"],
    }
    await channel_state.save_commerce(ctx.session, ctx.tenant_id, last_sync=summary)
    return {**summary, "skipped_items": skipped[:50]}


@router.get("/sync/status")
async def sync_status(
    handle: str,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """Meta's per-item verdict for a submitted batch handle."""
    credentials = await _credentials(ctx)
    state = await channel_state.channel_state(ctx.session, ctx.tenant_id)
    if not state["catalog_id"]:
        raise ConflictError("لم يُدخل معرّف كتالوج ميتا (Catalog ID) بعد")
    return await WhatsAppCatalogClient().batch_status(
        credentials, catalog_id=str(state["catalog_id"]), handle=handle
    )


__all__ = ["router"]

"""Meta Catalog sync + WhatsApp commerce settings, from FIHRIST products.

The audit's finding: FIHRIST could send product-shaped messages but never put a product INTO a
Meta catalog, so the card was a picture with text and a customer's cart came back as bare
retailer ids. This module is the missing half:

* one FIHRIST variant = one catalog item. Its `retailer_id` is the variant SKU when the shop
  gave one, else `fihrist:{variant_id}` — stable across syncs, and the same key the inbound
  cart enrichment looks up, so a cart line resolves back to the exact variant;
* items go through the Catalog Batch API (`POST /{catalog_id}/items_batch`, `allow_upsert`),
  which is asynchronous: Meta answers with handles, and per-item validation errors are read
  back from the handle instead of assuming HTTP 200 meant accepted;
* commerce settings are per phone number (`whatsapp_commerce_settings`): cart on/off and
  catalog visibility. Meta's defaults are cart ON, storefront hidden.

Permission honesty: writing a catalog needs the `catalog_management` permission, which the
Embedded Signup grant (`whatsapp_business_messaging` + `whatsapp_business_management`) does NOT
include. The gate below names that instead of letting Meta's 403 be the first explanation, and
the catalog must also be connected to the WABA in WhatsApp Manager — an API call cannot do
that step for the owner.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.circuit_breaker import PROVIDER_WHATSAPP, get_breaker
from app.core.errors import ExternalProviderError, ValidationError
from app.modules.conversations.gateway.base import parse_provider_body
from app.modules.conversations.gateway.whatsapp_flows import GRAPH_BASE

CATALOG_SCOPE = "catalog_management"
RETAILER_PREFIX = "fihrist:"
#: Meta's batch ceiling is far above this; chunking keeps one failure from voiding a catalogue.
BATCH_CHUNK = 500
NAME_MAX = 200
DESCRIPTION_MAX = 9999


def retailer_id_for(sku: str | None, variant_id: Any) -> str:
    sku = (sku or "").strip()
    return sku[:100] if sku else f"{RETAILER_PREFIX}{variant_id}"


def variant_id_from_retailer(retailer_id: str) -> str | None:
    """The variant uuid inside our own retailer id, or None for a shop SKU."""
    if retailer_id.startswith(RETAILER_PREFIX):
        candidate = retailer_id[len(RETAILER_PREFIX) :].strip()
        return candidate or None
    return None


def _https(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = urlparse(value.strip())
    return value.strip() if parsed.scheme == "https" and parsed.netloc else None


def catalog_item(row: dict, *, currency: str, shop_url: str | None) -> dict | None:
    """One variant row -> one items_batch CREATE request, or None with the reason in `skip`.

    Meta requires name, description, availability, condition, price+currency, image_url and
    url. A variant without a public https image or a product page cannot be listed; it is
    reported as skipped with its name, never silently dropped and never sent half-formed.
    """
    name = str(row.get("title") or "").strip()
    label = str(row.get("variant_label") or "").strip()
    if label and label.lower() not in name.lower():
        name = f"{name} — {label}" if name else label
    try:
        price = Decimal(str(row.get("price")))
    except (InvalidOperation, TypeError, ValueError):
        return None
    image_url = _https(row.get("image_url"))
    url = _https(row.get("url")) or _https(shop_url)
    if not name or price < 0 or not image_url or not url:
        return None
    stock = row.get("stock")
    in_stock = isinstance(stock, int | float) and stock > 0
    data: dict[str, Any] = {
        "name": name[:NAME_MAX],
        "description": (str(row.get("description") or "").strip() or name)[:DESCRIPTION_MAX],
        "availability": "in stock" if in_stock else "out of stock",
        "condition": "new",
        "price": int((price * 100).to_integral_value()),
        "currency": (currency or "EGP").upper()[:3],
        "image_url": image_url,
        "url": url,
    }
    if row.get("compare_at_price") is not None:
        try:
            compare = Decimal(str(row["compare_at_price"]))
        except (InvalidOperation, TypeError, ValueError):
            compare = None
        if compare is not None and compare > price:
            data["sale_price"] = int((price * 100).to_integral_value())
            data["price"] = int((compare * 100).to_integral_value())
    return {
        "method": "CREATE",
        "retailer_id": retailer_id_for(row.get("sku"), row.get("variant_id")),
        "data": data,
    }


def skip_reason(row: dict, *, shop_url: str | None) -> str:
    if not str(row.get("title") or "").strip():
        return "بلا اسم"
    if not _https(row.get("image_url")):
        return "بلا صورة عامة https"
    if not (_https(row.get("url")) or _https(shop_url)):
        return "بلا رابط منتج/متجر https"
    return "سعر غير صالح"


def commerce_blockers(*, granted_scopes: list[str] | None, catalog_id: str | None) -> list[str]:
    """Why catalog sync cannot run yet. Empty = it can. Checked before any Meta call."""
    blockers = []
    if granted_scopes is not None and CATALOG_SCOPE not in granted_scopes:
        blockers.append(
            "صلاحية catalog_management غير ممنوحة لهذا الربط — ربط واتساب الحالي يمنح "
            "المراسلة والإدارة فقط، ومزامنة الكتالوج تحتاج إعادة ربط/موافقة تشملها"
        )
    if not (catalog_id or "").strip():
        blockers.append("لم يُدخل معرّف كتالوج ميتا (Catalog ID) بعد")
    return blockers


class WhatsAppCatalogClient:
    """Commerce settings on the number + catalog item batches."""

    def __init__(self, *, base: str = GRAPH_BASE):
        self._base = base

    @staticmethod
    def _token(credentials: dict) -> str:
        token = credentials.get("access_token") or credentials.get("token")
        if not token:
            raise ValidationError("the whatsapp connection has no access token")
        return str(token)

    @staticmethod
    def _phone(credentials: dict) -> str:
        phone = credentials.get("phone_number_id") or (credentials.get("config") or {}).get(
            "phone_number_id"
        )
        if not phone:
            raise ValidationError("the whatsapp connection has no phone number id")
        return str(phone)

    async def _call(
        self,
        method: str,
        url: str,
        token: str,
        *,
        what: str,
        json_body: dict | None = None,
        params: dict | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> dict:
        async def _do() -> dict:
            client = _client or httpx.AsyncClient(timeout=60.0)
            own = _client is None
            try:
                response = await client.request(
                    method,
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    json=json_body,
                    params=params,
                )
            finally:
                if own:
                    await client.aclose()
            if response.status_code >= 400:
                raise ExternalProviderError(
                    f"whatsapp {what} failed: {response.status_code} {response.text[:300]}"
                )
            return parse_provider_body(response, f"whatsapp {what}")

        return await get_breaker(PROVIDER_WHATSAPP).call(_do)

    async def commerce_settings(
        self, credentials: dict, *, _client: httpx.AsyncClient | None = None
    ) -> dict:
        """Meta's current cart/visibility flags for this number (defaults: cart on, hidden)."""
        data = await self._call(
            "GET",
            f"{self._base}/{self._phone(credentials)}/whatsapp_commerce_settings",
            self._token(credentials),
            what="commerce settings read",
            _client=_client,
        )
        rows = data.get("data") or []
        row = rows[0] if rows and isinstance(rows[0], dict) else {}
        return {
            "is_cart_enabled": bool(row.get("is_cart_enabled", True)),
            "is_catalog_visible": bool(row.get("is_catalog_visible", False)),
        }

    async def set_commerce_settings(
        self,
        credentials: dict,
        *,
        is_cart_enabled: bool | None = None,
        is_catalog_visible: bool | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> dict:
        params: dict[str, str] = {}
        if is_cart_enabled is not None:
            params["is_cart_enabled"] = str(is_cart_enabled).lower()
        if is_catalog_visible is not None:
            params["is_catalog_visible"] = str(is_catalog_visible).lower()
        if not params:
            raise ValidationError("give is_cart_enabled and/or is_catalog_visible")
        await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/whatsapp_commerce_settings",
            self._token(credentials),
            what="commerce settings write",
            params=params,
            _client=_client,
        )
        # Meta answers first, then we read back: the screen shows Meta's state, not our hope.
        return await self.commerce_settings(credentials, _client=_client)

    async def sync_items(
        self,
        credentials: dict,
        *,
        catalog_id: str,
        requests: list[dict],
        _client: httpx.AsyncClient | None = None,
    ) -> dict:
        """Upsert items in chunks; collect Meta's batch handles for error read-back."""
        handles: list[str] = []
        for start in range(0, len(requests), BATCH_CHUNK):
            chunk = requests[start : start + BATCH_CHUNK]
            data = await self._call(
                "POST",
                f"{self._base}/{catalog_id}/items_batch",
                self._token(credentials),
                what="catalog items_batch",
                json_body={"allow_upsert": True, "requests": chunk},
                _client=_client,
            )
            for handle in data.get("handles") or []:
                if isinstance(handle, str):
                    handles.append(handle)
        return {"submitted": len(requests), "handles": handles}

    async def batch_status(
        self,
        credentials: dict,
        *,
        catalog_id: str,
        handle: str,
        _client: httpx.AsyncClient | None = None,
    ) -> dict:
        """Meta's per-item verdict for one submitted batch (accepted vs validation errors)."""
        return await self._call(
            "GET",
            f"{self._base}/{catalog_id}/items_batch",
            self._token(credentials),
            what="catalog batch status",
            params={"handle": handle},
            _client=_client,
        )

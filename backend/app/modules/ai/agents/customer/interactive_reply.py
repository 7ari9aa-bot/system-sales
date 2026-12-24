"""Interactive dressing for a customer-agent reply on WhatsApp.

The agent's words stay the model's, grounded as before. What this module adds
is only the WhatsApp shape around facts a tool already returned this turn:

* size choices as reply buttons (up to 3) or a list (4-10), when the customer
  is asking about sizes/availability and ``get_product_details`` returned
  variants that are actually in stock;
* a product card (the same card staff send) for the first in-stock variant,
  when the customer asked to see the product or its price.

Nothing here sells: a tapped size comes back as an ordinary inbound message
for the next turn or a human, exactly like a typed answer. No order, payment
or reservation is created. On any other channel, or without tool evidence,
the reply is plain text as before.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.apparel_axes import axis_for_key

_SIZE_ASK = ("مقاس", "مقاسات", "size", "sizes", "متاح", "متوفر", "موجود", "available", "stock")
_CARD_ASK = (
    "صورة",
    "صور",
    "شوف",
    "اشوف",
    "أشوف",
    "سعر",
    "بكام",
    "بكم",
    "price",
    "photo",
    "picture",
)
_IN_STOCK = ("متوفر", "قليل")


@dataclass(slots=True)
class InteractiveReply:
    """What may ride along with the text reply, derived from tool evidence."""

    spec: dict | None = None  # a whatsapp_interactive spec (buttons/list)
    # The one-line-per-choice text kept as the message body, in the same
    # shape the server's preview_text builds for staff-sent interactives.
    preview: str | None = None
    product_card_variant_id: str | None = None
    sizes: list[str] = field(default_factory=list)


def _asks(text: str | None, words: tuple[str, ...]) -> bool:
    lowered = (text or "").lower()
    return any(word in lowered for word in words)


def _details(tool_calls_made: list[dict]) -> dict | None:
    """The newest successful get_product_details result, or None."""
    found = None
    for call in tool_calls_made or []:
        if call.get("name") != "get_product_details" or call.get("status") != "ok":
            continue
        result = call.get("result")
        if isinstance(result, dict) and isinstance(result.get("variants"), list):
            found = result
    return found


def _variant_size(variant: dict) -> str | None:
    for key, value in (variant.get("option_values") or {}).items():
        if axis_for_key(key) == "size" and str(value).strip():
            return str(value).strip()
    return None


def _in_stock(variant: dict) -> bool:
    availability = variant.get("availability")
    if not isinstance(availability, dict):
        # Stock display is off for this shop: the variant is active, and the
        # card/buttons say nothing about quantity either way.
        return True
    return str(availability.get("status") or "") in _IN_STOCK


def derive_interactive_reply(
    *,
    channel: str | None,
    inbound_text: str | None,
    reply_text: str | None,
    tool_calls_made: list[dict],
    lang: str = "ar",
) -> InteractiveReply:
    """Size buttons/list and/or a product card for this turn, or neither.

    Pure: the same evidence always yields the same dressing, and every size
    offered is one a tool returned as in stock this turn.
    """
    out = InteractiveReply()
    if channel != "whatsapp" or not reply_text:
        return out
    details = _details(tool_calls_made)
    if details is None:
        return out
    variants = [v for v in details["variants"] if isinstance(v, dict) and _in_stock(v)]
    if not variants:
        return out

    sizes: list[str] = []
    for variant in variants:
        size = _variant_size(variant)
        if size and size not in sizes:
            sizes.append(size)
    out.sizes = sizes

    ar = lang != "en"
    if (
        sizes
        and len(sizes) <= 10
        and (_asks(inbound_text, _SIZE_ASK) or _asks(reply_text, ("مقاس", "size")))
    ):
        title = str(details.get("title") or "").strip()
        if len(sizes) <= 3:
            out.spec = {
                "kind": "buttons",
                "body": reply_text,
                "buttons": [{"id": f"size:{size}"[:256], "title": size[:20]} for size in sizes],
            }
        else:
            out.spec = {
                "kind": "list",
                "body": reply_text,
                "button": "اختار المقاس" if ar else "Choose a size",
                "sections": [
                    {
                        "title": (title or ("المقاسات المتاحة" if ar else "Available sizes"))[:24],
                        "rows": [
                            {"id": f"size:{size}"[:200], "title": size[:24]} for size in sizes
                        ],
                    }
                ],
            }

    if out.spec is not None:
        lines = [reply_text]
        if out.spec["kind"] == "buttons":
            lines += [f"[ {size} ]" for size in sizes]
        else:
            lines.append(f"[ {out.spec['button']} ]")
            lines += [f"- {size}" for size in sizes]
        out.preview = "\n".join(lines)

    if _asks(inbound_text, _CARD_ASK):
        variant_id = variants[0].get("variant_id")
        if variant_id:
            out.product_card_variant_id = str(variant_id)
    return out

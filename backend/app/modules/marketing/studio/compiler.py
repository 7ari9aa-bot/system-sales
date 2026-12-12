"""Deterministic compiler: ContentSpec + catalog facts -> CompiledContent.

Late binding is the whole point: placeholders like ``{price}`` are resolved
here, at compile/render time, from the facts snapshot — so a price change in
the catalog changes the compiled output and its hash, and an old approval
stops matching (see approval.py). The model never writes a price; it writes
``{price}`` and the catalog speaks.

Determinism contract: same spec + same fact values + same compiler version
=> byte-identical compiled plan and identical hashes. No clock reads inside
(``now`` is a parameter), no randomness, sorted iteration everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from app.modules.marketing.publishing.platform_specs import validate_format

from .canonical import hash_canonical
from .facts import FactsBlocked, FactsProvider, FactsSnapshot, resolve_facts
from .spec import (
    BadgeLayer,
    ContentSpec,
    SpecError,
    decimal_str,
    placeholders_in,
    to_canonical,
)

# "2": carousel slides + story + explicit caption order joined the
# compiled plan and its hash. Old approvals (flags OFF, none live)
# stop matching by design — re-approval is the honest path.
COMPILER_VERSION = "2"

# Compiler-owned wording for catalog-owned enum facts. This is rendering a
# fact, not a canned answer: the catalog decides availability, we only spell
# it. Wording is a product decision — flagged for HAMED in the build report.
_AVAILABILITY_LABELS = {
    "in_stock": "متاح الآن",
    "low_stock": "كمية محدودة",
    "out_of_stock": "غير متاح حاليا",
}

_CURRENCY_LABELS = {"EGP": "جنيه", "SAR": "ريال"}


@dataclass(frozen=True)
class CompiledLayer:
    layer_id: str
    kind: str
    z: int
    text: str | None  # resolved text for text/badge layers
    role: str | None
    align: str
    visible: bool  # a badge with no fact behind it is hidden, never faked
    product_image_sha256: str | None


@dataclass(frozen=True)
class CompiledSlide:
    """One carousel slide after late binding, in author order."""

    slide_id: str
    position: int  # 0 = cover; order is approval-covered
    product_id: str
    image_id: str
    image_sha256: str
    text: str | None  # resolved on-slide copy, if the slide carries any


@dataclass(frozen=True)
class CompiledTarget:
    channel: str
    format: str
    width: int
    height: int
    locale: str
    copy: dict[str, str]  # copy_key -> fully resolved text
    layers: tuple[CompiledLayer, ...]
    media_format: str = "feed"  # feed | carousel | story
    # The exact caption the gate will publish, assembled in the
    # author's caption_copy_keys order — preview == scheduled, byte
    # for byte. Empty for story (no caption field exists there).
    caption: str = ""
    slides: tuple[CompiledSlide, ...] = ()


@dataclass(frozen=True)
class CompiledContent:
    spec_id: str
    spec_hash: str
    facts_fingerprint: str
    compiler_version: str
    targets: tuple[CompiledTarget, ...]
    valid_until: datetime

    @property
    def compile_hash(self) -> str:
        return hash_canonical(
            {
                "spec_hash": self.spec_hash,
                "facts_fingerprint": self.facts_fingerprint,
                "compiler_version": self.compiler_version,
                "targets": [
                    {
                        "channel": t.channel,
                        "format": t.format,
                        "width": t.width,
                        "height": t.height,
                        "locale": t.locale,
                        "media_format": t.media_format,
                        "caption": t.caption,
                        "slides": [
                            {
                                "slide_id": s.slide_id,
                                "position": s.position,
                                "product_id": s.product_id,
                                "image_id": s.image_id,
                                "image_sha256": s.image_sha256,
                                "text": s.text,
                            }
                            for s in t.slides
                        ],
                        "copy": t.copy,
                        "layers": [
                            {
                                "layer_id": layer.layer_id,
                                "kind": layer.kind,
                                "z": layer.z,
                                "text": layer.text,
                                "role": layer.role,
                                "align": layer.align,
                                "visible": layer.visible,
                                "product_image_sha256": layer.product_image_sha256,
                            }
                            for layer in t.layers
                        ],
                    }
                    for t in self.targets
                ],
            }
        )


def spec_hash(spec: ContentSpec) -> str:
    return hash_canonical(to_canonical(spec))


def compile_spec(
    spec: ContentSpec,
    *,
    tenant_id: str,
    provider: FactsProvider,
    now: datetime,
) -> CompiledContent:
    spec.validate()
    if now > spec.valid_until:
        raise FactsBlocked(
            f"spec expired at {spec.valid_until.isoformat()}; refusing to compile",
            (),
        )
    snapshot = resolve_facts(
        provider=provider,
        tenant_id=tenant_id,
        product_id=spec.intent.product_id,
        bindings=spec.facts_bindings,
        now=now,
    )
    resolved_values = _resolved_fact_strings(snapshot)
    targets = tuple(
        _compile_target(spec, target, resolved_values, snapshot) for target in spec.targets
    )
    return CompiledContent(
        spec_id=spec.spec_id,
        spec_hash=spec_hash(spec),
        facts_fingerprint=snapshot.fingerprint(),
        compiler_version=COMPILER_VERSION,
        targets=targets,
        valid_until=spec.valid_until,
    )


def _resolved_fact_strings(snapshot: FactsSnapshot) -> dict[str, str]:
    """Fact values as display strings. Money formatting lives here only."""
    out: dict[str, str] = {}
    for key, fv in snapshot.values.items():
        if fv.value is None:
            continue
        if key in ("price", "compare_at_price") and isinstance(fv.value, Decimal):
            out[key] = _format_money(fv.value)
        elif key == "currency":
            out[key] = _CURRENCY_LABELS.get(str(fv.value), str(fv.value))
        elif key == "availability":
            out[key] = _AVAILABILITY_LABELS.get(str(fv.value), str(fv.value))
        else:
            out[key] = str(fv.value)
    discount = compute_discount_percent(snapshot)
    if discount is not None:
        out["discount_percent"] = str(discount)
    return out


def compute_discount_percent(snapshot: FactsSnapshot) -> int | None:
    """Compiler-computed from catalog price vs compare-at. None when there
    is no genuine discount — the badge then hides instead of inventing one."""
    price = snapshot.values.get("price")
    compare = snapshot.values.get("compare_at_price")
    if not price or not compare:
        return None
    if not isinstance(price.value, Decimal) or not isinstance(compare.value, Decimal):
        return None
    if compare.value <= price.value or compare.value <= 0:
        return None
    pct = (Decimal(1) - price.value / compare.value) * Decimal(100)
    return int(pct.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _format_money(value: Decimal) -> str:
    # Western digits, thousands separator, no trailing ".00" noise.
    # (Digit system for ar-EG prices is a HAMED decision; see build report.)
    quantized = value.quantize(Decimal("0.01"))
    whole, _, frac = decimal_str(quantized).partition(".")
    sign = ""
    if whole.startswith("-"):
        sign, whole = "-", whole[1:]
    groups = []
    while len(whole) > 3:
        groups.append(whole[-3:])
        whole = whole[:-3]
    groups.append(whole)
    rendered = sign + ",".join(reversed(groups))
    if frac != "00":
        rendered += "." + frac
    return rendered


def _resolve_copy(text: str, values: dict[str, str]) -> str:
    result = text
    for placeholder in placeholders_in(text):
        if placeholder not in values:
            raise FactsBlocked(
                f"placeholder {{{placeholder}}} has no catalog fact behind it",
                (placeholder,),
            )
        result = result.replace("{" + placeholder + "}", values[placeholder])
    return result


def _badge_text(layer: BadgeLayer, values: dict[str, str], snapshot: FactsSnapshot) -> str | None:
    if layer.badge_kind == "discount_percent":
        discount = compute_discount_percent(snapshot)
        return f"خصم {discount}٪" if discount else None
    if layer.badge_kind == "availability":
        return values.get("availability")
    if layer.badge_kind == "offer_label":
        return values.get("offer_label")
    return None


def _compile_target(spec, target, values, snapshot) -> CompiledTarget:
    copy = {key: _resolve_copy(spec.copy[key], values) for key in sorted(spec.copy)}
    layers: list[CompiledLayer] = []
    for layer in sorted(spec.layers, key=lambda item: (item.z, item.layer_id)):
        kind = layer.kind.value
        if kind == "text":
            layers.append(
                CompiledLayer(
                    layer_id=layer.layer_id,
                    kind=kind,
                    z=layer.z,
                    text=copy[layer.copy_key],
                    role=layer.role,
                    align=layer.align,
                    visible=True,
                    product_image_sha256=None,
                )
            )
        elif kind == "badge":
            text = _badge_text(layer, values, snapshot)
            layers.append(
                CompiledLayer(
                    layer_id=layer.layer_id,
                    kind=kind,
                    z=layer.z,
                    text=text,
                    role="badge",
                    align="right",
                    visible=text is not None,
                    product_image_sha256=None,
                )
            )
        elif kind == "product":
            layers.append(
                CompiledLayer(
                    layer_id=layer.layer_id,
                    kind=kind,
                    z=layer.z,
                    text=None,
                    role=None,
                    align="center",
                    visible=True,
                    product_image_sha256=layer.image_sha256,
                )
            )
        else:  # backdrop
            layers.append(
                CompiledLayer(
                    layer_id=layer.layer_id,
                    kind=kind,
                    z=layer.z,
                    text=None,
                    role=None,
                    align="center",
                    visible=True,
                    product_image_sha256=None,
                )
            )
    # Caption in author order. Sorted keys here once made the
    # scheduled caption differ from the merchant's preview.
    caption_keys = spec.caption_copy_keys or tuple(spec.copy)
    caption = "\n".join(copy[key] for key in caption_keys).strip()
    slides: tuple[CompiledSlide, ...] = ()
    if target.media_format == "carousel":
        slides = tuple(
            CompiledSlide(
                slide_id=slide.slide_id,
                position=position,
                product_id=slide.product_id,
                image_id=slide.image_id,
                image_sha256=slide.image_sha256,
                text=copy[slide.copy_key] if slide.copy_key else None,
            )
            for position, slide in enumerate(spec.slides)
        )
    if target.media_format == "story":
        # No caption field exists on an Instagram story; the words
        # live on the rendered image (text layers). Carrying a
        # caption here would promise text the audience never sees.
        caption = ""
    if target.channel in ("instagram", "facebook"):
        # Shape-check against the platform table now that facts are
        # bound (a resolved price can push a caption over the limit).
        # Media URLs do not exist yet at compile time; the gate
        # re-checks the full shape with real URLs before submit.
        media_count = len(slides) if target.media_format == "carousel" else 1
        reasons = validate_format(
            platform=target.channel,
            media_format=target.media_format,
            caption=caption,
            media_urls=tuple(
                f"https://media.invalid/{index}" for index in range(media_count)
            ),
            width=target.width,
            height=target.height,
        )
        # Facebook feed may legitimately be text-only at spec stage;
        # the gate enforces its own media rule at schedule time.
        reasons = tuple(r for r in reasons if r != "too_few_media")
        if reasons:
            raise SpecError(
                f"{target.channel}/{target.media_format} violates platform "
                f"spec: {', '.join(reasons)}"
            )
    return CompiledTarget(
        channel=target.channel,
        format=target.format,
        width=target.width,
        height=target.height,
        locale=target.locale,
        copy=copy,
        layers=tuple(layers),
        media_format=target.media_format,
        caption=caption,
        slides=slides,
    )

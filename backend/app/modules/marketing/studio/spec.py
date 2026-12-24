"""Content Spec — the structured, hashable contract for one marketing asset.

A spec is data, never prose instructions. The model (or a human) authors
*intent* and *copy with fact placeholders*; it never writes a price, a stock
count, or an offer value. Those facts are bound late, at compile time, from
the catalog (see compiler.py). Placeholders here are a deterministic render
contract — ``{price}`` in copy means "the compiler substitutes the catalog
price" — not canned answers and not routing.

Layers:
- ``product``  — locked to a real catalog photo, pinned by content hash.
  The compiler refuses bytes whose sha256 differs; a generated or swapped
  product image can never enter through this layer.
- ``backdrop`` — solid colour, gradient, or a referenced background asset
  (which may be generated; provenance says so).
- ``text``     — copy block rendered as text (headline, body, CTA).
- ``badge``    — bound to facts (e.g. discount computed by the compiler
  from price vs compare-at); the model cannot invent a badge value.

Stdlib-only on purpose: the spec/compiler core must be testable and
hash-stable without the web stack. API schemas adapt at the boundary.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum

SPEC_VERSION = "1"

# Fact keys the compiler knows how to bind from the catalog. Copy may only
# reference these; anything else is a spec error, never silently left in.
FACT_KEYS = frozenset(
    {
        "product_title",
        "price",
        "compare_at_price",
        "currency",
        "discount_percent",
        "availability",  # in_stock | low_stock | out_of_stock
        "stock_count",
        "offer_label",  # catalog-owned offer text, never model-written
        "variant_title",  # the variant price/stock facts describe (batch K)
        "variant_size",
        "variant_colour",
        "store_name",
    }
)

# Currency words that must never appear next to a literal number in copy:
# that is a model-written price, which this contract forbids outright.
_CURRENCY_TOKENS = ("جنيه", "ج.م", "ريال", "ر.س", "EGP", "SAR", "LE", "SR", "$", "£")
# Offer values are catalog facts too ({discount_percent}, computed
# from price vs compare-at) — see _reject_literal_offer below.


class SpecError(ValueError):
    """The spec violates the content contract."""


class FactPolicy(Enum):
    """What the compiler does when a bound fact is missing or stale."""

    BLOCK = "block"  # refuse to compile
    HOLD_AND_ASK = "hold_and_ask"  # compile nothing; ask the owner
    REFRESH = "refresh"  # re-fetch from catalog, then re-evaluate


class LayerKind(Enum):
    PRODUCT = "product"
    BACKDROP = "backdrop"
    TEXT = "text"
    BADGE = "badge"


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


@dataclass(frozen=True)
class Intent:
    """Why this asset exists, in structured terms."""

    goal: str  # e.g. "sell_product" | "announce_offer" | "brand_awareness"
    product_id: str | None
    audience: str  # free label from the owner, e.g. "نساء ٢٥-٣٥"
    angle: str  # the marketing angle in the author's words (not rendered)


@dataclass(frozen=True)
class TemplateRef:
    template_id: str
    template_version: int


@dataclass(frozen=True)
class ProductLayer:
    """Locked to a real catalog photo, pinned by content hash."""

    layer_id: str
    z: int
    product_id: str
    image_id: str
    image_sha256: str  # of the exact bytes; compiler verifies before render
    fit: str = "cover"  # cover | contain
    kind: LayerKind = field(default=LayerKind.PRODUCT, init=False)


@dataclass(frozen=True)
class BackdropLayer:
    layer_id: str
    z: int
    style: str  # solid | gradient | asset
    colors: tuple[str, ...] = ()  # hex, e.g. ("#111111", "#333333")
    asset_ref: str | None = None  # required when style == "asset"
    asset_sha256: str | None = None
    kind: LayerKind = field(default=LayerKind.BACKDROP, init=False)


@dataclass(frozen=True)
class TextLayer:
    layer_id: str
    z: int
    copy_key: str  # key into ContentSpec.copy
    role: str  # headline | body | cta | price_line
    align: str = "right"  # Arabic-first default
    kind: LayerKind = field(default=LayerKind.TEXT, init=False)


@dataclass(frozen=True)
class BadgeLayer:
    """A badge whose text is computed by the compiler from bound facts."""

    layer_id: str
    z: int
    badge_kind: str  # discount_percent | availability | offer_label
    kind: LayerKind = field(default=LayerKind.BADGE, init=False)


Layer = ProductLayer | BackdropLayer | TextLayer | BadgeLayer


@dataclass(frozen=True)
class FactBinding:
    fact_key: str
    policy: FactPolicy = FactPolicy.BLOCK
    max_age_seconds: int = 900  # facts older than this are stale


@dataclass(frozen=True)
class Target:
    channel: str  # facebook | instagram | whatsapp | web | print
    format: str  # post_square | post_portrait | story | banner
    width: int
    height: int
    locale: str = "ar-EG"
    # Platform media shape, distinct from the canvas ``format`` above:
    # feed (one picture) | carousel (2..10 ordered slides) | story
    # (one 9:16 picture, no caption field). Defaults to feed so specs
    # stored before carousel/story existed keep their exact meaning.
    media_format: str = "feed"


@dataclass(frozen=True)
class CarouselSlide:
    """One ordered carousel slide, locked to a real catalog photo.

    Order is the author's order and is part of the hash: slide 1 is
    the cover the audience sees first, so reordering slides is a
    different post and must not match an old approval. ``copy_key``
    optionally names on-slide text (resolved late like all copy);
    the caption itself lives on the parent post only.
    """

    slide_id: str
    product_id: str
    image_id: str
    image_sha256: str  # pinned like ProductLayer; compiler refuses drift
    copy_key: str | None = None


@dataclass(frozen=True)
class Provenance:
    authored_by: str  # user id or "assistant:<model-id>"
    authored_at: datetime
    source: str  # manual | assistant | import
    backdrop_generated: bool = False  # honest label if backdrop asset is AI-made


@dataclass(frozen=True)
class ContentSpec:
    spec_id: str
    intent: Intent
    template: TemplateRef
    layers: tuple[Layer, ...]
    copy: dict[str, str]  # copy_key -> text with {fact_key} placeholders
    facts_bindings: tuple[FactBinding, ...]
    targets: tuple[Target, ...]
    valid_until: datetime  # after this, compile/approval are refused
    provenance: Provenance
    spec_version: str = SPEC_VERSION
    # Carousel slides in author order (empty unless a target is a
    # carousel). Caption assembly order, explicitly: the caption the
    # merchant previews is copy joined in THIS order, and the gate
    # publishes exactly that string. (Joining sorted copy keys made
    # the scheduled caption differ from the preview — an eval defect.)
    # Empty = copy insertion order, for specs stored before this field.
    slides: tuple[CarouselSlide, ...] = ()
    caption_copy_keys: tuple[str, ...] = ()

    def validate(self) -> None:
        if self.spec_version != SPEC_VERSION:
            raise SpecError(f"unsupported spec_version {self.spec_version!r}")
        if not self.layers:
            raise SpecError("spec has no layers")
        ids = [layer.layer_id for layer in self.layers]
        if len(ids) != len(set(ids)):
            raise SpecError("duplicate layer_id")
        if not self.targets:
            raise SpecError("spec has no targets")
        for target in self.targets:
            if target.width <= 0 or target.height <= 0:
                raise SpecError(f"target {target.format} has non-positive size")
            if target.media_format not in ("feed", "carousel", "story"):
                raise SpecError(f"unknown media_format {target.media_format!r}")
            if target.media_format == "story" and target.channel != "instagram":
                raise SpecError("story media_format is instagram-only in this system")
            if target.media_format == "carousel" and target.channel != "instagram":
                raise SpecError("carousel media_format is instagram-only in this system")
            if target.media_format == "story":
                aspect = target.width / target.height
                if abs(aspect - 9 / 16) > 0.02:
                    raise SpecError("story target must be 9:16 (e.g. 1080x1920)")
            if target.media_format in ("feed", "carousel") and target.channel == "instagram":
                aspect = target.width / target.height
                if aspect < 4 / 5 - 0.02 or aspect > 1.91 + 0.02:
                    raise SpecError("instagram feed/carousel aspect must be between 4:5 and 1.91:1")
        wants_carousel = any(t.media_format == "carousel" for t in self.targets)
        if wants_carousel:
            if not 2 <= len(self.slides) <= 10:
                raise SpecError(
                    f"instagram carousel needs 2..10 slides, spec has {len(self.slides)}"
                )
            slide_ids = [slide.slide_id for slide in self.slides]
            if len(slide_ids) != len(set(slide_ids)):
                raise SpecError("duplicate carousel slide_id")
            pins = [slide.image_sha256 for slide in self.slides]
            if len(pins) != len(set(pins)):
                raise SpecError("carousel repeats the same pinned image")
            for slide in self.slides:
                if len(slide.image_sha256) != 64:
                    raise SpecError("carousel slide must pin image_sha256 (64 hex)")
                if slide.copy_key is not None and slide.copy_key not in self.copy:
                    raise SpecError(f"slide references missing copy {slide.copy_key!r}")
        elif self.slides:
            raise SpecError("slides present but no carousel target")
        for key in self.caption_copy_keys:
            if key not in self.copy:
                raise SpecError(f"caption_copy_keys references missing copy {key!r}")
        if len(self.caption_copy_keys) != len(set(self.caption_copy_keys)):
            raise SpecError("caption_copy_keys repeats a key")
        if self.valid_until.tzinfo is None:
            raise SpecError("valid_until must be timezone-aware")
        bound = {binding.fact_key for binding in self.facts_bindings}
        for binding in self.facts_bindings:
            if binding.fact_key not in FACT_KEYS:
                raise SpecError(f"unknown fact_key {binding.fact_key!r}")
            if binding.max_age_seconds < 0:
                raise SpecError("max_age_seconds must be >= 0")
        for layer in self.layers:
            if isinstance(layer, ProductLayer):
                if len(layer.image_sha256) != 64:
                    raise SpecError("product layer must pin image_sha256 (64 hex)")
                if layer.fit not in ("cover", "contain"):
                    raise SpecError(f"unknown product fit {layer.fit!r}")
            elif isinstance(layer, BackdropLayer):
                if layer.style not in ("solid", "gradient", "asset"):
                    raise SpecError(f"unknown backdrop style {layer.style!r}")
                if layer.style in ("solid", "gradient") and not layer.colors:
                    raise SpecError("solid/gradient backdrop needs colors")
                if layer.style == "asset" and not layer.asset_ref:
                    raise SpecError("asset backdrop needs asset_ref")
            elif isinstance(layer, TextLayer):
                if layer.copy_key not in self.copy:
                    raise SpecError(f"text layer references missing copy {layer.copy_key!r}")
            elif isinstance(layer, BadgeLayer):
                if layer.badge_kind not in ("discount_percent", "availability", "offer_label"):
                    raise SpecError(f"unknown badge_kind {layer.badge_kind!r}")
                needed = {
                    "discount_percent": {"price", "compare_at_price"},
                    "availability": {"availability"},
                    "offer_label": {"offer_label"},
                }[layer.badge_kind]
                if not needed <= bound:
                    raise SpecError(
                        f"badge {layer.badge_kind} requires fact bindings {sorted(needed)}"
                    )
        for copy_key, text in self.copy.items():
            for placeholder in placeholders_in(text):
                if placeholder not in FACT_KEYS:
                    raise SpecError(f"copy {copy_key!r} uses unknown placeholder {{{placeholder}}}")
                if placeholder not in bound:
                    raise SpecError(
                        f"copy {copy_key!r} uses {{{placeholder}}} without a fact binding"
                    )
            _reject_literal_price(copy_key, text)
            _reject_literal_offer(copy_key, text)


def placeholders_in(text: str) -> list[str]:
    """Extract {fact_key} placeholders by plain scanning (no regex routing)."""
    found: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "{":
            end = text.find("}", i + 1)
            if end == -1:
                raise SpecError("unclosed placeholder in copy")
            found.append(text[i + 1 : end].strip())
            i = end + 1
        elif text[i] == "}":
            raise SpecError("unmatched closing brace in copy")
        else:
            i += 1
    return found


_DIGITS = set("0123456789٠١٢٣٤٥٦٧٨٩")


def _digit_near_token(
    text: str, tokens: tuple[str, ...], *, before: int = 12, after: int = 12
) -> str | None:
    """The first token with a digit (Latin or Arabic-Indic) within the
    given window on either side, else None. Plain scan, no regex."""
    lowered = text.lower()
    if len(lowered) != len(text):  # e.g. İ expands; keep indices aligned
        lowered = text
    for token in tokens:
        start = 0
        while True:
            idx = lowered.find(token.lower(), start)
            if idx == -1:
                break
            window = (
                text[max(0, idx - before) : idx] + text[idx + len(token) : idx + len(token) + after]
            )
            if any(ch in _DIGITS for ch in window):
                return token
            start = idx + len(token)
    return None


def _reject_literal_price(copy_key: str, text: str) -> None:
    """Copy must never carry a literal price; prices come from {price} only."""
    token = _digit_near_token(text, _CURRENCY_TOKENS)
    if token is not None:
        raise SpecError(
            f"copy {copy_key!r} contains a literal price near {token!r}; "
            "use the {price} placeholder — the model never writes prices"
        )


def _reject_literal_offer(copy_key: str, text: str) -> None:
    """Copy must never carry a literal discount; the compiler computes
    {discount_percent} from catalog price vs compare-at, and a percent
    the model writes ("خصم ٥٠٪") is an ungrounded offer claim."""
    # Percent sign: digit tight on either side ("٥٠٪", "%50"). Offer
    # word: digit shortly AFTER it ("خصم ٥٠") — a size before the word
    # ("مقاس 42، خصم كبير") is apparel copy, not an offer value.
    token = _digit_near_token(text, ("%", "٪"), before=4, after=4) or _digit_near_token(
        text, ("خصم", "تخفيض", "discount"), before=0, after=6
    )
    if token is not None:
        raise SpecError(
            f"copy {copy_key!r} contains a literal discount near {token!r}; "
            "use the {discount_percent} placeholder — the model never writes offers"
        )


def to_canonical(spec: ContentSpec) -> dict:
    """Plain-data form of the spec, NFC-normalised, for hashing/diff/storage."""
    spec.validate()
    return {
        "spec_version": spec.spec_version,
        "spec_id": spec.spec_id,
        "intent": {
            "goal": _nfc(spec.intent.goal),
            "product_id": spec.intent.product_id,
            "audience": _nfc(spec.intent.audience),
            "angle": _nfc(spec.intent.angle),
        },
        "template": {
            "template_id": spec.template.template_id,
            "template_version": spec.template.template_version,
        },
        "layers": [
            _layer_canonical(layer)
            for layer in sorted(spec.layers, key=lambda item: (item.z, item.layer_id))
        ],
        "copy": {key: _nfc(spec.copy[key]) for key in sorted(spec.copy)},
        "facts_bindings": [
            {
                "fact_key": b.fact_key,
                "policy": b.policy.value,
                "max_age_seconds": b.max_age_seconds,
            }
            for b in sorted(spec.facts_bindings, key=lambda b: b.fact_key)
        ],
        "targets": [
            {
                "channel": t.channel,
                "format": t.format,
                "width": t.width,
                "height": t.height,
                "locale": t.locale,
                "media_format": t.media_format,
            }
            for t in spec.targets
        ],
        # Slide order is author order, never sorted: it is what the
        # audience swipes through and what the approval covers.
        "slides": [
            {
                "slide_id": s.slide_id,
                "product_id": s.product_id,
                "image_id": s.image_id,
                "image_sha256": s.image_sha256,
                "copy_key": s.copy_key,
            }
            for s in spec.slides
        ],
        "caption_copy_keys": list(spec.caption_copy_keys),
        "valid_until": spec.valid_until.astimezone(UTC).isoformat(),
        "provenance": {
            "authored_by": spec.provenance.authored_by,
            "authored_at": spec.provenance.authored_at.astimezone(UTC).isoformat(),
            "source": spec.provenance.source,
            "backdrop_generated": spec.provenance.backdrop_generated,
        },
    }


def _layer_canonical(layer: Layer) -> dict:
    base = {"layer_id": layer.layer_id, "z": layer.z, "kind": layer.kind.value}
    if isinstance(layer, ProductLayer):
        base.update(
            product_id=layer.product_id,
            image_id=layer.image_id,
            image_sha256=layer.image_sha256,
            fit=layer.fit,
        )
    elif isinstance(layer, BackdropLayer):
        base.update(
            style=layer.style,
            colors=list(layer.colors),
            asset_ref=layer.asset_ref,
            asset_sha256=layer.asset_sha256,
        )
    elif isinstance(layer, TextLayer):
        base.update(copy_key=layer.copy_key, role=layer.role, align=layer.align)
    elif isinstance(layer, BadgeLayer):
        base.update(badge_kind=layer.badge_kind)
    return base


def decimal_str(value: Decimal) -> str:
    """Stable string form for money in hashes (no exponent, trimmed zeros kept
    to 2dp — catalog money is 2dp)."""
    return format(value.quantize(Decimal("0.01")), "f")


def from_canonical(data: dict) -> ContentSpec:
    """Rebuild a spec from its stored canonical form (inverse of
    ``to_canonical``). Raises SpecError on any shape drift — stored data
    is untrusted input at this boundary."""
    try:
        layers: list[Layer] = []
        for raw in data["layers"]:
            kind = raw["kind"]
            if kind == "product":
                layers.append(
                    ProductLayer(
                        layer_id=raw["layer_id"],
                        z=int(raw["z"]),
                        product_id=raw["product_id"],
                        image_id=raw["image_id"],
                        image_sha256=raw["image_sha256"],
                        fit=raw.get("fit", "cover"),
                    )
                )
            elif kind == "backdrop":
                layers.append(
                    BackdropLayer(
                        layer_id=raw["layer_id"],
                        z=int(raw["z"]),
                        style=raw["style"],
                        colors=tuple(raw.get("colors") or ()),
                        asset_ref=raw.get("asset_ref"),
                        asset_sha256=raw.get("asset_sha256"),
                    )
                )
            elif kind == "text":
                layers.append(
                    TextLayer(
                        layer_id=raw["layer_id"],
                        z=int(raw["z"]),
                        copy_key=raw["copy_key"],
                        role=raw["role"],
                        align=raw.get("align", "right"),
                    )
                )
            elif kind == "badge":
                layers.append(
                    BadgeLayer(
                        layer_id=raw["layer_id"], z=int(raw["z"]), badge_kind=raw["badge_kind"]
                    )
                )
            else:
                raise SpecError(f"unknown layer kind {kind!r}")
        spec = ContentSpec(
            spec_id=data["spec_id"],
            intent=Intent(
                goal=data["intent"]["goal"],
                product_id=data["intent"].get("product_id"),
                audience=data["intent"].get("audience", ""),
                angle=data["intent"].get("angle", ""),
            ),
            template=TemplateRef(
                template_id=data["template"]["template_id"],
                template_version=int(data["template"]["template_version"]),
            ),
            layers=tuple(layers),
            copy=dict(data["copy"]),
            facts_bindings=tuple(
                FactBinding(
                    fact_key=b["fact_key"],
                    policy=FactPolicy(b.get("policy", "block")),
                    max_age_seconds=int(b.get("max_age_seconds", 900)),
                )
                for b in data["facts_bindings"]
            ),
            targets=tuple(
                Target(
                    channel=t["channel"],
                    format=t["format"],
                    width=int(t["width"]),
                    height=int(t["height"]),
                    locale=t.get("locale", "ar-EG"),
                    media_format=t.get("media_format", "feed"),
                )
                for t in data["targets"]
            ),
            slides=tuple(
                CarouselSlide(
                    slide_id=s["slide_id"],
                    product_id=s["product_id"],
                    image_id=s["image_id"],
                    image_sha256=s["image_sha256"],
                    copy_key=s.get("copy_key"),
                )
                for s in data.get("slides") or ()
            ),
            caption_copy_keys=tuple(data.get("caption_copy_keys") or ()),
            valid_until=datetime.fromisoformat(data["valid_until"]),
            provenance=Provenance(
                authored_by=data["provenance"]["authored_by"],
                authored_at=datetime.fromisoformat(data["provenance"]["authored_at"]),
                source=data["provenance"]["source"],
                backdrop_generated=bool(data["provenance"].get("backdrop_generated", False)),
            ),
            spec_version=data.get("spec_version", SPEC_VERSION),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise SpecError(f"stored spec is malformed: {exc}") from exc
    spec.validate()
    return spec

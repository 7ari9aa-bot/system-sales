"""Renderer: CompiledContent -> image bytes, deterministically.

Honest capability boundary (verified 2026-12-12 in the build environment):
Pillow 10.2 with libraqm and Noto Sans Arabic fonts exist on the dev system,
so real Arabic shaping/bidi rendering works here and is tested. Pillow is
NOT yet a backend dependency (not in pyproject.toml) and no Arabic font is
bundled with the repo — adding both is a HAMED decision flagged in the build
report. Until then this module imports Pillow optionally and raises
``RenderUnavailable`` instead of faking an image.

Determinism: fixed layout math, no clock/randomness, PNG written with no
metadata chunks. Same compiled content + same product bytes + same Pillow/
font versions => identical bytes and hash. (Cross-version byte equality is
not promised; the artifact hash records what was actually approved.)

The product layer is locked: caller supplies the catalog photo bytes and the
renderer verifies sha256 against the spec pin before drawing a pixel.
"""

from __future__ import annotations

import hashlib
import io
import os
from dataclasses import dataclass
from typing import Protocol

from .compiler import CompiledContent, CompiledTarget
from .spec import BackdropLayer, ContentSpec

RENDERER_VERSION = "pillow-1"

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
)


class RenderUnavailable(RuntimeError):
    """Rendering cannot honestly happen in this environment."""


class ProductImageMismatch(RuntimeError):
    """Supplied product bytes do not match the spec's pinned hash."""


@dataclass(frozen=True)
class RenderedArtifact:
    target_format: str
    channel: str
    width: int
    height: int
    png_bytes: bytes
    artifact_hash: str  # sha256 of png_bytes
    renderer_version: str
    media_format: str = "feed"  # feed | carousel | story
    position: int = 0  # carousel slide order; 0 for feed/story


class Renderer(Protocol):
    def render(
        self,
        spec: ContentSpec,
        compiled: CompiledContent,
        *,
        product_image_bytes: dict[str, bytes],  # layer_id -> catalog photo bytes
    ) -> tuple[RenderedArtifact, ...]: ...


def _load_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont, features
    except ImportError as exc:  # pragma: no cover - env-dependent
        raise RenderUnavailable(
            "Pillow is not installed in this environment; rendering unavailable "
            "(spec/compiler contract still applies)"
        ) from exc
    if not features.check("raqm"):
        raise RenderUnavailable(
            "Pillow without libraqm cannot shape Arabic correctly; refusing to "
            "render broken RTL text"
        )
    return Image, ImageDraw, ImageFont


def _font_path() -> str:
    override = os.environ.get("FIHRIST_STUDIO_FONT")
    if override and os.path.exists(override):
        return override
    for candidate in _FONT_CANDIDATES:
        if os.path.exists(candidate):
            return candidate
    raise RenderUnavailable(
        "no Arabic font found (looked in Noto Sans Arabic paths; set "
        "FIHRIST_STUDIO_FONT) — refusing to render Arabic with a fallback font"
    )


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    v = value.lstrip("#")
    return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))


class PillowRenderer:
    """Reference renderer. Layout is intentionally simple and fully
    deterministic; visual design polish is a later, prototype-approved step."""

    def render(self, spec, compiled, *, product_image_bytes):
        Image, ImageDraw, ImageFont = _load_pillow()
        font_path = _font_path()
        backdrop = next((layer for layer in spec.layers if isinstance(layer, BackdropLayer)), None)
        artifacts = []
        for target in compiled.targets:
            if target.media_format == "carousel":
                # One artifact per slide, in author order; bytes are
                # keyed by slide_id and verified against the slide pin.
                for slide in target.slides:
                    artifacts.append(
                        self._render_target(
                            Image,
                            ImageDraw,
                            ImageFont,
                            font_path,
                            backdrop,
                            target,
                            product_image_bytes,
                            slide=slide,
                        )
                    )
            else:
                artifacts.append(
                    self._render_target(
                        Image,
                        ImageDraw,
                        ImageFont,
                        font_path,
                        backdrop,
                        target,
                        product_image_bytes,
                    )
                )
        return tuple(artifacts)

    def _render_target(
        self,
        Image,
        ImageDraw,
        ImageFont,
        font_path,
        backdrop,
        target: CompiledTarget,
        product_image_bytes,
        slide=None,
    ):
        width, height = target.width, target.height
        bg = (17, 17, 17)
        if backdrop is not None and backdrop.colors:
            bg = _hex_to_rgb(backdrop.colors[0])
        canvas = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(canvas)
        margin = max(24, width // 20)

        text_cursor = int(height * 0.60)
        if slide is not None:
            raw = product_image_bytes.get(slide.slide_id)
            if raw is None:
                raise ProductImageMismatch(
                    f"no catalog bytes supplied for carousel slide {slide.slide_id}"
                )
            digest = hashlib.sha256(raw).hexdigest()
            if digest != slide.image_sha256:
                raise ProductImageMismatch(
                    f"carousel slide {slide.slide_id}: bytes hash != spec pin; "
                    "refusing to render a swapped/generated product image"
                )
            photo = Image.open(io.BytesIO(raw)).convert("RGB")
            box_w, box_h = width - 2 * margin, int(height * 0.55)
            canvas.paste(_fit_cover(Image, photo, box_w, box_h), (margin, margin))
            if slide.text:
                size = _font_size("headline", width)
                font = ImageFont.truetype(font_path, size)
                y = text_cursor
                for line in _wrap(
                    draw, _typographic(slide.text), font, width - 2 * margin
                ):
                    draw.text(
                        (width - margin, y),
                        line,
                        font=font,
                        fill=(255, 255, 255),
                        anchor="ra",
                        direction="rtl",
                        language="ar",
                    )
                    y += int(size * 1.35)
            buffer = io.BytesIO()
            canvas.save(buffer, format="PNG", optimize=False)
            png = buffer.getvalue()
            return RenderedArtifact(
                target_format=target.format,
                channel=target.channel,
                width=width,
                height=height,
                png_bytes=png,
                artifact_hash=hashlib.sha256(png).hexdigest(),
                renderer_version=RENDERER_VERSION,
                media_format=target.media_format,
                position=slide.position,
            )
        for layer in target.layers:
            if not layer.visible:
                continue
            if layer.kind == "product":
                raw = product_image_bytes.get(layer.layer_id)
                if raw is None:
                    raise ProductImageMismatch(
                        f"no catalog bytes supplied for product layer {layer.layer_id}"
                    )
                digest = hashlib.sha256(raw).hexdigest()
                if digest != layer.product_image_sha256:
                    raise ProductImageMismatch(
                        f"product layer {layer.layer_id}: bytes hash {digest} != "
                        f"spec pin {layer.product_image_sha256}; refusing to render "
                        "a swapped/generated product image"
                    )
                photo = Image.open(io.BytesIO(raw)).convert("RGB")
                box_w, box_h = width - 2 * margin, int(height * 0.55)
                photo = _fit_cover(Image, photo, box_w, box_h)
                canvas.paste(photo, (margin, margin))
            elif layer.kind in ("text", "badge") and layer.text:
                size = _font_size(layer.role, width)
                font = ImageFont.truetype(font_path, size)
                # Badge pins to the top corner; text layers flow sequentially
                # below the photo so wrapped lines never overlap or clip.
                y = margin if layer.role == "badge" else text_cursor
                lines = _wrap(draw, _typographic(layer.text), font, width - 2 * margin)
                for line in lines:
                    # libraqm shapes + bidi-orders; direction rtl for Arabic.
                    draw.text(
                        (width - margin, y),
                        line,
                        font=font,
                        fill=(255, 255, 255),
                        anchor="ra",
                        direction="rtl",
                        language="ar",
                    )
                    y += int(size * 1.35)
                if layer.role != "badge":
                    text_cursor = y + int(size * 0.3)
        buffer = io.BytesIO()
        canvas.save(buffer, format="PNG", optimize=False)
        png = buffer.getvalue()
        return RenderedArtifact(
            target_format=target.format,
            channel=target.channel,
            width=width,
            height=height,
            png_bytes=png,
            artifact_hash=hashlib.sha256(png).hexdigest(),
            renderer_version=RENDERER_VERSION,
            media_format=target.media_format,
            position=0,
        )


def _fit_cover(Image, photo, box_w: int, box_h: int):
    scale = max(box_w / photo.width, box_h / photo.height)
    new_w, new_h = max(box_w, int(photo.width * scale)), max(box_h, int(photo.height * scale))
    resized = photo.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - box_w) // 2
    top = (new_h - box_h) // 2
    return resized.crop((left, top, left + box_w, top + box_h))


def _font_size(role: str | None, width: int) -> int:
    base = max(20, width // 18)
    return {
        "headline": int(base * 1.6),
        "price_line": int(base * 1.4),
        "badge": base,
        "cta": base,
    }.get(role or "", base)


# Noto Sans Arabic lacks em/en dashes and middle dot (verified: they render
# as .notdef tofu). Deterministic typographic substitution at render time
# only — compiled copy and its hash are untouched, facts never altered.
_TYPOGRAPHIC = {"—": "-", "–": "-", "·": ".", "|": "-"}


def _typographic(text: str) -> str:
    for src, dst in _TYPOGRAPHIC.items():
        text = text.replace(src, dst)
    return text


def _wrap(draw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines, current = [], words[0]
    for word in words[1:]:
        trial = current + " " + word
        if draw.textlength(trial, font=font, direction="rtl", language="ar") <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines

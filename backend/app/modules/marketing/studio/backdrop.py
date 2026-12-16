"""Shadow backdrop generation: FLUX background + locked product on top.

The background model (Cloudflare FLUX trial in shadow; Nano Banana is
the intended production provider) only ever receives a scene prompt.
The real catalog product photo never enters the model: it is verified
against its pinned sha256 and composited, untouched apart from the
resize any layout does, over the generated background. The result is a
shadow preview — synthetic backdrop, labelled as such, never
publishable or schedulable from here.

Fail-closed at every layer: no adapter (flag off, kill switch, provider
unselected, or credentials absent) raises instead of inventing an
image, and the adapter's own gate enforces the per-tenant daily
call/cost ceiling before any provider call.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from dataclasses import dataclass

from app.modules.marketing.models.contracts import (
    BackgroundRequest,
    CallContext,
    ModelNotConfiguredError,
    Provenance,
)
from app.modules.marketing.studio.render import ProductImageMismatch, RenderUnavailable

_CANVAS = {"1:1": (1080, 1080), "4:5": (1080, 1350), "3:4": (1080, 1440), "9:16": (1080, 1920)}


@dataclass(frozen=True)
class BackdropPreview:
    png_bytes: bytes
    media_type: str
    width: int
    height: int
    product_sha256: str  # pin of the locked catalog photo composited on top
    backdrop_generated: bool  # honest synthetic label, always True here
    publishable: bool  # shadow preview: always False
    provenance: Provenance


async def generate_backdrop_preview(
    *,
    adapter,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    user_id: uuid.UUID,
    scene_prompt: str,
    product_image_bytes: bytes,
    product_sha256: str,
    aspect_ratio: str = "4:5",
) -> BackdropPreview:
    """Generate a background and composite the locked product over it."""
    if adapter is None:
        raise ModelNotConfiguredError(
            "background_image: not configured (flag off, kill switch, "
            "provider unselected, or credentials absent); refusing to invent an image"
        )
    if aspect_ratio not in _CANVAS:
        raise ValueError(f"unsupported aspect_ratio {aspect_ratio!r}")
    digest = hashlib.sha256(product_image_bytes).hexdigest()
    if digest != product_sha256:
        raise ProductImageMismatch(
            "product bytes do not match the pinned catalog hash; "
            "refusing to composite a swapped/generated product image"
        )
    background = await adapter.generate(
        BackgroundRequest(
            context=CallContext(
                tenant_id=tenant_id,
                workspace_id=workspace_id or tenant_id,
                user_id=user_id,
            ),
            scene_prompt=scene_prompt,
            aspect_ratio=aspect_ratio,
            resolution="1K",
        )
    )
    png, width, height = _composite(
        background.image_bytes, product_image_bytes, _CANVAS[aspect_ratio]
    )
    return BackdropPreview(
        png_bytes=png,
        media_type="image/png",
        width=width,
        height=height,
        product_sha256=digest,
        backdrop_generated=True,
        publishable=False,
        provenance=background.provenance,
    )


def _composite(background_bytes: bytes, product_bytes: bytes, size: tuple[int, int]):
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - Pillow is a dependency
        raise RenderUnavailable("Pillow is not installed; cannot composite") from exc
    width, height = size
    backdrop = Image.open(io.BytesIO(background_bytes)).convert("RGB")
    canvas = _fit_cover(Image, backdrop, width, height)
    product = Image.open(io.BytesIO(product_bytes)).convert("RGB")
    # Locked product, contain-fit in the upper area over the backdrop:
    # same photo, never redrawn by a model.
    box_w, box_h = width - 2 * (width // 10), int(height * 0.62)
    scale = min(box_w / product.width, box_h / product.height)
    fitted = product.resize(
        (max(1, int(product.width * scale)), max(1, int(product.height * scale))),
        Image.LANCZOS,
    )
    canvas.paste(fitted, ((width - fitted.width) // 2, height // 12))
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue(), width, height


def _fit_cover(Image, image, box_w: int, box_h: int):
    scale = max(box_w / image.width, box_h / image.height)
    resized = image.resize(
        (max(box_w, int(image.width * scale)), max(box_h, int(image.height * scale))),
        Image.LANCZOS,
    )
    left = (resized.width - box_w) // 2
    top = (resized.height - box_h) // 2
    return resized.crop((left, top, left + box_w, top + box_h))

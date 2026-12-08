"""The visual assistant's picture decks: customer photos + owner uploads.

Numbers are easy by voice; a model's photo should be shown, and the
assistant should see it directly. These two routes feed the picture
decks the screen can open:

- ``GET /voice/visual/customer-photos`` — recent inbound customer
  images as cards (item_id = message uuid). Inbox content, so it asks
  for ``conversations:read`` on top of the voice gate.
- ``POST /voice/visual/photo`` — one raw image the owner uploads for
  the assistant (item_id = the minted upload uuid). Screened like the
  catalog image upload and stored under the tenant's own prefix; the
  frame later names only the uuid and the server rebuilds the key.

Neither route accepts a client URL, and neither returns anything the
caller's tenant does not own.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict

from app.core.errors import ValidationError
from app.modules.voice.application.visual_context import (
    MAX_VISUAL_PHOTO_BYTES,
    list_customer_photos,
    store_visual_photo,
)

# TenantContext/require_permission ride through sessions, which already
# holds voice's identity edge — a second direct import would grow the
# cross-module import baseline for no new capability.
from app.modules.voice.routers.sessions import TenantContext, VoiceCtx, require_permission


# Customer photos are inbox content: the voice gate (analytics:read + AI
# entitlement) plus the inbox read permission, composed as one dependency
# so neither gate can silently vanish from the route's dependency tree
# (the _voice_gate lesson in sessions.py).
async def _customer_photos_gate(
    ctx: VoiceCtx,
    _inbox: Annotated[TenantContext, Depends(require_permission("conversations:read"))],
) -> TenantContext:
    return ctx


CustomerPhotosCtx = Annotated[TenantContext, Depends(_customer_photos_gate)]

router = APIRouter(prefix="/voice/visual", tags=["voice"])


class CustomerPhotoCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The message uuid — this is the frame's item_id for the deck.
    id: uuid.UUID
    image_url: str
    customer_name: str | None
    channel: str | None
    body: str | None
    created_at: str
    conversation_id: uuid.UUID


class VisualPhotoUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The upload uuid — this is the frame's item_id for the photo deck.
    id: uuid.UUID
    image_url: str


@router.get("/customer-photos", response_model=list[CustomerPhotoCard])
async def customer_photos(
    ctx: CustomerPhotosCtx,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
):
    """Recent inbound customer images, newest first, one card per message."""
    return await list_customer_photos(ctx.session, tenant_id=ctx.tenant_id, limit=limit)


@router.post("/photo", response_model=VisualPhotoUpload, status_code=201)
async def upload_visual_photo(request: Request, ctx: VoiceCtx):
    """Store one raw image body for the assistant; return its id + signed URL."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    chunks = bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks) > MAX_VISUAL_PHOTO_BYTES:
            raise ValidationError("image exceeds the 10 MB upload limit")
    upload_id, image_url = await store_visual_photo(
        tenant_id=ctx.tenant_id, data=bytes(chunks), content_type=content_type
    )
    return {"id": upload_id, "image_url": image_url}

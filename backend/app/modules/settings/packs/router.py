"""The signup choice cards: which verticals a new shop can pick.

``GET /api/v1/apps/verticals`` is public on purpose — the cards are shown
before anyone signs in, so there is no tenant and no token to check. The
reply is static pack data (id, Arabic and English name/tagline/description,
icon, colour, whether the vertical is choosable yet), never tenant data.

The shape is a contract with the frontend (design §10.1): the card UI is
built against exactly ``{id, name_ar, tagline_ar, description_ar, name_en,
tagline_en, description_en, icon, colour_primary, available, coming_soon}``.
Do not change it without saying so in the report.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.modules.settings.packs.loader import vertical_cards

router = APIRouter(prefix="/apps", tags=["apps"])


class VerticalCardOut(BaseModel):
    """One vertical on the signup choice cards."""

    id: str
    name_ar: str
    tagline_ar: str
    description_ar: str
    name_en: str
    tagline_en: str
    description_en: str
    icon: str
    colour_primary: str
    available: bool
    coming_soon: bool


@router.get("/verticals", response_model=list[VerticalCardOut])
async def list_verticals() -> list[VerticalCardOut]:
    """The verticals a new shop can choose from, available ones first."""
    return [VerticalCardOut(**card) for card in vertical_cards()]

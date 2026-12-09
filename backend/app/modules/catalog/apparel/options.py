"""A shop's own size sets and colours.

The till used to offer fixed lists. The owner now keeps their own: which sets of sizes the shop
sells (men's, babies', shoes) and which colours, in the order they chose. A shop that saved
nothing is shown the built-in lists unchanged, so nothing moves for it, and saving a list replaces
the previous one whole so an owner can drop a colour they no longer sell.

Names are cleaned exactly as the size x colour matrix cleans them, so a size typed here is the same
text the matrix will later build a SKU from.
"""

from __future__ import annotations

import copy
import re
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.apparel.gate import require_variant_matrix
from app.modules.catalog.apparel.matrix import _clean, normalise_size
from app.modules.catalog.models import ShopColour, ShopSizeSet
from app.modules.errors import ValidationError

#: The sets and colours the till has always offered. Returned as copies, never the originals.
DEFAULT_SIZE_SETS: dict[str, list[str]] = {
    "clothing": ["S", "M", "L", "XL", "XXL"],
    # Numeric waist sizes (INV-15): a jeans shop had to hand-build this set
    # or abuse a third axis («مقاس البنطلون» live gap). Even sizes 28-44,
    # the range EG/SA wholesale actually stocks.
    "pants": ["28", "30", "32", "34", "36", "38", "40", "42", "44"],
    # Abaya lengths, the other numeric clothing axis in EG/SA.
    "abaya": ["52", "54", "56", "58", "60"],
    "kids": ["2 سنة", "4 سنوات", "6 سنوات", "8 سنوات"],
    "shoes": ["36", "37", "38", "39", "40", "41", "42", "43", "44", "45", "46", "47"],
    # Trousers/jeans waist sizes (deep-audit D-08): numeric, even steps.
    "pants": ["28", "30", "32", "34", "36", "38", "40", "42", "44"],
    "one": ["مقاس واحد"],
}
#: The second half of the colours is the product form's quick swatches, merged in (settings map
#: D27, phase 6): the till and the form offered two different palettes, and the beige disagreed
#: (#D6C3A5 here, #E8DCB8 there). One canonical value per colour now: the backend's beige wins,
#: the form's beige is dropped, and the eight new shades join the ten that were already here.
DEFAULT_COLOURS: list[dict[str, str | None]] = [
    {"name": "أسود", "hex": "#18181B"},
    {"name": "أبيض", "hex": "#F4F4F5"},
    {"name": "كحلي", "hex": "#1E3A8A"},
    {"name": "أزرق فاتح", "hex": "#60A5FA"},
    {"name": "رمادي", "hex": "#6B7280"},
    {"name": "بيج", "hex": "#D6C3A5"},
    {"name": "أحمر", "hex": "#B91C1C"},
    {"name": "أخضر زيتي", "hex": "#4D7C0F"},
    {"name": "وردي", "hex": "#F472B6"},
    {"name": "بني", "hex": "#78350F"},
    {"name": "أوف وايت", "hex": "#FAF8F5"},
    {"name": "هافان", "hex": "#A45A2A"},
    {"name": "كشمير", "hex": "#D4A5A5"},
    {"name": "بترولي", "hex": "#1A5B66"},
    {"name": "زيتي", "hex": "#526343"},
    {"name": "عنابي", "hex": "#661824"},
    {"name": "مستردة", "hex": "#D4A017"},
    {"name": "كحلي داكن", "hex": "#121F38"},
]

#: Built-in shoe sizes per size system (settings map G13, phase 6): the owner's
#: catalog.size_system setting picks which of these a shop that never saved its own
#: sets is shown. EU is the built-in "shoes" set above; US/UK are the same range in
#: their own numbering. A shop that saved its own sets keeps them, whatever the
#: setting says.
SHOE_SIZES_BY_SYSTEM: dict[str, list[str]] = {
    "EU": DEFAULT_SIZE_SETS["shoes"],
    "US": ["4", "5", "6", "7", "8", "9", "10", "11", "12", "13"],
    "UK": ["3", "4", "5", "6", "7", "8", "9", "10", "11", "12"],
}

MAX_SIZE_SETS = 40
MAX_SIZES_PER_SET = 60
MAX_COLOURS = 200
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _fold(text: str) -> str:
    return text.casefold()


def _clean_sizes(raw: object, set_name: str) -> list[str]:
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValidationError(f"size set {set_name!r} needs at least one size")
    if len(raw) > MAX_SIZES_PER_SET:
        raise ValidationError(f"a size set has at most {MAX_SIZES_PER_SET} sizes")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        size = normalise_size(item)
        key = _fold(size)
        if key not in seen:
            seen.add(key)
            out.append(size)
    return out


def _clean_colour(raw: object) -> dict[str, str | None]:
    if not isinstance(raw, dict):
        raise ValidationError("a colour needs a name")
    name = _clean(raw.get("name", ""), "colour name")
    hex_value = raw.get("hex")
    if hex_value in (None, ""):
        return {"name": name, "hex": None}
    if not isinstance(hex_value, str) or not _HEX.match(hex_value):
        raise ValidationError(f"colour hex must look like #RRGGBB, not {hex_value!r}")
    return {"name": name, "hex": hex_value.upper()}


class ShopOptionsService:
    """Read, replace and reset the shop's size sets and colours."""

    @staticmethod
    async def _size_system(session: AsyncSession, tenant_id: UUID) -> str:
        """Which shoe-size system the shop uses (``catalog.size_system``, G13, phase 6)."""
        from app.modules.settings.service import SettingsService

        try:
            value = await SettingsService(session, tenant_id).value("catalog.size_system")
        except Exception:
            return "EU"
        return value if value in SHOE_SIZES_BY_SYSTEM else "EU"

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID) -> dict[str, Any]:
        size_system = await ShopOptionsService._size_system(session, tenant_id)
        sets = (
            (
                await session.execute(
                    select(ShopSizeSet)
                    .where(ShopSizeSet.tenant_id == tenant_id)
                    .order_by(ShopSizeSet.position, ShopSizeSet.name)
                )
            )
            .scalars()
            .all()
        )
        colours = (
            (
                await session.execute(
                    select(ShopColour)
                    .where(ShopColour.tenant_id == tenant_id)
                    .order_by(ShopColour.position, ShopColour.name)
                )
            )
            .scalars()
            .all()
        )
        if sets:
            size_sets = {s.name: list(s.sizes) for s in sets}
        else:
            # The built-in sets, with the shoe sizes of the shop's own system. A shop that
            # saved its own sets never reaches this branch, so the setting can never rewrite
            # what the owner chose.
            size_sets = copy.deepcopy(DEFAULT_SIZE_SETS)
            size_sets["shoes"] = list(SHOE_SIZES_BY_SYSTEM[size_system])
        return {
            "customised": bool(sets or colours),
            "size_system": size_system,
            "size_sets": size_sets,
            "colours": (
                [{"name": c.name, "hex": c.hex} for c in colours]
                if colours
                else copy.deepcopy(DEFAULT_COLOURS)
            ),
        }

    @staticmethod
    async def save_size_sets(
        session: AsyncSession, tenant_id: UUID, size_sets: dict[str, object]
    ) -> None:
        """Replace the shop's size sets. All of it is checked before anything is touched."""
        await require_variant_matrix(session, tenant_id)
        if not isinstance(size_sets, dict) or not size_sets:
            raise ValidationError("at least one size set is required")
        if len(size_sets) > MAX_SIZE_SETS:
            raise ValidationError(f"a shop has at most {MAX_SIZE_SETS} size sets")
        cleaned: list[tuple[str, list[str]]] = []
        seen: set[str] = set()
        for raw_name, raw_sizes in size_sets.items():
            name = _clean(raw_name, "size set name")
            if _fold(name) in seen:
                raise ValidationError(f"size set {name!r} is listed twice")
            seen.add(_fold(name))
            cleaned.append((name, _clean_sizes(raw_sizes, name)))
        async with session.begin_nested():
            await session.execute(delete(ShopSizeSet).where(ShopSizeSet.tenant_id == tenant_id))
            for position, (name, sizes) in enumerate(cleaned):
                session.add(
                    ShopSizeSet(tenant_id=tenant_id, name=name, sizes=sizes, position=position)
                )
            await session.flush()

    @staticmethod
    async def save_colours(session: AsyncSession, tenant_id: UUID, colours: list[object]) -> None:
        """Replace the shop's colours. All of it is checked before anything is touched."""
        await require_variant_matrix(session, tenant_id)
        if not isinstance(colours, list) or not colours:
            raise ValidationError("at least one colour is required")
        if len(colours) > MAX_COLOURS:
            raise ValidationError(f"a shop has at most {MAX_COLOURS} colours")
        cleaned: list[dict[str, str | None]] = []
        seen: set[str] = set()
        for raw in colours:
            colour = _clean_colour(raw)
            key = _fold(str(colour["name"]))
            if key not in seen:
                seen.add(key)
                cleaned.append(colour)
        async with session.begin_nested():
            await session.execute(delete(ShopColour).where(ShopColour.tenant_id == tenant_id))
            for position, colour in enumerate(cleaned):
                session.add(
                    ShopColour(
                        tenant_id=tenant_id,
                        name=str(colour["name"]),
                        hex=colour["hex"],
                        position=position,
                    )
                )
            await session.flush()

    @staticmethod
    async def add_colour(
        session: AsyncSession, tenant_id: UUID, colour: object
    ) -> list[dict[str, str | None]]:
        """Merge ONE colour into the shop's palette; never replace it (D27, phase 6).

        The product form used to PUT its whole local list through ``save_colours``,
        which replaced the palette the owner built in settings with whatever that
        browser had. Adding here merges: a new name is appended at the end, a name
        already there keeps its place and takes the new shade. A shop that saved
        nothing starts from the built-in list, so one add cannot shrink eighteen
        colours to one. Returns the palette as it now stands.
        """
        cleaned = _clean_colour(colour)
        current = await ShopOptionsService.get(session, tenant_id)
        colours: list[dict[str, str | None]] = list(current["colours"])
        folded = _fold(str(cleaned["name"]))
        replaced = False
        for i, existing in enumerate(colours):
            if _fold(str(existing["name"])) == folded:
                colours[i] = cleaned
                replaced = True
        if not replaced:
            if len(colours) >= MAX_COLOURS:
                raise ValidationError(f"a shop has at most {MAX_COLOURS} colours")
            colours.append(cleaned)
        await ShopOptionsService.save_colours(session, tenant_id, colours)
        return colours

    @staticmethod
    async def reset(session: AsyncSession, tenant_id: UUID) -> None:
        """Forget the shop's own lists, so it is shown the built-in ones again."""
        async with session.begin_nested():
            await session.execute(delete(ShopSizeSet).where(ShopSizeSet.tenant_id == tenant_id))
            await session.execute(delete(ShopColour).where(ShopColour.tenant_id == tenant_id))

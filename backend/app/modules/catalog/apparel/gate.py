"""The size-and-colour matrix is a capability, not a free-form feature.

A shop whose vertical may not use ``variant_matrix`` (a restaurant sells dishes, not sizes) must
not be able to create size sets, colours, size charts, or matrix variants — even by calling the
services directly. The check lives here, once, so the three services that write matrix data share
one door instead of each importing the settings module. ``shop_capabilities`` is the read that
already knows the vertical and the owner's switches; the gate in ``capabilities.py`` decides,
this helper enforces.

The one vertical that is never gated is ``general`` — the plain shop with no pack. Every shop
that existed before verticals is general, and it could always create size sets, colours, and
charts; the gate must not take that away from a shop that never chose a vertical (the
capability table says the same: general *allows* everything). A shop that chose a pack is
gated by its capability instead: a restaurant never, a pharmacy or a clothes shop by the
switch (on by default for apparel, off until the owner turns it on for pharmacy). The
reported capability and the gate therefore differ for general on purpose: the switch reads
off by default, and the gate still lets the plain shop through.

Reads stay open: seeing the built-in lists, or a matrix that already exists, never writes a
size set, so ``get`` and ``view`` do not ask. Forgetting (``reset``) is open for the same
reason — dropping your own lists cannot create a size set.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ValidationError


async def require_variant_matrix(session: AsyncSession, tenant_id: UUID) -> None:
    """Refuse unless this shop may use the size-and-colour matrix.

    The owner's switch is honoured through ``shop_capabilities``: a pharmacy that turned the
    matrix on may use it, a restaurant may not, whatever its stored switches say. The
    plain ``general`` shop is never gated: it is the shop that never chose a vertical,
    and it keeps the behaviour it always had.
    """
    from app.modules.settings.capabilities import shop_capabilities

    profile = await shop_capabilities(session, tenant_id)
    if profile["vertical"] == "general":
        return
    if not profile["capabilities"].get("variant_matrix"):
        vertical = profile["vertical"]
        raise ValidationError(
            f"a {vertical} shop cannot use the size-and-colour matrix "
            "(size sets, colours, size charts, matrix variants)"
        )

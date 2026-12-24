"""A shop's own seasons and collections, kept as data (settings map G13, phase 6).

Products used to carry the season as free text, so "SS26", "ss26" and " SS26" were three
seasons. A row here is the one spelling, in the order the owner gave; the product form
offers these instead of a free-text box. Retiring beats deleting: an old product keeps
its label, and the row can come back. Names are cleaned exactly as the size x colour
matrix cleans them, so a season typed here is the same text the product list filters on.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.apparel.matrix import _clean
from app.modules.catalog.models import Collection, Product, Season
from app.modules.errors import ConflictError, NotFoundError, ValidationError

MAX_ROWS = 200
_MODELS = {"season": Season, "collection": Collection}


def _model(kind: str):
    return _MODELS[kind]


def _out(row) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "position": row.position,
        "is_active": row.is_active,
    }


class ShopListService:
    """CRUD for one managed list: seasons or collections. ``kind`` is the table."""

    @staticmethod
    async def list(session: AsyncSession, tenant_id: UUID, kind: str) -> list[dict]:
        model = _model(kind)
        rows = (
            (
                await session.execute(
                    select(model)
                    .where(model.tenant_id == tenant_id)
                    .order_by(model.position, model.name)
                )
            )
            .scalars()
            .all()
        )
        return [_out(row) for row in rows]

    @staticmethod
    async def create(session: AsyncSession, tenant_id: UUID, kind: str, name: str) -> dict:
        model = _model(kind)
        cleaned = _clean(name, kind)
        folded = cleaned.casefold()
        existing = (
            (await session.execute(select(model).where(model.tenant_id == tenant_id)))
            .scalars()
            .all()
        )
        for row in existing:
            if row.name.casefold() == folded:
                raise ConflictError(f"{kind} {cleaned!r} already exists")
        if len(existing) >= MAX_ROWS:
            raise ValidationError(f"a shop has at most {MAX_ROWS} {kind}s")
        position = max((row.position for row in existing), default=-1) + 1
        row = model(tenant_id=tenant_id, name=cleaned, position=position, is_active=True)
        session.add(row)
        await session.flush()
        return _out(row)

    @staticmethod
    async def rename(
        session: AsyncSession, tenant_id: UUID, kind: str, row_id: UUID, name: str
    ) -> dict:
        model = _model(kind)
        row = (
            await session.execute(
                select(model).where(model.tenant_id == tenant_id, model.id == row_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError(f"{kind} {row_id} not found")
        cleaned = _clean(name, kind)
        folded = cleaned.casefold()
        siblings = (
            (
                await session.execute(
                    select(model).where(model.tenant_id == tenant_id, model.id != row_id)
                )
            )
            .scalars()
            .all()
        )
        for sibling in siblings:
            if sibling.name.casefold() == folded:
                raise ConflictError(f"{kind} {cleaned!r} already exists")
        old_name = row.name
        row.name = cleaned
        if kind == "season" and old_name != cleaned:
            # Products carry the season as text: renaming only the list row
            # orphans every product filed under the old spelling.
            await session.execute(
                update(Product)
                .where(
                    Product.tenant_id == tenant_id,
                    func.lower(Product.season) == old_name.casefold(),
                )
                .values(season=cleaned)
            )
        await session.flush()
        return _out(row)

    @staticmethod
    async def set_active(
        session: AsyncSession, tenant_id: UUID, kind: str, row_id: UUID, is_active: bool
    ) -> dict:
        model = _model(kind)
        row = (
            await session.execute(
                select(model).where(model.tenant_id == tenant_id, model.id == row_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError(f"{kind} {row_id} not found")
        row.is_active = bool(is_active)
        await session.flush()
        return _out(row)

    @staticmethod
    async def delete(session: AsyncSession, tenant_id: UUID, kind: str, row_id: UUID) -> None:
        """Delete a row outright. Only for rows nothing points at: retiring (set_active
        False) is the way to take a season out of the form while old products keep it."""
        model = _model(kind)
        count = (
            await session.execute(
                select(func.count())
                .select_from(model)
                .where(model.tenant_id == tenant_id, model.id == row_id)
            )
        ).scalar_one()
        if not count:
            raise NotFoundError(f"{kind} {row_id} not found")
        if kind == "season":
            row = (
                await session.execute(
                    select(model).where(model.tenant_id == tenant_id, model.id == row_id)
                )
            ).scalar_one()
            used = (
                await session.execute(
                    select(func.count(Product.id)).where(
                        Product.tenant_id == tenant_id,
                        func.lower(Product.season) == row.name.casefold(),
                    )
                )
            ).scalar_one()
            if used:
                raise ConflictError(
                    f"season '{row.name}' is used by {used} products; merge it or move them first"
                )
        await session.execute(delete(model).where(model.tenant_id == tenant_id, model.id == row_id))
        await session.flush()

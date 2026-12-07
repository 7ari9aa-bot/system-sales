"""A shop's size charts, kept as data (settings map G13, round 2).

A size chart is the measurements behind a size set: the shop picks a size
system (EU/US/UK — the same systems ``catalog.size_system`` picks between),
links the chart to one of its size sets, and writes one row per size with
the measures it records (chest, waist, length...). Measure names are
free-form on purpose — a shoe shop measures differently from a shirt shop —
so the rows are JSONB, not a fixed column per measure. Same managed-list
shape as seasons and collections: one spelling, in the owner's order,
retired rather than deleted.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.apparel.gate import require_variant_matrix
from app.modules.catalog.apparel.matrix import _clean
from app.modules.catalog.apparel.options import MAX_SIZE_SETS, SHOE_SIZES_BY_SYSTEM
from app.modules.catalog.models import ShopSizeSet, SizeChart
from app.modules.errors import ConflictError, NotFoundError, ValidationError

MAX_CHARTS = MAX_SIZE_SETS
MAX_ROWS_PER_CHART = 60
SIZE_SYSTEMS = frozenset(SHOE_SIZES_BY_SYSTEM)


def _out(row: SizeChart) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "size_system": row.size_system,
        "size_set_id": str(row.size_set_id) if row.size_set_id is not None else None,
        "rows": list(row.rows or []),
        "position": row.position,
        "is_active": row.is_active,
    }


def _clean_rows(rows: object) -> list[dict]:
    """One row per size: {"size": "M", "measures": {"chest_cm": 104}}.

    A size that repeats is a typo, not two rows; a measure value is a
    number or a short text, never a nested object.
    """
    if not isinstance(rows, list):
        raise ValidationError("rows must be a list of {size, measures} objects")
    if len(rows) > MAX_ROWS_PER_CHART:
        raise ValidationError(f"a chart has at most {MAX_ROWS_PER_CHART} rows")
    seen: set[str] = set()
    cleaned: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValidationError("each row must be an object with a size")
        size = _clean(row.get("size"), "size")
        if size.casefold() in seen:
            raise ValidationError(f"size {size!r} appears twice in the chart")
        seen.add(size.casefold())
        measures = row.get("measures", {})
        if not isinstance(measures, dict):
            raise ValidationError(f"size {size!r}: measures must be an object")
        clean_measures: dict[str, object] = {}
        for key, value in measures.items():
            name = _clean(key, "measure")
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ValidationError(
                    f"size {size!r}: measure {name!r} must be a number or short text"
                )
            if isinstance(value, str) and len(value) > 63:
                raise ValidationError(f"size {size!r}: measure {name!r} is too long")
            clean_measures[name] = value
        cleaned.append({"size": size, "measures": clean_measures})
    return cleaned


class SizeChartService:
    """CRUD for a shop's size charts."""

    @staticmethod
    async def list(session: AsyncSession, tenant_id: UUID) -> list[dict]:
        rows = (
            (
                await session.execute(
                    select(SizeChart)
                    .where(SizeChart.tenant_id == tenant_id)
                    .order_by(SizeChart.position, SizeChart.name)
                )
            )
            .scalars()
            .all()
        )
        return [_out(row) for row in rows]

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, chart_id: UUID) -> dict:
        row = await SizeChartService._get(session, tenant_id, chart_id)
        return _out(row)

    @staticmethod
    async def _get(session: AsyncSession, tenant_id: UUID, chart_id: UUID) -> SizeChart:
        row = (
            await session.execute(
                select(SizeChart).where(SizeChart.tenant_id == tenant_id, SizeChart.id == chart_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError(f"size chart {chart_id} not found")
        return row

    @staticmethod
    async def _check_size_set(
        session: AsyncSession, tenant_id: UUID, size_set_id: UUID | None
    ) -> None:
        if size_set_id is None:
            return
        found = (
            await session.execute(
                select(func.count())
                .select_from(ShopSizeSet)
                .where(ShopSizeSet.tenant_id == tenant_id, ShopSizeSet.id == size_set_id)
            )
        ).scalar_one()
        if not found:
            raise NotFoundError(f"size set {size_set_id} not found")

    @staticmethod
    async def _check_name(
        session: AsyncSession, tenant_id: UUID, name: str, exclude: UUID | None = None
    ) -> str:
        cleaned = _clean(name, "size chart")
        folded = cleaned.casefold()
        stmt = select(SizeChart).where(SizeChart.tenant_id == tenant_id)
        if exclude is not None:
            stmt = stmt.where(SizeChart.id != exclude)
        for row in (await session.execute(stmt)).scalars().all():
            if row.name.casefold() == folded:
                raise ConflictError(f"size chart {cleaned!r} already exists")
        return cleaned

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        name: str,
        size_system: str | None = None,
        size_set_id: UUID | None = None,
        rows: list[dict] | None = None,
    ) -> dict:
        await require_variant_matrix(session, tenant_id)
        if size_system is not None and size_system not in SIZE_SYSTEMS:
            raise ValidationError(
                f"size_system must be one of {sorted(SIZE_SYSTEMS)}, not {size_system!r}"
            )
        await SizeChartService._check_size_set(session, tenant_id, size_set_id)
        cleaned_name = await SizeChartService._check_name(session, tenant_id, name)
        count = (
            await session.execute(
                select(func.count()).select_from(SizeChart).where(SizeChart.tenant_id == tenant_id)
            )
        ).scalar_one()
        if count >= MAX_CHARTS:
            raise ValidationError(f"a shop has at most {MAX_CHARTS} size charts")
        existing = (
            (await session.execute(select(SizeChart).where(SizeChart.tenant_id == tenant_id)))
            .scalars()
            .all()
        )
        position = max((row.position for row in existing), default=-1) + 1
        row = SizeChart(
            tenant_id=tenant_id,
            name=cleaned_name,
            size_system=size_system,
            size_set_id=size_set_id,
            rows=_clean_rows(rows or []),
            position=position,
            is_active=True,
        )
        session.add(row)
        await session.flush()
        return _out(row)

    @staticmethod
    async def update(
        session: AsyncSession,
        tenant_id: UUID,
        chart_id: UUID,
        *,
        name: str | None = None,
        size_system: str | None = None,
        size_set_id: UUID | None = None,
        rows: list[dict] | None = None,
        is_active: bool | None = None,
        clear_size_set: bool = False,
    ) -> dict:
        row = await SizeChartService._get(session, tenant_id, chart_id)
        if name is not None:
            row.name = await SizeChartService._check_name(
                session, tenant_id, name, exclude=chart_id
            )
        if size_system is not None:
            if size_system not in SIZE_SYSTEMS:
                raise ValidationError(
                    f"size_system must be one of {sorted(SIZE_SYSTEMS)}, not {size_system!r}"
                )
            row.size_system = size_system
        if clear_size_set:
            row.size_set_id = None
        elif size_set_id is not None:
            await SizeChartService._check_size_set(session, tenant_id, size_set_id)
            row.size_set_id = size_set_id
        if rows is not None:
            row.rows = _clean_rows(rows)
        if is_active is not None:
            row.is_active = bool(is_active)
        await session.flush()
        return _out(row)

    @staticmethod
    async def delete(session: AsyncSession, tenant_id: UUID, chart_id: UUID) -> None:
        count = (
            await session.execute(
                select(func.count())
                .select_from(SizeChart)
                .where(SizeChart.tenant_id == tenant_id, SizeChart.id == chart_id)
            )
        ).scalar_one()
        if not count:
            raise NotFoundError(f"size chart {chart_id} not found")
        await session.execute(
            delete(SizeChart).where(SizeChart.tenant_id == tenant_id, SizeChart.id == chart_id)
        )
        await session.flush()

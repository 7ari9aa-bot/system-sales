"""Marketing's one door to the segments module (batch K).

Campaigns resolve a segment to member ids; journey conditions evaluate
segment DSL for one customer. Both go through here so marketing has a
single cross-module import site into segments (the boundary ratchet
counts sites, and module-scope service imports separately) and the DSL
semantics can never fork between the blast door and the journey door.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant


def _segments():
    from app.modules.segments import service

    return service


async def segment_member_ids(
    session: AsyncSession, tenant_id: uuid.UUID, segment_id: uuid.UUID
) -> list[uuid.UUID]:
    return sorted(
        await _segments().SegmentService.list_segment_customers(session, tenant_id, segment_id),
        key=str,
    )


def validate_expression(expression: dict) -> None:
    """Segment-DSL validation for journey condition expressions."""
    _segments().validate_dsl(expression)


async def customer_matches_expression(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    customer_id: uuid.UUID,
    expression: dict,
) -> bool:
    """Does this customer match the DSL right now? Same compiler the
    segment screen uses, narrowed to one customer."""
    segments = _segments()
    segments.validate_dsl(expression)
    params: dict = {"t": tenant_id, "cid": customer_id}
    where = segments._compile_where(expression, params)
    await bind_tenant(session, tenant_id)
    return (
        await session.execute(
            text(
                "SELECT 1 FROM customers WHERE tenant_id = :t AND id = :cid "
                f"AND deleted_at IS NULL AND {where}"
            ),
            params,
        )
    ).first() is not None

"""OPERATIONS request/response contracts — global search (§45)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel


class SearchHit(BaseModel):
    entity_type: str
    entity_id: uuid.UUID
    title: str
    snippet: str | None
    # Per-group mode only: more hits exist in this group than the cap
    # returned (the server fetched cap+1 to know). A group that exactly
    # fills the cap is complete and reports False.
    group_truncated: bool = False

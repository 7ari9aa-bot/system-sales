"""OPERATIONS routes — global search (§45) only.

The tasks/jobs/SLA-admin/SLO HTTP surface was removed as dormant (no UI,
mobile, desktop or agent caller). The SLA engine itself stays in
``sla.py``: conversations and the scheduler sweep call it directly.
"""

from __future__ import annotations

from app.modules.operations.routers._deps import search_router
from app.modules.operations.routers.search import global_search

# Preserve module qualification for introspection and test sweeps.
global_search.__module__ = "app.modules.operations.router"

__all__ = ["global_search", "search_router"]

"""operations/routers subpackage entry point."""

from . import search as _search  # noqa: F401
from ._deps import search_router

__all__ = ["search_router"]

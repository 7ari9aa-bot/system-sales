"""Marketing models package: ORM tables + Brand Marketing model adapters.

The ORM classes live in ``orm.py`` (the former ``models.py``, moved
verbatim) and are re-exported lazily so importing an adapter submodule
(``contracts``/``registry``/``adapters``, stdlib-only) does not drag in
SQLAlchemy. ``from app.modules.marketing.models import Campaign`` keeps
working exactly as before.

Caution: lazy re-export means merely importing this package does NOT
register the marketing tables on ``Base.metadata``. The one place that
needs completeness -- ``app.core.model_registry`` -- imports ``orm``
explicitly.
"""

from __future__ import annotations

_ORM_NAMES = (
    "Ad",
    "AdSet",
    "Attribution",
    "Campaign",
    "Conversion",
    "Lead",
    "Touchpoint",
)

__all__ = list(_ORM_NAMES)


def __getattr__(name: str):
    if name in _ORM_NAMES:
        from app.modules.marketing.models import orm

        return getattr(orm, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)

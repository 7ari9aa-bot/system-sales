"""Vertical preset packs — one JSON file per vertical, read as data.

See ``loader.py`` for the format and the rules. The pack files are the
definition of each vertical: preset keys, dashboard, product model, stock
rules, setup questions, seed data, templates, and the launch checklist that
decides whether the vertical appears on the signup choice cards.
"""

from app.modules.settings.packs.loader import (
    CHECKLIST_ITEMS,
    PackError,
    checklist_passes,
    failing_checklist_items,
    is_available,
    list_packs,
    load_pack,
    validate_pack,
    vertical_cards,
)

__all__ = [
    "CHECKLIST_ITEMS",
    "PackError",
    "checklist_passes",
    "failing_checklist_items",
    "is_available",
    "list_packs",
    "load_pack",
    "validate_pack",
    "vertical_cards",
]

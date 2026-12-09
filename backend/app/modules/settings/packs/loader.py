"""Vertical preset packs: one file per vertical, read as data.

A pack is the whole definition of a vertical (design §5): preset keys,
dashboard config, product-model config, stock rules, setup questions, seed
data, and notification/receipt templates. A new vertical is a new ``*.json``
file in this directory — no core changes, no new database tables.

This module is pure: it reads JSON and checks shapes. It never touches the
database, the settings registry, or any other module, so a pack file can be
validated (and a new vertical discovered) without importing the app.

``available`` is derived, never stored: a pack is available when it is the
live vertical today (``live: true``) or when every item of its launch
checklist passes. Everything else is "coming soon" on the choice cards.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

PACKS_DIR = Path(__file__).resolve().parent

#: The six launch-checklist items (design §5). Every pack carries all six.
CHECKLIST_ITEMS: tuple[str, ...] = (
    "pack_complete",
    "setup_questions",
    "arabic_wording",
    "demo_data_and_test_sale",
    "compliance_rule",
    "switcher_test",
)

#: Keys a full pack (one with a preset) must carry, besides the identity keys.
FULL_PACK_KEYS: tuple[str, ...] = (
    "preset_name",
    "preset_label_ar",
    "preset_label_en",
    "preset_keys",
    "capabilities_on",
    "capabilities_allowed",
    "dashboard",
    "settings_tree",
    "product_model",
    "stock_rules",
    "setup_questions",
    "seed",
    "templates",
    "policies",
)

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_STATUSES = frozenset({"pass", "pending", "fail"})


class PackError(ValueError):
    """A pack file is missing, unreadable, or not shaped like a pack."""


def _fail(source: str, where: str, problem: str) -> None:
    raise PackError(f"pack {source}: {where}: {problem}")


def _need_str(data: dict, key: str, source: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        _fail(source, where, f"{key!r} must be a non-empty string")
    return value


def _need_list(data: dict, key: str, source: str, where: str) -> list:
    value = data.get(key)
    if not isinstance(value, list):
        _fail(source, where, f"{key!r} must be a list")
    return value


def _need_dict(data: dict, key: str, source: str, where: str) -> dict:
    value = data.get(key)
    if not isinstance(value, dict):
        _fail(source, where, f"{key!r} must be an object")
    return value


def _check_seed(data: dict, source: str) -> None:
    """The seed data a pack plants: categories, lists, demo products, lots, tables."""
    seed = data["seed"]
    categories = seed.get("categories")
    if categories is not None:
        if not isinstance(categories, dict) or not categories:
            _fail(source, "seed.categories", "must be a non-empty object")
        for branch, children in categories.items():
            if (
                not isinstance(children, list)
                or not children
                or not all(isinstance(c, str) and c.strip() for c in children)
            ):
                _fail(source, "seed.categories", f"branch {branch!r} needs non-empty string names")
    for key in ("size_sets",):
        sets = seed.get(key)
        if sets is not None:
            if not isinstance(sets, dict) or not sets:
                _fail(source, f"seed.{key}", "must be a non-empty object")
            for name, sizes in sets.items():
                if (
                    not isinstance(sizes, list)
                    or not sizes
                    or not all(isinstance(s, str) and s.strip() for s in sizes)
                ):
                    _fail(source, f"seed.{key}", f"set {name!r} needs non-empty string sizes")
    colours = seed.get("colours")
    if colours is not None:
        if not isinstance(colours, list) or not colours:
            _fail(source, "seed.colours", "must be a non-empty list")
        for colour in colours:
            if not isinstance(colour, dict) or not colour.get("name"):
                _fail(source, "seed.colours", "each colour needs a name")
            hex_value = colour.get("hex")
            if hex_value is not None and (
                not isinstance(hex_value, str) or not _HEX.match(hex_value)
            ):
                _fail(source, "seed.colours", f"colour {colour.get('name')!r} has a bad hex")
    charts = seed.get("size_charts")
    if charts is not None:
        if not isinstance(charts, list):
            _fail(source, "seed.size_charts", "must be a list")
        for chart in charts:
            if not isinstance(chart, dict) or not chart.get("name"):
                _fail(source, "seed.size_charts", "each chart needs a name")
            for row in chart.get("rows", []):
                if not isinstance(row, dict) or not row.get("size"):
                    _fail(source, "seed.size_charts", "each row needs a size")
                if not isinstance(row.get("measures", {}), dict):
                    _fail(source, "seed.size_charts", "each row needs a measures object")
    products = seed.get("products")
    if products is not None:
        if not isinstance(products, list):
            _fail(source, "seed.products", "must be a list")
        for product in products:
            if not isinstance(product, dict) or not product.get("title") or not product.get("slug"):
                _fail(source, "seed.products", "each product needs a title and a slug")
            variants = product.get("variants")
            if not isinstance(variants, list) or not variants:
                _fail(source, "seed.products", f"product {product.get('slug')!r} needs variants")
            for variant in variants:
                if not isinstance(variant, dict):
                    _fail(source, "seed.products", "each variant must be an object")
                try:
                    price = Decimal(str(variant.get("price")))
                except (InvalidOperation, ValueError, TypeError):
                    _fail(
                        source,
                        "seed.products",
                        f"variant of {product.get('slug')!r} has no decimal price",
                    )
                if price <= 0:
                    _fail(
                        source,
                        "seed.products",
                        f"variant of {product.get('slug')!r} has no positive price",
                    )
                stock = variant.get("stock")
                if stock is not None and (
                    not isinstance(stock, int) or isinstance(stock, bool) or stock < 0
                ):
                    _fail(
                        source,
                        "seed.products",
                        f"variant of {product.get('slug')!r} has a bad stock",
                    )
            # A size×colour product is built by the matrix in one call at one price, so its
            # variants must agree on the price; a unit product prices each unit separately.
            if variants and "size" in variants[0]:
                if len({str(v.get("price")) for v in variants}) != 1:
                    _fail(
                        source,
                        "seed.products",
                        f"product {product.get('slug')!r}: a size×colour product "
                        "needs one price for all its variants",
                    )
    lots = seed.get("lots")
    if lots is not None:
        if not isinstance(lots, list):
            _fail(source, "seed.lots", "must be a list")
        for lot in lots:
            if not isinstance(lot, dict) or not lot.get("lot_code") or not lot.get("product_slug"):
                _fail(source, "seed.lots", "each lot needs a lot_code and a product_slug")
            expires = lot.get("expires_at")
            if not isinstance(expires, str):
                _fail(source, "seed.lots", f"lot {lot.get('lot_code')!r} needs an expires_at date")
            try:
                from datetime import date

                date.fromisoformat(expires)
            except ValueError:
                _fail(source, "seed.lots", f"lot {lot.get('lot_code')!r} has a bad expires_at date")
    tables = seed.get("tables")
    if tables is not None:
        if not isinstance(tables, list) or not tables:
            _fail(source, "seed.tables", "must be a non-empty list")
        for table in tables:
            if not isinstance(table, dict) or not table.get("id") or not table.get("name"):
                _fail(source, "seed.tables", "each table needs an id and a name")
            seats = table.get("seats")
            if not isinstance(seats, int) or isinstance(seats, bool) or seats < 1:
                _fail(source, "seed.tables", f"table {table.get('id')!r} needs seats >= 1")

    # A product's category must name exactly one category in the pack's own tree, or name
    # its branch as well: the clothing tree has "بناطيل" under both "رجالي" and "نسائي",
    # so a bare "بناطيل" is ambiguous and must fail here, at load time, instead of
    # crashing the plant with MultipleResultsFound. A category the tree never names is
    # left alone — the planter leaves that product unlinked, the way it always has.
    by_name: dict[str, set[str | None]] = {}
    for branch, children in (seed.get("categories") or {}).items():
        by_name.setdefault(branch, set()).add(None)
        for child in children:
            by_name.setdefault(child, set()).add(branch)
    for product in seed.get("products") or []:
        category = product.get("category")
        if not category:
            continue
        parents = by_name.get(category)
        if parents is None:
            continue
        parent = product.get("category_parent")
        if len(parents) > 1 and not parent:
            _fail(
                source,
                "seed.products",
                f"product {product.get('slug')!r}: category {category!r} names "
                f"several branches ({sorted(p for p in parents if p)}) — "
                "name its branch in category_parent",
            )
        if parent and parent not in parents:
            _fail(
                source,
                "seed.products",
                f"product {product.get('slug')!r}: category {category!r} is not "
                f"under branch {parent!r}",
            )


def validate_pack(data: object, *, source: str) -> dict:
    """Check a parsed pack file. Returns the pack unchanged; raises ``PackError``."""
    if not isinstance(data, dict):
        _fail(source, "$", "a pack must be a JSON object")
    _need_str(data, "id", source, "$")
    _need_str(data, "name_ar", source, "$")
    _need_str(data, "tagline_ar", source, "$")
    # The one line under the card name that supports the (irreversible) choice:
    # who this app is for, in plain Arabic. Required, so a new pack cannot
    # ship a card the owner cannot tell apart from the others.
    _need_str(data, "description_ar", source, "$")
    _need_str(data, "icon", source, "$")
    colour = data.get("colour_primary")
    if not isinstance(colour, str) or not _HEX.match(colour):
        _fail(source, "$", "colour_primary must look like #RRGGBB")
    if not isinstance(data.get("live"), bool):
        _fail(source, "$", "live must be true or false")

    checklist = _need_dict(data, "launch_checklist", source, "$")
    if set(checklist) != set(CHECKLIST_ITEMS):
        _fail(source, "launch_checklist", f"must carry exactly {sorted(CHECKLIST_ITEMS)}")
    for item in CHECKLIST_ITEMS:
        entry = checklist[item]
        if not isinstance(entry, dict):
            _fail(source, f"launch_checklist.{item}", "must be an object")
        if entry.get("status") not in _STATUSES:
            _fail(source, f"launch_checklist.{item}", "status must be pass, pending or fail")
        if not isinstance(entry.get("note"), str) or not entry["note"].strip():
            _fail(source, f"launch_checklist.{item}", "needs a note saying why")

    # A coming-soon-only pack (shoes) carries identity + checklist + a note, and
    # deliberately no model, seed or preset: building those on inference is the
    # mistake the design forbids.
    if "preset_name" not in data:
        return data

    for key in FULL_PACK_KEYS:
        if key not in data:
            _fail(source, "$", f"a full pack needs {key!r}")
    _need_str(data, "preset_name", source, "$")
    _need_str(data, "preset_label_ar", source, "$")
    _need_str(data, "preset_label_en", source, "$")
    preset_keys = _need_dict(data, "preset_keys", source, "$")
    if not preset_keys:
        _fail(source, "preset_keys", "must not be empty")
    for key, value in preset_keys.items():
        if not isinstance(key, str) or not key.strip():
            _fail(source, "preset_keys", "keys must be non-empty strings")
        if not isinstance(value, (str, bool, int, float, type(None))):
            _fail(source, "preset_keys", f"{key!r} must be a plain setting value")

    on = _need_list(data, "capabilities_on", source, "$")
    allowed = _need_list(data, "capabilities_allowed", source, "$")
    if not all(isinstance(n, str) and n.strip() for n in on + allowed):
        _fail(source, "capabilities_*", "capability names must be non-empty strings")
    if not set(on) <= set(allowed):
        _fail(source, "capabilities_on", "a capability that starts on must also be allowed")

    dashboard = _need_dict(data, "dashboard", source, "$")
    widgets = _need_list(dashboard, "widgets", source, "dashboard")
    if not widgets:
        _fail(source, "dashboard.widgets", "must not be empty")
    widget_ids = set()
    for widget in widgets:
        if not isinstance(widget, dict) or not widget.get("id") or not widget.get("title_ar"):
            _fail(source, "dashboard.widgets", "each widget needs an id and a title_ar")
        widget_ids.add(widget["id"])
    first_metrics = dashboard.get("first_metrics", [])
    if not isinstance(first_metrics, list) or not set(first_metrics) <= widget_ids:
        _fail(source, "dashboard.first_metrics", "must name widgets from this pack")

    tree = _need_dict(data, "settings_tree", source, "$")
    pages = _need_list(tree, "vertical_pages", source, "settings_tree")
    for page in pages:
        if not isinstance(page, dict):
            _fail(source, "settings_tree.vertical_pages", "each page must be an object")
        for field in ("id", "title_ar", "section", "section_ar"):
            if not page.get(field):
                _fail(source, "settings_tree.vertical_pages", f"each page needs {field!r}")

    _need_dict(data, "product_model", source, "$")
    _need_dict(data, "stock_rules", source, "$")
    questions = _need_list(data, "setup_questions", source, "$")
    if not questions:
        _fail(source, "setup_questions", "must not be empty")
    for question in questions:
        if not isinstance(question, dict):
            _fail(source, "setup_questions", "each question must be an object")
        for field in ("id", "question_ar", "step", "kind"):
            if not question.get(field):
                _fail(source, "setup_questions", f"each question needs {field!r}")
        minutes = question.get("estimate_minutes")
        if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 1:
            _fail(
                source,
                "setup_questions",
                f"question {question.get('id')!r} needs estimate_minutes >= 1",
            )

    _need_dict(data, "seed", source, "$")
    _check_seed(data, source)

    templates = _need_dict(data, "templates", source, "$")
    _need_dict(templates, "notifications", source, "templates")
    _need_dict(templates, "receipt", source, "templates")
    policies = _need_dict(data, "policies", source, "$")
    _need_str(policies, "returns_ar", source, "policies")
    return data


def load_pack(vertical: str, *, packs_dir: Path | None = None) -> dict:
    """Read and validate one pack file. ``vertical`` is the file stem (``apparel``)."""
    directory = packs_dir or PACKS_DIR
    path = directory / f"{vertical}.json"
    if not path.is_file():
        raise PackError(f"no pack file for vertical {vertical!r} ({path})")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PackError(f"pack {path}: cannot be read as JSON: {exc}") from exc
    pack = validate_pack(data, source=str(path))
    if pack["id"] != vertical:
        raise PackError(f"pack {path}: id is {pack['id']!r}, not {vertical!r}")
    return pack


def list_packs(*, packs_dir: Path | None = None) -> list[dict]:
    """Every pack file in the directory, validated, sorted by id."""
    directory = packs_dir or PACKS_DIR
    packs = [load_pack(path.stem, packs_dir=directory) for path in sorted(directory.glob("*.json"))]
    return sorted(packs, key=lambda p: p["id"])


def checklist_passes(pack: dict) -> bool:
    """All six launch-checklist items pass."""
    return all(pack["launch_checklist"][item]["status"] == "pass" for item in CHECKLIST_ITEMS)


def is_available(pack: dict) -> bool:
    """On the choice cards when it is the live vertical or its checklist is all green."""
    return bool(pack.get("live")) or checklist_passes(pack)


def vertical_cards(*, packs_dir: Path | None = None) -> list[dict]:
    """The choice cards at signup, in exactly the shape the frontend builds against.

    Available verticals first (the one a new shop can actually choose), then the
    coming-soon ones, each group alphabetical by id so the order never depends
    on the filesystem.
    """
    cards = [
        {
            "id": pack["id"],
            "name_ar": pack["name_ar"],
            "tagline_ar": pack["tagline_ar"],
            "description_ar": pack["description_ar"],
            # English card copy (deep-audit A09): the signup wizard in
            # English must not fall back to Arabic card names.
            "name_en": pack.get("name_en") or pack["name_ar"],
            "tagline_en": pack.get("tagline_en") or pack["tagline_ar"],
            "description_en": pack.get("description_en") or pack["description_ar"],
            "icon": pack["icon"],
            "colour_primary": pack["colour_primary"],
            "available": is_available(pack),
            "coming_soon": not is_available(pack),
        }
        for pack in list_packs(packs_dir=packs_dir)
    ]
    return sorted(cards, key=lambda c: (not c["available"], c["id"]))


def failing_checklist_items(pack: dict) -> list[str]:
    """The checklist items that keep this pack off the choice cards."""
    return [item for item in CHECKLIST_ITEMS if pack["launch_checklist"][item]["status"] != "pass"]

"""Every settings section an application declares must be a page the shop can open.

The shell answers `/applications/shell` with section slugs taken from
`platform/applications/manifests.py`, and the shop's settings index joins them with
`frontend/src/components/settings/settingsManifest.js`. Two vocabularies drifted apart once
already: the manifest said `business`, `products` and `receipts` while the section table knows
`store`, `catalog` and `pos`, so every row on the shop's settings screen had no label and its
link pointed at `/settings/`. This test reads both files and refuses any section that does not
exist on the other side.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFESTS = ROOT / "backend" / "app" / "platform" / "applications" / "manifests.py"
SECTIONS_JS = ROOT / "frontend" / "src" / "components" / "settings" / "settingsManifest.js"


def _declared_sections() -> dict[str, tuple[str, ...]]:
    source = MANIFESTS.read_text(encoding="utf-8")
    found: dict[str, tuple[str, ...]] = {}
    for block in source.split("ApplicationManifest(")[1:]:
        key = re.search(r'key="([^"]+)"', block)
        sections = re.search(r"settings_sections=\(([^)]*)\)", block)
        if not key or not sections:
            continue
        found[key.group(1)] = tuple(re.findall(r'"([^"]+)"', sections.group(1)))
    return found


def _frontend_slugs() -> set[str]:
    source = SECTIONS_JS.read_text(encoding="utf-8")
    return set(re.findall(r'^\s*slug:\s*"([a-z0-9-]+)"', source, re.MULTILINE))


def test_every_application_section_has_a_frontend_page():
    slugs = _frontend_slugs()
    assert "catalog" in slugs and "pos" in slugs, "section table not read — wrong path?"

    missing = {
        application: [section for section in sections if section not in slugs]
        for application, sections in _declared_sections().items()
    }
    missing = {key: value for key, value in missing.items() if value}

    assert not missing, (
        "these application settings sections have no page in settingsManifest.js, so the shop's "
        f"settings index would render a row with no label and a dead link: {missing}"
    )


def test_no_application_declares_a_section_twice():
    for application, sections in _declared_sections().items():
        assert len(sections) == len(set(sections)), f"{application} repeats a settings section"

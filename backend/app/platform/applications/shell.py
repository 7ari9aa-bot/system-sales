"""The shell of a sector application: the modules and screens a workspace may see.

Two questions meet here. The database answers "what did this workspace buy", and
the release answers "what does this application contain". The interface needs
both at once, because a menu item that opens a refusal teaches the owner nothing:
the module whose commercial application is not allowed is left out instead.

Pure and synchronous on purpose. The caller supplies the allowed set, so the
shell can be tested without a database and the gate stays the single place that
decides access.
"""

from __future__ import annotations

import importlib
from typing import Any

from app.platform.applications.manifests import REGISTRY

#: Sector application key -> the module that declares its manifest.
#:
#: A second sector adds one line here and its own manifest; nothing in the
#: platform learns the names of a sector's modules.
SECTOR_MANIFESTS: dict[str, str] = {"apparel": "app.applications.apparel.manifest"}


def _sector_manifest(application_key: str) -> Any | None:
    """The sector's manifest module, or None for a key this release does not ship."""
    path = SECTOR_MANIFESTS.get(application_key)
    if path is None:
        return None
    return getattr(importlib.import_module(path), "APP_MANIFEST", None)


def _routes(manifest: Any) -> tuple[Any, ...]:
    """The sector's declared screens; an unshipped registry is an empty shell."""
    registry = getattr(manifest, "routes_registry", None)
    if not registry:
        return ()
    try:
        module = importlib.import_module(registry)
    except ModuleNotFoundError:  # pragma: no cover - a release would ship it
        return ()
    return tuple(getattr(module, "ROUTES", ()))


def _screen_allowed(
    application_key: str,
    permission: str | None,
    codes: frozenset[str] | set[str] | None,
) -> bool:
    """Whether the caller may open a screen. No declared code, or no codes at all, means yes.

    The rule belongs to the application, which may bridge platform-era codes to its own; it
    registers that answer in ``sector_registry``. Comparing strings here would refuse a member the
    guard would let through, which is how a menu goes empty while the API keeps answering.
    """
    if permission is None or codes is None:
        return True
    from app.core import sector_registry

    return sector_registry.satisfies(application_key, permission, codes)


def build_shell(
    application_key: str,
    *,
    allowed_applications: frozenset[str] | set[str],
    permission_codes: frozenset[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Modules and screens of ``application_key``, minus what was not bought."""
    manifest = _sector_manifest(application_key)
    if manifest is None:
        return {
            "application": application_key,
            "title_ar": None,
            "title_en": None,
            "entrypoint": None,
            "modules": [],
            "settings_sections": [],
        }

    routes = _routes(manifest)
    modules: list[dict[str, Any]] = []
    for module in manifest.modules:
        if module.application not in allowed_applications:
            continue
        modules.append(
            {
                "key": module.key,
                "title_ar": module.title_ar,
                "title_en": module.title_en,
                "application": module.application,
                "application_title_ar": REGISTRY[module.application].title_ar
                if module.application in REGISTRY
                else None,
                "settings_domains": list(module.settings_domains),
                "routes": [
                    {
                        "path": route.path,
                        "title_ar": route.title_ar,
                        "legacy_path": route.legacy_path,
                        # The code the server already enforces on this screen's API, so the
                        # menu can hide what would only answer 403.
                        "permission": getattr(route, "permission", None),
                        # One decision, made where the code is enforced: the screen is open
                        # when the caller holds its code. `None` codes mean "not known here",
                        # and an unknown grant never closes a screen.
                        "allowed": _screen_allowed(
                            application_key, getattr(route, "permission", None), permission_codes
                        ),
                    }
                    for route in routes
                    if route.module == module.key
                ],
            }
        )

    sections = sorted(
        {
            section
            for key in allowed_applications
            if key in REGISTRY
            for section in REGISTRY[key].settings_sections
        }
    )

    return {
        "application": application_key,
        "title_ar": manifest.title_ar,
        "title_en": manifest.title_en,
        "entrypoint": manifest.entrypoint,
        "modules": modules,
        "settings_sections": sections,
    }

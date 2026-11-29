"""What a module may do when a workspace is born.

A workspace with no ``WorkspaceAppInstallation`` row is unlicensed as far as the
application gate is concerned, and the gate refuses it - correctly, because a
workspace must not run an application it never installed. But the row is created
by the applications layer, and the workspace itself is created here in identity,
which may not import that layer. Core owns the seam: modules hand their work in
through this registry and identity calls it, exactly as ``activity_setup`` does
for setup completion.

Without this, a shop that skipped the setup dialog - or that signed up and went
straight to a screen - kept a workspace with zero installation rows, so every
gated route answered 403 ``workspace_not_configured`` and the shop could never
recover: the screen that would have installed the application was itself gated.
The live-api end-to-end registration test is what caught it.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

WorkspaceCreatedHook = Callable[..., Awaitable[Any]]

_hooks: list[WorkspaceCreatedHook] = []


def register_workspace_created_hook(hook: WorkspaceCreatedHook) -> None:
    """Let a module act when a workspace is created. Idempotent by identity."""
    if hook not in _hooks:
        _hooks.append(hook)


async def workspace_created(session: Any, *, tenant_id: uuid.UUID, workspace_id: uuid.UUID) -> None:
    """Run every registered hook for a freshly created workspace, in registration order."""
    for hook in _hooks:
        await hook(session, tenant_id=tenant_id, workspace_id=workspace_id)


# --- the licence arrives after the workspace does -------------------------
#
# Registration creates the workspace first and sells the plan a moment later: the
# trial subscription, and the plan's inclusions, are written further down the same
# seeding function. So the hook above runs when `entitled()` is still empty and
# installs nothing, and the shop ends up with a workspace and no licence rows -
# `workspace_not_configured` on every gated route again, this time with a paid
# subscription behind it. This second seam is the moment the licence exists, and
# the applications layer registers what to do about it.

LicenceGrantedHook = Callable[..., Awaitable[Any]]

_licence_hooks: list[LicenceGrantedHook] = []


def register_licence_granted_hook(hook: LicenceGrantedHook) -> None:
    """Let a module act once a tenant has a live subscription. Idempotent by identity."""
    if hook not in _licence_hooks:
        _licence_hooks.append(hook)


async def licence_granted(session: Any, *, tenant_id: uuid.UUID) -> None:
    """Run every registered licence hook, in registration order."""
    for hook in _licence_hooks:
        await hook(session, tenant_id=tenant_id)

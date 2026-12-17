"""Shared guards for the security matrices.

The app gate is not the subject of these files: they measure who may call what.
A fabricated tenant has no lifecycle row, so the gate would answer
tenant_not_operational to every role and each deny assertion would pass for the
wrong reason while every allow assertion failed. It says yes here once for the
whole package instead of inside one file, which is how the sibling matrix kept
failing after the first file was fixed.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _the_application_gate_says_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the fabricated tenant the workspace a real one has.

    ``workspace_gate`` reads the account's lifecycle and the subscription on the
    request session before the role gate runs. This suite's session is inert and
    its tenant id exists only in memory, so the gate read "tenant_not_operational"
    and answered 403 to every role — including owners — which made the deny
    assertions pass for the wrong reason and the allow assertions fail. The gate
    has its own tests (``test_application_gate_db.py``); here it must say yes so
    the only thing under measurement is the permission check.
    """

    from app.modules.applications.access import AccessFacts
    from app.modules.applications.manifests import REGISTRY

    keys = frozenset(REGISTRY)
    capabilities = frozenset(
        capability
        for manifest in REGISTRY.values()
        for capability in manifest.requires_capabilities
    )

    async def _facts(  # noqa: ANN001
        session, *, tenant_id, workspace_id=None, application_key, lifecycle_state=None
    ):
        return AccessFacts(
            application_key=application_key,
            entitled_applications=keys,
            installation_states={key: "active" for key in keys},
            enabled_capabilities=capabilities,
        )

    monkeypatch.setattr("app.modules.applications.dependencies.gather_facts", _facts)

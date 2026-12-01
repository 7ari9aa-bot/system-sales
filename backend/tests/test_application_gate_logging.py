"""What the gate leaves behind when it says no.

``PermissionDeniedError`` carries the reason to the caller, where it is
deliberately flattened: a stranger must not learn which gate closed. That makes
the log line the only record of the decision, so it has to exist, name the
application and the workspace, and stay quiet when the answer is yes.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts

LOG = "app.modules.applications.dependencies"


def _ctx() -> SimpleNamespace:
    return SimpleNamespace(
        session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4()
    )


async def _facts(monkeypatch: pytest.MonkeyPatch, facts: AccessFacts) -> SimpleNamespace:
    async def _gather(*_args, **_kwargs):
        return facts

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    return _ctx()


async def test_a_denial_is_recorded_with_its_reason(monkeypatch, caplog) -> None:
    ctx = await _facts(
        monkeypatch,
        AccessFacts(
            application_key="retail.purchasing",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        ),
    )
    with caplog.at_level("INFO", logger=LOG), pytest.raises(PermissionDeniedError):
        await dependencies.workspace_gate("retail.purchasing", ctx)
    denials = [r for r in caplog.records if "denied" in r.getMessage()]
    assert len(denials) == 1
    assert denials[0].application_key == "retail.purchasing"
    assert denials[0].workspace_id == str(ctx.workspace_id)
    assert denials[0].reason and denials[0].reason != "denied"


async def test_an_allowed_request_is_not_logged_as_a_denial(monkeypatch, caplog) -> None:
    ctx = await _facts(
        monkeypatch,
        AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        ),
    )
    with caplog.at_level("INFO", logger=LOG):
        await dependencies.workspace_gate("retail.core", ctx)
    assert not [r for r in caplog.records if "denied" in r.getMessage()]

"""The repository must fill every fact the gate judges.

The gate claimed to check "account operational" and "workspace active" from the
start, but ``AccessFacts`` defaults both to True and the repository never
overwrote them, so in production those two gates could not close. These tests pin
the reads, and pin that a missing row is False rather than "no restriction".
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.applications import repository


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _Session:
    """Answers each statement with the next canned scalar."""

    def __init__(self, *values):
        self._values = list(values)

    async def execute(self, statement):  # noqa: ANN001, ARG002
        return _Result(self._values.pop(0))


@pytest.mark.asyncio
async def test_a_suspended_account_is_not_operational() -> None:
    suspended = await repository.tenant_operational(_Session("suspended"), tenant_id=uuid.uuid4())
    assert suspended is False


@pytest.mark.asyncio
async def test_an_active_account_is_operational() -> None:
    assert await repository.tenant_operational(_Session("active"), tenant_id=uuid.uuid4()) is True


@pytest.mark.asyncio
async def test_a_missing_account_does_not_read_as_no_restriction() -> None:
    assert await repository.tenant_operational(_Session(None), tenant_id=uuid.uuid4()) is False


@pytest.mark.asyncio
async def test_an_inactive_workspace_is_not_active() -> None:
    session = _Session(False)
    assert (
        await repository.workspace_active(
            session, tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4()
        )
        is False
    )


@pytest.mark.asyncio
async def test_a_workspace_from_another_account_does_not_count() -> None:
    # The query filters on tenant_id, so a foreign id comes back as no row.
    session = _Session(None)
    assert (
        await repository.workspace_active(
            session, tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4()
        )
        is False
    )


@pytest.mark.asyncio
async def test_gather_facts_carries_the_account_and_workspace_state(monkeypatch) -> None:
    async def _installed(session, *, workspace_id):  # noqa: ANN001, ARG001
        return {"retail.core": "active"}

    async def _entitled(session, *, tenant_id, workspace_id):  # noqa: ANN001, ARG001
        return frozenset({"retail.core"})

    async def _profile(session, *, tenant_id, workspace_id):  # noqa: ANN001, ARG001
        return ("apparel", frozenset({"variant_matrix"}))

    monkeypatch.setattr(repository, "installed", _installed)
    monkeypatch.setattr(repository, "entitled", _entitled)
    monkeypatch.setattr(repository, "shop_profile", _profile)

    facts = await repository.gather_facts(
        _Session("suspended", True),
        tenant_id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        application_key="retail.core",
    )
    assert facts.tenant_operational is False
    assert facts.workspace_active is True


def test_the_gate_and_the_billing_service_share_one_live_state_list() -> None:
    """A state that grants access must be listed once, not once per reader.

    The tuple was copied into the gate and into two queries in the subscription
    service. Adding a state in one place would have granted access there and not
    in the other, silently, which is exactly the kind of drift a gate cannot
    afford.
    """
    from app.modules.billing.models import LIVE_SUBSCRIPTION_STATUSES

    assert repository.LIVE is LIVE_SUBSCRIPTION_STATUSES


def test_no_module_hardcodes_the_live_state_tuple_again() -> None:
    """Guard against a third copy of the tuple appearing later.

    Matches the literal list itself, not the word: a trial row is created with
    ``status="trialing"`` and the expiry job compares against that one state, and
    neither is a second definition of which states grant access.
    """
    import pathlib
    import re

    literal = re.compile(r"""["']trialing["']\s*,\s*["']active["']""")
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    owner = "app/modules/billing/models.py"
    offenders = [
        str(path.relative_to(root.parent))
        for path in root.rglob("*.py")
        if literal.search(path.read_text()) and str(path.relative_to(root.parent)) != owner
    ]
    assert offenders == [], f"the live-state tuple was copied into {offenders}"


class _Recording:
    """Captures the SQL it is asked to run, so a test can read the scope."""

    def __init__(self, *values):
        self.statements: list[str] = []
        self.bound: list[list[object]] = []
        self._values = list(values)

    async def execute(self, statement):  # noqa: ANN001
        self.statements.append(str(statement.compile(compile_kwargs={"literal_binds": True})))
        self.bound.append(list(statement.compile().params.values()))
        return _Rows(self._values.pop(0) if self._values else [])


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def scalars(self):
        return self

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


@pytest.mark.asyncio
async def test_a_subscription_pinned_to_another_business_does_not_count() -> None:
    """Shop B must not inherit the plan sold to shop A in the same account."""
    workspace = uuid.uuid4()
    session = _Recording([])
    assert (
        await repository.entitled(session, tenant_id=uuid.uuid4(), workspace_id=workspace)
        == frozenset()
    )
    assert session.statements, "no query ran"
    sql = session.statements[0]
    assert "subscriptions.workspace_id" in sql, "the subscription read is not workspace-scoped"
    assert workspace in session.bound[0], "the current workspace is not in the scope"


@pytest.mark.asyncio
async def test_an_account_wide_subscription_covers_every_business() -> None:
    """A subscription with no workspace is the whole account's, as it always was."""
    session = _Recording([])
    await repository.entitled(session, tenant_id=uuid.uuid4(), workspace_id=None)
    assert "subscriptions.workspace_id" not in session.statements[0]


@pytest.mark.asyncio
async def test_gather_facts_carries_the_trade_and_the_switches(monkeypatch) -> None:
    """The vertical and the capabilities must reach the gate, not stay at their defaults.

    Left empty, two gates in ``decide_access`` could never close: an application for one
    trade was offered to every trade, and an application that needs a capability was
    refused to the shop that had switched it on.
    """

    async def _installed(session, *, workspace_id):  # noqa: ANN001, ARG001
        return {"retail.core": "active"}

    async def _entitled(session, *, tenant_id, workspace_id):  # noqa: ANN001, ARG001
        return frozenset({"retail.core"})

    async def _profile(session, *, tenant_id, workspace_id):  # noqa: ANN001, ARG001
        return ("pharmacy", frozenset({"lot_expiry"}))

    monkeypatch.setattr(repository, "installed", _installed)
    monkeypatch.setattr(repository, "entitled", _entitled)
    monkeypatch.setattr(repository, "shop_profile", _profile)

    facts = await repository.gather_facts(
        _Session("active", True),
        tenant_id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        application_key="retail.core",
    )
    assert facts.industry == "pharmacy"
    assert facts.enabled_capabilities == frozenset({"lot_expiry"})


@pytest.mark.asyncio
async def test_only_a_switch_that_is_really_on_counts(monkeypatch) -> None:
    """A capability row that is off, or not a boolean, must not read as enabled."""

    async def _shop_capabilities(session, tenant_id, *, workspace_id=None):  # noqa: ANN001, ARG001
        return {
            "vertical": "apparel",
            "capabilities": {"variant_matrix": True, "lot_expiry": False, "modifiers": "yes"},
        }

    from app.modules.settings import capabilities as settings_capabilities

    monkeypatch.setattr(settings_capabilities, "shop_capabilities", _shop_capabilities)
    vertical, enabled = await repository.shop_profile(
        _Session(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4()
    )
    assert vertical == "apparel"
    assert enabled == frozenset({"variant_matrix"})


@pytest.mark.asyncio
async def test_an_unknown_trade_does_not_invent_one(monkeypatch) -> None:
    """A missing vertical stays None so the industry gate is skipped, not guessed."""

    async def _shop_capabilities(session, tenant_id, *, workspace_id=None):  # noqa: ANN001, ARG001
        return {"vertical": "", "capabilities": {}}

    from app.modules.settings import capabilities as settings_capabilities

    monkeypatch.setattr(settings_capabilities, "shop_capabilities", _shop_capabilities)
    vertical, enabled = await repository.shop_profile(
        _Session(), tenant_id=uuid.uuid4(), workspace_id=None
    )
    assert vertical is None
    assert enabled == frozenset()


def test_the_capability_gate_opens_for_the_shop_that_switched_it_on() -> None:
    """End to end on the decision: same application, two trades, different answer."""
    from app.modules.applications.access import AccessFacts, decide_access

    base = {
        "application_key": "retail.inventory_advanced",
        "entitled_applications": frozenset(
            {"retail.core", "retail.warehouse", "retail.inventory_advanced"}
        ),
        "installation_states": {
            "retail.core": "active",
            "retail.warehouse": "active",
            "retail.inventory_advanced": "active",
        },
    }
    pharmacy = decide_access(AccessFacts(**base, enabled_capabilities=frozenset({"lot_expiry"})))
    clothes = decide_access(AccessFacts(**base, enabled_capabilities=frozenset({"variant_matrix"})))

    assert pharmacy.allowed is True, pharmacy.reason
    assert clothes.reason == "capability_missing:lot_expiry"

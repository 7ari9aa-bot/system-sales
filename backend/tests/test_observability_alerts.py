"""Frontend crash telemetry must alert the operator, not sit in a table."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.modules.platform.services.telemetry import record_visitor_event


def _body(event_type="error"):
    return SimpleNamespace(
        event_type=event_type,
        visitor_id="visitor123",
        session_id="session123",
        path="/cashier/sales",
        url=None,
        referrer=None,
        element="t is not a function",
        status_code=None,
        duration_ms=None,
        metadata={"kind": "render"},
    )


@pytest.mark.asyncio
async def test_error_event_fires_operator_alert():
    session = MagicMock()
    session.execute = AsyncMock()
    with patch("app.core.ops_alerts.fire_and_forget") as alert:
        await record_visitor_event(session, _body(), ip=None, user_agent=None)
    alert.assert_called_once()
    assert "render" in alert.call_args[0][0]
    assert alert.call_args[0][1] == "/cashier/sales"


@pytest.mark.asyncio
async def test_expected_auth_401_does_not_alert():
    session = MagicMock()
    session.execute = AsyncMock()
    body = _body()
    body.path = "/dashboard"
    body.element = "login required"
    body.status_code = 401
    body.metadata = {"kind": "api"}
    with patch("app.core.ops_alerts.fire_and_forget") as alert:
        await record_visitor_event(session, body, ip=None, user_agent=None)
    alert.assert_not_called()


@pytest.mark.asyncio
async def test_page_view_does_not_alert():
    session = MagicMock()
    session.execute = AsyncMock()
    with patch("app.core.ops_alerts.fire_and_forget") as alert:
        await record_visitor_event(session, _body("page_view"), ip=None, user_agent=None)
    alert.assert_not_called()

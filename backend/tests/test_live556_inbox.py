import asyncio
import uuid

import pytest

from app.core.errors import ConflictError, ValidationError
from app.modules.conversations.routers.facebook_pages import _require_post_control_scope
from app.modules.conversations.routers.inbox import StartConversationRequest, start_conversation


class _Ctx:
    session = None
    tenant_id = uuid.uuid4()


def test_start_refuses_channels_that_cannot_initiate():
    for channel in ("instagram", "messenger", "telegram"):
        with pytest.raises(ValidationError):
            asyncio.run(
                start_conversation(
                    StartConversationRequest(channel=channel, phone="201012345678"), _Ctx()
                )
            )


def test_start_refuses_unusable_phone():
    with pytest.raises(ValidationError):
        asyncio.run(
            start_conversation(
                StartConversationRequest(channel="whatsapp", phone="abcdefg"), _Ctx()
            )
        )


def test_pin_gate_names_missing_scope_and_reconnect():
    with pytest.raises(ConflictError, match="pages_manage_posts"):
        _require_post_control_scope({"_connection": {"granted_scopes": ["pages_show_list"]}})
    # Granted, and manual-token (no recorded grant): Meta decides.
    _require_post_control_scope({"_connection": {"granted_scopes": ["pages_manage_posts"]}})
    _require_post_control_scope({})

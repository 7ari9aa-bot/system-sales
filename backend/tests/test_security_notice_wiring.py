"""Every security-email template must have a path that actually queues it.

Three Arabic templates sat in ``email_delivery.py`` with no caller for weeks:
the code compiled, the suite stayed green, and a sign-in from an unknown device
or a completed password change reached nobody. Nothing caught it because a
template that is never called looks exactly like one that is.

These tests fail instead: every ``send_*`` on the sender must be referenced from
somewhere in ``app/``, and the two request paths must go through the queue
rather than calling the sender directly.
"""

from __future__ import annotations

import inspect
import pathlib
import re

from app.modules.identity import security_notices
from app.modules.identity.email_delivery import ResendEmailSender

APP = pathlib.Path(__file__).resolve().parents[1] / "app"


def _all_app_source() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in APP.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def test_every_send_template_has_a_call_site() -> None:
    source = _all_app_source()
    templates = [
        name
        for name in dir(ResendEmailSender)
        if name.startswith("send_") and callable(getattr(ResendEmailSender, name))
    ]
    # The class that defines them is not a call site; everything else is.
    others = source.replace(inspect.getsource(ResendEmailSender), "", 1)
    missing = [name for name in templates if f".{name}(" not in others]
    assert not missing, f"templates with no call site: {missing}"


def test_the_two_notice_templates_are_reached_by_kind() -> None:
    from app.modules.identity.email_delivery import SecurityNoticeDelivery

    source = inspect.getsource(SecurityNoticeDelivery)
    assert ".send_new_device_alert(" in source
    assert ".send_password_changed(" in source
    assert set(SecurityNoticeDelivery._KINDS) == {"new_device", "password_changed"}


def test_sign_in_queues_the_new_device_notice_instead_of_sending_it() -> None:
    from app.modules.identity.services.auth import AuthService

    login = inspect.getsource(AuthService.login)
    helper = inspect.getsource(AuthService._queue_new_device_notice)
    assert "_queue_new_device_notice(" in login
    assert "enqueue_security_notice(" in helper
    assert "send_new_device_alert(" not in login + helper
    assert "RefreshToken.user_agent == user_agent" in helper


def test_password_change_queues_the_notice_instead_of_sending_it() -> None:
    from app.modules.identity.services.auth import AuthService

    change = inspect.getsource(AuthService.change_password)
    assert "enqueue_security_notice(" in change
    assert "PASSWORD_CHANGED" in change
    assert "send_password_changed(" not in change


def test_a_failed_enqueue_never_fails_the_sign_in() -> None:
    from app.modules.identity.services.auth import AuthService

    helper = inspect.getsource(AuthService._queue_new_device_notice)
    assert "except Exception" in helper


def test_device_label_is_short_and_single_line() -> None:
    label = security_notices.describe_device("Mozilla/5.0  (X11)\nChrome/120 " + "x" * 400)
    assert "\n" not in label
    assert len(label) <= security_notices._MAX_LABEL
    assert security_notices.describe_device(None) == ""


def test_the_when_text_reads_on_the_cairo_clock() -> None:
    from datetime import datetime, timezone

    text = security_notices.local_time_text(datetime(2026, 12, 3, 19, 30, tzinfo=timezone.utc))
    assert text == "2026-12-03 الساعة 21:30"
    assert re.match(r"^\d{4}-\d{2}-\d{2} الساعة \d{2}:\d{2}$", text)

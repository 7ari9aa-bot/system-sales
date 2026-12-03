"""The auth-email module must import, and its sweepers must point at real code.

A name in that module's import list can be missing while the whole suite stays
green, because the worker imports the module lazily inside each sweeper. That is
how `InvitationEmail` — a model for a table that was never created — shipped and
took all four auth-email queues down at once: the import failed at call time, the
scheduler logged one line per sweep, and nothing left the queue.

Importing the module here fails the suite instead, and every registered auth-email
sweeper is checked to be a coroutine function so a name cannot point at nothing.
"""

from __future__ import annotations

import inspect

from app.workers.scheduler_worker import GLOBAL_SWEEPERS


def test_the_auth_email_module_imports() -> None:
    import app.modules.identity.email_delivery  # noqa: F401


def test_every_email_sweeper_points_at_a_real_handler() -> None:
    for name in ("password_reset_email", "email_verification_email", "email_change_email"):
        assert name in GLOBAL_SWEEPERS, name
        _interval, handler = GLOBAL_SWEEPERS[name]
        assert inspect.iscoroutinefunction(handler), name


def test_no_email_model_is_named_before_it_exists() -> None:
    from app.modules.identity import models

    import app.modules.identity.email_delivery as delivery

    source = inspect.getsource(delivery)
    for model in ("PasswordResetToken", "EmailVerificationToken", "EmailChangeToken"):
        assert model in source
        assert hasattr(models, model), model


def test_every_sender_call_exists_on_the_sender() -> None:
    """The email-change queue died in production with
    ``AttributeError: 'ResendEmailSender' object has no attribute
    'send_email_change_confirm'``: the method had been written inside the
    verification queue class instead of the sender, so the sweep found a row,
    tried to send it and threw every five seconds while the suite stayed green.

    This reads the sender calls out of the module and checks each name against
    the class, so a method in the wrong class fails here instead of in the log.
    """
    import inspect
    import re
    from pathlib import Path

    from app.modules.identity.email_delivery import ResendEmailSender

    source = Path(inspect.getfile(ResendEmailSender)).read_text(encoding="utf-8")
    called = set(re.findall(r"\(sender or ResendEmailSender\(\)\)\.([a-z_]+)\(", source))
    assert called, "the scan found no sender calls to check"
    missing = sorted(name for name in called if not hasattr(ResendEmailSender, name))
    assert not missing, f"queues call methods the sender does not have: {missing}"

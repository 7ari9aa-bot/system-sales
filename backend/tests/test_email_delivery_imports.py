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

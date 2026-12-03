"""The invitation message has a queue, and the invite route puts rows in it.

Before this the template existed and nothing called it: an invitation was a row
in a table and silence in the invited person's inbox. These guards are written
against the parts a database-free test can see — the model's columns, the
worker's registration, the sweep's own filters, and the line that enqueues — so
deleting any one of them fails here instead of in production.
"""

import inspect
import pathlib

from app.modules.identity.email_delivery import InvitationEmailDelivery
from app.modules.identity.models import Invitation
from app.modules.identity.services.tenant import TenantService
from app.workers.scheduler_worker import GLOBAL_SWEEPERS

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def test_the_row_carries_what_a_retry_needs():
    columns = set(Invitation.__table__.columns.keys())
    for column in (
        "encrypted_token",
        "next_attempt_at",
        "sent_at",
        "delivery_failed_at",
        "attempts",
        "lease_expires_at",
    ):
        assert column in columns, f"invitations lost its {column} column"


def test_the_sweep_is_registered_and_runs_often():
    interval, handler = GLOBAL_SWEEPERS["invitation_email"]
    assert interval.total_seconds() <= 60
    assert handler.__name__ == "_deliver_invitation_email"


def test_the_sweep_only_takes_rows_it_can_send():
    source = inspect.getsource(InvitationEmailDelivery.run_once)
    for guard in ("sent_at.is_(None)", "delivery_failed_at.is_(None)", "next_attempt_at <= now"):
        assert guard in source, f"the invitation sweep dropped its {guard} guard"
    # An expired link is terminal: the token must not stay readable.
    assert 'encrypted_token=""' in source


def test_inviting_someone_enqueues_the_message():
    source = inspect.getsource(TenantService.invite)
    assert "encrypted_token = get_envelope_store().encrypt(raw_token)" in source
    assert "next_attempt_at = _now()" in source


def test_the_migration_adds_every_column_the_worker_reads():
    migration = (BACKEND / "migrations/versions/fe2026120303_invitation_email_queue.py").read_text(
        encoding="utf-8"
    )
    for column in ("encrypted_token", "next_attempt_at", "sent_at", "attempts", "lease_expires_at"):
        assert f'"{column}"' in migration, f"the migration does not add {column}"
    assert 'down_revision: str | None = "fe2026120302"' in migration

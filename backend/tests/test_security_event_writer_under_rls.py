"""The section 67 audit row is written by the SECURITY DEFINER function.

Production rejected every direct insert into ``security_events`` (FORCE RLS):
pre-auth rows with a NULL tenant and tenant-bound rows alike, so
``record_security_event`` logged ``security_event.write_failed`` and the trail
stayed empty. The writer now calls ``public.record_security_event``, which owns
the insert. These tests keep that route in place.
"""

from __future__ import annotations

import pathlib

SOURCE = pathlib.Path("app/modules/platform/security_events.py").read_text(encoding="utf-8")


def test_the_writer_calls_the_definer_function() -> None:
    assert "public.record_security_event(" in SOURCE


def test_the_writer_no_longer_inserts_directly() -> None:
    assert "SecurityEvent(" not in SOURCE, "a direct ORM insert is refused by FORCE RLS"
    assert "session.add(" not in SOURCE


def test_the_failure_is_still_swallowed() -> None:
    assert "security_event.write_failed" in SOURCE

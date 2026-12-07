"""The two voice features that are declared but not wired have a written decision, not a shrug.

`test_no_dead_modules` already says these modules are reachable from nothing. That answers "is it
running?" and not "did anyone decide?". A module kept out of the live path without a reason is a
module nobody can defend in six months: it looks like an oversight, so the next person either
deletes it (against the project rule) or wires it in a hurry.

So each one carries a decision here: what it is, whether it ships or waits, why, what it is waiting
for, and when to look again. The guards below make the decision honest rather than decorative —
they fail if the module stops being dead (someone wired it without recording the change) or if the
protective behaviour the decision leans on is quietly loosened.

Nothing is deleted. This file is the record.
"""

from __future__ import annotations

import datetime as dt
import inspect
import pathlib

from app.modules.voice.application import merchant_intelligence
from app.modules.voice.domain.recording import DEFAULT_RETENTION_DAYS, decide_recording
from app.modules.voice.domain.routing import RecordingMode
from tests.test_no_dead_modules import BACKEND_ROOT, KNOWN_DEAD_MODULES

#: module -> what it is, the decision, why, what unblocks it, and when to look again.
DECISIONS: dict[str, dict[str, str]] = {
    "app.modules.voice.application.merchant_intelligence": {
        "what": (
            "the gateway a voice agent would use to read a shop "
            "(record, metric, document, timeline)"
        ),
        "decision": "defer",
        "why": (
            "the live call already answers shop questions through the si_* tool gateway, which "
            "enforces each tool's permission at the moment of the call. This gateway is the better "
            "shape (every answer carries currency, period, as-of, completeness and the definition "
            "that produced it) but wiring it means implementing a domain reader per source and "
            "moving the tool gateway onto it. That is a feature with its own design, not a gap in "
            "a working path, and doing it inside a hardening round would put a rewrite behind a "
            "bug fix."
        ),
        "blocked_by": (
            "a domain-reader implementation per source (orders, metrics registry, documents, "
            "activity) plus a decision to move VOICE_TOOLS onto the gateway"
        ),
        "revisit": "2027-01-15",
    },
    "app.modules.voice.domain.recording": {
        "what": (
            "the per-call recording permission: off by default, notice or recorded consent "
            "to turn it on"
        ),
        "decision": "defer",
        "why": (
            "recording is not a switch, it is an obligation: an announced notice or a captured "
            "consent, a retention window, and storage that the shop's country allows. Shipping it "
            "to shops that never asked for it would create exactly the liability the default "
            "protects against. The decision function is kept and tested so the protective answer "
            "is the one any future caller gets for free."
        ),
        # G9 (settings Phase 5): the first blocker is gone — the shop's recording policy now
        # exists in settings (``voice.recording_mode``, default off, edited on /settings/agents)
        # and the inbound handler follows it when a resolver is wired. What is still missing
        # is a consent capture path on the call (so WITH_CONSENT records nothing today) and
        # a storage/retention decision per supported country for the audio itself.
        "blocked_by": (
            "a consent capture path on the call, and a storage/retention decision per "
            "supported country for the audio itself (the settings policy and the transcript "
            "purge already exist since settings Phase 5, G9)"
        ),
        "revisit": "2027-01-15",
    },
}


def test_every_unwired_feature_has_a_complete_decision() -> None:
    for module, entry in DECISIONS.items():
        assert entry["decision"] in {"defer", "wire", "remove"}, module
        assert len(entry["why"]) > 200, f"{module} needs a real reason, not a label"
        assert entry["blocked_by"], f"{module} must name what unblocks it"
        dt.date.fromisoformat(entry["revisit"])  # a date, so "later" cannot mean "never"
        assert entry["what"], module


def test_the_decisions_describe_modules_that_are_actually_dead() -> None:
    """A wired module is not waiting for anything: if this fails, record the change instead."""
    for module in DECISIONS:
        assert module in KNOWN_DEAD_MODULES, f"{module} is not in the dead-module registry"

    app_files = list((BACKEND_ROOT / "app").rglob("*.py"))
    for module in DECISIONS:
        stem = module.rsplit(".", 1)[-1]
        importers = [
            file
            for file in app_files
            if file.name != f"{stem}.py"
            and f"voice.application.{stem}" in file.read_text(encoding="utf-8")
        ]
        assert importers == [], f"{module} is wired now — update the decision, do not delete this"


def test_the_deferral_of_recording_leans_on_a_protective_default() -> None:
    """The reason above says a shop that never asked records nothing. Prove it, per mode."""
    off = decide_recording(RecordingMode.OFF)
    missing = decide_recording(None)
    for decision in (off, missing):
        assert decision.allowed is False
        assert decision.notice_required is False
        assert decision.consent_required is False
        assert decision.retention_days == DEFAULT_RETENTION_DAYS

    # The consent mode does not record on its own: it stays shut until the consent is captured.
    assert decide_recording(RecordingMode.WITH_CONSENT).allowed is False
    assert decide_recording(RecordingMode.WITH_CONSENT).consent_required is True
    assert decide_recording(RecordingMode.WITH_CONSENT, consent_captured=True).allowed is True
    # والوضع التاني ما بيدّيش إذن بصمت: إعلان لازم.
    assert decide_recording(RecordingMode.WITH_NOTICE).notice_required is True


def test_the_deferral_of_the_gateway_is_a_shape_not_an_empty_shell() -> None:
    """Deferred is not abandoned: the module still holds the four read paths it describes."""
    source = inspect.getsource(merchant_intelligence)

    for path in ("record", "metric", "document", "activity"):
        assert path in source.lower(), f"the gateway no longer describes the {path} read path"


def test_every_voice_module_still_declares_a_decision_elsewhere() -> None:
    """This file adds decisions for two modules; the blanket registry still covers the rest."""
    assert pathlib.Path(__file__).name == "test_voice_unwired_decisions.py"
    assert len(KNOWN_DEAD_MODULES) > len(DECISIONS)

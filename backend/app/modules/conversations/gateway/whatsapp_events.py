"""The WhatsApp webhook fields that are neither messages nor coexistence sync.

Meta delivers six more fields on the ``whatsapp_business_account`` object and
FIHRIST read none of them, so each arrived, was ACKed, and vanished:

* ``calls`` — Calling API events (connect / terminate / recording / transcript)
  and call statuses (RINGING / ACCEPTED / REJECTED).
* ``message_template_quality_update`` — a template's quality score moved.
* ``template_category_update`` — Meta reclassified a template (an impending
  change is announced ~24h ahead with ``correct_category``; the completed one
  carries ``previous_category`` -> ``new_category``). A UTILITY -> MARKETING
  move raises the price of every send with that template.
* ``phone_number_name_update`` — the display-name review decision.
* ``security`` — two-step PIN events (changed / reset requested / succeeded).
* ``user_preferences`` — a customer stopped or resumed MARKETING messages in
  WhatsApp itself. This is the opt-out the consent ledger must hear about;
  without it the next campaign walks into error 131050.

Everything here is pure — payload in, plain dicts out — and deliberately
lossy in the safe direction: values are clipped to short printable text and
the call SDP offer/answer is never carried through (it is session material,
not a fact the inbox stores).
"""

from __future__ import annotations

FIELDS = frozenset(
    {
        "calls",
        "message_template_quality_update",
        "template_category_update",
        "phone_number_name_update",
        "security",
        "user_preferences",
        "group_lifecycle_update",
        "group_participants_update",
        "group_settings_update",
        "group_status_update",
    }
)


def _short(value: object, limit: int = 200) -> str:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ""
    return "".join(ch for ch in str(value) if ch.isprintable())[:limit].strip()


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _changes(payload: dict) -> list[tuple[str, dict, str]]:
    """(field, value, entry_id) for every change this module owns, in order."""
    out: list[tuple[str, dict, str]] = []
    for entry in payload.get("entry", []) or []:
        if not isinstance(entry, dict):
            continue
        entry_id = _short(entry.get("id"), 64)
        for change in entry.get("changes", []) or []:
            if not isinstance(change, dict) or change.get("field") not in FIELDS:
                continue
            value = change.get("value")
            out.append((change["field"], value if isinstance(value, dict) else {}, entry_id))
    return out


def _phone_number_id(value: dict) -> str:
    metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
    return _short(metadata.get("phone_number_id"), 64)


def _call_events(value: dict) -> list[dict]:
    events: list[dict] = []
    for call in value.get("calls") or []:
        if not isinstance(call, dict):
            continue
        direction = _short(call.get("direction"), 32).upper()
        # The customer is the far side: `from` on a user-initiated call, `to`
        # on a business-initiated one. Either may be absent for a username
        # customer, whose BSUID rides in from_user_id / to_user_id.
        if direction == "BUSINESS_INITIATED":
            phone, bsuid = _short(call.get("to"), 32), _short(call.get("to_user_id"), 160)
        else:
            phone, bsuid = _short(call.get("from"), 32), _short(call.get("from_user_id"), 160)
            bsuid = bsuid or _short(call.get("to_user_id"), 160)
        events.append(
            {
                "kind": "call",
                "call_id": _short(call.get("id"), 255),
                "event": _short(call.get("event"), 64),
                "direction": direction or None,
                "status": _short(call.get("status"), 32) or None,
                "customer_ref": phone or bsuid or None,
                "identity_type": "phone" if phone else ("bsuid" if bsuid else None),
                "bsuid": bsuid or None,
                "duration": _int_or_none(call.get("duration")),
                "timestamp": _int_or_none(call.get("timestamp")),
                "phone_number_id": _phone_number_id(value),
                # SDP is session material: ingest keeps it in Redis for 90s
                # so the inbox can answer, never in Postgres.
                "sdp": (
                    (call.get("session") or {}).get("sdp")
                    if isinstance(call.get("session"), dict)
                    else None
                ),
                "sdp_type": _short((call.get("session") or {}).get("sdp_type"), 16) or None
                if isinstance(call.get("session"), dict)
                else None,
                # Recording/transcript availability names a media id (kept ~7
                # days at Meta); the id is recorded, the bytes are not fetched
                # here — answering/recording is the Calling batch, not ingest.
                "recording_media_id": _short(
                    (call.get("call_recording") or {}).get("media_id")
                    if isinstance(call.get("call_recording"), dict)
                    else call.get("recording_media_id"),
                    64,
                )
                or None,
                "transcript_media_id": _short(
                    (call.get("call_transcript") or {}).get("media_id")
                    if isinstance(call.get("call_transcript"), dict)
                    else call.get("transcript_media_id"),
                    64,
                )
                or None,
            }
        )
    for status in value.get("statuses") or []:
        if not isinstance(status, dict):
            continue
        events.append(
            {
                "kind": "call_status",
                "call_id": _short(status.get("id"), 255),
                "event": "status",
                "direction": None,
                "status": _short(status.get("status"), 32) or None,
                "customer_ref": _short(status.get("recipient_id"), 32)
                or _short(status.get("recipient_user_id"), 160)
                or None,
                "identity_type": "phone" if status.get("recipient_id") else "bsuid",
                "bsuid": _short(status.get("recipient_user_id"), 160) or None,
                "duration": None,
                "timestamp": _int_or_none(status.get("timestamp")),
                "phone_number_id": _phone_number_id(value),
                "recording_media_id": None,
                "transcript_media_id": None,
            }
        )
    return [e for e in events if e["call_id"] and e["event"]]


def _template_ref(value: dict) -> dict:
    return {
        "template_id": _short(value.get("message_template_id") or value.get("id"), 64) or None,
        "name": _short(value.get("message_template_name") or value.get("name"), 127) or None,
        "language": _short(value.get("message_template_language") or value.get("language"), 15)
        or None,
    }


def parse_whatsapp_events(payload: dict) -> list[dict]:
    """Normalize the six fields into event dicts ingest can act on."""
    events: list[dict] = []
    for field, value, entry_id in _changes(payload):
        if field == "calls":
            events.extend(_call_events(value))
        elif field == "message_template_quality_update":
            events.append(
                {
                    "kind": "template_quality",
                    **_template_ref(value),
                    "previous_quality": _short(value.get("previous_quality_score"), 16) or None,
                    "new_quality": _short(value.get("new_quality_score"), 16) or None,
                    "waba_id": entry_id or None,
                }
            )
        elif field == "template_category_update":
            events.append(
                {
                    "kind": "template_category",
                    **_template_ref(value),
                    "previous_category": _short(value.get("previous_category"), 16) or None,
                    "new_category": _short(value.get("new_category"), 16) or None,
                    # Impending shape: Meta announces the category it WILL
                    # apply and when; new_category still says the current one.
                    "correct_category": _short(value.get("correct_category"), 16) or None,
                    "category_update_timestamp": _int_or_none(
                        value.get("category_update_timestamp")
                    ),
                    "waba_id": entry_id or None,
                }
            )
        elif field == "phone_number_name_update":
            events.append(
                {
                    "kind": "name_update",
                    "decision": _short(value.get("decision"), 16) or None,
                    "requested_verified_name": _short(value.get("requested_verified_name"), 200)
                    or None,
                    "rejection_reason": _short(value.get("rejection_reason"), 200) or None,
                    "display_phone_number": _short(value.get("display_phone_number"), 32) or None,
                    "phone_number_id": _phone_number_id(value) or None,
                    "waba_id": entry_id or None,
                }
            )
        elif field == "security":
            events.append(
                {
                    "kind": "security",
                    "event": _short(value.get("event"), 64) or None,
                    "requester": _short(value.get("requester"), 200) or None,
                    "display_phone_number": _short(value.get("display_phone_number"), 32) or None,
                    "phone_number_id": _phone_number_id(value) or None,
                    "waba_id": entry_id or None,
                }
            )
        elif field.startswith("group_"):
            group = value.get("group") if isinstance(value.get("group"), dict) else value
            events.append(
                {
                    "kind": "group",
                    "field": field,
                    "group_id": _short(group.get("id") or value.get("group_id"), 128) or None,
                    "subject": _short(group.get("subject"), 100) or None,
                    "invite_link": _short(group.get("invite_link") or value.get("invite_link"), 300)
                    or None,
                    "event": _short(value.get("event") or group.get("event"), 64) or None,
                    "phone_number_id": _phone_number_id(value),
                }
            )
        elif field == "user_preferences":
            for pref in value.get("user_preferences") or []:
                if not isinstance(pref, dict):
                    continue
                events.append(
                    {
                        "kind": "user_preference",
                        "wa_id": _short(pref.get("wa_id"), 32) or None,
                        # Never parent_user_id: Meta never applies a preference
                        # at the parent-BSUID level.
                        "bsuid": _short(pref.get("user_id"), 160) or None,
                        "category": _short(pref.get("category"), 64) or None,
                        "value": _short(pref.get("value"), 16).lower() or None,
                        "detail": _short(pref.get("detail"), 200) or None,
                        "timestamp": _int_or_none(pref.get("timestamp")),
                        "phone_number_id": _phone_number_id(value) or None,
                    }
                )
    return events

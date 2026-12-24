"""The three coexistence payloads, read the way Meta actually sends them.

Contacts, history chunks and the merchant's own app replies are DATA TO IMPORT, never a customer
turn, so they are parsed outside ``parse_inbound``. These tests pin the parts that decide whether an
import is correct:

* a history chunk keeps its phase/chunk_order/progress, so out-of-order arrivals can be ordered;
* a message's direction comes from the thread (the customer), not from guessing;
* a chunk that carries only ``progress: 100`` is still returned — it is the completion signal;
* a media-only echo is not dropped, and its customer is the ``to`` side;
* a contact without a WhatsApp number is skipped instead of stored as a nameless row;
* 131060 is an explainable gap, not a broken channel.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.modules.conversations.gateway import whatsapp_coexistence as wa


def _envelope(field: str, value: dict) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "1", "changes": [{"field": field, "value": value}]}],
    }


def _history_value(*, messages: list, phase: int = 0, chunk_order: int = 0, progress: int = 0):
    return {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "201000000000", "phone_number_id": "456"},
        "request_id": "req-1",
        "phase": phase,
        "chunk_order": chunk_order,
        "progress": progress,
        "history": [
            {
                "metadata": {"phase": phase, "chunk_order": chunk_order, "progress": progress},
                "threads": [{"id": "201111111111", "messages": messages}],
            }
        ],
    }


# ---------- history ----------


def test_a_history_chunk_keeps_its_place_in_the_transfer() -> None:
    batches = wa.parse_history_batches(
        _envelope("history", _history_value(messages=[], phase=2, chunk_order=7, progress=64))
    )
    assert len(batches) == 1
    batch = batches[0]
    assert (batch["phase"], batch["chunk_order"], batch["progress"]) == (2, 7, 64)
    assert batch["request_id"] == "req-1"
    assert batch["phone_number_id"] == "456"


def test_two_history_elements_are_two_batches_with_their_own_progress() -> None:
    """One webhook can carry two history[] elements with different places in the transfer.

    Folding them into one batch meant one progress record and one chunk key: the second element
    looked like a replay of the first, so its messages were dropped and its progress never landed.
    """
    value = _history_value(messages=[], phase=0, chunk_order=1, progress=20)
    value["history"].append(
        {
            "metadata": {"phase": 1, "chunk_order": 2, "progress": 80},
            "threads": [
                {
                    "id": "201222222222",
                    "messages": [
                        {
                            "id": "wamid.TWO",
                            "from": "201222222222",
                            "timestamp": "1700000200",
                            "type": "text",
                            "text": {"body": "الرسالة التانية"},
                        }
                    ],
                }
            ],
        }
    )

    batches = wa.parse_history_batches(_envelope("history", value))

    assert len(batches) == 2
    assert [(b["phase"], b["chunk_order"], b["progress"]) for b in batches] == [
        (0, 1, 20),
        (1, 2, 80),
    ]
    # Each element keeps its own messages, and the keys differ so neither is deduped away.
    assert [len(b["messages"]) for b in batches] == [0, 1]
    assert batches[0]["chunk_key"] != batches[1]["chunk_key"]
    assert batches[1]["messages"][0]["customer_ref"] == "201222222222"


def _identity_value(*, thread_id: str | None, bsuid: str | None, message: dict) -> dict:
    thread: dict = {"messages": [message]}
    if thread_id:
        thread["id"] = thread_id
    if bsuid:
        thread["context"] = {"user_id": bsuid}
    value = _history_value(messages=[])
    value["history"] = [{"metadata": {"phase": 0}, "threads": [thread]}]
    return value


def test_a_customer_with_a_phone_and_a_bsuid_stays_one_customer() -> None:
    """The phone is the identity everywhere else, so it has to be the identity here too.

    Preferring the BSUID split one person into two customers: their history under the BSUID and
    everything after the link under their number.
    """
    value = _identity_value(
        thread_id="201111111111",
        bsuid="EG.BSUID.1",
        message={
            "id": "wamid.ID1",
            "from_user_id": "EG.BSUID.1",
            "timestamp": "1700000000",
            "type": "text",
            "text": {"body": "أهلاً"},
        },
    )

    message = wa.parse_history_batches(_envelope("history", value))[0]["messages"][0]

    assert message["customer_ref"] == "201111111111"
    assert message["identity_type"] == "phone"
    assert message["phone"] == "201111111111"
    # The BSUID is kept as the alias, not thrown away.
    assert message["bsuid"] == "EG.BSUID.1"
    # And the customer's own message is still INBOUND even though it names the BSUID.
    assert message["direction"] == "inbound"


def test_a_customer_without_a_phone_keeps_the_bsuid_as_identity() -> None:
    value = _identity_value(
        thread_id=None,
        bsuid="EG.BSUID.2",
        message={
            "id": "wamid.ID2",
            "from_user_id": "EG.BSUID.2",
            "timestamp": "1700000000",
            "type": "text",
            "text": {"body": "بدون رقم"},
        },
    )

    message = wa.parse_history_batches(_envelope("history", value))[0]["messages"][0]

    assert message["customer_ref"] == "EG.BSUID.2"
    assert message["identity_type"] == "bsuid"
    assert message["phone"] is None
    assert message["direction"] == "inbound"


def test_the_same_webhook_parses_to_the_same_chunk_keys() -> None:
    """Replay safety: identical payloads must produce identical keys, or dedupe stops working."""
    value = _history_value(messages=[], phase=3, chunk_order=4, progress=50)
    first = wa.parse_history_batches(_envelope("history", value))
    second = wa.parse_history_batches(_envelope("history", value))
    assert [b["chunk_key"] for b in first] == [b["chunk_key"] for b in second]


def test_direction_comes_from_the_thread_not_from_the_payload_order() -> None:
    value = _history_value(
        messages=[
            {
                "id": "wamid.A",
                "from": "201111111111",
                "timestamp": "1700000000",
                "type": "text",
                "text": {"body": "عايز مقاس 42"},
            },
            {
                "id": "wamid.B",
                "from": "201000000000",
                "timestamp": "1700000060",
                "type": "text",
                "text": {"body": "متوفر"},
            },
        ]
    )
    messages = wa.parse_history_batches(_envelope("history", value))[0]["messages"]
    assert [m["direction"] for m in messages] == ["inbound", "outbound"]
    assert messages[0]["customer_ref"] == "201111111111"
    assert messages[1]["customer_ref"] == "201111111111"


def test_a_historical_voice_note_is_a_voice_note_not_a_file() -> None:
    value = _history_value(
        messages=[
            {
                "id": "wamid.C",
                "from": "201111111111",
                "timestamp": "1700000100",
                "type": "audio",
                "audio": {"id": "media-1", "mime_type": "audio/ogg"},
            },
        ]
    )
    message = wa.parse_history_batches(_envelope("history", value))[0]["messages"][0]
    assert message["content_type"] == "voice"
    assert message["media_type"] == "audio"
    assert message["media_url"] is None  # an id is not a URL
    assert message["provider_media_id"] == "media-1"


def test_the_original_timestamp_is_kept() -> None:
    value = _history_value(
        messages=[
            {
                "id": "wamid.D",
                "from": "201111111111",
                "timestamp": "1700000000",
                "type": "text",
                "text": {"body": "قديمة"},
            },
        ]
    )
    message = wa.parse_history_batches(_envelope("history", value))[0]["messages"][0]
    assert message["occurred_at"] == datetime.fromtimestamp(1700000000, tz=UTC)


def test_a_chunk_that_only_reports_completion_is_still_a_batch() -> None:
    """progress 100 is the only signal that the whole transfer finished — never drop it."""
    batches = wa.parse_history_batches(
        _envelope("history", _history_value(messages=[], phase=2, chunk_order=99, progress=100))
    )
    assert len(batches) == 1 and batches[0]["progress"] == 100 and batches[0]["messages"] == []


def test_a_thread_sent_without_the_history_wrapper_still_parses() -> None:
    value = {
        "metadata": {"phone_number_id": "456"},
        "phase": 1,
        "chunk_order": 3,
        "progress": 40,
        "threads": [
            {
                "id": "201222222222",
                "messages": [
                    {
                        "id": "wamid.E",
                        "from": "201222222222",
                        "timestamp": "1700000200",
                        "type": "text",
                        "text": {"body": "hi"},
                    }
                ],
            }
        ],
    }
    batches = wa.parse_history_batches(_envelope("history", value))
    assert batches[0]["messages"][0]["customer_ref"] == "201222222222"
    assert batches[0]["chunk_order"] == 3


def test_a_reply_keeps_its_quoted_message_id() -> None:
    value = _history_value(
        messages=[
            {
                "id": "wamid.F",
                "from": "201111111111",
                "timestamp": "1700000300",
                "type": "text",
                "text": {"body": "ده رد"},
                "context": {"id": "wamid.ORIGINAL"},
            },
        ]
    )
    message = wa.parse_history_batches(_envelope("history", value))[0]["messages"][0]
    assert message["reply_to_message_id"] == "wamid.ORIGINAL"


# ---------- contacts ----------


def _state_value(*items: dict) -> dict:
    return {
        "messaging_product": "whatsapp",
        "metadata": {"phone_number_id": "456"},
        "request_id": "req-2",
        "state_sync": list(items),
    }


def test_contact_add_update_and_remove_are_all_carried() -> None:
    batches = wa.parse_state_sync_batches(
        _envelope(
            "smb_app_state_sync",
            _state_value(
                {
                    "type": "contact",
                    "action": "add",
                    "contact": {"full_name": "أحمد", "phone_number": "201111111111"},
                },
                {
                    "type": "contact",
                    "action": "update",
                    "contact": {"full_name": "منى", "phone_number": "201222222222"},
                },
                {
                    "type": "contact",
                    "action": "remove",
                    "contact": {"phone_number": "201333333333"},
                },
            ),
        )
    )
    contacts = batches[0]["contacts"]
    assert [c["action"] for c in contacts] == ["add", "update", "remove"]
    assert contacts[0]["name"] == "أحمد"
    assert contacts[0]["phone"] == "201111111111"


def test_a_contact_without_a_whatsapp_number_is_skipped() -> None:
    """Meta only syncs contacts that have a WhatsApp number; a nameless row helps nobody."""
    batches = wa.parse_state_sync_batches(
        _envelope("smb_app_state_sync", _state_value({"contact": {"full_name": "بلا رقم"}}))
    )
    assert batches[0]["contacts"] == []


def test_an_unknown_action_falls_back_to_add() -> None:
    batches = wa.parse_state_sync_batches(
        _envelope(
            "smb_app_state_sync",
            _state_value({"action": "merge", "contact": {"phone_number": "201444444444"}}),
        )
    )
    assert batches[0]["contacts"][0]["action"] == "add"


# ---------- the merchant's own replies ----------


def _echo_value(*echoes: dict) -> dict:
    return {
        "messaging_product": "whatsapp",
        "metadata": {"phone_number_id": "456"},
        "message_echoes": list(echoes),
    }


def test_an_echo_is_outbound_to_the_customer_who_received_it() -> None:
    echoes = wa.parse_message_echoes(
        _envelope(
            "smb_message_echoes",
            _echo_value(
                {
                    "id": "wamid.G",
                    "from": "201000000000",
                    "to": "201111111111",
                    "timestamp": "1700000400",
                    "type": "text",
                    "text": {"body": "تم الشحن"},
                },
            ),
        )
    )
    assert len(echoes) == 1
    assert echoes[0]["customer_ref"] == "201111111111"
    assert echoes[0]["body"] == "تم الشحن"
    assert echoes[0]["source"] == "whatsapp_business_app"


def test_a_media_only_echo_is_not_dropped() -> None:
    """The old echo path required text; a photo reply from the phone is still a reply."""
    echoes = wa.parse_message_echoes(
        _envelope(
            "smb_message_echoes",
            _echo_value(
                {
                    "id": "wamid.H",
                    "to": "201111111111",
                    "timestamp": "1700000500",
                    "type": "image",
                    "image": {"id": "media-2", "mime_type": "image/jpeg"},
                },
            ),
        )
    )
    assert echoes[0]["content_type"] == "image"
    assert echoes[0]["media_url"] is None
    assert echoes[0]["provider_media_id"] == "media-2"
    assert echoes[0]["body"] is None


def test_an_echo_without_a_recipient_is_ignored() -> None:
    echoes = wa.parse_message_echoes(
        _envelope("smb_message_echoes", _echo_value({"id": "wamid.I", "type": "text"}))
    )
    assert echoes == []


# ---------- unsupported messages ----------


def test_an_unsupported_message_is_reported_not_crashed() -> None:
    payload = _envelope(
        "messages",
        {
            "metadata": {"phone_number_id": "456"},
            "statuses": [
                {
                    "id": "wamid.J",
                    "status": "failed",
                    "errors": [
                        {
                            "code": 131060,
                            "title": "Unsupported message",
                            "error_data": {
                                "details": "Message from an unsupported companion device"
                            },
                        }
                    ],
                }
            ],
        },
    )
    notices = wa.parse_unsupported_notices(payload)
    assert notices[0]["code"] == 131060
    assert "companion" in notices[0]["details"]


def test_other_delivery_errors_are_not_unsupported_message_notices() -> None:
    payload = _envelope(
        "messages",
        {"statuses": [{"id": "wamid.K", "status": "failed", "errors": [{"code": 131047}]}]},
    )
    assert wa.parse_unsupported_notices(payload) == []


# ---------- official Meta coexistence payload regressions ----------


def test_official_history_metadata_is_read_from_nested_history_metadata() -> None:
    value = {
        "metadata": {"phone_number_id": "456"},
        "history": [
            {
                "metadata": {"phase": 2, "chunk_order": 7, "progress": 100},
                "threads": [],
            }
        ],
    }
    batch = wa.parse_history_batches(_envelope("history", value))[0]
    assert (batch["phase"], batch["chunk_order"], batch["progress"]) == (2, 7, 100)


def test_history_declined_webhook_2593109_is_explicit_not_shared() -> None:
    value = {
        "metadata": {"phone_number_id": "456"},
        "request_id": "req-declined",
        "history": [
            {
                "metadata": {"phase": 0, "chunk_order": 0, "progress": 0},
                "errors": [{"code": 2593109, "message": "User declined history"}],
                "threads": [],
            }
        ],
    }
    batch = wa.parse_history_batches(_envelope("history", value))[0]
    assert batch["not_shared"] is True
    assert "declined" in batch["error"].lower()
    assert batch["messages"] == []


def test_bsuid_only_history_thread_and_sender_are_preserved() -> None:
    value = {
        "metadata": {"phone_number_id": "456"},
        "history": [
            {
                "metadata": {"phase": 1, "chunk_order": 2, "progress": 50},
                "threads": [
                    {
                        "context": {"user_id": "bsuid-customer-1", "parent_user_id": "parent-1"},
                        "messages": [
                            {
                                "id": "wamid.BSUID",
                                "from_user_id": "bsuid-customer-1",
                                "timestamp": "1700000000",
                                "type": "text",
                                "text": {"body": "مرحبا"},
                                "history_context": {"status": "read"},
                            }
                        ],
                    }
                ],
            }
        ],
    }
    message = wa.parse_history_batches(_envelope("history", value))[0]["messages"][0]
    assert message["customer_ref"] == "bsuid-customer-1"
    assert message["identity_type"] == "bsuid"
    assert message["parent_ref"] == "parent-1"
    assert message["direction"] == "inbound"
    assert message["status"] == "read"


def test_media_placeholder_is_an_explicit_unavailable_media_message() -> None:
    value = _history_value(
        messages=[
            {
                "id": "wamid.PLACEHOLDER",
                "from": "201111111111",
                "timestamp": "1700000000",
                "type": "media_placeholder",
                "media_placeholder": {"type": "image"},
            }
        ]
    )
    message = wa.parse_history_batches(_envelope("history", value))[0]["messages"][0]
    assert message["content_type"] == "unsupported"
    assert "unavailable" in message["body"].lower()
    assert message["media_url"] is None


def test_app_state_sync_preserves_bsuid_and_provider_timestamp() -> None:
    payload = _envelope(
        "smb_app_state_sync",
        {
            "metadata": {"phone_number_id": "456", "timestamp": "1700000000"},
            "state_sync": [
                {
                    "type": "contact",
                    "action": "add",
                    "contact": {"user_id": "bsuid-contact", "full_name": "مستخدم بلا رقم"},
                }
            ],
        },
    )
    contact = wa.parse_state_sync_batches(payload)[0]["contacts"][0]
    assert contact["identity_ref"] == "bsuid-contact"
    assert contact["identity_type"] == "bsuid"
    assert contact["phone"] is None
    assert contact["timestamp"] == datetime.fromtimestamp(1700000000, tz=UTC)


def test_echo_recipient_can_be_bsuid_only() -> None:
    echoes = wa.parse_message_echoes(
        _envelope(
            "smb_message_echoes",
            _echo_value(
                {
                    "id": "wamid.ECHO-BSUID",
                    "to_user_id": "bsuid-recipient",
                    "timestamp": "1700000000",
                    "type": "text",
                    "text": {"body": "وصلت"},
                }
            ),
        )
    )
    assert len(echoes) == 1
    assert echoes[0]["customer_ref"] == "bsuid-recipient"
    assert echoes[0]["identity_type"] == "bsuid"

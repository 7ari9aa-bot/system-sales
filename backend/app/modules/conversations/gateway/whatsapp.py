"""WhatsApp Cloud API adapter.

Platform details owned here: signature verification, payload normalization,
media expiry (fetched to durable storage at ingest), 24-hour customer service
window, template sending, rate limits, retries (via worker runtime).
"""

from __future__ import annotations

import hashlib
import hmac

import httpx

from app.core.circuit_breaker import PROVIDER_WHATSAPP, get_breaker
from app.core.config import get_settings
from app.core.errors import ExternalProviderError, ValidationError
from app.modules.conversations.gateway.base import (
    ChannelAdapter,
    InboundMessage,
    OutboundMessage,
    ProviderCredentials,
    StatusUpdate,
    parse_provider_body,
    provider_error_text,
)
from app.modules.conversations.gateway.whatsapp_coexistence import (
    extract_content,
    extract_media,
    parse_history_batches,
    parse_message_echoes,
    parse_state_sync_batches,
    parse_unsupported_notices,
)
from app.modules.conversations.gateway.whatsapp_interactive import build_interactive
from app.modules.conversations.gateway.whatsapp_templates import build_send_components
from app.modules.conversations.policy import template_language

GRAPH_BASE = "https://graph.facebook.com/v27.0"

# §155: provider media type → canonical Message.content_type. The model
# supports text | image | voice | video | file | location | contact | buttons
# | list | reaction | unsupported — every surface reads THAT column, so the
# adapter (the only component that knows WhatsApp's vocabulary) must set it.
# WhatsApp has no distinct "voice note" type: voice notes arrive as `audio`.
# A sticker is a WebP image; media_type keeps the provider nuance.
_CANONICAL_MEDIA_CONTENT: dict[str, str] = {
    "image": "image",
    "audio": "voice",
    "video": "video",
    "document": "file",
    "sticker": "image",
}


# Stored as the body of a reaction row that withdraws the sender's earlier reaction.
REACTION_REMOVED = "\u2205"


def _short(value: object, limit: int = 60) -> str:
    """A provider-supplied label as short printable text ("" when it is not text at all)."""
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ""
    return "".join(ch for ch in str(value) if ch.isprintable())[:limit].strip()


def _safe_json(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError:
        return response.text[:200]


def _restriction_detail(event: str, value: dict) -> str:
    """The one phrase that says WHY, from the documented field of each restricting event."""
    if event == "ACCOUNT_RESTRICTION":
        info = value.get("restriction_info")
        first = info[0] if isinstance(info, list) and info and isinstance(info[0], dict) else {}
        return _short(first.get("restriction_type"))
    if event == "DISABLED_UPDATE":
        info = value.get("ban_info")
        return _short(info.get("waba_ban_state")) if isinstance(info, dict) else ""
    info = value.get("violation_info")
    return _short(info.get("violation_type")) if isinstance(info, dict) else ""


class WhatsAppAdapter(ChannelAdapter):
    name = "whatsapp"

    # ---------- webhook auth ----------

    def verify_request(self, query_params: dict[str, str]) -> str | None:
        expected = get_settings().whatsapp_verify_token
        if not expected:
            # Not configured -> cannot verify -> reject (fail closed), exactly
            # like check_signature below and the Telegram adapter. Without this
            # an empty `hub.verify_token` equalled the empty default.
            return None
        provided = query_params.get("hub.verify_token") or ""
        # Constant-time compare on BYTES: compare_digest raises TypeError on
        # non-ASCII str, which would turn a hostile query string into a 500.
        if query_params.get("hub.mode") == "subscribe" and hmac.compare_digest(
            provided.encode(), expected.encode()
        ):
            return query_params.get("hub.challenge", "")
        return None

    def check_signature(self, headers: dict[str, str], raw_body: bytes) -> bool:
        secret = get_settings().whatsapp_app_secret
        if not secret:
            # No secret configured → cannot verify; reject (fail closed).
            return False
        signature = headers.get("x-hub-signature-256", "")
        if not signature.startswith("sha256="):
            return False
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        # Compared on BYTES: a str compare_digest raises TypeError on non-ASCII
        # input, which would turn a hostile header into a 500.
        return hmac.compare_digest(signature[7:].encode(), expected.encode())

    # ---------- tenant resolution ----------

    def resolve_tenant_key(self, payload: dict) -> str | None:
        try:
            return payload["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"]
        except (KeyError, IndexError, TypeError):
            return None

    def partition_payloads(self, payload: dict) -> list[tuple[str | None, dict]]:
        """Split a Meta envelope by phone number before tenant attribution.

        Meta may batch changes for several phone numbers in one signed
        envelope. Each partition is processed under the tenant that owns that
        phone number, so a batch can never write one merchant's message into
        another merchant's inbox.
        """
        grouped: dict[object, list[dict]] = {}
        # The entry an account-level change came from: its id (and time) is
        # the fallback resolve_template_account reads when the change names
        # no phone number and no waba_info. Rebuilding the part as a bare
        # {"changes": [...]} used to drop it, so an account-level-only
        # delivery (template/quality/account update) was ACKed and then
        # dropped as unplaceable. Each part keeps its first entry's id/time.
        # Account-level changes are keyed per entry, never merged: two
        # business accounts batched together must not collapse under the
        # first entry's id and be filed under the wrong tenant.
        origins: dict[object, dict] = {}
        for index, entry in enumerate(payload.get("entry", []) or []):
            for change in entry.get("changes", []) or []:
                value = change.get("value") or {}
                metadata = value.get("metadata") or {}
                phone_number_id = str(metadata.get("phone_number_id") or "").strip()
                if phone_number_id:
                    key: object = phone_number_id
                else:
                    key = ("__account__", str(entry.get("id") or ""), index)
                grouped.setdefault(key, []).append(change)
                origins.setdefault(
                    key,
                    {"id": entry.get("id"), "time": entry.get("time")},
                )

        if len(grouped) == 1 and isinstance(next(iter(grouped)), str):
            return [(next(iter(grouped)), payload)]  # type: ignore[list-item]

        return [
            (
                key if isinstance(key, str) else None,
                {
                    **{k: value for k, value in payload.items() if k != "entry"},
                    "entry": [
                        {
                            **{k: v for k, v in origins[key].items() if v is not None},
                            "changes": changes,
                        }
                    ],
                },
            )
            for key, changes in grouped.items()
        ]

    #: Meta's field name for "a template's review state changed".
    TEMPLATE_STATUS_FIELD = "message_template_status_update"
    #: Account-level news that names the business account and no phone number.
    ACCOUNT_UPDATE_FIELD = "account_update"
    QUALITY_UPDATE_FIELD = "phone_number_quality_update"
    #: Every field whose envelope is placed by business account rather than by phone number.
    #: Fields Meta added after the first seven. `calls`/`user_preferences`
    #: usually carry metadata.phone_number_id, but the rest name only the
    #: business account — without them here those deliveries resolved to no
    #: tenant and were ACKed into the void.
    CALLS_FIELD = "calls"
    TEMPLATE_QUALITY_FIELD = "message_template_quality_update"
    TEMPLATE_CATEGORY_FIELD = "template_category_update"
    NAME_UPDATE_FIELD = "phone_number_name_update"
    SECURITY_FIELD = "security"
    USER_PREFERENCES_FIELD = "user_preferences"
    ACCOUNT_LEVEL_FIELDS = frozenset(
        {
            TEMPLATE_STATUS_FIELD,
            ACCOUNT_UPDATE_FIELD,
            QUALITY_UPDATE_FIELD,
            CALLS_FIELD,
            TEMPLATE_QUALITY_FIELD,
            TEMPLATE_CATEGORY_FIELD,
            NAME_UPDATE_FIELD,
            SECURITY_FIELD,
            USER_PREFERENCES_FIELD,
        }
    )
    #: `account_update` events that mean Meta has limited or switched off the account.
    RESTRICTING_EVENTS = frozenset({"ACCOUNT_RESTRICTION", "DISABLED_UPDATE", "ACCOUNT_VIOLATION"})
    #: `account_update` events that mean the PARTNER was taken off the account: our app is no
    #: longer allowed to send or receive for this number, so the channel has to go disconnected
    #: instead of looking healthy while every send fails.
    PARTNER_REMOVED_EVENTS = frozenset({"PARTNER_REMOVED", "ACCOUNT_OFFBOARDED"})
    #: The account came back: the number has to be verified again before anything is sent.
    PARTNER_RECONNECTED_EVENTS = frozenset({"ACCOUNT_RECONNECTED"})

    def resolve_template_account(self, payload: dict) -> str | None:
        """The business account id when this envelope is only account-level news.

        Meta's template, account and quality events name the business account (`entry[].id`) and
        carry no phone number, so `resolve_tenant_key` cannot place them. An envelope that mixes
        in anything else, or names several accounts, answers None and keeps its normal routing.
        """
        accounts: set[str] = set()
        for entry in payload.get("entry", []) or []:
            if not isinstance(entry, dict):
                return None
            changes = entry.get("changes") or []
            if not changes or any(
                not isinstance(c, dict) or c.get("field") not in self.ACCOUNT_LEVEL_FIELDS
                for c in changes
            ):
                return None
            # A coexistence `account_update` names the business account inside `waba_info`;
            # `entry.id` is not guaranteed to be the WABA (it can be the phone number), and
            # routing by it put the event on a channel that does not exist.
            account = ""
            for change in changes:
                value = change.get("value") if isinstance(change.get("value"), dict) else {}
                waba = (value.get("waba_info") or {}).get("waba_id")
                if waba:
                    account = str(waba).strip()
                    break
            account = account or str(entry.get("id") or "").strip()
            if not account:
                return None
            accounts.add(account)
        return next(iter(accounts)) if len(accounts) == 1 else None

    def has_template_status_change(self, payload: dict) -> bool:
        """True when any change in the envelope reports a template's review state."""
        return any(
            isinstance(change, dict) and change.get("field") == self.TEMPLATE_STATUS_FIELD
            for entry in payload.get("entry", []) or []
            if isinstance(entry, dict)
            for change in entry.get("changes", []) or []
        )

    def parse_account_signals(self, payload: dict) -> list[dict]:
        """What Meta says about the health of the account, reduced to facts we act on.

        Two kinds, both read from fields Meta documents:

        * ``{"kind": "restriction", "event": ..., "detail": ...}`` for `account_update` events
          `ACCOUNT_RESTRICTION` (policy enforcement; `restriction_info[].restriction_type`),
          `DISABLED_UPDATE` (`ban_info.waba_ban_state`) and `ACCOUNT_VIOLATION`
          (`violation_info.violation_type`). Every other `account_update` event (partner sharing,
          pricing tiers, calling quality...) is not a limit on sending and is ignored here.
        * ``{"kind": "limit", "event": ..., "limit": ...}`` for `phone_number_quality_update`,
          which reports throughput / messaging-limit changes. Informational only.

        Values are clipped to short printable text: they end up in a status line, never in a query.
        """
        signals: list[dict] = []
        for entry in payload.get("entry", []) or []:
            if not isinstance(entry, dict):
                continue
            for change in entry.get("changes", []) or []:
                if not isinstance(change, dict):
                    continue
                value = change.get("value")
                value = value if isinstance(value, dict) else {}
                field = change.get("field")
                event = _short(value.get("event"))
                waba_info = (
                    value.get("waba_info") if isinstance(value.get("waba_info"), dict) else {}
                )
                if field == self.ACCOUNT_UPDATE_FIELD and event in self.PARTNER_REMOVED_EVENTS:
                    # The merchant removed our app from their account (or Meta offboarded it).
                    # Nothing can be sent any more, and pretending otherwise is how a dead channel
                    # keeps collecting replies nobody receives.
                    signals.append(
                        {
                            "kind": "offboarded",
                            "event": event,
                            "waba_id": _short(waba_info.get("waba_id")),
                            "reason": _short(
                                value.get("reason")
                                or (value.get("disconnection_info") or {}).get("reason")
                                or (value.get("offboarding_info") or {}).get("reason")
                                or (value.get("partner_removal") or {}).get("reason")
                            ),
                            "initiated_by": _short(
                                (value.get("disconnection_info") or {}).get("initiated_by")
                            ),
                        }
                    )
                elif (
                    field == self.ACCOUNT_UPDATE_FIELD and event in self.PARTNER_RECONNECTED_EVENTS
                ):
                    signals.append(
                        {
                            "kind": "reconnected",
                            "event": event,
                            "waba_id": _short(waba_info.get("waba_id")),
                        }
                    )
                elif field == self.ACCOUNT_UPDATE_FIELD and event in self.RESTRICTING_EVENTS:
                    signals.append(
                        {
                            "kind": "restriction",
                            "event": event,
                            "detail": _restriction_detail(event, value),
                        }
                    )
                elif field == self.QUALITY_UPDATE_FIELD:
                    limit = value.get("max_daily_conversations_per_business") or value.get(
                        "current_limit"
                    )
                    signals.append(
                        {
                            "kind": "limit",
                            "event": event,
                            "limit": _short(limit),
                            "quality_rating": _short(
                                value.get("quality_rating") or value.get("quality")
                            ),
                            "current_limit": _short(value.get("current_limit")),
                        }
                    )
        return signals

    def split_by_account(self, payload: dict) -> list[dict]:
        """One envelope per phone number, which is how the webhook router asks adapters to split.

        The router resolves the store from the FIRST envelope's key, so without this a delivery
        naming two numbers is filed entirely under the first number's store. `partition_payloads`
        already does the grouping; this exposes it under the name the router looks for.
        """
        return [part for _key, part in self.partition_payloads(payload)]

    # ---------- normalization ----------

    def parse_inbound(self, payload: dict) -> list[InboundMessage]:
        messages: list[InboundMessage] = []
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                # A contact is keyed by its phone number OR by its Business-Scoped User ID: a
                # person who shares no number arrives with `user_id` only, and looking them up by
                # `wa_id` alone left their name (and their whole identity) blank.
                contacts: dict[str, dict] = {}
                for contact in value.get("contacts", []) or []:
                    for key in (contact.get("wa_id"), contact.get("user_id")):
                        if key:
                            contacts[str(key)] = contact
                for msg in value.get("messages", []):
                    wa_id = str(msg.get("from") or "").strip()
                    bsuid = str(msg.get("from_user_id") or "").strip()
                    # The phone is the ordinary handle; the BSUID is what a number-less customer
                    # has instead. Empty means the provider told us nobody — refused at ingest
                    # rather than collapsed into one blank identity shared by every such message.
                    customer_ref = wa_id or bsuid
                    contact = contacts.get(customer_ref, {})
                    # The BSUID alias may ride only on the contact, not the message.
                    bsuid = bsuid or str(contact.get("user_id") or "").strip()
                    profile_name = (contact.get("profile") or {}).get("name")
                    body, media_url, media_type, content_type = self._extract_content(msg)
                    media_facts = extract_media(msg) or {}
                    raw = msg
                    referral = msg.get("referral")
                    if isinstance(referral, dict) and referral:
                        # Click-to-WhatsApp ad referral: keep it where ingest
                        # reads referrals, normalized to the shared shape.
                        raw = {
                            **msg,
                            "_whatsapp": {
                                "referral": {
                                    "source": "ADS",
                                    "ad_id": str(referral.get("source_id") or ""),
                                    "source_type": referral.get("source_type"),
                                    "source_url": referral.get("source_url"),
                                    "headline": referral.get("headline"),
                                    "body": referral.get("body"),
                                    "ctwa_clid": referral.get("ctwa_clid"),
                                }
                            },
                        }
                    messages.append(
                        InboundMessage(
                            channel=self.name,
                            channel_message_id=msg.get("id"),
                            customer_ref=customer_ref,
                            identity_type=("phone" if wa_id else ("bsuid" if bsuid else "unknown")),
                            username=(contact.get("username") or None),
                            bsuid=bsuid or None,
                            provider_media_id=media_facts.get("provider_media_id"),
                            media_mime_type=media_facts.get("mime_type"),
                            media_filename=media_facts.get("filename"),
                            parent_ref=(str(msg.get("from_parent_user_id") or "").strip() or None),
                            customer_name=profile_name,
                            body=body,
                            media_url=media_url,
                            media_type=media_type,
                            content_type=content_type,
                            reply_to_message_id=self._reply_context(msg),
                            raw=raw,
                        )
                    )
        # A message with no phone and no BSUID names nobody. Storing it would put every such
        # message on ONE blank identity — two different customers in one thread. It is dropped
        # here, and ingest refuses an empty ref as a second line of defence.
        return [m for m in messages if m.customer_ref]

    def parse_status_updates(self, payload: dict) -> list[StatusUpdate]:
        updates: list[StatusUpdate] = []
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for status in value.get("statuses", []):
                    errors = status.get("errors") or []
                    first = errors[0] if errors and isinstance(errors[0], dict) else {}
                    code = first.get("code")
                    title = first.get("title") or first.get("message")
                    details = (first.get("error_data") or {}).get("details") or first.get("details")
                    # The stored error keeps Meta's code in front of its text, because the row has
                    # one text column and the code is what support and the merchant search for.
                    text = first.get("message") or title
                    if text and code is not None:
                        text = f"{code}: {text}"
                    if text and details and details not in text:
                        text = f"{text} ({details})"
                    updates.append(
                        StatusUpdate(
                            channel_message_id=status.get("id", ""),
                            status=status.get("status", ""),
                            error=text,
                            timestamp=status.get("timestamp"),
                            error_code=code if isinstance(code, int) else None,
                            error_title=title,
                            error_details=details,
                            pricing=status.get("pricing")
                            if isinstance(status.get("pricing"), dict)
                            else None,
                            conversation=status.get("conversation")
                            if isinstance(status.get("conversation"), dict)
                            else None,
                        )
                    )
        return updates

    # ---------- coexistence (WhatsApp Business app on the same number) ----------

    #: Webhook fields that exist only for a coexistence number. Deliberately separate from
    #: ``messages``: these payloads carry DATA TO IMPORT (the app's contacts, up to 180 days of
    #: history, the merchant's own replies), never a live customer turn, so they must not be fed to
    #: ``parse_inbound`` — a thousand imported messages would each start an AI answer.
    HISTORY_FIELD = "history"
    APP_STATE_SYNC_FIELD = "smb_app_state_sync"
    MESSAGE_ECHOES_FIELD = "smb_message_echoes"
    #: Every field a coexistence number must be subscribed to.
    COEXISTENCE_FIELDS = (HISTORY_FIELD, APP_STATE_SYNC_FIELD, MESSAGE_ECHOES_FIELD)

    def parse_history_sync(self, payload: dict) -> list[dict]:
        """History chunks with their phase, chunk_order and progress, and their messages."""
        return parse_history_batches(payload)

    def parse_app_state_sync(self, payload: dict) -> list[dict]:
        """The WhatsApp Business app's contact list, and later changes to it."""
        return parse_state_sync_batches(payload)

    def parse_app_echoes(self, payload: dict) -> list[dict]:
        """Messages the merchant typed in the app on the phone — outbound, and human."""
        return parse_message_echoes(payload)

    def parse_unsupported_notices(self, payload: dict) -> list[dict]:
        """Messages Meta could not hand over (131060) — a known gap, not a broken channel."""
        return parse_unsupported_notices(payload)

    def parse_whatsapp_events(self, payload: dict) -> list[dict]:
        """calls / template quality+category / name / security / user_preferences."""
        from app.modules.conversations.gateway.whatsapp_events import parse_whatsapp_events

        return parse_whatsapp_events(payload)

    def has_coexistence_payload(self, payload: dict) -> bool:
        """True when the envelope carries any of the three coexistence fields."""
        return any(
            isinstance(change, dict) and change.get("field") in self.COEXISTENCE_FIELDS
            for entry in payload.get("entry", []) or []
            if isinstance(entry, dict)
            for change in entry.get("changes", []) or []
        )

    def _extract_content(self, msg: dict) -> tuple[str | None, str | None, str | None, str]:
        """Normalize one provider message (body, media_url, media_type, canonical content_type).

        The rules live in ``whatsapp_coexistence.extract_content`` because the history import and
        the Business App echoes must read a voice note exactly the way the live path does — two
        readers drifting apart would show the same message in two shapes in one thread.
        """
        return extract_content(msg)

    @staticmethod
    def _contact_body(contacts: list | None) -> str | None:
        """First shared contact as a short human-readable body (§155)."""
        from app.modules.conversations.gateway.whatsapp_coexistence import contact_body

        return contact_body(contacts)

    @staticmethod
    def _reply_context(msg: dict) -> str | None:
        """§155 threading: the provider id this message replies to.

        Every reply-shaped payload carries `context.id` (a quoted message,
        a button tap quoting the template, a reaction quoting its target).
        """
        context = msg.get("context") or {}
        return context.get("id") or (msg.get("reaction") or {}).get("message_id")

    # ---------- outbound ----------

    async def send(
        self,
        credentials: ProviderCredentials,
        message: OutboundMessage,
        _client: httpx.AsyncClient | None = None,
    ) -> str:
        """Send directly to the WhatsApp Cloud API.

        ``_client`` is an injection point for tests (MockTransport).
        """
        phone_number_id = credentials.get("phone_number_id")
        token = credentials.get("access_token")
        if not phone_number_id or not token:
            raise ExternalProviderError("whatsapp integration missing credentials")

        # Meta allows 20 messages a second for ONE number, shared by every worker process. The
        # slot is taken here, before the provider call, so a burst paces itself instead of
        # collecting 130429s that look like failures to the merchant.
        from app.modules.conversations.gateway import whatsapp_throughput

        await whatsapp_throughput.acquire(str(phone_number_id))

        # A file we hold (an agent's upload) goes up through Graph media upload
        # and is sent by id: Meta then serves its own copy instead of fetching
        # our signed link, which could expire or be unreachable from Meta's
        # network. A public https media_url (a product photo) still sends by link.
        media_bytes = message.meta.get("media_bytes")
        if media_bytes and not message.template_name:
            media_id = await self.upload_media(
                credentials,
                data=bytes(media_bytes),
                mime=str(message.meta.get("media_mime") or "application/octet-stream"),
                filename=str(message.meta.get("filename") or "file"),
                _client=_client,
            )
            message.meta = {**message.meta, "provider_media_id": media_id}
            message.meta.pop("media_bytes", None)
        body_payload = self._build_send_payload(message)

        async def _post() -> str:
            """Post and return the provider message id — entirely inside the breaker."""
            url = f"{GRAPH_BASE}/{phone_number_id}/messages"
            headers = {"Authorization": f"Bearer {token}"}
            if _client is not None:
                response = await _client.post(url, headers=headers, json=body_payload)
            else:
                async with httpx.AsyncClient(timeout=30) as client:
                    response = await client.post(url, headers=headers, json=body_payload)

            # A provider that REJECTS the send is a provider FAILURE, so it must be
            # raised INSIDE the breaker. Wrapping only the request meant a provider
            # answering 500 to every call was recorded as a SUCCESS and the breaker
            # never opened — the single case it exists for.
            if response.status_code >= 400:
                try:
                    refusal = response.json()
                except ValueError:
                    refusal = response.text[:200]
                raise ExternalProviderError(
                    provider_error_text("whatsapp send", response.status_code, refusal)
                )
            # A 2xx is not proof of acceptance either: Graph answers 200 with an
            # `error` object, and an intermediary can answer 200 with HTML. Both
            # must be raised here too, or they count as breaker SUCCESSES.
            data = parse_provider_body(response, "whatsapp send")
            if isinstance(data.get("error"), dict):
                raise ExternalProviderError(
                    provider_error_text("whatsapp send", response.status_code, data)
                )
            try:
                message_id = data["messages"][0]["id"]
            except (KeyError, IndexError, TypeError) as exc:
                raise ExternalProviderError(
                    f"whatsapp send: no message id in response: {str(data)[:200]}"
                ) from exc
            if not message_id:
                raise ExternalProviderError("whatsapp send: empty message id in response")
            return str(message_id)

        # §47: the outbound call goes through the process-wide `provider.whatsapp`
        # breaker, so a dead provider is backed off instead of hammered. An OPEN
        # breaker raises CircuitOpenError; deciding whether that retries, defers or
        # fails is the caller's job, not the adapter's.
        return await get_breaker(PROVIDER_WHATSAPP).call(_post)

    @staticmethod
    def _addressee(message: OutboundMessage) -> dict:
        """How Meta wants this customer addressed.

        A phone number goes in ``to``; a BSUID-only customer (username, no
        shared number) goes in ``recipient`` with NO ``to`` — putting the
        BSUID in ``to`` is what Meta rejects, and sending both makes ``to``
        win, so the BSUID is only used when there is no phone to send to.
        The worker marks that case with ``meta["bsuid"]``.
        """
        bsuid = str(message.meta.get("bsuid") or "").strip()
        if bsuid:
            return {"recipient": bsuid}
        return {"to": message.customer_ref}

    # ---------- media: resolve inbound ids, upload outbound bytes ----------

    #: Our storage cap; a larger provider file is refused before download.
    MAX_MEDIA_BYTES = 25 * 1024 * 1024

    async def resolve_media(
        self,
        credentials: ProviderCredentials,
        media_id: str,
        _client: httpx.AsyncClient | None = None,
    ) -> tuple[bytes, str | None]:
        """Media id -> (bytes, mime). GET /{media-id} then its download URL.

        Both hops need the bearer token; the download URL is short-lived and
        is used here and never stored or logged (it is a bearer-equivalent
        for the file while it lives).
        """
        from urllib.parse import quote, urlsplit

        token = credentials.get("access_token")
        if not token:
            raise ExternalProviderError("whatsapp integration missing credentials")
        clean_id = str(media_id or "").strip()
        if not clean_id or any(ch in clean_id for ch in "/?# \t"):
            raise ExternalProviderError("whatsapp media: unusable media id")

        async def _run(client: httpx.AsyncClient) -> tuple[bytes, str | None]:
            headers = {"Authorization": f"Bearer {token}"}
            meta_resp = await client.get(
                f"{GRAPH_BASE}/{quote(clean_id, safe='')}", headers=headers
            )
            if meta_resp.status_code >= 400:
                raise ExternalProviderError(
                    provider_error_text(
                        "whatsapp media lookup", meta_resp.status_code, _safe_json(meta_resp)
                    )
                )
            meta = parse_provider_body(meta_resp, "whatsapp media lookup")
            if isinstance(meta.get("error"), dict):
                raise ExternalProviderError(
                    provider_error_text("whatsapp media lookup", meta_resp.status_code, meta)
                )
            url = str(meta.get("url") or "")
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.netloc:
                raise ExternalProviderError("whatsapp media lookup: no download url")
            declared_size = meta.get("file_size")
            if isinstance(declared_size, int) and declared_size > self.MAX_MEDIA_BYTES:
                raise ExternalProviderError("whatsapp media exceeds the size limit")
            download = await client.get(url, headers=headers)
            if download.status_code >= 400:
                raise ExternalProviderError(
                    f"whatsapp media download failed: HTTP {download.status_code}"
                )
            if len(download.content) > self.MAX_MEDIA_BYTES:
                raise ExternalProviderError("whatsapp media exceeds the size limit")
            mime = str(meta.get("mime_type") or "").strip() or download.headers.get("content-type")
            return download.content, mime

        if _client is not None:
            return await _run(_client)
        async with httpx.AsyncClient(timeout=30) as client:
            return await _run(client)

    async def upload_media(
        self,
        credentials: ProviderCredentials,
        *,
        data: bytes,
        mime: str,
        filename: str = "file",
        _client: httpx.AsyncClient | None = None,
    ) -> str:
        """POST /{phone-number-id}/media -> the media id a send references.

        The id lives ~30 days on Meta; we upload at send time, so expiry is
        not a concern and no id is cached across sends.
        """
        phone_number_id = credentials.get("phone_number_id")
        token = credentials.get("access_token")
        if not phone_number_id or not token:
            raise ExternalProviderError("whatsapp integration missing credentials")
        if not data:
            raise ValidationError("the file is empty")
        if len(data) > self.MAX_MEDIA_BYTES:
            raise ValidationError("the file is too large to send on WhatsApp")

        async def _post() -> str:
            url = f"{GRAPH_BASE}/{phone_number_id}/media"
            headers = {"Authorization": f"Bearer {token}"}
            files = {"file": (filename or "file", data, mime)}
            form = {"messaging_product": "whatsapp", "type": mime}
            if _client is not None:
                response = await _client.post(url, headers=headers, data=form, files=files)
            else:
                async with httpx.AsyncClient(timeout=60) as client:
                    response = await client.post(url, headers=headers, data=form, files=files)
            if response.status_code >= 400:
                raise ExternalProviderError(
                    provider_error_text(
                        "whatsapp media upload", response.status_code, _safe_json(response)
                    )
                )
            payload = parse_provider_body(response, "whatsapp media upload")
            media_id = str(payload.get("id") or "").strip()
            if not media_id:
                raise ExternalProviderError(
                    f"whatsapp media upload: no id in response: {str(payload)[:200]}"
                )
            return media_id

        return await get_breaker(PROVIDER_WHATSAPP).call(_post)

    async def upload_template_header_handle(
        self,
        credentials: ProviderCredentials,
        *,
        data: bytes,
        mime: str,
        filename: str = "file",
        _client: httpx.AsyncClient | None = None,
    ) -> str:
        """Resumable Upload API -> the ``header_handle`` a template definition needs.

        This is NOT the /media upload: a media id in ``header_handle`` is
        rejected by template review. The resumable flow opens a session on
        the APP (POST /{app-id}/uploads) and posts the bytes to it with an
        ``OAuth`` header; the ``h`` it returns is the handle. Needs the Meta
        app id (settings or credentials); without one this fails honestly
        instead of inventing a handle.
        """
        token = credentials.get("access_token")
        app_id = str(credentials.get("app_id") or get_settings().meta_app_id or "").strip()
        if not token:
            raise ExternalProviderError("whatsapp integration missing credentials")
        if not app_id:
            raise ExternalProviderError(
                "template header upload needs the Meta app id (META_APP_ID) configured"
            )
        clean_mime = (mime or "").split(";")[0].strip().lower()
        if clean_mime not in {
            "image/jpeg",
            "image/jpg",
            "image/png",
            "video/mp4",
            "application/pdf",
        }:
            raise ValidationError(
                "a template header file must be a JPEG/PNG image, an MP4 video or a PDF"
            )
        if not data:
            raise ValidationError("the file is empty")
        if len(data) > self.MAX_MEDIA_BYTES:
            raise ValidationError("the file is too large")

        async def _run(client: httpx.AsyncClient) -> str:
            session = await client.post(
                f"{GRAPH_BASE}/{app_id}/uploads",
                headers={"Authorization": f"Bearer {token}"},
                params={
                    "file_name": filename or "file",
                    "file_length": str(len(data)),
                    "file_type": clean_mime,
                },
            )
            if session.status_code >= 400:
                raise ExternalProviderError(
                    provider_error_text(
                        "whatsapp resumable upload session",
                        session.status_code,
                        _safe_json(session),
                    )
                )
            session_body = parse_provider_body(session, "whatsapp resumable upload session")
            upload_id = str(session_body.get("id") or "").strip()
            if not upload_id:
                raise ExternalProviderError("whatsapp resumable upload: no session id")
            from urllib.parse import quote

            done = await client.post(
                f"{GRAPH_BASE}/{quote(upload_id, safe=':')}",
                headers={"Authorization": f"OAuth {token}", "file_offset": "0"},
                content=data,
            )
            if done.status_code >= 400:
                raise ExternalProviderError(
                    provider_error_text(
                        "whatsapp resumable upload", done.status_code, _safe_json(done)
                    )
                )
            done_body = parse_provider_body(done, "whatsapp resumable upload")
            handle = str(done_body.get("h") or "").strip()
            if not handle:
                raise ExternalProviderError("whatsapp resumable upload: no handle returned")
            return handle

        async def _call() -> str:
            if _client is not None:
                return await _run(_client)
            async with httpx.AsyncClient(timeout=60) as client:
                return await _run(client)

        return await get_breaker(PROVIDER_WHATSAPP).call(_call)

    @staticmethod
    def build_read_signal(provider_message_id: str, *, typing: bool) -> dict:
        """The Cloud API body that marks a customer's message read (blue ticks on
        THEIR phone) and, optionally, shows them "typing…".

        It is ONE request: ``status: read`` plus ``typing_indicator``. Meta also
        marks every earlier message in the conversation read, and clears the
        indicator after 25 seconds or when we reply, whichever is first.
        """
        body: dict = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": provider_message_id,
        }
        if typing:
            body["typing_indicator"] = {"type": "text"}
        return body

    async def send_read_signal(
        self,
        credentials: ProviderCredentials,
        provider_message_id: str,
        *,
        typing: bool,
        _client: httpx.AsyncClient | None = None,
    ) -> None:
        """Tell WhatsApp the customer's message was read, and optionally that we are typing.

        Same rules as ``send``: it goes through the ``provider.whatsapp`` breaker, a
        provider rejection is raised INSIDE it, and a 200 carrying an ``error`` body
        is a failure too. The caller decides whether a failure matters; for a
        courtesy signal it never should block the agent.
        """
        phone_number_id = credentials.get("phone_number_id")
        token = credentials.get("access_token")
        if not phone_number_id or not token:
            raise ExternalProviderError("whatsapp integration missing credentials")
        if not provider_message_id:
            raise ExternalProviderError("whatsapp read signal: no message id")
        body_payload = self.build_read_signal(provider_message_id, typing=typing)

        async def _post() -> None:
            url = f"{GRAPH_BASE}/{phone_number_id}/messages"
            headers = {"Authorization": f"Bearer {token}"}
            if _client is not None:
                response = await _client.post(url, headers=headers, json=body_payload)
            else:
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.post(url, headers=headers, json=body_payload)
            if response.status_code >= 400:
                try:
                    refusal = response.json()
                except ValueError:
                    refusal = response.text[:200]
                raise ExternalProviderError(
                    provider_error_text("whatsapp read signal", response.status_code, refusal)
                )
            data = parse_provider_body(response, "whatsapp read signal")
            if data.get("success") is not True:
                raise ExternalProviderError(f"whatsapp read signal not accepted: {str(data)[:200]}")

        await get_breaker(PROVIDER_WHATSAPP).call(_post)

    def _build_send_payload(self, message: OutboundMessage) -> dict:
        # A reaction is its own message type: it names the target by provider id
        # and carries only the emoji (an empty one withdraws the reaction). It is
        # never a quoted reply, so it returns before the context block below.
        if message.meta.get("reaction_to_provider_id"):
            emoji = message.body or ""
            return {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                **self._addressee(message),
                "type": "reaction",
                "reaction": {
                    "message_id": message.meta["reaction_to_provider_id"],
                    "emoji": "" if emoji == REACTION_REMOVED else emoji,
                },
            }
        payload = self._build_send_body(message)
        # A quoted reply. Templates are never replies (they open a conversation
        # outside the window), so they are left exactly as they were.
        reply_to = message.meta.get("reply_to_provider_id")
        if reply_to and payload.get("type") != "template":
            payload["context"] = {"message_id": reply_to}
        return payload

    def _build_send_body(self, message: OutboundMessage) -> dict:
        base = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **self._addressee(message),
        }
        # An interactive message (buttons, list, link button). The spec was validated when the
        # agent composed it; it is built again here so that what reaches Meta is always a freshly
        # checked object and never a stored dict trusted as-is.
        interactive = message.meta.get("interactive")
        if interactive and not message.template_name:
            return {**base, "type": "interactive", "interactive": build_interactive(interactive)}
        # A shared place / contact card from the attach menu. Rebuilt and
        # re-checked here, like the interactive spec, so what reaches Meta is
        # never a stored dict trusted as-is.
        if message.meta.get("location") and not message.template_name:
            from app.modules.conversations.gateway.whatsapp_structured import build_location

            return {
                **base,
                "type": "location",
                "location": build_location(message.meta["location"]),
            }
        if message.meta.get("contacts") and not message.template_name:
            from app.modules.conversations.gateway.whatsapp_structured import build_contacts

            return {
                **base,
                "type": "contacts",
                "contacts": build_contacts(message.meta["contacts"]),
            }
        if message.template_name:
            lang = template_language(message.template_vars)
            components = build_send_components(message.template_vars)
            return {
                **base,
                "type": "template",
                "template": {
                    "name": message.template_name,
                    "language": {"code": lang},
                    "components": components,
                },
            }
        if message.media_url or message.meta.get("provider_media_id"):
            media_type = message.meta.get("media_type", "image")
            media_block: dict = (
                {"id": str(message.meta["provider_media_id"])}
                if message.meta.get("provider_media_id")
                else {"link": message.media_url}
            )
            if media_type == "document":
                media_block["filename"] = message.meta.get("filename", "file")
            # The Cloud API takes the caption INSIDE the media object, and only
            # for images, videos and documents: audio and stickers reject one.
            if message.body and media_type in ("image", "video", "document"):
                media_block["caption"] = message.body
            return {**base, "type": media_type, media_type: media_block}
        return {**base, "type": "text", "text": {"preview_url": True, "body": message.body or ""}}


whatsapp_adapter = WhatsAppAdapter()

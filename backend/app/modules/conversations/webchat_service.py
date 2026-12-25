"""Website-chat widget settings, presence and anti-spam — the parts with no provider.

Webchat is our own surface, so everything the market expects from a live-chat
widget (branding, prechat identity, proactive teaser, domain allowlist, CSAT,
typing, honest read receipts) is a product decision stored per shop in the
webchat integration's ``config["widget"]`` — no new table, and the public key
beside it stays server-minted. Cross-module reads/writes (integrations,
customers, tenants) are parameter-bound SQL, the ``inbox_tools`` precedent,
so conversations gains no new import edges. Services flush only.

Presence (typing) is ephemeral by nature: Redis with a short TTL, shared
across API instances, with a process-local fallback when Redis is down —
a lost typing dot must never fail a message.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from urllib.parse import urlparse

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError

logger = logging.getLogger(__name__)

DEFAULT_WIDGET = {
    "color": "#0f766e",
    "welcome_text": "",
    "position": "end",  # end | start (inline, so RTL/LTR both make sense)
    "prechat_enabled": True,
    "prechat_required": False,
    "proactive_enabled": False,
    "proactive_text": "",
    "proactive_delay_seconds": 20,
    "allowed_domains": [],
    "csat_enabled": True,
}

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_DOMAIN_RE = re.compile(
    r"^(?:\*\.)?[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$"
)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^\+?[0-9][0-9\s-]{6,19}$")


def clean_widget_config(raw: dict | None) -> dict:
    """Validate + normalise a widget config; unknown keys are dropped."""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_WIDGET)
    color = str(raw.get("color") or "").strip()
    if color:
        if not _COLOR_RE.match(color):
            raise ValidationError("widget color must be a #rrggbb hex color")
        out["color"] = color.lower()
    welcome = str(raw.get("welcome_text") or "").strip()
    if len(welcome) > 300:
        raise ValidationError("welcome text is at most 300 characters")
    out["welcome_text"] = welcome
    position = str(raw.get("position") or "end").strip().lower()
    if position not in ("end", "start"):
        raise ValidationError("widget position must be 'end' or 'start'")
    out["position"] = position
    out["prechat_enabled"] = bool(raw.get("prechat_enabled", True))
    out["prechat_required"] = bool(raw.get("prechat_required")) and out["prechat_enabled"]
    proactive_text = str(raw.get("proactive_text") or "").strip()
    if len(proactive_text) > 200:
        raise ValidationError("proactive text is at most 200 characters")
    out["proactive_text"] = proactive_text
    out["proactive_enabled"] = bool(raw.get("proactive_enabled")) and bool(proactive_text)
    if isinstance(raw.get("proactive_delay_seconds"), bool):
        raise ValidationError("proactive delay must be a number of seconds")
    try:
        delay = int(raw.get("proactive_delay_seconds", 20))
    except (TypeError, ValueError):
        raise ValidationError("proactive delay must be a number of seconds") from None
    if not 3 <= delay <= 300:
        raise ValidationError("proactive delay must be between 3 and 300 seconds")
    out["proactive_delay_seconds"] = delay
    raw_domains = raw.get("allowed_domains") or []
    if not isinstance(raw_domains, list):
        raise ValidationError("allowed domains must be a list")
    domains: list[str] = []
    for item in raw_domains:
        domain = str(item or "").strip().lower()
        domain = re.sub(r"^https?://", "", domain).split("/")[0].split(":")[0]
        if not domain:
            continue
        if not _DOMAIN_RE.match(domain):
            raise ValidationError(f"not a valid domain: {item!r}")
        if domain not in domains:
            domains.append(domain)
    if len(domains) > 20:
        raise ValidationError("at most 20 allowed domains")
    out["allowed_domains"] = domains
    out["csat_enabled"] = bool(raw.get("csat_enabled", True))
    return out


def origin_allowed(allowed_domains: list[str], page_origin: str | None) -> bool:
    """Domain allowlist check. Empty list = anywhere (the historical default).

    ``page_origin`` is what the loader/widget reports for the embedding page
    (``document.referrer`` / the loader's own location). A direct API caller
    can lie about it — this stops other sites embedding the widget and
    casual abuse, it is not authentication; the session token, rate limits,
    honeypot and block list carry the rest.
    """
    if not allowed_domains:
        return True
    host = (urlparse(page_origin or "").hostname or "").lower()
    if not host:
        return False
    for domain in allowed_domains:
        if domain.startswith("*."):
            suffix = domain[1:]  # ".example.com"
            if host.endswith(suffix) and host != suffix[1:]:
                return True
        elif host == domain:
            return True
    return False


def clean_page_context(raw: dict | None) -> dict:
    """The embedding page's context (URL/title/UTM), bounded and http(s) only."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    url = str(raw.get("url") or "").strip()[:500]
    if url.startswith(("https://", "http://")):
        out["url"] = url
    title = str(raw.get("title") or "").strip()[:200]
    if title:
        out["title"] = title
    utm = raw.get("utm")
    if isinstance(utm, dict):
        kept = {
            k: str(utm[k])[:100]
            for k in ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content")
            if utm.get(k)
        }
        if kept:
            out["utm"] = kept  # type: ignore[assignment]
    return out


def clean_contact(phone: str | None, email: str | None) -> tuple[str | None, str | None]:
    phone = (phone or "").strip() or None
    email = (email or "").strip().lower() or None
    if phone and not _PHONE_RE.match(phone):
        raise ValidationError("that phone number does not look right")
    if email and not _EMAIL_RE.match(email):
        raise ValidationError("that email address does not look right")
    return phone, email


# ---------------------------------------------------------------- presence --

_TYPING_TTL = 8  # seconds; the widget/staff refresh while actually typing
_local_presence: dict[str, float] = {}


def _presence_key(tenant_id: uuid.UUID, session_key: str, who: str) -> str:
    return f"webchat:typing:{tenant_id}:{session_key}:{who}"


async def set_typing(tenant_id: uuid.UUID, session_key: str, who: str, typing: bool) -> None:
    key = _presence_key(tenant_id, session_key, who)
    try:
        from app.core.redis import get_redis_or_none

        client = get_redis_or_none()
        if client is not None:
            if typing:
                await client.set(key, "1", ex=_TYPING_TTL)
            else:
                await client.delete(key)
            return
    except Exception:  # noqa: BLE001 — presence is a courtesy, never fatal
        logger.debug("webchat.typing_redis_failed", exc_info=True)
    if typing:
        _local_presence[key] = time.monotonic() + _TYPING_TTL
    else:
        _local_presence.pop(key, None)


async def is_typing(tenant_id: uuid.UUID, session_key: str, who: str) -> bool:
    key = _presence_key(tenant_id, session_key, who)
    try:
        from app.core.redis import get_redis_or_none

        client = get_redis_or_none()
        if client is not None:
            return bool(await client.exists(key))
    except Exception:  # noqa: BLE001
        logger.debug("webchat.typing_redis_failed", exc_info=True)
    return _local_presence.get(key, 0) > time.monotonic()


# ---------------------------------------------------------------- anti-spam --

#: New visitor sessions one IP may mint per widget per hour. A real shop page
#: mints one per browser; a spam script mints hundreds (each creating a
#: customer + waking the AI). Existing sessions are never capped here.
MAX_NEW_SESSIONS_PER_HOUR = 10
#: Visitor files one session may store per hour. Each is up to 25 MB of
#: durable storage; without a cap one session is a disk-fill vector even
#: inside the per-IP public rate bucket.
MAX_UPLOADS_PER_HOUR = 30
_local_sessions: dict[str, tuple[int, float]] = {}


async def _hourly_allow(key: str, limit: int) -> bool:
    try:
        from app.core.redis import get_redis_or_none

        client = get_redis_or_none()
        if client is not None:
            count = await client.incr(key)
            if count == 1:
                await client.expire(key, 3600)
            return count <= limit
    except Exception:  # noqa: BLE001 — fall through to the local counter
        logger.debug("webchat.spam_redis_failed", exc_info=True)
    now = time.monotonic()
    count, window_start = _local_sessions.get(key, (0, now))
    if now - window_start > 3600:
        count, window_start = 0, now
    count += 1
    _local_sessions[key] = (count, window_start)
    return count <= limit


async def allow_new_session(public_key: str, ip: str) -> bool:
    return await _hourly_allow(f"webchat:newsession:{public_key}:{ip}", MAX_NEW_SESSIONS_PER_HOUR)


async def allow_upload(public_key: str, session_key: str) -> bool:
    return await _hourly_allow(f"webchat:upload:{public_key}:{session_key}", MAX_UPLOADS_PER_HOUR)


# ------------------------------------------------------------------ storage --


class WebchatSettingsService:
    """Widget config on the webchat integration row (``config["widget"]``)."""

    @staticmethod
    async def _integration(session: AsyncSession, tenant_id: uuid.UUID):
        row = (
            await session.execute(
                text(
                    "SELECT id, config FROM integrations "
                    "WHERE tenant_id = :t AND provider = 'webchat' AND kind = 'channel' "
                    "ORDER BY created_at DESC LIMIT 1"
                ),
                {"t": tenant_id},
            )
        ).first()
        return row

    @staticmethod
    async def get(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
        row = await WebchatSettingsService._integration(session, tenant_id)
        config = row[1] if row and isinstance(row[1], dict) else {}
        return {
            "connected": row is not None,
            "public_key": config.get("public_key"),
            "widget": clean_widget_config(config.get("widget")),
        }

    @staticmethod
    async def put(session: AsyncSession, tenant_id: uuid.UUID, widget: dict) -> dict:
        row = await WebchatSettingsService._integration(session, tenant_id)
        if row is None:
            raise NotFoundError("webchat is not connected yet")
        config = dict(row[1]) if isinstance(row[1], dict) else {}
        config["widget"] = clean_widget_config(widget)
        await session.execute(
            text(
                "UPDATE integrations SET config = CAST(:c AS jsonb) "
                "WHERE id = :id AND tenant_id = :t"
            ),
            {"c": json.dumps(config), "id": row[0], "t": tenant_id},
        )
        await session.flush()
        return await WebchatSettingsService.get(session, tenant_id)

    @staticmethod
    async def tenant_facts(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
        row = (
            await session.execute(
                text("SELECT name, timezone FROM tenants WHERE id = :t"), {"t": tenant_id}
            )
        ).first()
        return {"name": (row[0] if row else "") or "", "timezone": row[1] if row else None}

    @staticmethod
    async def apply_prechat_identity(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        name: str | None,
        phone: str | None,
        email: str | None,
    ) -> None:
        """Fill the customer's blanks from prechat — never overwrite real data.

        A visitor naming themselves must not be able to rewrite the phone of
        the customer their session merged into; blanks only, and the phone
        unique index is respected by checking before writing.
        """
        if name:
            await session.execute(
                text(
                    "UPDATE customers SET name = :n WHERE id = :id AND tenant_id = :t "
                    "AND (name IS NULL OR name = '' OR name LIKE 'زائر%' OR name LIKE 'Visitor%')"
                ),
                {"n": name[:255], "id": customer_id, "t": tenant_id},
            )
        if phone:
            await session.execute(
                text(
                    "UPDATE customers SET phone = :p WHERE id = :id AND tenant_id = :t "
                    "AND (phone IS NULL OR phone = '') "
                    "AND NOT EXISTS (SELECT 1 FROM customers c2 "
                    "WHERE c2.tenant_id = :t AND c2.phone = :p AND c2.id <> :id)"
                ),
                {"p": phone[:31], "id": customer_id, "t": tenant_id},
            )
        if email:
            await session.execute(
                text(
                    "UPDATE customers SET email = :e WHERE id = :id AND tenant_id = :t "
                    "AND (email IS NULL OR email = '')"
                ),
                {"e": email[:320], "id": customer_id, "t": tenant_id},
            )
        await session.flush()

    @staticmethod
    async def customer_blocked(
        session: AsyncSession, tenant_id: uuid.UUID, session_key: str
    ) -> bool:
        row = (
            await session.execute(
                text(
                    "SELECT c.is_blocked FROM customers c "
                    "JOIN customer_identities ci ON ci.customer_id = c.id "
                    "WHERE ci.tenant_id = :t AND ci.channel = 'webchat' "
                    "AND ci.external_id = :s LIMIT 1"
                ),
                {"t": tenant_id, "s": session_key},
            )
        ).first()
        return bool(row and row[0])

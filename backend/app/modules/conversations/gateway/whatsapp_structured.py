"""The structured half of a WhatsApp message: a place, a contact card, a tapped option.

The canonical row keeps a one-line body for every message, which is what a chat list needs. But a
shared location is not the text "📍 Café 12 Nile St": it has a latitude and a longitude that open a
map, and a shared contact is a name with phone numbers, not one concatenated string. The same goes
for a tapped list option, whose `id` is what a bot routes on — the title is for humans.

Nothing here reads or writes the database. Each function takes the stored webhook body and returns a
CHECKED dict, so only known fields ever reach a browser: a hostile or broken payload yields None
rather than being passed through.
"""

from __future__ import annotations

from typing import Any

from app.core.errors import ValidationError

#: Meta's own ceiling for a contact's phone list, and for the numbers in one card.
_MAX_PHONES = 5
_MAX_CONTACTS = 10


def _number(value: Any, *, limit: float) -> float | None:
    """A coordinate, as a number Meta would send, or None. Never a guess from a string label."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not -limit <= float(value) <= limit:
        return None
    return float(value)


def _text(value: Any, limit: int = 255) -> str | None:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def parse_location(raw: Any) -> dict | None:
    """A shared place: latitude/longitude plus the name and address the customer sent.

    Both coordinates are required by Meta, so a location without them is not a location and comes
    back None instead of a half-filled card that cannot open a map.
    """
    if not isinstance(raw, dict):
        return None
    location = raw.get("location") if isinstance(raw.get("location"), dict) else raw
    latitude = _number(location.get("latitude"), limit=90)
    longitude = _number(location.get("longitude"), limit=180)
    if latitude is None or longitude is None:
        return None
    return {
        "latitude": latitude,
        "longitude": longitude,
        "name": _text(location.get("name")),
        "address": _text(location.get("address"), limit=512),
    }


def parse_contacts(raw: Any) -> list[dict] | None:
    """Shared contact cards: a name and its phone numbers, at most a handful.

    A contact with no name and no number is nothing to show, so it is dropped rather than drawn as
    an empty card.
    """
    if not isinstance(raw, dict):
        return None
    contacts = raw.get("contacts")
    if not isinstance(contacts, list):
        return None
    out: list[dict] = []
    for entry in contacts[:_MAX_CONTACTS]:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") if isinstance(entry.get("name"), dict) else {}
        phones = [
            _text(phone.get("phone"), limit=32)
            for phone in (entry.get("phones") or [])[:_MAX_PHONES]
            if isinstance(phone, dict)
        ]
        card = {
            "name": _text(name.get("formatted_name")),
            "first_name": _text(name.get("first_name")),
            "last_name": _text(name.get("last_name")),
            "phones": [phone for phone in phones if phone],
        }
        if card["name"] or card["phones"]:
            out.append(card)
    return out or None


def parse_selection(raw: Any) -> dict | None:
    """A tapped reply button or list option: the id a bot routes on, plus the words shown.

    `id` is the important half. The canonical body keeps only the title, so without this a bot
    could not tell two options apart when the merchant reused a title across sections.
    """
    if not isinstance(raw, dict):
        return None
    interactive = raw.get("interactive") if isinstance(raw.get("interactive"), dict) else None
    if interactive is None:
        button = raw.get("button") if isinstance(raw.get("button"), dict) else None
        if button is None:
            return None
        # A template quick-reply carries text and a payload, no id.
        payload = _text(button.get("payload"), limit=255)
        return {"kind": "template_button", "id": payload, "title": _text(button.get("text"))}
    for kind, key in (("button", "button_reply"), ("list", "list_reply")):
        reply = interactive.get(key)
        if isinstance(reply, dict):
            return {
                "kind": kind,
                "id": _text(reply.get("id"), limit=255),
                "title": _text(reply.get("title")),
                "description": _text(reply.get("description"), limit=255),
            }
    return None


def structured_payload(content_type: str, raw: Any) -> dict | None:
    """The checked structured payload for a message kind, or None when it has none.

    Called at READ time from the stored webhook body, the same way the order card is rebuilt, so a
    row written before this existed still gets its map or its contact card.
    """
    if content_type == "location":
        location = parse_location(raw)
        return {"type": "location", **location} if location else None
    if content_type == "contact":
        contacts = parse_contacts(raw)
        return {"type": "contacts", "contacts": contacts} if contacts else None
    if content_type in ("buttons", "list"):
        selection = parse_selection(raw)
        return {"type": "selection", **selection} if selection else None
    return None


# ---------- outbound: the shop shares its location / a contact card ----------
#
# The attach menu's Location and Contact entries. These build the exact
# objects the Cloud API takes (`type: location` / `type: contacts`) from the
# flat spec the inbox sends, refusing anything Meta would refuse — naming the
# field — before the customer waits on a provider rejection. The preview text
# is the one line the thread, list and search keep.


_LOCATION_NAME_MAX = 255
_LOCATION_ADDRESS_MAX = 512
_CONTACT_NAME_MAX = 255
_CONTACT_PHONE_MAX = 32
_CONTACT_EMAIL_MAX = 128
_CONTACT_ORG_MAX = 255


def _required_text(value: Any, where: str, *, limit: int) -> str:
    text = _text(value, limit=limit + 1)
    if not text:
        raise ValidationError(f"{where} is required")
    if len(text) > limit:
        raise ValidationError(f"{where} is at most {limit} characters")
    return text


def _optional_text(value: Any, where: str, *, limit: int) -> str | None:
    if value in (None, ""):
        return None
    return _required_text(value, where, limit=limit)


def build_location(spec: Any) -> dict:
    """The Cloud API `location` object for a shared place, or a ValidationError."""
    if not isinstance(spec, dict):
        raise ValidationError("location must be an object")
    latitude = spec.get("latitude")
    longitude = spec.get("longitude")
    # Strings from a form are fine ("30.04"); a label is not a coordinate.
    for where, value, limit in (("latitude", latitude, 90), ("longitude", longitude, 180)):
        try:
            number = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValidationError(f"location.{where} must be a number") from None
        if isinstance(value, bool) or not -limit <= number <= limit:
            raise ValidationError(f"location.{where} must be between -{limit} and {limit}")
    out: dict[str, Any] = {
        "latitude": float(latitude),  # type: ignore[arg-type]
        "longitude": float(longitude),  # type: ignore[arg-type]
    }
    name = _optional_text(spec.get("name"), "location.name", limit=_LOCATION_NAME_MAX)
    address = _optional_text(spec.get("address"), "location.address", limit=_LOCATION_ADDRESS_MAX)
    if name:
        out["name"] = name
    if address:
        out["address"] = address
    return out


def location_preview(location: dict) -> str:
    """The one line kept as the message body for a shared place."""
    parts = [location.get("name"), location.get("address")]
    text = " — ".join(part for part in parts if part)
    return f"📍 {text}" if text else "📍 الموقع"


def build_contacts(spec: Any) -> list[dict]:
    """The Cloud API `contacts` array for shared contact cards, or a ValidationError.

    One card is what the attach menu sends; a handful is what Meta accepts.
    Each card needs a formatted name and at least one phone number — a card
    with neither is nothing the customer can act on.
    """
    if not isinstance(spec, list) or not spec:
        raise ValidationError("contacts: give at least one contact card")
    if len(spec) > _MAX_CONTACTS:
        raise ValidationError(f"contacts: at most {_MAX_CONTACTS} cards")
    out: list[dict] = []
    for index, entry in enumerate(spec):
        where = f"contacts[{index}]"
        if not isinstance(entry, dict):
            raise ValidationError(f"{where} must be an object")
        raw_name = entry.get("name")
        if isinstance(raw_name, dict):
            formatted = raw_name.get("formatted_name")
            first = _optional_text(
                raw_name.get("first_name"), f"{where}.name.first_name", limit=_CONTACT_NAME_MAX
            )
            last = _optional_text(
                raw_name.get("last_name"), f"{where}.name.last_name", limit=_CONTACT_NAME_MAX
            )
        else:
            formatted, first, last = raw_name, None, None
        name: dict[str, Any] = {
            "formatted_name": _required_text(formatted, f"{where}.name", limit=_CONTACT_NAME_MAX)
        }
        if first:
            name["first_name"] = first
        if last:
            name["last_name"] = last
        raw_phones = entry.get("phones")
        if not isinstance(raw_phones, list) or not raw_phones:
            raise ValidationError(f"{where}.phones: give at least one phone number")
        if len(raw_phones) > _MAX_PHONES:
            raise ValidationError(f"{where}.phones: at most {_MAX_PHONES} numbers")
        phones = []
        for phone in raw_phones:
            value = phone.get("phone") if isinstance(phone, dict) else phone
            phones.append(
                {"phone": _required_text(value, f"{where}.phones", limit=_CONTACT_PHONE_MAX)}
            )
        card: dict[str, Any] = {"name": name, "phones": phones}
        email = _optional_text(entry.get("email"), f"{where}.email", limit=_CONTACT_EMAIL_MAX)
        if email:
            if "@" not in email:
                raise ValidationError(f"{where}.email must be an email address")
            card["emails"] = [{"email": email}]
        org = _optional_text(entry.get("org"), f"{where}.org", limit=_CONTACT_ORG_MAX)
        if org:
            card["org"] = {"company": org}
        out.append(card)
    return out


def contacts_preview(contacts: list[dict]) -> str:
    """The one line kept as the message body for shared contact cards."""
    lines = []
    for card in contacts:
        name = (card.get("name") or {}).get("formatted_name") or ""
        phone = ((card.get("phones") or [{}])[0]).get("phone") or ""
        lines.append(" ".join(part for part in (name, phone) if part))
    return "\n".join(line for line in lines if line) or "[contacts]"

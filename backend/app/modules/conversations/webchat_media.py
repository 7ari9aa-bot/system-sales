"""Files a website visitor may attach in webchat — our own limits, checked on bytes.

The widget is a public surface, so the allowlist is narrower than the staff
composer's: pictures, short video/audio and office documents. No SVG/HTML
(script carriers), no archives, no executables. The declared content type is
never trusted alone — the magic bytes must agree, exactly like the staff
upload path (``outbound_media``), whose WhatsApp wording does not fit here.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.errors import ValidationError
from app.modules.conversations.outbound_media import normalize_mime, safe_filename

MB = 1024 * 1024

MAX_BYTES = {
    "image": 10 * MB,
    "video": 25 * MB,
    "audio": 16 * MB,
    "document": 25 * MB,
}
ABSOLUTE_MAX_BYTES = max(MAX_BYTES.values())

_KIND_BY_MIME = {
    "image/jpeg": "image",
    "image/png": "image",
    "image/gif": "image",
    "image/webp": "image",
    "video/mp4": "video",
    "video/webm": "video",
    "video/quicktime": "video",
    "audio/mpeg": "audio",
    "audio/mp4": "audio",
    "audio/ogg": "audio",
    "audio/wav": "audio",
    "audio/x-wav": "audio",
    "application/pdf": "document",
    "text/plain": "document",
    "application/msword": "document",
    "application/vnd.ms-excel": "document",
    "application/vnd.ms-powerpoint": "document",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "document",
}

ACCEPT = ",".join(sorted(_KIND_BY_MIME))


def _starts(*prefixes: bytes):
    return lambda d: any(d.startswith(p) for p in prefixes)


_SIGNATURE = {
    "image/jpeg": _starts(b"\xff\xd8\xff"),
    "image/png": _starts(b"\x89PNG\r\n\x1a\n"),
    "image/gif": _starts(b"GIF87a", b"GIF89a"),
    "image/webp": lambda d: len(d) >= 12 and d[:4] == b"RIFF" and d[8:12] == b"WEBP",
    "video/mp4": lambda d: len(d) >= 12 and d[4:8] == b"ftyp",
    "video/quicktime": lambda d: len(d) >= 12 and d[4:8] == b"ftyp",
    "video/webm": _starts(b"\x1a\x45\xdf\xa3"),
    "audio/mpeg": lambda d: (
        d.startswith(b"ID3") or (len(d) >= 2 and d[0] == 0xFF and d[1] & 0xE0 == 0xE0)
    ),
    "audio/mp4": lambda d: len(d) >= 12 and d[4:8] == b"ftyp",
    "audio/ogg": _starts(b"OggS"),
    "audio/wav": lambda d: len(d) >= 12 and d[:4] == b"RIFF" and d[8:12] == b"WAVE",
    "audio/x-wav": lambda d: len(d) >= 12 and d[:4] == b"RIFF" and d[8:12] == b"WAVE",
    "application/pdf": _starts(b"%PDF-"),
    # Plain text has no magic: refuse anything that looks like markup/binary.
    "text/plain": lambda d: b"\x00" not in d[:1024] and not d.lstrip()[:1] == b"<",
    "application/msword": _starts(b"\xd0\xcf\x11\xe0"),
    "application/vnd.ms-excel": _starts(b"\xd0\xcf\x11\xe0"),
    "application/vnd.ms-powerpoint": _starts(b"\xd0\xcf\x11\xe0"),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": _starts(
        b"PK\x03\x04"
    ),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": _starts(b"PK\x03\x04"),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": _starts(
        b"PK\x03\x04"
    ),
}

# Canonical messages.content_type for a kind (§155 vocabulary).
CONTENT_TYPE = {"image": "image", "video": "video", "audio": "voice", "document": "file"}


@dataclass(frozen=True)
class WebchatMediaSpec:
    mime: str
    kind: str  # image | video | audio | document
    size: int
    filename: str

    @property
    def content_type(self) -> str:
        return CONTENT_TYPE[self.kind]


def check_webchat_media(
    *, content_type: str | None, data: bytes, filename: str | None
) -> WebchatMediaSpec:
    """Validate a visitor upload and say what it is. Raises ``ValidationError``."""
    mime = normalize_mime(content_type)
    kind = _KIND_BY_MIME.get(mime)
    if kind is None:
        raise ValidationError(
            f"{mime or 'this file type'} cannot be sent in website chat",
            details={"reason": "unsupported_type", "content_type": mime},
        )
    if not data:
        raise ValidationError("the file is empty", details={"reason": "empty"})
    if not _SIGNATURE[mime](data):
        raise ValidationError(
            "the file's content does not match its type",
            details={"reason": "content_mismatch", "content_type": mime},
        )
    limit = MAX_BYTES[kind]
    if len(data) > limit:
        raise ValidationError(
            f"a {kind} can be at most {limit // MB} MB in website chat",
            details={"reason": "too_large", "kind": kind, "max_bytes": limit, "size": len(data)},
        )
    return WebchatMediaSpec(mime=mime, kind=kind, size=len(data), filename=safe_filename(filename))

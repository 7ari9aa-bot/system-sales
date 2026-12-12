"""Product-image facts extracted from the bytes themselves.

FIHRIST stored product images as a URL and nothing else: no dimensions, no
byte size, no fingerprint. Marketing cannot judge whether an image is fit to
publish (Meta's catalog rejects images under 500x500 and recommends
1080x1080) from a URL string, and the merchant was never told their photo is
too weak until a channel refused it.

This module reads the facts out of the image header — PNG IHDR, JPEG SOF
(with EXIF orientation applied, so a portrait phone photo reports portrait
dimensions), GIF logical screen, WebP VP8/VP8L/VP8X, BMP DIB, AVIF ``ispe``
— plus the SHA-256 fingerprint of the exact bytes. Header parsing is exact
for dimensions and needs no imaging dependency (Pillow is not a project
dependency; adding one for six header formats would be the heavier change).
It deliberately does NOT decode pixels: blur/sharpness judgement needs a
decoder and is recorded as a known gap, not faked from file size.

Pure standard library, no I/O: callers fetch bytes through
``app.core.storage`` (SSRF-guarded) and hand them here.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field

# Meta catalog / Instagram publish floor and recommendation. The shortest
# side decides: a 2000x400 banner is not a publishable product shot.
MIN_PUBLISHABLE_SIDE = 500
RECOMMENDED_SIDE = 1080
# Beyond this the channel crops the product out of frame.
MAX_ASPECT_RATIO = 2.5
# JPEG/WebP under ~0.05 bytes/pixel at publishable size is visibly
# over-compressed (blocking artefacts on fabric texture). A warning signal,
# never a blocker on its own: a plain white-background shot compresses
# legitimately far below a busy one.
HEAVY_COMPRESSION_BYTES_PER_PIXEL = 0.05

QUALITY_GOOD = "good"
QUALITY_USABLE = "usable"
QUALITY_WEAK = "weak"


class ImageProbeError(ValueError):
    """The bytes are not a readable image of a supported format.

    ``reason`` is a stable machine code (``unsupported_format``,
    ``truncated``, ``corrupt_header``) so the caller can persist WHY an
    image could not be assessed instead of a bare failure.
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class ImageFacts:
    format: str  # jpeg | png | gif | webp | bmp | avif
    width: int  # display width (EXIF orientation applied for JPEG)
    height: int
    byte_size: int
    sha256: str
    orientation: int | None = None  # EXIF orientation when present

    @property
    def shortest_side(self) -> int:
        return min(self.width, self.height)

    @property
    def aspect_ratio(self) -> float:
        return max(self.width, self.height) / max(1, min(self.width, self.height))


@dataclass(frozen=True)
class QualityVerdict:
    tier: str  # good | usable | weak
    issues: tuple[str, ...] = field(default_factory=tuple)


def probe_image(data: bytes) -> ImageFacts:
    """Extract format/dimensions/fingerprint, or raise ImageProbeError."""
    if not data:
        raise ImageProbeError("truncated", "empty image bytes")
    sha256 = hashlib.sha256(data).hexdigest()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        width, height = _png_dimensions(data)
        return ImageFacts("png", width, height, len(data), sha256)
    if data.startswith(b"\xff\xd8"):
        width, height, orientation = _jpeg_dimensions(data)
        if orientation in (5, 6, 7, 8):
            width, height = height, width
        return ImageFacts("jpeg", width, height, len(data), sha256, orientation)
    if data.startswith((b"GIF87a", b"GIF89a")):
        width, height = _gif_dimensions(data)
        return ImageFacts("gif", width, height, len(data), sha256)
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        width, height = _webp_dimensions(data)
        return ImageFacts("webp", width, height, len(data), sha256)
    if data.startswith(b"BM"):
        width, height = _bmp_dimensions(data)
        return ImageFacts("bmp", width, height, len(data), sha256)
    if (
        len(data) >= 12
        and data[4:8] == b"ftyp"
        and data[8:12]
        in (
            b"avif",
            b"avis",
            b"heic",
            b"heix",
            b"mif1",
        )
    ):
        width, height = _ispe_dimensions(data)
        return ImageFacts("avif", width, height, len(data), sha256)
    raise ImageProbeError("unsupported_format", "unrecognised image signature")


def assess_quality(facts: ImageFacts) -> QualityVerdict:
    """Tier an image for marketing publication from its measured facts."""
    issues: list[str] = []
    shortest = facts.shortest_side
    if shortest < MIN_PUBLISHABLE_SIDE:
        tier = QUALITY_WEAK
        issues.append("too_small")
    elif shortest < RECOMMENDED_SIDE:
        tier = QUALITY_USABLE
        issues.append("below_recommended_size")
    else:
        tier = QUALITY_GOOD
    if facts.aspect_ratio > MAX_ASPECT_RATIO:
        issues.append("extreme_aspect_ratio")
        if tier == QUALITY_GOOD:
            tier = QUALITY_USABLE
    pixels = facts.width * facts.height
    if (
        facts.format in ("jpeg", "webp")
        and pixels >= MIN_PUBLISHABLE_SIDE * MIN_PUBLISHABLE_SIDE
        and facts.byte_size / pixels < HEAVY_COMPRESSION_BYTES_PER_PIXEL
    ):
        issues.append("heavily_compressed")
    return QualityVerdict(tier=tier, issues=tuple(issues))


# --- per-format header readers -------------------------------------------


def _png_dimensions(data: bytes) -> tuple[int, int]:
    # 8-byte signature, then IHDR chunk: length(4) type(4) width(4) height(4).
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise ImageProbeError("truncated", "PNG without a complete IHDR")
    width, height = struct.unpack(">II", data[16:24])
    if width == 0 or height == 0:
        raise ImageProbeError("corrupt_header", "PNG IHDR declares a zero dimension")
    return width, height


def _gif_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 10:
        raise ImageProbeError("truncated", "GIF without a logical screen descriptor")
    width, height = struct.unpack("<HH", data[6:10])
    if width == 0 or height == 0:
        raise ImageProbeError("corrupt_header", "GIF declares a zero dimension")
    return width, height


def _bmp_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 18:
        raise ImageProbeError("truncated", "BMP without a DIB header")
    dib_size = struct.unpack("<I", data[14:18])[0]
    if dib_size == 12:  # BITMAPCOREHEADER: uint16 dimensions
        if len(data) < 22:
            raise ImageProbeError("truncated", "BMP core header is incomplete")
        width, height = struct.unpack("<HH", data[18:22])
    elif dib_size >= 40:  # BITMAPINFOHEADER and later: int32, height may be negative (top-down)
        if len(data) < 26:
            raise ImageProbeError("truncated", "BMP info header is incomplete")
        width, height = struct.unpack("<ii", data[18:26])
        height = abs(height)
    else:
        raise ImageProbeError("corrupt_header", f"unknown BMP DIB header size {dib_size}")
    if width <= 0 or height == 0:
        raise ImageProbeError("corrupt_header", "BMP declares a zero dimension")
    return width, height


def _webp_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 21:
        raise ImageProbeError("truncated", "WebP without a first chunk")
    chunk = data[12:16]
    if chunk == b"VP8X":
        # flags(1) reserved(3) canvas width-1 (24-bit LE) height-1 (24-bit LE)
        if len(data) < 30:
            raise ImageProbeError("truncated", "WebP VP8X chunk is incomplete")
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return width, height
    if chunk == b"VP8L":
        # signature byte 0x2f, then width-1 and height-1 as 14-bit fields.
        if len(data) < 25 or data[20] != 0x2F:
            raise ImageProbeError("corrupt_header", "WebP VP8L signature missing")
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 ":
        # frame tag(3) start code 9d 01 2a, then 14-bit width/height with scale bits.
        if len(data) < 30 or data[23:26] != b"\x9d\x01\x2a":
            raise ImageProbeError("corrupt_header", "WebP VP8 frame header missing")
        width = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        height = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        if width == 0 or height == 0:
            raise ImageProbeError("corrupt_header", "WebP VP8 declares a zero dimension")
        return width, height
    raise ImageProbeError("unsupported_format", f"unknown WebP chunk {chunk!r}")


_JPEG_SOF_MARKERS = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)
_JPEG_STANDALONE = frozenset({0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8})


def _jpeg_dimensions(data: bytes) -> tuple[int, int, int | None]:
    """Walk JPEG segments to the start-of-frame; collect EXIF orientation."""
    pos = 2  # past SOI
    orientation: int | None = None
    size = len(data)
    while pos + 4 <= size:
        if data[pos] != 0xFF:
            raise ImageProbeError("corrupt_header", "JPEG segment does not start with 0xFF")
        marker = data[pos + 1]
        # Padding 0xFF bytes before a marker are legal.
        while marker == 0xFF and pos + 2 < size:
            pos += 1
            marker = data[pos + 1]
        if marker in _JPEG_STANDALONE:
            pos += 2
            continue
        if marker == 0xD9 or marker == 0xDA:  # EOI / SOS before any SOF: no frame header
            break
        segment_length = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        if segment_length < 2 or pos + 2 + segment_length > size:
            raise ImageProbeError("truncated", "JPEG segment overruns the file")
        payload = data[pos + 4 : pos + 2 + segment_length]
        if marker in _JPEG_SOF_MARKERS:
            if len(payload) < 5:
                raise ImageProbeError("truncated", "JPEG start-of-frame is incomplete")
            height, width = struct.unpack(">HH", payload[1:5])
            if width == 0 or height == 0:
                raise ImageProbeError("corrupt_header", "JPEG declares a zero dimension")
            return width, height, orientation
        if marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            orientation = _exif_orientation(payload[6:]) or orientation
        pos += 2 + segment_length
    raise ImageProbeError("corrupt_header", "JPEG has no start-of-frame segment")


def _exif_orientation(tiff: bytes) -> int | None:
    """IFD0 tag 0x0112 from a TIFF block; None when absent/unreadable."""
    try:
        if len(tiff) < 8:
            return None
        endian = "<" if tiff[:2] == b"II" else ">" if tiff[:2] == b"MM" else None
        if endian is None:
            return None
        ifd_offset = struct.unpack(endian + "I", tiff[4:8])[0]
        if ifd_offset + 2 > len(tiff):
            return None
        entries = struct.unpack(endian + "H", tiff[ifd_offset : ifd_offset + 2])[0]
        for index in range(entries):
            entry = ifd_offset + 2 + index * 12
            if entry + 12 > len(tiff):
                return None
            tag, _type, _count = struct.unpack(endian + "HHI", tiff[entry : entry + 8])
            if tag == 0x0112:
                value = struct.unpack(endian + "H", tiff[entry + 8 : entry + 10])[0]
                return value if 1 <= value <= 8 else None
    except struct.error:
        return None
    return None


def _ispe_dimensions(data: bytes) -> tuple[int, int]:
    """AVIF/HEIF image spatial extents: scan (bounded) for the ispe box."""
    # The meta box sits near the head of the file; bound the scan so a
    # hostile 10 MB body cannot turn this into a full-buffer search loop.
    window = data[: 256 * 1024]
    index = window.find(b"ispe")
    while index != -1:
        # box: size(4) 'ispe' version/flags(4) width(4) height(4)
        if index + 16 <= len(window):
            width, height = struct.unpack(">II", window[index + 8 : index + 16])
            if 0 < width <= 100_000 and 0 < height <= 100_000:
                return width, height
        index = window.find(b"ispe", index + 4)
    raise ImageProbeError("corrupt_header", "AVIF/HEIF without a readable ispe box")

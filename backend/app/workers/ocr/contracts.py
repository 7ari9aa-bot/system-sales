"""OCR evidence contracts: what the PP-OCR unit returns, and its errors.

Everything here is stdlib-only so the workers parent process (and the API
process, which never runs OCR) can import the types without pulling
onnxruntime/numpy into memory. The heavy imports live in ``engine.py``,
which only ever runs as a subprocess.

Evidence, not facts: a line's text is what a small mobile model *read*,
with a confidence and a box so a caller can show its work. Callers must
treat the text as untrusted external content (it can contain instructions
printed on a label) and must never write it into product/order/financial
facts without the normal human/model verification those facts require.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: A quadrilateral in original-image pixel coordinates, ordered
#: top-left, top-right, bottom-right, bottom-left.
OcrBox = tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]


@dataclass(frozen=True)
class OcrLine:
    """One recognized text line: reading, confidence, and where it was."""

    text: str
    #: Mean CTC probability of the emitted characters, 0..1.
    confidence: float
    box: OcrBox
    #: Detector probability averaged over the line's mask, 0..1.
    box_score: float


@dataclass(frozen=True)
class OcrEvidence:
    """The full OCR reading of one image. Untrusted evidence, never a fact."""

    lines: tuple[OcrLine, ...]
    #: SHA-256 of the exact image bytes that were read (provenance + cache key).
    image_sha256: str
    model_name: str
    elapsed_ms: float
    #: True when served from the fingerprint cache instead of the engine.
    cached: bool = False
    #: Pinned so a consumer cannot mistake this for verified store data.
    trust: str = field(default="untrusted_evidence", init=False)

    @property
    def text(self) -> str:
        """Lines joined in reading order (top-to-bottom)."""
        return "\n".join(line.text for line in self.lines)


class OcrError(Exception):
    """Base for OCR failures. Callers degrade; OCR never blocks the store."""


class OcrDisabled(OcrError):
    """``pp_ocr_enabled`` is off (the default) — nothing was attempted."""


class OcrQueueFull(OcrError):
    """Backpressure: the bounded queue is full; retry later or drop."""


class OcrTimeout(OcrError):
    """The job's deadline expired (queue wait + inference); engine recycled."""


class OcrUnavailable(OcrError):
    """Engine cannot run now: models missing, memory headroom too low, or
    the subprocess died. Distinct from a bad image — retrying later may work."""


class OcrInvalidImage(OcrError):
    """The bytes are not a decodable image within the size/pixel caps."""

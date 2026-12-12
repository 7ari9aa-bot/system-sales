"""PP-OCRv5 Arabic Mobile as a logical unit inside ``system-workers``.

Flag-gated (``pp_ocr_enabled``, default off), ONNX-only, one subprocess,
concurrency 1, bounded queue with backpressure, fingerprint cache, and
evidence (text/confidence/boxes) out — never facts. See ``service.py`` for
the resource contract and ``docs/PP_OCR_WORKERS.md`` for operations.
"""

from app.workers.ocr.contracts import (
    OcrDisabled,
    OcrError,
    OcrEvidence,
    OcrInvalidImage,
    OcrLine,
    OcrQueueFull,
    OcrTimeout,
    OcrUnavailable,
)
from app.workers.ocr.service import OcrConfig, OcrService, get_ocr_service, set_ocr_service

__all__ = [
    "OcrConfig",
    "OcrDisabled",
    "OcrError",
    "OcrEvidence",
    "OcrInvalidImage",
    "OcrLine",
    "OcrQueueFull",
    "OcrService",
    "OcrTimeout",
    "OcrUnavailable",
    "get_ocr_service",
    "set_ocr_service",
]

"""Pinned PP-OCRv5 Arabic Mobile ONNX artifacts (single source of truth).

The weights are NOT committed to this public repository and are NOT fetched
at runtime. ``backend/scripts/fetch_pp_ocr_models.py`` downloads exactly
these files at image-build time (best-effort: a model-CDN outage must never
block a backend deploy — see ``infra/Dockerfile.backend``) and the engine
re-verifies every SHA-256 before loading a session, failing closed on any
mismatch. Upstream is PaddlePaddle's own ONNX export on Hugging Face
(Apache-2.0), pinned by revision so a silent upstream change cannot ride
into production: bumping a model means bumping the revision AND the hashes
here, deliberately, in one commit.

Sizes: detector 4,826,518 bytes, Arabic recognizer 7,998,947 bytes. The
full PaddlePaddle/PaddleOCR stack is deliberately absent — ONNX Runtime
only, in a subprocess (see ``service.py``) — because the production
``system-workers`` container is 0.2 vCPU / 512 MB shared with the message
and webhook pools.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelArtifact:
    """One pinned file: where it lives in the model dir, where it came from."""

    #: Path relative to the model directory.
    relative_path: str
    #: Pinned download URL (revision-addressed, never a moving branch).
    url: str
    sha256: str
    size_bytes: int


MODEL_NAME = "PP-OCRv5_mobile_det+arabic_PP-OCRv5_mobile_rec (ONNX)"

#: Default in-image location; ``PP_OCR_MODEL_DIR`` overrides it.
DEFAULT_MODEL_DIR = "/app/models/pp-ocrv5-arabic-mobile"

ARTIFACTS: tuple[ModelArtifact, ...] = (
    ModelArtifact(
        relative_path="det/inference.onnx",
        url=(
            "https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx/resolve/"
            "e6f4fa85f00e168c862bc462aebca69eef9b3d3d/inference.onnx"
        ),
        sha256="a431985659dc921974177a95adcfbb90fd9e51989a5e04d70d0b75f597b6e61d",
        size_bytes=4_826_518,
    ),
    ModelArtifact(
        relative_path="det/inference.yml",
        url=(
            "https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx/resolve/"
            "e6f4fa85f00e168c862bc462aebca69eef9b3d3d/inference.yml"
        ),
        sha256="98069072e1b6b37d727fd9d9f11725faa46d6ea0de012f2ed26caea011c37699",
        size_bytes=903,
    ),
    ModelArtifact(
        relative_path="rec/inference.onnx",
        url=(
            "https://huggingface.co/PaddlePaddle/arabic_PP-OCRv5_mobile_rec_onnx/resolve/"
            "14aaedcd75825982689ecf5cd64ab33ee083215a/inference.onnx"
        ),
        sha256="799113ebf267fbe742deb99eb36e8d42c9ddc5291ceacf92add41b4d52a59110",
        size_bytes=7_998_947,
    ),
    ModelArtifact(
        relative_path="rec/inference.yml",
        url=(
            "https://huggingface.co/PaddlePaddle/arabic_PP-OCRv5_mobile_rec_onnx/resolve/"
            "14aaedcd75825982689ecf5cd64ab33ee083215a/inference.yml"
        ),
        sha256="21368419e6c016c31db55d316d59e11c128e1913e6e6fe10287084710043d3a6",
        size_bytes=6_165,
    ),
)

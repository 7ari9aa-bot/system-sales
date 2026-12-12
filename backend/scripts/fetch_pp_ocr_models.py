"""Fetch the pinned PP-OCRv5 Arabic Mobile ONNX models at image-build time.

Downloads exactly the artifacts in ``app.workers.ocr.manifest`` (official
PaddlePaddle ONNX exports, revision-pinned, SHA-256-verified) into the
model directory the workers OCR unit reads. Weights are not committed to
this public repo and are never fetched at runtime.

Best-effort by design (``--best-effort``, used by infra/Dockerfile.backend):
the OCR unit is flag-off and lowest priority, so a model-CDN outage must
never block a backend deploy that messages/webhooks depend on. A failed
fetch leaves the model dir absent, the build log says so loudly, and the
OCR service refuses to run until models are present. Without the flag the
script exits non-zero on any failure (operator/manual use).

Usage: python scripts/fetch_pp_ocr_models.py [--dest DIR] [--best-effort]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers.ocr.manifest import ARTIFACTS, DEFAULT_MODEL_DIR  # noqa: E402


def fetch_one(url: str, dest: Path, sha256: str, size_bytes: int) -> None:
    if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha256:
        print(f"pp-ocr model present, hash ok: {dest}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "fihrist-pp-ocr-fetch"})
            with urllib.request.urlopen(request, timeout=120) as response:
                data = response.read()
            if len(data) != size_bytes:
                raise ValueError(f"size {len(data)} != pinned {size_bytes}")
            digest = hashlib.sha256(data).hexdigest()
            if digest != sha256:
                raise ValueError(f"sha256 {digest} != pinned {sha256}")
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
            print(f"pp-ocr model fetched, hash ok: {dest} ({size_bytes} bytes)")
            return
        except Exception as exc:  # noqa: BLE001 — retry, then report
            last_error = exc
            print(f"pp-ocr fetch attempt {attempt + 1} failed for {url}: {exc}", file=sys.stderr)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"could not fetch {url}: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=DEFAULT_MODEL_DIR)
    parser.add_argument("--best-effort", action="store_true")
    args = parser.parse_args()
    dest_root = Path(args.dest)
    try:
        for artifact in ARTIFACTS:
            fetch_one(
                artifact.url,
                dest_root / artifact.relative_path,
                artifact.sha256,
                artifact.size_bytes,
            )
    except Exception as exc:  # noqa: BLE001
        print(f"PP-OCR MODELS NOT FETCHED: {exc}", file=sys.stderr)
        if args.best_effort:
            print(
                "Continuing build without OCR models: pp_ocr stays unavailable "
                "(flag off by default) until an image build fetches them.",
                file=sys.stderr,
            )
            return 0
        return 1
    print(f"pp-ocr models ready under {dest_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""PP-OCRv5 Arabic Mobile inference engine — subprocess only, ONNX only.

Run by :mod:`app.workers.ocr.service` as ``python -m app.workers.ocr.engine``;
never imported by the API or workers parent process (it pulls numpy +
onnxruntime). Protocol: length-prefixed JSON header + raw image bytes on
stdin, length-prefixed JSON evidence on stdout, logs on stderr.

Pipeline (the official PP-OCRv5 mobile pair, Apache-2.0):
``PP-OCRv5_mobile_det`` (DBNet) finds text lines, each line is perspective-
cropped and read by ``arabic_PP-OCRv5_mobile_rec`` (CTC). Pre/post-processing
follows the models' own ``inference.yml`` (det: BGR, long side 960, ImageNet
normalization, thresh 0.3 / box_thresh 0.6 / unclip 1.5; rec: BGR, height
48, ``(x/255-0.5)/0.5``). No OpenCV: connected components, min-area rects
and the perspective warp are numpy, keeping the child small enough to share
a 512 MB container with the message/webhook pools.

Resource contract: 1 thread everywhere, ``nice``\\ d below the pools,
``RLIMIT_AS`` cap, idle self-exit (memory returns to the container), image
byte/pixel caps checked before decode. Model files are SHA-256-verified
against :mod:`app.workers.ocr.manifest` before any session loads.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import select
import struct
import sys
import time
from pathlib import Path


def _apply_early_limits(argv: list[str]) -> None:
    """Cap address space + drop scheduling priority BEFORE numpy/onnxruntime
    import, so the rlimit covers their mappings too. Parsed by hand because
    argparse runs after imports; unknown args are argparse's problem later."""
    memory_mb = 0
    nice = 0
    for index, arg in enumerate(argv):
        if arg == "--memory-limit-mb" and index + 1 < len(argv):
            memory_mb = int(argv[index + 1])
        elif arg == "--nice" and index + 1 < len(argv):
            nice = int(argv[index + 1])
    if nice:
        try:
            os.nice(nice)
        except OSError:
            pass
    if memory_mb > 0:
        limit = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


_apply_early_limits(sys.argv[1:])

import numpy as np  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from app.workers.ocr.manifest import ARTIFACTS, MODEL_NAME  # noqa: E402

_HEADER = struct.Struct(">I")
#: Decode-bomb guard: reject before allocating the pixel buffer.
MAX_IMAGE_PIXELS = 25_000_000
MAX_LINES = 100
_REC_HEIGHT = 48
_REC_MAX_WIDTH = 640
_DET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_DET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# Character dictionary (from rec/inference.yml; no yaml dependency)
# --------------------------------------------------------------------------


def parse_character_dict(yml_text: str) -> list[str]:
    """Extract ``PostProcess.character_dict`` entries from inference.yml.

    Entries are one per line under ``character_dict:``; values may be plain,
    single-quoted (``''`` escapes a quote) or double-quoted.
    """
    entries: list[str] = []
    in_dict = False
    for raw_line in yml_text.splitlines():
        stripped = raw_line.strip()
        if stripped == "character_dict:":
            in_dict = True
            continue
        if in_dict:
            if not stripped.startswith("- "):
                if stripped:
                    break
                continue
            value = stripped[2:].strip()
            if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
                value = value[1:-1].replace("''", "'")
            elif len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                value = json.loads(value)
            entries.append(value)
    if not entries:
        raise ValueError("character_dict not found in inference.yml")
    return entries


def reorder_arabic(text: str) -> str:
    """Visual-order CTC output → logical (reading) order.

    The Arabic recognizer emits characters left-to-right as they appear on
    the line, so Arabic runs come out reversed. Reversing the whole string
    (PaddleOCR's ``pred_reverse``) also reverses embedded Latin/digit runs
    (``250`` → ``052``), so this reverses by token: a run of ASCII
    alphanumerics stays intact, every other character is its own token.
    """
    tokens: list[str] = []
    run = ""
    for char in text:
        if char.isascii() and char.isalnum():
            run += char
            continue
        if run:
            tokens.append(run)
            run = ""
        tokens.append(char)
    if run:
        tokens.append(run)
    return "".join(reversed(tokens))


def ctc_decode(probs: np.ndarray, dictionary: list[str]) -> tuple[str, float]:
    """Greedy CTC decode. ``probs`` is [timesteps, classes]; class 0 is the
    blank, classes 1..len(dictionary) map to dictionary entries (the caller
    appends the space character PaddleOCR adds)."""
    if probs.ndim != 2 or probs.shape[0] == 0:
        return "", 0.0
    best = np.argmax(probs, axis=1)
    best_prob = np.max(probs, axis=1)
    chars: list[str] = []
    confidences: list[float] = []
    previous = 0
    for index, cls in enumerate(best):
        cls = int(cls)
        if cls != 0 and cls != previous and cls - 1 < len(dictionary):
            chars.append(dictionary[cls - 1])
            confidences.append(float(best_prob[index]))
        previous = cls
    if not chars:
        return "", 0.0
    text = reorder_arabic("".join(chars)).strip()
    return text, float(sum(confidences) / len(confidences))


# --------------------------------------------------------------------------
# DBNet post-processing (numpy only, no OpenCV)
# --------------------------------------------------------------------------


def _connected_components(mask: np.ndarray, prob: np.ndarray) -> list[dict]:
    """Label mask components via row runs + union-find.

    Returns per-component boundary points, pixel count and mean probability.
    Runs keep this O(pixels) in numpy plus O(runs) in Python — text masks
    have few runs, so a 960px map stays cheap on 0.2 vCPU.
    """
    height, width = mask.shape
    runs: list[tuple[int, int, int]] = []  # (y, x0, x1 inclusive)
    row_run_ids: list[list[int]] = []
    for y in range(height):
        row = mask[y]
        if not row.any():
            row_run_ids.append([])
            continue
        edges = np.diff(np.concatenate(([0], row.view(np.int8), [0])))
        starts = np.flatnonzero(edges == 1)
        ends = np.flatnonzero(edges == -1) - 1
        ids = []
        for x0, x1 in zip(starts, ends, strict=True):
            ids.append(len(runs))
            runs.append((y, int(x0), int(x1)))
        row_run_ids.append(ids)

    parent = list(range(len(runs)))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for y in range(1, height):
        prev_ids, curr_ids = row_run_ids[y - 1], row_run_ids[y]
        i = j = 0
        while i < len(prev_ids) and j < len(curr_ids):
            _, px0, px1 = runs[prev_ids[i]]
            _, cx0, cx1 = runs[curr_ids[j]]
            if cx1 < px0 - 1:
                j += 1
            elif px1 < cx0 - 1:
                i += 1
            else:
                union(prev_ids[i], curr_ids[j])
                if px1 < cx1:
                    i += 1
                else:
                    j += 1

    components: dict[int, dict] = {}
    for run_id, (y, x0, x1) in enumerate(runs):
        root = find(run_id)
        comp = components.setdefault(root, {"points": [], "pixels": 0, "prob_sum": 0.0})
        comp["points"].append((x0, y))
        comp["points"].append((x1, y))
        comp["pixels"] += x1 - x0 + 1
        comp["prob_sum"] += float(prob[y, x0 : x1 + 1].sum())
    for comp in components.values():
        comp["score"] = comp["prob_sum"] / max(1, comp["pixels"])
    return list(components.values())


def _convex_hull(points: list[tuple[int, int]]) -> list[tuple[float, float]]:
    unique = sorted(set(points))
    if len(unique) <= 2:
        return [(float(x), float(y)) for x, y in unique]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[int, int]] = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[int, int]] = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    hull = lower[:-1] + upper[:-1]
    return [(float(x), float(y)) for x, y in hull]


def _min_area_rect(points: list[tuple[int, int]]) -> np.ndarray | None:
    """Rotating-calipers min-area rectangle; corners TL,TR,BR,BL."""
    hull = _convex_hull(points)
    if len(hull) < 3:
        return None
    if len(hull) > 200:  # bound the O(h^2) sweep on noisy masks
        step = len(hull) / 200
        hull = [hull[int(i * step)] for i in range(200)]
    pts = np.array(hull, dtype=np.float64)
    best: tuple[float, np.ndarray] | None = None
    for i in range(len(pts)):
        edge = pts[(i + 1) % len(pts)] - pts[i]
        norm = float(np.hypot(edge[0], edge[1]))
        if norm == 0:
            continue
        axis_u = edge / norm
        axis_v = np.array([-axis_u[1], axis_u[0]])
        proj_u = pts @ axis_u
        proj_v = pts @ axis_v
        area = (proj_u.max() - proj_u.min()) * (proj_v.max() - proj_v.min())
        if best is None or area < best[0]:
            corners_uv = np.array(
                [
                    [proj_u.min(), proj_v.min()],
                    [proj_u.max(), proj_v.min()],
                    [proj_u.max(), proj_v.max()],
                    [proj_u.min(), proj_v.max()],
                ]
            )
            corners = corners_uv[:, :1] * axis_u + corners_uv[:, 1:] * axis_v
            best = (float(area), corners)
    if best is None:
        return None
    return _order_corners(best[1])


def _order_corners(corners: np.ndarray) -> np.ndarray:
    """Order 4 corners TL,TR,BR,BL (clockwise from the top-left-most)."""
    center = corners.mean(axis=0)
    angles = np.arctan2(corners[:, 1] - center[1], corners[:, 0] - center[0])
    ordered = corners[np.argsort(angles)]  # CCW in image coords (y down) = CW visually
    start = int(np.argmin(ordered[:, 0] + ordered[:, 1]))
    return np.roll(ordered, -start, axis=0)


def _unclip(corners: np.ndarray, ratio: float = 1.5) -> np.ndarray:
    """DB unclip: expand the rect outward by area*ratio/perimeter."""
    width = float(np.hypot(*(corners[1] - corners[0])))
    height = float(np.hypot(*(corners[3] - corners[0])))
    if width == 0 or height == 0:
        return corners
    distance = width * height * ratio / (2.0 * (width + height))
    center = corners.mean(axis=0)
    axis_u = (corners[1] - corners[0]) / width
    axis_v = (corners[3] - corners[0]) / height
    half_w, half_h = width / 2.0 + distance, height / 2.0 + distance
    return np.array(
        [
            center - axis_u * half_w - axis_v * half_h,
            center + axis_u * half_w - axis_v * half_h,
            center + axis_u * half_w + axis_v * half_h,
            center - axis_u * half_w + axis_v * half_h,
        ]
    )


def db_postprocess(
    prob: np.ndarray,
    *,
    thresh: float = 0.3,
    box_thresh: float = 0.6,
    unclip_ratio: float = 1.5,
    max_candidates: int = MAX_LINES,
) -> list[tuple[np.ndarray, float]]:
    """Probability map → [(box corners TL,TR,BR,BL, box_score)] in map coords."""
    mask = prob > thresh
    boxes: list[tuple[np.ndarray, float]] = []
    for comp in _connected_components(mask, prob):
        if comp["score"] < box_thresh or comp["pixels"] < 12:
            continue
        rect = _min_area_rect(comp["points"])
        if rect is None:
            continue
        width = float(np.hypot(*(rect[1] - rect[0])))
        height = float(np.hypot(*(rect[3] - rect[0])))
        if min(width, height) < 3:
            continue
        boxes.append((_unclip(rect, unclip_ratio), float(comp["score"])))
    boxes.sort(key=lambda item: (item[0][:, 1].min(), -item[0][:, 0].max()))
    return boxes[:max_candidates]


def warp_crop(image: np.ndarray, corners: np.ndarray) -> np.ndarray | None:
    """Perspective-crop a quad to an axis-aligned line image (bilinear)."""
    width = int(
        round(max(np.hypot(*(corners[1] - corners[0])), np.hypot(*(corners[2] - corners[3]))))
    )
    height = int(
        round(max(np.hypot(*(corners[3] - corners[0])), np.hypot(*(corners[2] - corners[1]))))
    )
    width, height = min(width, 2048), min(height, 512)
    if width < 4 or height < 4:
        return None
    dst = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float64
    )
    # Homography dst→src via 8x8 solve.
    matrix_rows, rhs = [], []
    for (dx, dy), (sx, sy) in zip(dst, corners, strict=True):
        matrix_rows.append([dx, dy, 1, 0, 0, 0, -dx * sx, -dy * sx])
        rhs.append(sx)
        matrix_rows.append([0, 0, 0, dx, dy, 1, -dx * sy, -dy * sy])
        rhs.append(sy)
    try:
        h = np.linalg.solve(np.array(matrix_rows), np.array(rhs))
    except np.linalg.LinAlgError:
        return None
    grid_y, grid_x = np.mgrid[0:height, 0:width].astype(np.float64)
    denom = h[6] * grid_x + h[7] * grid_y + 1.0
    src_x = (h[0] * grid_x + h[1] * grid_y + h[2]) / denom
    src_y = (h[3] * grid_x + h[4] * grid_y + h[5]) / denom
    img_h, img_w = image.shape[:2]
    x0 = np.clip(np.floor(src_x).astype(np.int64), 0, img_w - 1)
    y0 = np.clip(np.floor(src_y).astype(np.int64), 0, img_h - 1)
    x1 = np.clip(x0 + 1, 0, img_w - 1)
    y1 = np.clip(y0 + 1, 0, img_h - 1)
    wx = np.clip(src_x - np.floor(src_x), 0, 1)[..., None]
    wy = np.clip(src_y - np.floor(src_y), 0, 1)[..., None]
    top = image[y0, x0] * (1 - wx) + image[y0, x1] * wx
    bottom = image[y1, x0] * (1 - wx) + image[y1, x1] * wx
    crop = top * (1 - wy) + bottom * wy
    return crop.astype(np.uint8)


# --------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------


class EngineError(Exception):
    def __init__(self, error_type: str, message: str) -> None:
        super().__init__(message)
        self.error_type = error_type


class PpOcrEngine:
    def __init__(self, model_dir: Path) -> None:
        self._model_dir = model_dir
        self._verify_models()
        import onnxruntime as ort

        def session(path: Path):
            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
            options.enable_mem_pattern = False
            # No CPU memory arena: with the arena, a 20-line page at det 960
            # grew child RSS 154→273 MB and kept it; without it, peak RSS is
            # lower and stable across jobs (measured, docs/PP_OCR_WORKERS.md).
            # The container is 512 MB shared — returning memory beats the
            # arena's small speed win.
            options.enable_cpu_mem_arena = False
            return ort.InferenceSession(
                str(path), sess_options=options, providers=["CPUExecutionProvider"]
            )

        self._det = session(model_dir / "det" / "inference.onnx")
        self._rec = session(model_dir / "rec" / "inference.onnx")
        self._det_input = self._det.get_inputs()[0].name
        self._rec_input = self._rec.get_inputs()[0].name
        yml = (model_dir / "rec" / "inference.yml").read_text(encoding="utf-8")
        # PaddleOCR CTCLabelDecode appends a space class after the dict.
        self._dictionary = [*parse_character_dict(yml), " "]
        log(f"engine ready model={MODEL_NAME} dict={len(self._dictionary)}")

    def _verify_models(self) -> None:
        for artifact in ARTIFACTS:
            path = self._model_dir / artifact.relative_path
            if not path.is_file():
                raise EngineError("models_missing", f"missing {artifact.relative_path}")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != artifact.sha256:
                raise EngineError(
                    "model_hash_mismatch",
                    f"{artifact.relative_path} sha256 mismatch — refusing to load",
                )

    def read(self, image_bytes: bytes, *, det_long_side: int, min_confidence: float) -> list[dict]:
        image = self._decode(image_bytes)
        orig_h, orig_w = image.shape[:2]
        prob, scale_x, scale_y = self._detect(image, det_long_side)
        lines: list[dict] = []
        for corners, box_score in db_postprocess(prob):
            corners = corners * np.array([scale_x, scale_y])
            crop = warp_crop(image, corners)
            if crop is None:
                continue
            if crop.shape[0] > crop.shape[1] * 1.5:
                crop = np.rot90(crop)  # vertical line → horizontal for the recognizer
            text, confidence = self._recognize(crop)
            if not text or confidence < min_confidence:
                continue
            clipped = np.clip(corners, [0, 0], [orig_w, orig_h])
            lines.append(
                {
                    "text": text,
                    "confidence": round(confidence, 4),
                    "box": [[round(float(x), 1), round(float(y), 1)] for x, y in clipped],
                    "box_score": round(box_score, 4),
                }
            )
            if len(lines) >= MAX_LINES:
                break
        return lines

    def _decode(self, image_bytes: bytes) -> np.ndarray:
        import io

        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                width, height = img.size
                if width * height > MAX_IMAGE_PIXELS or width == 0 or height == 0:
                    raise EngineError("invalid_image", f"image {width}x{height} exceeds pixel cap")
                img = ImageOps.exif_transpose(img).convert("RGB")
                return np.asarray(img)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001 — any decode failure is invalid input
            raise EngineError("invalid_image", f"cannot decode image: {exc}") from exc

    def _detect(self, image: np.ndarray, det_long_side: int) -> tuple[np.ndarray, float, float]:
        orig_h, orig_w = image.shape[:2]
        ratio = min(1.0, det_long_side / max(orig_h, orig_w))
        resized_w = max(32, int(round(orig_w * ratio / 32)) * 32)
        resized_h = max(32, int(round(orig_h * ratio / 32)) * 32)
        resized = Image.fromarray(image).resize((resized_w, resized_h), Image.BILINEAR)
        arr = np.asarray(resized, dtype=np.float32)[:, :, ::-1]  # RGB → BGR (inference.yml)
        arr = (arr / 255.0 - _DET_MEAN) / _DET_STD
        tensor = np.ascontiguousarray(arr.transpose(2, 0, 1)[None])
        output = self._det.run(None, {self._det_input: tensor})[0]
        prob = np.asarray(output, dtype=np.float32)[0, 0]
        return prob, orig_w / resized_w, orig_h / resized_h

    def _recognize(self, crop: np.ndarray) -> tuple[str, float]:
        crop_h, crop_w = crop.shape[:2]
        # Width as if the height were 64, not 48: CTC timesteps are width/8,
        # and at exact aspect a mixed Arabic+digits line gets ~2 timesteps
        # per character — measured on rendered Arabic, the digits drop out
        # ("السعر جنيه" for "السعر 250 جنيه"); the 4/3 wider input reads
        # them and raises confidence, at ~30% more recognizer CPU.
        resized_w = int(np.clip(np.ceil(64 * crop_w / max(1, crop_h)), 16, _REC_MAX_WIDTH))
        resized = Image.fromarray(crop).resize((resized_w, _REC_HEIGHT), Image.BILINEAR)
        arr = np.asarray(resized, dtype=np.float32)[:, :, ::-1]  # RGB → BGR
        arr = (arr / 255.0 - 0.5) / 0.5
        tensor = np.ascontiguousarray(arr.transpose(2, 0, 1)[None])
        output = self._rec.run(None, {self._rec_input: tensor})[0]
        probs = np.asarray(output, dtype=np.float32)[0]
        return ctc_decode(probs, self._dictionary)


def _read_exactly(stream, count: int) -> bytes | None:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PP-OCR engine subprocess")
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--memory-limit-mb", type=int, default=0)  # applied early, above
    parser.add_argument("--nice", type=int, default=0)  # applied early, above
    parser.add_argument("--idle-exit-seconds", type=float, default=60.0)
    args = parser.parse_args(argv)

    try:
        engine = PpOcrEngine(Path(args.model_dir))
    except Exception as exc:  # noqa: BLE001 — parent reports engine death
        log(f"engine failed to load: {exc}")
        return 1

    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        ready, _, _ = select.select([stdin], [], [], args.idle_exit_seconds)
        if not ready:
            log("engine idle exit (memory returned to container)")
            return 0
        raw_header = _read_exactly(stdin, _HEADER.size)
        if raw_header is None:
            return 0
        (header_len,) = _HEADER.unpack(raw_header)
        header_raw = _read_exactly(stdin, header_len)
        if header_raw is None:
            return 0
        header = json.loads(header_raw)
        image_bytes = _read_exactly(stdin, int(header["image_len"]))
        if image_bytes is None:
            return 0
        started = time.monotonic()
        try:
            lines = engine.read(
                image_bytes,
                det_long_side=int(header.get("det_long_side", 960)),
                min_confidence=float(header.get("min_confidence", 0.3)),
            )
            payload = {
                "ok": True,
                "lines": lines,
                "model_name": MODEL_NAME,
                "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            }
        except EngineError as exc:
            payload = {"ok": False, "error_type": exc.error_type, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 — one bad image must not kill the engine
            log(f"engine job failed: {exc!r}")
            payload = {"ok": False, "error_type": "engine_error", "message": str(exc)[:500]}
        encoded = json.dumps(payload, ensure_ascii=False).encode()
        stdout.write(_HEADER.pack(len(encoded)) + encoded)
        stdout.flush()


if __name__ == "__main__":
    raise SystemExit(main())

"""PP-OCR unit inside system-workers: flag, bounds, backpressure, evidence.

The service tests drive a fake engine subprocess speaking the real frame
protocol (no models, no onnxruntime needed). Engine pure-function tests
need numpy (the ``ocr`` extra) and skip without it. The real-model test
runs only when PP_OCR_TEST_MODEL_DIR points at fetched models.
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import subprocess
import sys
import time

import pytest

from app.core.config import get_settings
from app.workers.ocr.contracts import (
    OcrDisabled,
    OcrInvalidImage,
    OcrQueueFull,
    OcrTimeout,
    OcrUnavailable,
)
from app.workers.ocr.manifest import ARTIFACTS
from app.workers.ocr.service import OcrConfig, OcrService

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

FAKE_ENGINE = """
import json, struct, sys, time
count_path = sys.argv[1]
header_struct = struct.Struct(">I")
def read_exactly(n):
    data = b""
    while len(data) < n:
        chunk = sys.stdin.buffer.read(n - len(data))
        if not chunk:
            return None
        data += chunk
    return data
while True:
    raw = read_exactly(4)
    if raw is None:
        break
    (hlen,) = header_struct.unpack(raw)
    header = json.loads(read_exactly(hlen))
    image = read_exactly(int(header["image_len"]))
    with open(count_path, "a") as fh:
        fh.write("job\\n")
    if image.startswith(b"hang"):
        time.sleep(30)
    elif image.startswith(b"slow"):
        time.sleep(0.4)
    if image.startswith(b"bad"):
        payload = {"ok": False, "error_type": "invalid_image", "message": "nope"}
    else:
        payload = {"ok": True, "model_name": "fake", "elapsed_ms": 1.0, "lines": [
            {"text": "السعر 250", "confidence": 0.9,
             "box": [[0, 0], [10, 0], [10, 5], [0, 5]], "box_score": 0.95}]}
    encoded = json.dumps(payload, ensure_ascii=False).encode()
    sys.stdout.buffer.write(header_struct.pack(len(encoded)) + encoded)
    sys.stdout.buffer.flush()
"""


def make_service(tmp_path, **overrides) -> tuple[OcrService, pathlib.Path]:
    count_path = tmp_path / "engine-calls.txt"
    script = tmp_path / "fake_engine.py"
    script.write_text(FAKE_ENGINE)
    config = OcrConfig(enabled=True, idle_exit_seconds=30.0, **overrides)
    service = OcrService(
        config,
        engine_command=[sys.executable, str(script), str(count_path)],
        free_memory_mb=lambda: None,
    )
    return service, count_path


def engine_calls(count_path: pathlib.Path) -> int:
    if not count_path.exists():
        return 0
    return len(count_path.read_text().splitlines())


# -- flag / defaults --------------------------------------------------------


def test_pp_ocr_flag_is_off_by_default() -> None:
    assert get_settings().pp_ocr_enabled is False
    assert OcrConfig().enabled is False


async def test_submit_refuses_when_disabled() -> None:
    service = OcrService(OcrConfig(enabled=False))
    await service.start()
    with pytest.raises(OcrDisabled):
        await service.submit(b"image")
    await service.stop()


def test_parent_process_never_imports_onnxruntime_or_numpy() -> None:
    code = (
        "import sys; import app.workers.ocr.service; import app.workers.run; "
        "assert 'onnxruntime' not in sys.modules, 'onnxruntime leaked into parent'; "
        "assert 'numpy' not in sys.modules, 'numpy leaked into parent'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "ENVIRONMENT": "test"},
    )
    assert result.returncode == 0, result.stderr


def test_config_bounds_are_enforced() -> None:
    with pytest.raises(ValueError):
        OcrConfig(queue_max=0)
    with pytest.raises(ValueError):
        OcrConfig(queue_max=10_000)
    with pytest.raises(ValueError):
        OcrConfig(det_long_side=4000)


# -- queue / backpressure / concurrency -------------------------------------


async def test_bounded_queue_backpressures_and_concurrency_is_one(tmp_path) -> None:
    service, count_path = make_service(tmp_path, queue_max=1, timeout_seconds=10.0)
    await service.start()
    try:
        started = time.monotonic()
        first = asyncio.create_task(service.submit(b"slow-1"))
        await asyncio.sleep(0.1)  # first job is running in the engine
        second = asyncio.create_task(service.submit(b"slow-2"))
        await asyncio.sleep(0.05)  # second job fills the one queue slot
        with pytest.raises(OcrQueueFull):
            await service.submit(b"slow-3")
        results = await asyncio.gather(first, second)
        elapsed = time.monotonic() - started
        assert all(r.lines[0].text == "السعر 250" for r in results)
        # Two 0.4s jobs serially = concurrency 1, never parallel.
        assert elapsed >= 0.75
        assert engine_calls(count_path) == 2
        assert service.stats()["queue_full"] == 1
    finally:
        await service.stop()


async def test_event_loop_is_not_blocked_while_engine_works(tmp_path) -> None:
    service, _ = make_service(tmp_path, timeout_seconds=10.0)
    await service.start()
    try:
        lags: list[float] = []

        async def ticker() -> None:
            last = time.monotonic()
            for _ in range(30):
                await asyncio.sleep(0.02)
                now = time.monotonic()
                lags.append(now - last - 0.02)
                last = now

        tick_task = asyncio.create_task(ticker())
        await service.submit(b"slow-loop")
        await tick_task
        assert max(lags) < 0.2  # pools/relay keep breathing during OCR
    finally:
        await service.stop()


# -- cache / dedupe -----------------------------------------------------------


async def test_fingerprint_cache_and_concurrent_dedupe(tmp_path) -> None:
    service, count_path = make_service(tmp_path, timeout_seconds=10.0)
    await service.start()
    try:
        first, second = await asyncio.gather(
            service.submit(b"same-image"), service.submit(b"same-image")
        )
        assert engine_calls(count_path) == 1  # concurrent duplicates share one job
        third = await service.submit(b"same-image")
        assert third.cached is True
        assert engine_calls(count_path) == 1  # cache hit: engine not re-run
        assert first.image_sha256 == second.image_sha256 == third.image_sha256
        assert third.trust == "untrusted_evidence"
    finally:
        await service.stop()


# -- deadline / memory gate / invalid input -----------------------------------


async def test_deadline_kills_and_recycles_engine(tmp_path) -> None:
    service, _ = make_service(tmp_path, timeout_seconds=1.0)
    await service.start()
    try:
        with pytest.raises(OcrTimeout):
            await service.submit(b"hang-forever")
        assert service.stats()["timeouts"] == 1
        evidence = await service.submit(b"good-image")  # fresh engine works
        assert evidence.lines
        assert service.stats()["engine_spawns"] >= 2
    finally:
        await service.stop()


async def test_dead_engine_is_respawned_not_written_to(tmp_path) -> None:
    """Idle exit / crash between jobs: the next submit must respawn, not
    fail writing to a dead child's pipe."""
    service, _ = make_service(tmp_path, timeout_seconds=10.0)
    await service.start()
    try:
        await service.submit(b"first")
        assert service._proc is not None
        service._proc.kill()  # simulate idle exit / crash
        await asyncio.sleep(0.2)
        evidence = await service.submit(b"second")
        assert evidence.lines
        assert service.stats()["engine_spawns"] == 2
    finally:
        await service.stop()


async def test_memory_headroom_gate_refuses_to_spawn(tmp_path) -> None:
    count_path = tmp_path / "engine-calls.txt"
    script = tmp_path / "fake_engine.py"
    script.write_text(FAKE_ENGINE)
    service = OcrService(
        OcrConfig(enabled=True, min_free_memory_mb=192),
        engine_command=[sys.executable, str(script), str(count_path)],
        free_memory_mb=lambda: 64.0,  # container nearly full: pools keep it
    )
    await service.start()
    try:
        with pytest.raises(OcrUnavailable, match="memory headroom"):
            await service.submit(b"image")
        assert service.stats()["memory_rejected"] == 1
        assert service.stats()["engine_spawns"] == 0
    finally:
        await service.stop()


async def test_invalid_and_oversize_images(tmp_path) -> None:
    service, _ = make_service(tmp_path, max_image_bytes=1024, timeout_seconds=10.0)
    await service.start()
    try:
        with pytest.raises(OcrInvalidImage):
            await service.submit(b"")
        with pytest.raises(OcrInvalidImage):
            await service.submit(b"x" * 2048)
        with pytest.raises(OcrInvalidImage):
            await service.submit(b"bad-image")
    finally:
        await service.stop()


async def test_missing_models_refuse_without_crashing(tmp_path) -> None:
    service = OcrService(
        OcrConfig(enabled=True, model_dir=str(tmp_path / "no-models")),
        free_memory_mb=lambda: None,
    )
    await service.start()  # must not raise: OCR never takes workers down
    try:
        with pytest.raises(OcrUnavailable, match="models missing"):
            await service.submit(b"image")
    finally:
        await service.stop()


# -- manifest / packaging -------------------------------------------------------


def test_manifest_is_revision_pinned_with_hashes() -> None:
    assert len(ARTIFACTS) == 4
    for artifact in ARTIFACTS:
        assert "/resolve/" in artifact.url
        assert "/main/" not in artifact.url  # never a moving branch
        assert len(artifact.sha256) == 64
        assert artifact.size_bytes > 0
    total_mb = sum(a.size_bytes for a in ARTIFACTS) / (1024 * 1024)
    assert total_mb < 16  # mobile pair, not server models


def test_packaging_is_onnx_only_and_image_fetches_models() -> None:
    pyproject = (BACKEND_ROOT / "pyproject.toml").read_text()
    assert "onnxruntime" in pyproject
    # No Paddle dependency may ever be declared (comments may name it).
    declared = [line.strip().strip('",') for line in pyproject.splitlines()]
    assert not any(dep.lower().startswith(("paddle", "paddlepaddle")) for dep in declared)
    dockerfile = (REPO_ROOT / "infra" / "Dockerfile.backend").read_text()
    assert ".[ocr]" in dockerfile
    assert "fetch_pp_ocr_models.py" in dockerfile
    assert "--best-effort" in dockerfile  # CDN outage must not block deploys


# -- engine pure functions (need numpy from the ocr extra) ----------------------


def test_engine_pure_functions() -> None:
    np = pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    from app.workers.ocr.engine import (
        ctc_decode,
        db_postprocess,
        parse_character_dict,
        reorder_arabic,
        warp_crop,
    )

    dictionary = parse_character_dict(
        "PostProcess:\n  name: CTCLabelDecode\n  character_dict:\n  - '!'\n  - ''''\n  - ا\n  - ب\n"
    )
    assert dictionary == ["!", "'", "ا", "ب"]

    # Visual-order output → logical order, digit runs stay intact.
    assert reorder_arabic("250 رعسلا") == "السعر 250"
    assert reorder_arabic("هينج 250 رعسلا") == "السعر 250 جنيه"

    # CTC: blank=0, repeat collapse, dictionary offset by one.
    probs = np.zeros((5, 6), dtype=np.float32)  # blank + dict(4) + space
    probs[0, 4] = 0.9  # ب
    probs[1, 4] = 0.8  # repeat, collapsed
    probs[2, 0] = 0.99  # blank
    probs[3, 3] = 0.7  # ا
    probs[4, 0] = 0.99
    text, confidence = ctc_decode(probs, [*dictionary, " "])
    assert text == "اب"  # visual با reversed to logical اب
    assert 0.7 < confidence < 0.9

    # DB postprocess finds two text-like blobs, rejects a faint one.
    prob = np.zeros((100, 300), dtype=np.float32)
    prob[10:30, 20:140] = 0.95
    prob[50:70, 60:220] = 0.9
    prob[85:95, 20:80] = 0.4  # below box_thresh
    boxes = db_postprocess(prob)
    assert len(boxes) == 2
    assert all(score > 0.6 for _, score in boxes)

    image = np.full((100, 300, 3), 255, dtype=np.uint8)
    crop = warp_crop(image, boxes[0][0])
    assert crop is not None and crop.shape[0] >= 4 and crop.shape[1] >= 4


# -- real models (opt-in: PP_OCR_TEST_MODEL_DIR=/path/to/models) -----------------


@pytest.mark.skipif(
    not os.environ.get("PP_OCR_TEST_MODEL_DIR"),
    reason="set PP_OCR_TEST_MODEL_DIR to fetched PP-OCR models to run",
)
async def test_real_engine_reads_an_image() -> None:
    pytest.importorskip("onnxruntime")
    pil_image = pytest.importorskip("PIL.Image")
    pil_draw = pytest.importorskip("PIL.ImageDraw")
    import io

    img = pil_image.new("RGB", (640, 160), "white")
    draw = pil_draw.Draw(img)
    draw.text((30, 50), "250", fill="black")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")

    service = OcrService(
        OcrConfig(
            enabled=True,
            model_dir=os.environ["PP_OCR_TEST_MODEL_DIR"],
            timeout_seconds=60.0,
        ),
        free_memory_mb=lambda: None,
    )
    await service.start()
    try:
        evidence = await service.submit(buffer.getvalue())
        assert evidence.trust == "untrusted_evidence"
        assert "PP-OCRv5" in evidence.model_name
        assert isinstance(evidence.lines, tuple)
    finally:
        await service.stop()

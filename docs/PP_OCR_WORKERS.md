# PP-OCR inside system-workers / PP-OCR داخل system-workers

Status: **merged; the unit and its first caller both default OFF.**
Enabling either flag is a separate operator decision after the
measurements below are re-checked on the production container.

## What it is

PP-OCRv5 Arabic Mobile (`PP-OCRv5_mobile_det` + `arabic_PP-OCRv5_mobile_rec`,
official PaddlePaddle ONNX exports, Apache-2.0) as a **logical unit inside
the existing `system-workers` process** — no third service, no plan upgrade,
no public endpoint. Code: `backend/app/workers/ocr/`
(`service.py` = async front door, `engine.py` = subprocess inference,
`manifest.py` = pinned artifacts, `contracts.py` = evidence types).

Output is **evidence, not facts**: lines of text with per-line confidence
and quadrilateral boxes, `trust="untrusted_evidence"`. Callers must treat
the text as untrusted external content and never write it into
product/order/financial facts without the normal verification path.

## Resource contract (0.2 vCPU / 512 MB, shared with messages/webhooks)

Messages and webhooks outrank OCR by construction:

- One dispatcher, **concurrency 1**, engine child with **1 thread**
  everywhere (`intra_op_num_threads=1`, BLAS thread env pinned to 1).
- Child `nice`s itself **+10** so the scheduler prefers pool work.
- **Bounded queue** (`PP_OCR_QUEUE_MAX=4` waiting): `submit` raises
  `OcrQueueFull` immediately instead of queueing stale work (backpressure).
- **Deadline** per job (`PP_OCR_TIMEOUT_SECONDS=60`, queue + inference);
  expiry kills and recycles the child.
- **Fingerprint cache**: SHA-256 of image bytes, LRU 32 entries, 1 h TTL;
  concurrent duplicates share one job.
- **Memory headroom gate**: before spawning, the service reads cgroup
  memory; below `PP_OCR_MIN_FREE_MEMORY_MB=192` free it refuses
  (`OcrUnavailable`) rather than risk an OOM kill of the pools. The child
  also caps its address space (`PP_OCR_CHILD_MEMORY_LIMIT_MB=512`,
  `RLIMIT_AS`) and **exits after 60 s idle**, returning its memory.
- Image caps: 8 MB bytes, 25 MP pixels (checked before decode), max 100
  lines, detector long side 736 (see measurements).
- The child gets an **allowlisted environment** (no DB/Redis/provider
  secrets) and only stdin/stdout frames. The parent process never imports
  onnxruntime/numpy (pinned by test), so flag-off cost is zero.
- An OCR dispatcher failure never crash-loops the pools: it is not part of
  the pool task set in `app/workers/run.py`, and missing models log loudly
  and refuse jobs instead of failing worker startup.

## Models in the image

Weights are not committed to this public repo and never fetched at runtime.
`infra/Dockerfile.backend` installs the `ocr` extra (onnxruntime + numpy,
pinned in `backend/constraints.txt` — **not** the full Paddle stack) and
runs `backend/scripts/fetch_pp_ocr_models.py --best-effort`, which downloads
the revision-pinned artifacts from `app/workers/ocr/manifest.py` and verifies
SHA-256. Best-effort means a model-CDN outage cannot block a backend deploy;
the engine re-verifies hashes before loading and refuses mismatches.

Before enabling, check the Northflank build log for
`pp-ocr models ready under /app/models/pp-ocrv5-arabic-mobile`. If the fetch
failed, OCR stays unavailable (jobs refuse) until a later image build
succeeds — messages/webhooks are unaffected either way.

## Enabling (operator, later — not done here)

1. Merge + deploy; confirm `/healthz` + `/readyz` and worker pools healthy.
2. Confirm the build log line above (models present in the image).
3. Set `PP_OCR_ENABLED=true` on **system-workers only** and restart it.
4. Watch worker memory: expect a step up only while OCR jobs run, returning
   after the idle window. If headroom refusals appear in logs
   (`insufficient memory headroom`), OCR is yielding to the pools as designed.

Rollback: set `PP_OCR_ENABLED=false` and restart workers. No migration, no
schema, no persisted OCR state exists to undo.

## Measurements (2026-12-12, this branch — not production)

Method: real pinned models + real engine subprocess through `OcrService`.
The sandbox VM delegates no cgroup cpu/memory controllers (a
`systemd-run -p CPUQuota=20% -p MemoryMax=512M` scope did **not** throttle a
2 CPU-second burn), so 0.2 vCPU was simulated with a 20 ms-run/80 ms-stop
duty-cycle throttle on the whole process group (≈ CFS quota behaviour),
and 512 MB by a 220 MB touched baseline allocation in the parent
(parent RSS 251 MB ≈ the stated workers peak of 259 MB) plus measured
child RSS. These are honest simulations, not a Northflank live check.

| Case | Unthrottled wall | At 0.2 CPU (duty-cycle) | Lines |
|---|---|---|---|
| 900×420, 4 Arabic lines incl. digits | 0.34 s | 1.8 s (first job incl. spawn+load: 4.0 s) | 4/4, digits read |
| 1400×1500, 20 Arabic lines | 1.85 s | 9.2 s | 20/20 |
| 4× 20-line jobs queued + message-like task | — | 44.9 s total | 80/80 |

- Memory: child peak RSS **187 MB** on the 20-line page at det 736 with
  the CPU arena off (at det 960 with arena it was 256–273 MB and kept
  growing — that configuration was rejected). After a job the child sits
  at ~92–148 MB; idle exit returns it entirely. Parent 251 MB + child
  peak 187 MB = **438 MB < 512 MB**, ~74 MB headroom at workers peak.
- Event loop: max ticker lag 7 ms unthrottled, 56 ms under the throttle
  (the freeze itself). A message-like task (wake/100 ms, 5 ms CPU) saw
  p95 schedule delay 35 ms baseline → 64 ms during one big OCR job →
  72 ms with 4 queued, max 85 ms. Pools keep breathing; OCR yields.
- Deadline check: 4 queued 20-line jobs finish in ~45 s at 0.2 CPU, inside
  the 60 s default deadline. A 5th concurrent submit is refused
  (`OcrQueueFull`) by design.
- Quality caveat: rendered-text fixtures only. Arabic words read cleanly;
  embedded digit runs are read but spacing around them is imperfect
  (`السعر250 جنيه`). Real photos/labels/handwriting are **unmeasured** —
  evidence with confidence/boxes is the contract, not accuracy claims.

## Caller surface

In-process only: `app.workers.ocr.get_ocr_service()` (registered by
`app.workers.run` when the flag is on) → `await service.submit(image_bytes)`
→ `OcrEvidence`. There is deliberately **no stream pool, result
persistence, or HTTP endpoint yet** — where evidence lands for
search/marketing is the next product decision.

First production caller (shadow): the scheduler's
`pp_ocr.product_shadow` global sweeper (every 15 minutes,
`app/workers/ocr/product_shadow.py`) reads the newest sellable product
image per active tenant inside a 20-minute recency window, fetches bytes
through `ObjectStorage.read_product_image` (SSRF-guarded,
tenant-prefix-checked), and submits them to the service. Behind a second
flag, `PP_OCR_PRODUCT_SHADOW_ENABLED` (default off; needs
`PP_OCR_ENABLED` too — either off and the sweep returns before touching
DB/storage/engine). Shadow means metrics only: line count, mean
confidence, elapsed, and cache hit reach the log; recognised text is
neither persisted nor logged, and no store fact can change. Bounded per
pass (4 images, rotating tenant order, 30 s per-image wait, 60 s pass
budget) so the sequential global sweepers behind it — the 5-second
auth-email ones — are never starved; every failure is a counted skip.

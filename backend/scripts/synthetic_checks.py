"""Synthetic route checks: catch a crashing page before a customer does.

Hits health/readiness + key frontend routes, fails (exit 1) on non-200,
error-boundary text, or slow response. Run by .github/workflows/synthetic.yml
every 15 minutes; optionally posts to OPS_ALERT_WEBHOOK_URL.
"""

from __future__ import annotations

import os
import sys
import time

import httpx

BASE = os.environ.get("SYNTHETIC_BASE_URL", "https://fihrist.world").rstrip("/")
API = os.environ.get("SYNTHETIC_API_URL", "https://fihrist.world").rstrip("/")
ROUTES = [
    "/",
    "/eg/ar",
    "/dashboard",
    "/cashier/sales",
    "/cashier/products",
    "/customers",
    "/analytics",
    "/settings/channels",
    "/sales-assistant",
]
ERROR_MARKERS = ("حدث خطأ وتوقف النظام", "Something went wrong here")
MAX_MS = int(os.environ.get("SYNTHETIC_MAX_MS", "8000"))


def main() -> int:
    failures = []
    with httpx.Client(timeout=20, follow_redirects=True) as c:
        for url in [f"{API}/healthz", f"{API}/readyz"] + [f"{BASE}{r}" for r in ROUTES]:
            t = time.monotonic()
            try:
                r = c.get(url)
                ms = int((time.monotonic() - t) * 1000)
                bad = r.status_code >= 400 or any(m in r.text for m in ERROR_MARKERS) or ms > MAX_MS
                print(f"{'FAIL' if bad else 'ok'} {url} {r.status_code} {ms}ms")
                if bad:
                    failures.append(f"{url} status={r.status_code} {ms}ms")
            except Exception as exc:
                print(f"FAIL {url} {type(exc).__name__}")
                failures.append(f"{url} {type(exc).__name__}")
    if failures:
        hook = os.environ.get("OPS_ALERT_WEBHOOK_URL", "").strip()
        if hook:
            text = "[synthetic] route checks failing:\n" + "\n".join(failures)
            try:
                httpx.post(hook, json={"text": text, "content": text}, timeout=5)
            except Exception:
                pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

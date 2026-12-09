"""Production failure 2026-12-09: /settings/channels alerted
"outbound HTTP client is not available".

The Messenger profile router reads ``request.app.state.http``, but the
lifespan never installed it — every profile read/write failed in
production while route tests mocked ``_http`` and stayed green. Pin the
installation statically so it is checked without a database.
"""

from __future__ import annotations

from pathlib import Path


def test_lifespan_installs_shared_outbound_http_client():
    main = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text()
    assert "app.state.http = httpx.AsyncClient" in main
    assert "await app.state.http.aclose()" in main

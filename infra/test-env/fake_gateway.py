"""Fake provider gateway for the test environment (Phase 0b, boundary only).

Stands in for EXTERNAL providers only — model chat/embeddings and message
sinks — behind the same HTTP shapes production adapters call. It proves
wiring, policy, timeout/retry handling and sink capture. It proves NOTHING
about model intelligence or tool choice; that is the scheduled eval-live
gate on a real model over synthetic data (plan §5.2). No FIHRIST logic
lives here, and nothing in production may import or call this.

Stdlib only, so the compose service is a bare python image with this file
mounted — no build step to drift.

Endpoints:
  GET  /healthz
  POST /v1/chat/completions   deterministic reply; header
                              ``x-fake-tool: <name>`` forces one tool call
                              with ``{}`` arguments (adapter/policy tests)
  POST /v1/embeddings         hash-derived deterministic vectors
  POST /sink/<name>           record a would-be email/push/channel send
  GET  /sink/<name>           {"count": n, "items": [...]} for assertions
  POST /sink/<name>/reset

Failure scenarios via header ``x-fake-scenario`` on any POST:
  error-429 | error-500 | malformed | slow:<seconds>
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SINKS: dict[str, list[dict]] = {}


def _vector(text: str, dimensions: int) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [((digest[i % len(digest)] / 255.0) * 2 - 1) for i in range(dimensions)]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test logs readable
        pass

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    def _scenario(self) -> bool:
        """Apply x-fake-scenario; True when the response is already sent."""
        scenario = self.headers.get("x-fake-scenario", "")
        if scenario == "error-429":
            self._send(429, {"error": {"message": "fake rate limit", "type": "rate_limit"}})
            return True
        if scenario == "error-500":
            self._send(500, {"error": {"message": "fake provider failure"}})
            return True
        if scenario == "malformed":
            body = b"not-json{"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return True
        if scenario.startswith("slow:"):
            time.sleep(min(float(scenario.split(":", 1)[1]), 30.0))
        return False

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path == "/healthz":
            self._send(200, {"status": "ok", "fake": True})
        elif self.path.startswith("/sink/"):
            items = SINKS.get(self.path.removeprefix("/sink/"), [])
            self._send(200, {"count": len(items), "items": items})
        else:
            self._send(404, {"error": {"message": "unknown fake-gateway path"}})

    def do_POST(self):  # noqa: N802
        if self._scenario():
            return
        payload = self._body()
        if self.path == "/v1/chat/completions":
            tool = self.headers.get("x-fake-tool")
            message: dict = {"role": "assistant", "content": "fake-gateway reply"}
            finish = "stop"
            if tool:
                message = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_fake_1",
                            "type": "function",
                            "function": {"name": tool, "arguments": "{}"},
                        }
                    ],
                }
                finish = "tool_calls"
            self._send(
                200,
                {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion",
                    "model": payload.get("model", "fake-model"),
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
            )
        elif self.path == "/v1/embeddings":
            inputs = payload.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            dimensions = int(payload.get("dimensions") or 8)
            self._send(
                200,
                {
                    "object": "list",
                    "model": payload.get("model", "fake-embedding"),
                    "data": [
                        {
                            "object": "embedding",
                            "index": i,
                            "embedding": _vector(str(text), dimensions),
                        }
                        for i, text in enumerate(inputs)
                    ],
                },
            )
        elif self.path.startswith("/sink/") and self.path.endswith("/reset"):
            SINKS[self.path.removeprefix("/sink/").removesuffix("/reset")] = []
            self._send(200, {"reset": True})
        elif self.path.startswith("/sink/"):
            name = self.path.removeprefix("/sink/")
            SINKS.setdefault(name, []).append(payload)
            self._send(202, {"recorded": name, "count": len(SINKS[name])})
        else:
            self._send(404, {"error": {"message": "unknown fake-gateway path"}})


if __name__ == "__main__":
    port = int(os.environ.get("FAKE_GATEWAY_PORT", "8090"))
    print(f"fake-gateway listening on :{port} (test only — proves wiring, not intelligence)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()

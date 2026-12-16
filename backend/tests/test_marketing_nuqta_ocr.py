"""Nuqta Lightning OCR compatibility: multipart wire format, fail-closed.

HTTP is mocked with ``httpx.MockTransport`` -- no live Nuqta call, no
real key. The contract under test (HAMED's deployment): ``POST /ocr``
multipart ``file`` + ``mode=fast|accurate``, ``X-API-Key`` header,
protected ``GET /health``. The role stays behind
``MARKETING_MODEL_ARABIC_OCR`` (default off); endpoint/key/mode come
from ``MARKETING_OCR_ENDPOINT`` / ``MARKETING_OCR_API_KEY`` /
``MARKETING_OCR_MODE`` (default ``fast`` = 0.8B, ``accurate`` = 4B).
"""

from __future__ import annotations

import os
import unittest
import uuid
from unittest import mock

import httpx

from app.modules.marketing.models import registry
from app.modules.marketing.models.adapters import ArabicOcrAdapter, FakeTransport
from app.modules.marketing.models.contracts import (
    AdapterError,
    CallContext,
    ModelDisabledError,
    ModelNotConfiguredError,
    ModelRole,
    OcrRequest,
)
from app.modules.marketing.models.transport import (
    NuqtaOcrTransport,
    build_ocr,
    nuqta_base_url,
)

CTX = CallContext(tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4(), user_id=uuid.uuid4())
TEST_KEY = "test-key-not-a-secret"
ON_ENV = {
    "MARKETING_MODEL_ARABIC_OCR": "on",
    "MARKETING_OCR_ENDPOINT": "https://nuqta.example.invalid",
    "MARKETING_OCR_API_KEY": TEST_KEY,
}
IMAGE = b"\x89PNG-fake-label-bytes"


def recording_transport(handler):
    """MockTransport that records requests before delegating to handler."""
    seen: list[httpx.Request] = []

    def _handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return httpx.MockTransport(_handle), seen


def ok_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/health"):
        return httpx.Response(200, json={"status": "ok", "mode": "fast"})
    return httpx.Response(200, json={"text": "خصم ٥٠٪"})


def make_adapter(
    handler=ok_handler,
    *,
    endpoint="https://nuqta.example.invalid",
    mode="fast",
    env=None,
):
    mock_transport, seen = recording_transport(handler)
    transport = NuqtaOcrTransport(
        endpoint=endpoint, api_key=TEST_KEY, mode=mode, transport=mock_transport
    )
    adapter = ArabicOcrAdapter(transport, env=dict(ON_ENV if env is None else env))
    return adapter, seen


class EndpointNormalisationTests(unittest.TestCase):
    def test_base_and_ocr_forms_mean_the_same(self) -> None:
        for endpoint in (
            "https://nuqta.example.invalid",
            "https://nuqta.example.invalid/",
            "https://nuqta.example.invalid/ocr",
            "https://nuqta.example.invalid/ocr/",
        ):
            self.assertEqual(nuqta_base_url(endpoint), "https://nuqta.example.invalid")
        self.assertEqual(
            nuqta_base_url("https://nuqta.example.invalid/api/ocr"),
            "https://nuqta.example.invalid/api",
        )
        transport = NuqtaOcrTransport(
            endpoint="https://nuqta.example.invalid/ocr", api_key=TEST_KEY
        )
        self.assertEqual(transport.ocr_url, "https://nuqta.example.invalid/ocr")
        self.assertEqual(transport.health_url, "https://nuqta.example.invalid/health")

    def test_ambiguous_endpoints_rejected(self) -> None:
        for endpoint in (
            "",
            "nuqta.example.invalid",
            "ftp://nuqta.example.invalid",
            "http://nuqta.example.invalid",  # key must not travel plaintext
            "https://user:pass@nuqta.example.invalid",
            "https://nuqta.example.invalid/ocr?key=abc",
        ):
            with self.assertRaises(ModelNotConfiguredError, msg=endpoint):
                nuqta_base_url(endpoint)


class WireFormatTests(unittest.IsolatedAsyncioTestCase):
    async def test_multipart_file_mode_and_api_key_header(self) -> None:
        adapter, seen = make_adapter()
        result = await adapter.read(
            OcrRequest(context=CTX, image_bytes=IMAGE, media_type="image/png")
        )
        self.assertEqual(result.text.text, "خصم ٥٠٪")
        self.assertEqual(result.text.source, "image_ocr")  # untrusted data
        self.assertEqual(result.provenance.provider, "nuqta-lightning")
        self.assertIn("0.8b-fast/4b-accurate", result.provenance.model_pin)
        self.assertIsNone(result.provenance.cost_usd)  # price unverified

        self.assertEqual(len(seen), 1)
        request = seen[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(str(request.url), "https://nuqta.example.invalid/ocr")
        self.assertEqual(request.headers.get("x-api-key"), TEST_KEY)
        self.assertNotIn("authorization", request.headers)  # not Bearer
        content_type = request.headers.get("content-type", "")
        self.assertTrue(content_type.startswith("multipart/form-data"), content_type)
        body = request.content
        self.assertIn(b'name="file"', body)
        self.assertIn(b'filename="image.png"', body)
        self.assertIn(IMAGE, body)
        self.assertIn(b'name="mode"', body)
        self.assertIn(b"fast", body)  # default mode
        self.assertNotIn(b"image_base64", body)  # not the old JSON dialect

    async def test_accurate_mode_and_ocr_suffix_endpoint(self) -> None:
        adapter, seen = make_adapter(
            endpoint="https://nuqta.example.invalid/ocr/",
            mode="accurate",
            env={**ON_ENV, "MARKETING_OCR_MODE": "accurate"},
        )
        await adapter.read(OcrRequest(context=CTX, image_bytes=IMAGE))
        self.assertEqual(str(seen[0].url), "https://nuqta.example.invalid/ocr")
        self.assertIn(b"accurate", seen[0].content)

    async def test_health_is_protected_get(self) -> None:
        adapter, seen = make_adapter()
        payload = await adapter.health(CTX)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].method, "GET")
        self.assertEqual(str(seen[0].url), "https://nuqta.example.invalid/health")
        self.assertEqual(seen[0].headers.get("x-api-key"), TEST_KEY)


class FailClosedTests(unittest.IsolatedAsyncioTestCase):
    async def test_flag_off_refuses_before_http(self) -> None:
        adapter, seen = make_adapter(env={**ON_ENV, "MARKETING_MODEL_ARABIC_OCR": "off"})
        with self.assertRaises(ModelDisabledError):
            await adapter.read(OcrRequest(context=CTX, image_bytes=IMAGE))
        with self.assertRaises(ModelDisabledError):
            await adapter.health(CTX)
        self.assertEqual(seen, [])
        # Default (env without the flag) is off too.
        self.assertFalse(registry.role_enabled(ModelRole.ARABIC_OCR, {}))

    async def test_no_key_or_no_endpoint_refuses_before_http(self) -> None:
        for dropped in ("MARKETING_OCR_API_KEY", "MARKETING_OCR_ENDPOINT"):
            env = {k: v for k, v in ON_ENV.items() if k != dropped}
            adapter, seen = make_adapter(env=env)
            with self.assertRaises(ModelNotConfiguredError, msg=dropped):
                await adapter.read(OcrRequest(context=CTX, image_bytes=IMAGE))
            self.assertEqual(seen, [])
        # Transport itself refuses an empty key / bad mode at build time.
        with self.assertRaises(ModelNotConfiguredError):
            NuqtaOcrTransport(endpoint="https://nuqta.example.invalid", api_key="")
        with self.assertRaises(ModelNotConfiguredError):
            NuqtaOcrTransport(
                endpoint="https://nuqta.example.invalid", api_key=TEST_KEY, mode="turbo"
            )
        adapter, seen = make_adapter(env={**ON_ENV, "MARKETING_OCR_MODE": "turbo"})
        with self.assertRaises(ModelNotConfiguredError):
            await adapter.read(OcrRequest(context=CTX, image_bytes=IMAGE))
        self.assertEqual(seen, [])

    async def test_http_error_raises_without_leaking_key(self) -> None:
        def unauthorized(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"detail": "bad key"})

        adapter, _seen = make_adapter(unauthorized)
        with self.assertRaises(AdapterError) as caught:
            await adapter.read(OcrRequest(context=CTX, image_bytes=IMAGE))
        self.assertIn("401", str(caught.exception))
        self.assertNotIn(TEST_KEY, str(caught.exception))

        def boom(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        adapter, _seen = make_adapter(boom)
        with self.assertRaises(AdapterError):
            await adapter.health(CTX)

    async def test_missing_text_in_reply_raises(self) -> None:
        adapter, _seen = make_adapter(lambda request: httpx.Response(200, json={"result": "x"}))
        with self.assertRaises(AdapterError):
            await adapter.read(OcrRequest(context=CTX, image_bytes=IMAGE))


class BuildOcrTests(unittest.TestCase):
    def test_build_ocr_flag_off_and_unconfigured_return_none(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(build_ocr())  # flag default off
        with mock.patch.dict(os.environ, {"MARKETING_MODEL_ARABIC_OCR": "on"}, clear=True):
            self.assertIsNone(build_ocr())  # no endpoint/key: fail-closed
        with mock.patch.dict(
            os.environ,
            {
                "MARKETING_MODEL_ARABIC_OCR": "on",
                "MARKETING_OCR_ENDPOINT": "https://nuqta.example.invalid/ocr",
            },
            clear=True,
        ):
            self.assertIsNone(build_ocr())  # key missing: fail-closed

    def test_build_ocr_configured_defaults_to_fast(self) -> None:
        with mock.patch.dict(os.environ, dict(ON_ENV), clear=True):
            adapter = build_ocr()
        self.assertIsNotNone(adapter)
        self.assertIsInstance(adapter, ArabicOcrAdapter)
        self.assertEqual(adapter._transport.mode, "fast")
        with mock.patch.dict(os.environ, {**ON_ENV, "MARKETING_OCR_MODE": "accurate"}, clear=True):
            adapter = build_ocr()
        self.assertEqual(adapter._transport.mode, "accurate")
        with (
            mock.patch.dict(os.environ, {**ON_ENV, "MARKETING_OCR_MODE": "turbo"}, clear=True),
            self.assertRaises(ModelNotConfiguredError),
        ):
            build_ocr()

    def test_registry_pins_nuqta_with_qari_alternate(self) -> None:
        spec = registry.spec_for(ModelRole.ARABIC_OCR)
        self.assertEqual(spec.provider, "nuqta-lightning")
        self.assertEqual(spec.flag_env, "MARKETING_MODEL_ARABIC_OCR")
        self.assertIn("nuqta", spec.pin.lower())
        self.assertTrue(any("Qari" in alt for alt in spec.alternates))
        # FakeTransport still satisfies the adapter boundary in tests.
        fake = FakeTransport(ocr_replies=[{"text": "x"}], health_reply={"status": "ok"})
        self.assertIsNotNone(ArabicOcrAdapter(fake, env=dict(ON_ENV)))


if __name__ == "__main__":
    unittest.main()

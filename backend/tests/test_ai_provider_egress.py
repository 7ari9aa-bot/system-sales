"""§43 — provider data-egress governance on the real send path.

``AIProviderPolicyService.evaluate()`` sits inside ``AIGateway.chat`` /
``embed``, and ``decide()`` implements the precedence ladder — but the matrix
could not say ✅ because the parts the spec names were missing:

* **Classify** (§43's first pre-send step): ``chat``/``embed`` hardcoded
  ``data_class="internal"``, so a customer phone number in a prompt and a
  product brochure were indistinguishable to the policy — clearance could
  never block anything that mattered.
* **Data residency / retention** (policy fields the spec lists): absent
  entirely — a tenant with "EU data must not leave the EU" had nothing to
  declare and the gateway nothing to enforce.
* **Coverage**: every ``test_ai_governance`` case is a DB-free ``decide()``
  unit; nothing proved a denied policy actually stops the HTTP call, or that
  ``pii_redaction_required`` actually masks before send.

The pure-decide cases run everywhere; the send-path cases are CI-only.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select

from app.core.errors import ValidationError
from app.modules.ai import gateway as ai_gateway
from app.modules.ai.gateway import AIGateway, _contains_nontext_media, _redact_pii
from app.modules.ai.models import AIProviderPolicy, ModelCall, ModelConfig
from app.modules.ai.policy import classify_data, decide

# ---------------------------------------------------------------------------
# Doubles
# ---------------------------------------------------------------------------


class _StubSettings:
    ai_provider_primary = "openai"
    ai_api_key_primary = "test-key"
    ai_base_url_primary = "https://api.test/v1"
    ai_model_primary = "gpt-test"


def _ok_chat_response(content: str = "pong") -> dict:
    return {
        "model": "gpt-test",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4},
    }


def _policy(**kw) -> AIProviderPolicy:
    fields = dict(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        provider="openai",
        status="allowed",
        allowed_models=[],
        pii_redaction_required=False,
        data_classification="restricted",
    )
    fields.update(kw)
    return AIProviderPolicy(**fields)


# ---------------------------------------------------------------------------
# 1. §43 Classify — the payload decides the class, not the caller
# ---------------------------------------------------------------------------


def test_classify_data_detects_pii_in_message_content() -> None:
    clean = [{"role": "user", "content": "what is the warranty on the widget?"}]
    pii = [
        {
            "role": "user",
            "content": "call me on +20 100 555 7788 or email nour@example.com",
        }
    ]
    assert classify_data(clean) == "internal"
    assert classify_data(pii) == "restricted"


def test_classify_data_ordinary_business_context_is_internal() -> None:
    """Regression (production voice 2026-12-19): the system context always
    carries ISO dates (``today_context``), so a phone pattern matching any
    long digit run classified every ordinary turn ``restricted`` and an
    internal-cleared provider blocked all five turns of a call. Dates,
    figures, epochs and UUIDs are not identifiers."""
    messages = [
        {
            "role": "system",
            "content": (
                "النهارده عند صاحب المحل: 2026-12-19 (السبت). أمس: 2026-12-18. "
                "start_date=2026-12-01 وend_date=2026-12-19"
            ),
        },
        {"role": "user", "content": "كام مبيعات النهارده؟"},
        {
            "role": "tool",
            "content": (
                '{"as_of": "2026-12-19T12:25:58+02:00", "total": 125000, '
                '"orders": 34000, "epoch": 1797661266, '
                '"id": "378983f4-13c2-4697-4892-85a48c2040c7"}'
            ),
        },
    ]
    assert classify_data(messages) == "internal"
    decision = decide(
        _policy(data_classification="internal"),
        provider="openai",
        model="qwen/qwen3.8-flash",
        data_class=classify_data(messages),
    )
    assert decision.allowed is True


def test_classify_data_real_identifiers_stay_restricted() -> None:
    """The structural detector still catches what identifies a person:
    EG/SA mobiles (incl. Arabic-Indic digits), email, Luhn-valid card,
    structured Egyptian national ID, landlines."""
    for text in (
        "رقمي 01012345678",
        "واتساب ٠١٠١٢٣٤٥٦٧٨",
        "call +20 100 555 7788",
        "saudi mobile 0551234567 or +966 55 123 4567",
        "email nour@example.com",
        "card 4111 1111 1111 1111",
        "my national id is 29811051234567",
        "cairo landline 02 2345 6789",
    ):
        assert classify_data([{"role": "user", "content": text}]) == "restricted", text
    # A card-shaped run that fails Luhn is a figure, not a card.
    assert classify_data(["reference 4111 1111 1111 1112"]) == "internal"


def test_redaction_masks_identifiers_and_leaves_dates_and_figures() -> None:
    """Redaction and classification share one detector: masking downgrades
    exactly the restricted payload, and business context survives."""
    messages = [
        {
            "role": "user",
            "content": "كلّم العميل على 01012345678 يوم 2026-12-19 بخصوص طلب 125000",
        },
        {"role": "tool", "content": '{"phone": "01012345678", "date": "2026-12-19"}'},
    ]
    redacted = _redact_pii(messages)
    assert "01012345678" not in redacted[0]["content"]
    assert "[REDACTED_PHONE]" in redacted[0]["content"]
    assert "2026-12-19" in redacted[0]["content"]
    assert "125000" in redacted[0]["content"]
    assert "01012345678" not in redacted[1]["content"]
    assert classify_data(redacted) == "internal"


def test_classify_data_treats_multimodal_parts_as_restricted() -> None:
    image = [
        {
            "role": "user",
            "content": [{"type": "image_url", "image_url": {"url": "https://x/image"}}],
        }
    ]
    audio = [
        {
            "role": "user",
            "content": [
                {
                    "type": "input_audio",
                    "input_audio": {"data": "data:audio/ogg;base64,AAAA", "format": "ogg"},
                }
            ],
        }
    ]
    assert classify_data(image) == "restricted"
    assert classify_data(audio) == "restricted"
    assert _contains_nontext_media(image) is True
    assert _contains_nontext_media(audio) is True
    text_only = [{"role": "user", "content": [{"type": "text", "text": "hello"}]}]
    assert _contains_nontext_media(text_only) is False


def test_text_redaction_masks_text_parts_inside_multimodal_content() -> None:
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "call +20 100 555 7788"},
                {
                    "type": "input_audio",
                    "input_audio": {"data": "data:audio/ogg;base64,AAAA", "format": "ogg"},
                },
            ],
        }
    ]
    redacted = _redact_pii(messages)
    assert "[REDACTED_PHONE]" in redacted[0]["content"][0]["text"]
    assert redacted[0]["content"][1] == messages[0]["content"][1]


def test_classify_data_scans_embedding_texts_too() -> None:
    assert classify_data(["product brochure text"]) == "internal"
    assert classify_data(["my national id is 29811051234567"]) == "restricted"


def test_decide_denies_restricted_payload_above_clearance() -> None:
    """The gate only bites once the class is real: restricted payload against
    an internal-cleared provider must deny — the hardcoded "internal" caller
    made this branch unreachable for every PII prompt."""
    decision = decide(
        _policy(data_classification="internal"),
        provider="openai",
        model="gpt-test",
        data_class=classify_data([{"role": "user", "content": "card 4111 1111 1111 1111"}]),
    )
    assert decision.allowed is False
    assert "clearance" in decision.reason


# ---------------------------------------------------------------------------
# 2. §43 residency + retention declared, enforced, and honest when unknown
# ---------------------------------------------------------------------------


def test_decide_blocks_when_model_region_outside_residency() -> None:
    policy = _policy(data_residency="eu")
    decision = decide(
        policy, provider="openai", model="gpt-test", data_class="internal", region="us-east"
    )
    assert decision.allowed is False
    assert "residency" in decision.reason


def test_decide_blocks_when_residency_required_but_region_unknown() -> None:
    """Fail CLOSED: a tenant that declared EU residency must not have data
    shipped to a provider whose region nobody recorded."""
    policy = _policy(data_residency="eu")
    decision = decide(
        policy, provider="openai", model="gpt-test", data_class="internal", region=None
    )
    assert decision.allowed is False
    assert "unknown" in decision.reason


def test_decide_passes_when_region_matches_residency() -> None:
    policy = _policy(data_residency="eu")
    decision = decide(
        policy, provider="openai", model="gpt-test", data_class="internal", region="eu-west"
    )
    assert decision.allowed is True


def test_policy_carries_retention_terms_for_the_record() -> None:
    """§43: provider retention terms must be documented per policy — stored on
    the row so the trace/audit trail can answer "where did this data go".
    Enforcement is a provider contract, not a claim we make; declaring it on
    the model row is what the spec asks ("يجب توثيق provider
    data-processing terms/retention requirements")."""
    policy = _policy(retention_terms="30d, no training on customer data")
    assert policy.retention_terms == "30d, no training on customer data"


def test_router_exposes_the_new_governance_fields() -> None:
    """The upsert schema must accept residency + retention or staff cannot
    declare what §43 requires them to declare."""
    from app.main import create_app

    schema = create_app().openapi()["components"]["schemas"]
    fields = schema["ProviderPolicyUpsertRequest"]["properties"]
    assert {"data_residency", "retention_terms"} <= set(fields)


# ---------------------------------------------------------------------------
# 3. The send path honours the decision (CI Postgres)
# ---------------------------------------------------------------------------


async def test_chat_blocks_at_egress_before_any_http_call(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="openai",
            status="denied",
            allowed_models=[],
            pii_redaction_required=False,
            data_classification="restricted",
        )
    )
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("provider must not be called for a denied provider")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError, match="data-egress"):
            await AIGateway().chat(
                db,
                tenant_id,
                alias="fast",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )


async def test_chat_redacts_pii_when_policy_requires_it(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="openai",
            status="allowed",
            allowed_models=[],
            pii_redaction_required=True,
            data_classification="restricted",
        )
    )
    await db.flush()

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode()
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await AIGateway().chat(
            db,
            tenant_id,
            alias="fast",
            messages=[
                {"role": "user", "content": "my email is nour@example.com, call +201005557788"}
            ],
            _client=client,
        )

    assert "nour@example.com" not in captured["body"]
    assert "[REDACTED_EMAIL]" in captured["body"]


def test_clearance_denial_carries_redaction_demand_for_downgrade() -> None:
    """A clearance denial ALWAYS demands redaction, whatever the
    mandatory-redaction flag says: the gateway redacts the payload
    down to its downgraded class and re-evaluates (Classify -> Redact
    -> Apply policy). Production 2026-12-19: internal clearance with
    redaction NOT required blocked every real voice question
    restricted>internal because tool/history context carried a phone
    — masking sends strictly less than clearance allows, so the flag
    governs already-cleared payloads, never whether an ordinary turn
    may proceed masked."""
    for required in (True, False):
        decision = decide(
            _policy(data_classification="internal", pii_redaction_required=required),
            provider="openai",
            model="qwen/qwen3.8-flash",
            data_class="restricted",
        )
        assert decision.allowed is False
        assert decision.redact_required is True


async def test_chat_redacts_then_sends_under_internal_clearance(db, tenant_ctx, monkeypatch):
    """Send-path proof of the downgrade: a customer phone in the prompt,
    an internal-cleared provider, mandatory redaction — the call goes
    out masked instead of dying as an egress block (voice turns carry
    tool results with customer phones; blocking them silences the
    assistant, sending them raw leaks PII)."""
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="openai",
            status="allowed",
            allowed_models=[],
            pii_redaction_required=True,
            data_classification="internal",
        )
    )
    await db.flush()

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode()
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await AIGateway().chat(
            db,
            tenant_id,
            alias="fast",
            messages=[
                {"role": "system", "content": "today is 2026-12-19"},
                {"role": "tool", "content": '{"phone": "01012345678", "total": 125000}'},
            ],
            _client=client,
        )

    assert "01012345678" not in captured["body"]
    assert "[REDACTED_PHONE]" in captured["body"]
    assert "2026-12-19" in captured["body"]
    assert "125000" in captured["body"]


async def test_chat_masks_then_sends_above_clearance_without_mandatory_redaction(
    db, tenant_ctx, monkeypatch
):
    """The production voice shape: internal clearance, redaction not
    required, a customer phone in tool context. The turn must go out
    MASKED — PII never leaves, the ordinary question still answers —
    not die as an egress block."""
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="openai",
            status="allowed",
            allowed_models=[],
            pii_redaction_required=False,
            data_classification="internal",
        )
    )
    await db.flush()

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode()
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await AIGateway().chat(
            db,
            tenant_id,
            alias="fast",
            messages=[
                {"role": "user", "content": "طيب انت اسمك ايه"},
                {"role": "tool", "content": '{"phone": "01012345678", "total": 125000}'},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "c1",
                            "type": "function",
                            "function": {
                                "name": "lookup",
                                "arguments": '{"email": "nour@example.com"}',
                            },
                        }
                    ],
                },
            ],
            _client=client,
        )

    assert "01012345678" not in captured["body"]
    assert "nour@example.com" not in captured["body"]
    assert "[REDACTED_PHONE]" in captured["body"]
    assert "[REDACTED_EMAIL]" in captured["body"]
    assert "125000" in captured["body"]


async def test_chat_still_blocks_unmaskable_media_above_clearance(db, tenant_ctx, monkeypatch):
    """Masking is not a weakening: media that cannot be redacted still
    blocks above clearance instead of leaving raw."""
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="openai",
            status="allowed",
            allowed_models=[],
            pii_redaction_required=False,
            data_classification="internal",
        )
    )
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("unmaskable media must not reach the provider")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError, match="redaction"):
            await AIGateway().chat(
                db,
                tenant_id,
                alias="fast",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "شوف الصورة"},
                            {"type": "image_url", "image_url": {"url": "https://x/y.jpg"}},
                        ],
                    }
                ],
                _client=client,
            )


async def test_embed_honours_residency_before_calling_the_provider(db, tenant_ctx, monkeypatch):
    """Embeddings ship customer text to the provider too — residency must stop
    that path, and an unknown region must fail closed."""
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        ModelConfig(
            tenant_id=tenant_id,
            alias="embedding",
            provider="openai",
            model="emb-test",
            config={"base_url": "https://api.test/v1", "api_key": "k"},
        )
    )
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="openai",
            status="allowed",
            allowed_models=[],
            pii_redaction_required=False,
            data_classification="restricted",
            data_residency="eu",
        )
    )
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("region-unknown embedding call must not happen")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError, match="data-egress"):
            await AIGateway().embed(db, tenant_id, texts=["any text"], _client=client)


async def test_redaction_required_policy_refuses_unredactable_audio_before_http(
    db, tenant_ctx, monkeypatch
):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        ModelConfig(
            tenant_id=tenant_id,
            alias="fast",
            provider="openai",
            model="qwen3.8-omni-flash",
            config={"base_url": "https://api.test/v1", "api_key": "cfg-key"},
        )
    )
    db.add(
        _policy(
            tenant_id=tenant_id,
            provider="openai",
            status="allowed",
            pii_redaction_required=True,
            data_classification="restricted",
        )
    )
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("unredactable voice must be refused before HTTP")

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "hello"},
                {
                    "type": "input_audio",
                    "input_audio": {"data": "data:audio/ogg;base64,AAAA", "format": "ogg"},
                },
            ],
        }
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError, match="cannot be redacted"):
            await AIGateway().chat(db, tenant_id, alias="fast", messages=messages, _client=client)


# ---------------------------------------------------------------------------
# 4. S6 — the base_url itself is an egress surface
#
# A tenant-supplied ``model_configs.base_url`` used to be POSTed to verbatim,
# so a tenant could aim the gateway at cloud metadata (169.254.169.254), our
# own API behind the edge (localhost), or any RFC1918 host and read the
# response through error messages — with a deployment bearer key attached.
# providers.assert_provider_base_url now runs net_guard's rules before the
# request is built. These tests prove the refusal happens BEFORE any HTTP
# call, on the real gateway send path.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_base_url",
    [
        "http://169.254.169.254/v1",  # cloud instance metadata (link-local)
        "http://localhost:8000/v1",  # our own API, past the edge
        "http://10.0.0.5:9000/v1",  # RFC1918 private literal
        "https://metadata.google.internal/v1",  # GCP metadata hostname
    ],
)
async def test_tenant_base_url_to_internal_target_is_refused_before_http(
    db, tenant_ctx, monkeypatch, bad_base_url
):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        ModelConfig(
            tenant_id=tenant_id,
            alias="fast",
            provider="openai",
            model="cfg-model",
            config={"base_url": bad_base_url, "api_key": "cfg-key"},
        )
    )
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError(f"request must never be issued to {bad_base_url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError):
            await AIGateway().chat(
                db,
                tenant_id,
                alias="fast",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )


async def test_blocked_base_url_is_recorded_as_a_failed_model_call(db, tenant_ctx, monkeypatch):
    """The refusal is a governed outcome, not a silent drop: a ModelCall row
    with status=error exists, and none of it carries the tenant's key."""
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        ModelConfig(
            tenant_id=tenant_id,
            alias="fast",
            provider="openai",
            model="cfg-model",
            config={"base_url": "http://169.254.169.254/v1", "api_key": "cfg-key"},
        )
    )
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request may be issued")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError):
            await AIGateway().chat(
                db,
                tenant_id,
                alias="fast",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )

    row = (
        (await db.execute(select(ModelCall).where(ModelCall.tenant_id == tenant_id)))
        .scalars()
        .one()
    )
    assert row.status == "error"
    assert "cfg-key" not in str(row.__dict__)


async def _failover_setup(db, tenant_id, monkeypatch, *, fallback_policy: dict):
    """Primary (settings, openai) allowed; fallback alias points at a
    different provider whose policy is the one under test."""
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    # Stub hosts must not depend on ambient DNS (a wildcard resolver can
    # map *.test to a CGNAT address and trip the SSRF guard before the
    # mock transport runs); the guard itself is covered elsewhere.
    monkeypatch.setattr("app.modules.ai.providers._net_guard_assert_public_url", lambda url: url)
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="openai",
            status="allowed",
            allowed_models=[],
            pii_redaction_required=False,
            data_classification="restricted",
        )
    )
    db.add(
        AIProviderPolicy(
            tenant_id=tenant_id,
            provider="otherco",
            allowed_models=[],
            **fallback_policy,
        )
    )
    db.add(
        ModelConfig(
            tenant_id=tenant_id,
            alias="fallback",
            provider="otherco",
            model="fallback-model",
            config={"base_url": "https://fallback.test/v1", "api_key": "fb-key"},
        )
    )
    await db.flush()


async def test_failover_rechecks_egress_for_the_fallback_provider(db, tenant_ctx, monkeypatch):
    """HIGH-3: the primary was evaluated/redacted, then failover
    re-sent the same payload to a different provider with no policy
    re-evaluation. A tenant-denied fallback must never receive it."""
    tenant_id = tenant_ctx.tenant_id
    await _failover_setup(
        db,
        tenant_id,
        monkeypatch,
        fallback_policy=dict(
            status="denied", pii_redaction_required=False, data_classification="restricted"
        ),
    )
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "fallback.test" in str(request.url):
            raise AssertionError("denied fallback provider must not be called")
        return httpx.Response(500, json={"error": {"message": "boom"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError, match="data-egress"):
            await AIGateway().chat(
                db,
                tenant_id,
                alias="fast",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )
    assert len(calls) == 1  # primary only; failover refused at the gate


async def test_failover_redacts_when_only_the_fallback_policy_requires_it(
    db, tenant_ctx, monkeypatch
):
    """The primary needed no redaction; the fallback does. The payload
    that reaches the fallback is the redacted one, not the
    primary-cleared original."""
    tenant_id = tenant_ctx.tenant_id
    await _failover_setup(
        db,
        tenant_id,
        monkeypatch,
        fallback_policy=dict(
            status="allowed", pii_redaction_required=True, data_classification="restricted"
        ),
    )
    bodies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content.decode())
        if "fallback.test" in str(request.url):
            return httpx.Response(200, json=_ok_chat_response())
        return httpx.Response(500, json={"error": {"message": "boom"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIGateway().chat(
            db,
            tenant_id,
            alias="fast",
            messages=[{"role": "user", "content": "my email is nour@example.com"}],
            _client=client,
        )
    assert result.content == "pong"
    assert len(bodies) == 2
    assert "nour@example.com" in bodies[0]  # primary policy allowed it raw
    assert "nour@example.com" not in bodies[1]  # fallback demanded redaction
    assert "[REDACTED_EMAIL]" in bodies[1]

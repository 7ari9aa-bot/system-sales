import base64
import binascii
import logging
from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Environments allowed to run with development defaults. Anything else —
# including a misspelled or never-set ENVIRONMENT — must satisfy the
# production-grade checks, so they fail CLOSED instead of being skipped.
_DEV_ENVIRONMENTS = frozenset({"local", "test"})

_INSECURE_JWT_SECRETS = frozenset({"", "change-me", "changeme", "secret", "test"})
_INSECURE_SERVICE_TOKENS = frozenset({"", "change-me", "change-me-too"})
_INSECURE_MASTER_KEYS = frozenset({"", "change-me", "change-me-too", "secret", "test"})

# Used only when neither the voice setting nor the primary AI provider names a
# base URL. Kept here so the two resolution properties cannot drift apart.
_DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
#: The Vercel AI Gateway's OpenAI-compatible HTTP base — the same gateway
#: live voice already speaks to over ``wss://ai-gateway.vercel.sh/v1/live``.
#: Voice features (TTS previews) route through it when no explicit TTS
#: config exists; speech goes to the gateway's v4 ``speech-model``
#: endpoint (it serves no REST ``/audio/speech`` — probed live).
_AI_GATEWAY_HTTP_BASE_URL = "https://ai-gateway.vercel.sh/v1"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    # runtime
    #
    # Defaults to "production" — the SECURE direction. It used to default to
    # "local", which meant an UNSET or empty ENVIRONMENT silently selected the
    # development branch and skipped every check below. (Review G-05: a test
    # that passed `environment=""` as a constructor argument did not cover that,
    # because an unset variable yields the default, not an empty string.)
    #
    # Local development sets ENVIRONMENT=local explicitly — see .env.example and
    # the CI job env. A deploy that forgets the variable now fails closed rather
    # than running unvalidated.
    environment: str = "production"
    # DEBUG defaults to the QUIET direction (it used to default True, so a
    # deploy that never set it ran verbose in production). Local development
    # sets DEBUG=true explicitly — see .env.example. Outside local/test a
    # lingering debug=true is logged loudly (not a hard failure: it only
    # controls log verbosity — see _refuse_insecure_configuration below).
    debug: bool = False

    # data stores
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/sales"
    # §58: Supavisor pooler port is 6543 (5432 is the direct/admin port).
    # The pooler URL is used by the app runtime; admin/migrations use 5432.
    database_url_pooler: str = "postgresql+asyncpg://postgres:postgres@localhost:6543/sales"
    # Direct/admin URL used by migrations and maintenance scripts (bypasses pgbouncer).
    database_url_admin: str = ""
    # App runtime role (sales_app, no bypassrls — RLS applies to it). Written by
    # scripts/provision.py; API and workers should use this, not postgres.
    database_url_app: str = ""
    database_url_app_admin: str = ""
    sales_app_db_password: str = ""
    redis_url: str = "redis://localhost:6379/0"
    # Canonical HTTPS origin used to register provider callbacks. Do not infer
    # it from an untrusted inbound Host header.
    api_public_base_url: str = ""

    # Synthetic probes (owner console "see it before the customer does"): the
    # URLs the platform monitor fetches every cycle. Empty list disables
    # probing. Put the MARKETING origin and the API health endpoint here —
    # a probe that stops returning 2xx means the storefront broke before any
    # visitor had to tell us.
    owner_probe_urls: str = ""

    # Account recovery email. Delivery stays disabled until the operator has
    # verified a sending domain and configured these server-side values.
    resend_api_key: str = ""
    email_from: str = ""
    # Where platform-level alerts (monitor trips, stuck sweeps) are emailed.
    # Comma-separated. Platform admins are always included; this list exists
    # because a fresh install has NO platform admins, so every alert had a
    # recipient list of zero and was dropped in silence — the alerting path
    # looked healthy while delivering to nobody.
    platform_alert_emails: str = ""
    # Firebase Cloud Messaging (push notifications). Empty = FCM not
    # configured, so push delivery is a no-op (the in-app bell still lands).
    # The legacy server key is DEAD (Google shut the legacy fcm/send API down
    # in July 2024); the v1 provider reads the project id + service-account
    # JSON instead. The key field stays so an old deployment env still parses.
    fcm_server_key: str = ""
    fcm_project_id: str = ""
    fcm_service_account_json: str = ""
    frontend_public_url: str = ""
    # Platform subscription payments (Polar, the merchant of record — shops
    # paying FIHRIST for their plan, never shop customers). Empty token =
    # no checkout path; the plans page keeps its honest contact-sales
    # request. The environment defaults to sandbox so a token pasted into
    # the wrong service can never charge a real shop; production is an
    # explicit operator choice. Secrets live in the deployment secret
    # store only, never in the repo.
    polar_access_token: str = ""
    polar_webhook_secret: str = ""
    polar_environment: str = "sandbox"
    # Plan code -> Polar product id, comma-separated "basic=<uuid>,pro=<uuid>".
    # Overrides plans.polar_product_id so going live is an env change, not a
    # database edit; the column stays the durable record once provisioned.
    polar_product_ids: str = ""
    email_delivery_enabled: bool = False
    # Soft-launch escape hatch: a secure-environment deployment may boot with
    # email delivery OFF (password-reset-by-email then degrades — the reset
    # endpoint's anti-enumeration 202 still holds) ONLY when this opt-out is
    # EXPLICIT. Default True: the hard requirement the recovery wave shipped.
    email_delivery_strict: bool = True

    # auth
    jwt_secret: str = "change-me"
    # Pinned to HS256 (security.py defines the same constant and BOTH encode
    # and decode use it): the previous split — encode honoring this setting,
    # decode hardcoding HS256 — minted tokens no decoder accepted the moment
    # an operator changed it. A non-HS256 value in a secure environment is
    # refused outright (see _refuse_insecure_configuration).
    jwt_algorithm: str = "HS256"
    # Zero-logout rotation: the secret the PREVIOUS deployment signed with.
    # Tokens carry a kid header (the current secret's fingerprint) and
    # decode_token verifies against current or previous — so a secret roll
    # invalidates nothing until the old tokens expire on their own. Empty
    # (the default) means no rotation is in progress.
    jwt_secret_previous: str = ""

    # The media plane. Empty values mean the control plane runs with no media path, and the
    # transport endpoint answers 503 instead of handing out a credential nobody can use.
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""

    # The voice model. Empty key means the merchant assistant runs without a live voice
    # path; the adapter then refuses to open a session instead of failing mid-sentence.
    gpt_live_api_key: str = ""
    gpt_live_url: str = "wss://ai-gateway.vercel.sh/v1/live/sessions"
    gpt_live_model: str = "openai/gpt-live-1.1"
    gpt_live_voice: str = "marin"

    # Which live-voice runtime may open a call (2026-12-16, HAMED): the
    # GPT-Live path stays in code but is DISABLED unless an operator sets
    # VOICE_RUNTIME=gpt_live; "pipecat" runs the Pipecat pipeline inside
    # system-workers (Silero VAD, the same assistant turn as
    # chat, Sawtak Arabi TTS). Default "off" = no runtime opens, stream
    # tickets are refused, and pipecat is never imported. DEPLOY NOTE:
    # shipping this code without setting VOICE_RUNTIME on BOTH services
    # turns live voice off (GPT-Live included, HAMED's decision) — set
    # it explicitly as part of the deploy. Rolling back is
    # one env edit in either direction; nothing is deleted. An
    # unrecognised value refuses voice loudly at resolution
    # (app/modules/voice/runtime/selector.py), never a silent fallback
    # to a runtime nobody chose.
    voice_runtime: str = "off"
    # Sawtak Arabi TTS (Pipecat runtime only). The key is a secret-store
    # value (Northflank), never committed and never logged; empty key or
    # voice id = the Pipecat runtime refuses to open a call (fail
    # closed) instead of answering silently. The voice id is a ready
    # voice from Sawtak's catalog, chosen by the operator.
    sawtak_api_key: str = ""
    sawtak_base_url: str = "https://api.sawtakarabi.ai/v1"
    sawtak_voice_id: str = ""
    sawtak_model: str = "arabic-tts-1"
    # Deepgram streaming STT (Pipecat runtime only). The key is a
    # secret-store value on system-workers, never committed or logged;
    # empty key = Pipecat refuses to open a call. Nova-3 Egyptian Arabic
    # through Deepgram's EU endpoint only; the workers STT config refuses
    # any other model/language/endpoint, and every connection opts out of
    # Deepgram's model-improvement retention in code.
    deepgram_api_key: str = ""
    deepgram_base_url: str = "https://api.eu.deepgram.com"
    deepgram_model: str = "nova-3"
    deepgram_language: str = "ar-EG"
    # Pipecat unit inside system-workers (0.2 vCPU / 512 MB shared with
    # the message/webhook pools): refuse a call unless the cgroup has
    # at least this much free memory, so voice can never OOM the pools.
    # Unknown free memory refuses too (fail closed); 0 disables the
    # gate and is only for a genuinely unbounded box. Concurrency is
    # fixed at one call in code, not a setting.
    voice_pipecat_min_free_memory_mb: int = 192
    access_token_ttl_seconds: int = 60 * 30
    refresh_token_ttl_seconds: int = 60 * 60 * 24 * 14
    # HttpOnly cookie auth (the XSS-hardening wave). None means AUTO:
    # secure everywhere except ENVIRONMENT=local, whose dashboard runs on
    # plain http. Set AUTH_COOKIE_SECURE explicitly in staging/production if
    # the dashboard ever serves over http behind a trusted proxy.
    auth_cookie_secure: bool | None = None
    # Webchat visitor sessions are long-lived by nature (a returning visitor
    # keeps the same conversation) but are still server-signed (S2).
    webchat_session_ttl_seconds: int = 60 * 60 * 24 * 30

    # event bus / workers
    stream_maxlen: int = 100_000
    consumer_block_ms: int = 5_000
    # Connection-pool sizing. The worker process holds TWO connections per
    # in-flight event (the §127 claim transaction stays open across the whole
    # effect, and every handler opens its own session — GAP_REGISTER's measured
    # arithmetic), so the pool must cover 2 x (pools + relay) + headroom or the
    # fleet times out at 30 s with no database error anywhere. The invariant is
    # pinned by tests/test_db_pool_invariant.py; overriding these in a deploy
    # must keep it true.
    # 18 + 10 = 28: POOLS now holds eleven streams (marketing_catalog added),
    # so the 2 x (pools + relay) floor is 24 and the 4-headroom lands on 28.
    db_pool_size: int = 18
    db_max_overflow: int = 10
    # Explicit, not SQLAlchemy's silent 30s default (loading-review2): a
    # request queued 30s for a connection has already lost its user, and
    # the analytics cards fan-out deadline (8s) must be the binding bound
    # there, not an invisible pool wait. 10s fails fast and visibly.
    db_pool_timeout: float = 10.0
    # §144: per-tenant in-flight cap. 0 (the default) DERIVES the gate from the
    # DB pool (pool_size + max_overflow): the old hard-coded 50 exceeded the
    # 12+10 pool, so a tenant that was admitted past the gate could still
    # starve on pool timeouts it thought were another tenant's fault. Set an
    # explicit TENANT_CONCURRENCY to override; the invariant
    # (gate <= pool capacity) still holds because 0-derivation is the default
    # and an explicit value is an operator decision. See tenancy.TenantConcurrencyGovernor.
    tenant_concurrency: int = 0
    worker_max_attempts: int = 5
    worker_backoff_base_seconds: float = 2.0
    # Review-2 HIGH-2: a hung handler must not wedge its pool forever. The
    # bound is generous (AI/import handlers legitimately run minutes) and a
    # pool may override it via ``handler_timeout_seconds``; expiry is a
    # retryable failure, so the event follows the normal backoff/DLQ path.
    worker_handler_timeout_seconds: float = 900.0
    # Review-2 HIGH-1: visibility lease for a claimed ``jobs`` row. A row
    # still ``processing`` with no write for this long belongs to a worker
    # that died (crash/OOM/deploy drain) and is reclaimed to retrying/failed.
    # Must exceed the longest legitimate job handler (si.deep_analysis is an
    # LLM pipeline) — hence 30 minutes, not the stream PEL's 60 seconds.
    job_lease_seconds: float = 1800.0
    # Review-2 LOW-1: each /readyz dependency check is bounded so a hung
    # Redis/DB connect cannot hang the probe itself.
    readyz_timeout_seconds: float = 2.0
    # Review-3 F12: consumer-inbox markers (processed_events) older than this
    # are purged by a global sweeper; redelivery windows are minutes, not weeks.
    processed_events_retention_days: int = 30
    # Review-3 F12: build identity for /healthz. BUILD_SHA may be set
    # explicitly at deploy (or baked into the image — see
    # infra/Dockerfile.backend), but production never set it, so /healthz
    # reported "unknown" and "which build is serving?" was unanswerable.
    # The platform already knows: Northflank (the production backend host)
    # injects NF_DEPLOYMENT_SHA at runtime and NF_GIT_SHA at build time;
    # Vercel injects VERCEL_GIT_COMMIT_SHA (already relied on by
    # frontend/vite.config.js). resolved_build_sha walks that chain.
    build_sha: str = ""
    nf_deployment_sha: str = ""
    nf_git_sha: str = ""
    vercel_git_commit_sha: str = ""

    @property
    def resolved_build_sha(self) -> str:
        """The serving commit SHA, or "" when no source names one.

        First non-empty of BUILD_SHA (explicit/baked), NF_DEPLOYMENT_SHA
        (Northflank runtime), NF_GIT_SHA (Northflank build), then
        VERCEL_GIT_COMMIT_SHA. Only a hex string of 7-64 chars is accepted:
        /healthz is public, so a mis-set variable must never echo an
        arbitrary value (least of all a secret pasted into the wrong slot)
        — a non-SHA candidate is skipped, never reported.
        """
        for candidate in (
            self.build_sha,
            self.nf_deployment_sha,
            self.nf_git_sha,
            self.vercel_git_commit_sha,
        ):
            value = candidate.strip()
            if 7 <= len(value) <= 64 and all(c in "0123456789abcdefABCDEF" for c in value):
                return value
        return ""

    # AI providers (OpenAI-compatible endpoints; per-tenant overrides via
    # model_configs table take precedence over these defaults)
    ai_provider_primary: str = ""
    # The model NAME is its own setting: `provider` identifies the API dialect
    # ("openai"), not a model. Reading this through getattr(..., "") let a
    # missing field degrade the request to `model="openai"`, and extra="ignore"
    # swallowed AI_MODEL_PRIMARY from the environment — a tenant with no
    # model_configs row then failed at the provider with an unattributable 400.
    ai_model_primary: str = ""
    ai_api_key_primary: str = ""
    ai_base_url_primary: str = ""

    # Text embedding (knowledge items, store policies, memories) has its OWN
    # deployment config, deliberately separate from the chat primary above.
    # The `embedding` alias used to fall back to the chat settings, so a chat
    # model name was POSTed to /embeddings and the provider answered 404 —
    # which then failed the merchant's policy save (2026-12-13). Now the alias
    # resolves only from a tenant model_configs row or these settings; with
    # neither, writes are stored pending/unindexed instead of failing.
    # The model must emit vectors matching the stored column (1536 dims);
    # ai_embedding_dimensions asks the provider to truncate to that size when
    # the model supports it (0 = send no dimensions parameter). Changing the
    # model invalidates every stored vector, like the vision stack below.
    ai_embedding_provider: str = ""
    ai_embedding_model: str = ""
    ai_embedding_api_key: str = ""
    ai_embedding_base_url: str = ""
    ai_embedding_dimensions: int = 0

    # Customer Agent vision stack (§12): the multimodal embedding speaks
    # DashScope's native (non-OpenAI) schema and the reranker speaks Jina's.
    # tongyi-embedding-vision-flash emits fixed 768-dim vectors — verified
    # 2026-09-29; a model change invalidates every stored vector (§12.6).
    ai_embedding_vision_base_url: str = "https://dashscope-intl.aliyuncs.com/api/v1"
    ai_embedding_vision_api_key: str = ""
    ai_embedding_vision_model: str = "tongyi-embedding-vision-flash"
    ai_embedding_vision_dimensions: int = 768
    # Provider label used for data-egress policy rows and ModelCall records.
    ai_embedding_vision_provider: str = "dashscope"
    # Vision INDEXING pace (offline backfill only; retrieval stays interactive).
    # Production 2026-12-12: Jina answered 429 at 218k-221k tokens/min against
    # a 100k/min key limit and processed stayed zero. Indexing therefore
    # reserves an intentionally conservative per-image estimate from an
    # 80k/min budget (20k headroom for retrieval/rerank on the same key),
    # in batches of two. At the estimate below that is one batch every
    # ~24.6s / ~4.9 images/min; if an image really costs ~13.7k tokens the
    # provider sees ~67k/min, safely under the limit. Operators may tune
    # these from the provider usage logged on every successful call.
    ai_embedding_vision_index_batch_size: int = 2
    ai_embedding_vision_index_tokens_per_minute: int = 80_000
    ai_embedding_vision_index_estimated_tokens_per_image: int = 16_384
    ai_embedding_vision_index_max_attempts: int = 3
    ai_embedding_vision_index_circuit_cooldown_seconds: float = 60.0
    ai_embedding_vision_index_sweep_max_seconds: float = 60.0
    ai_reranker_base_url: str = "https://api.jina.ai/v1"
    ai_reranker_api_key: str = ""
    ai_reranker_model: str = "jina-reranker-m0"
    ai_reranker_provider: str = "jina"

    # §42: the monthly AI spend cap (USD) applied when a tenant has no
    # BudgetPolicy row. Configurable so an operator can change the ceiling
    # without a deploy; the default preserves the previous hard-coded constant.
    ai_monthly_budget_cap_default: float = 50.0

    # v1 global kill switch (AI_KILL_SWITCH): the emergency stop for the
    # LIVE AI surfaces, distinct from AI_V2_KILL_SWITCH below which only
    # forces the (off-by-default) v2 flags off. Engaged, every gateway
    # model call (chat, embedding, vision embedding, rerank — customer,
    # owner, sales-intelligence, titles, memory) and every NEW live voice
    # session/preview (GPT-Live and Pipecat alike) is refused BEFORE any
    # budget reservation or provider spend, with the same graceful
    # handover/error shape as an exhausted budget. Settings are
    # process-cached, so engaging it is an env change + restart/redeploy.
    ai_kill_switch: bool = False

    # Prompt/model canary automation (Batch N, ledger I17): DEFAULT OFF.
    # Approving a canary stays a human decision either way; this flag
    # only governs the hourly monitor — off, it measures candidate vs
    # stable success and records what it WOULD do, moving no traffic;
    # on, it ramps healthy canaries and auto-rolls-back a candidate
    # whose success rate degrades below the threshold or regresses
    # against the stable baseline. Enabling it is an operator decision.
    ai_canary_auto_rollback: bool = False

    # §42 per-model pricing overrides as JSON, USD per million tokens:
    #   AI_MODEL_PRICING_JSON={"vendor/model": {"input": 0.10, "output": 0.50}}
    # Keys match the model id exactly, or as a substring (so a dated
    # snapshot id still prices). A tenant model_configs row may instead
    # carry config.pricing {"input_per_million": ..., "output_per_million": ...}
    # which wins over this table. Models with no entry anywhere fall back
    # to the flat conservative rate in app/modules/ai/budget.py and are
    # logged once per process so the gap is visible, never silent.
    ai_model_pricing_json: str = ""

    # ADR-062: the ClamAV clamd INSTREAM endpoint that scans inbound media.
    # TCP host/port of a running clamd daemon (e.g. a clamav/clamav container
    # beside the API). Empty (the default) means NO scanner is configured —
    # which does NOT refuse boot: it leaves every durable image at
    # scan_status="pending", and the runtime vision gate (which admits only
    # "scanned") then refuses ALL customer-image egress. Fail-closed by
    # construction; the state is logged loudly at startup instead.
    media_scanner_host: str = ""
    media_scanner_port: int = 0

    # §36: USD per minute of audio for inbound voice transcription. Whisper is
    # billed per minute, so this is what the budget gate reserves before the
    # provider call. Operator-tunable for the same reason as the cap above.
    ai_stt_cost_per_minute: float = 0.01

    # Live-voice carrier rates (Batch J): Deepgram STT minutes reuse
    # AI_STT_COST_PER_MINUTE above; Sawtak TTS minutes book at this rate.
    # Both are operator-tunable estimates of the provider's per-minute
    # price — the point is that carrier minutes land in ai_usage at a
    # named rate instead of being invisible to the budget cap. Set them
    # to the contracted Deepgram/Sawtak prices when voice is enabled.
    ai_tts_cost_per_minute: float = 0.01

    # Customer voice notes may go DIRECTLY to an Omni-capable model (text reply
    # only), bypassing separate STT. Off by default: enable only after the
    # tenant's `omni` model_configs alias has been verified to accept the
    # `input_audio` chat-completions content part. The worker uses the same
    # flag to skip Whisper transcription so there is no duplicate call.
    ai_voice_audio_input: bool = False
    ai_voice_model_alias: str = "omni"

    # FIHRIST v2 Phase 2A: route the assistant's si_* READ tools through the
    # capability registry / execution kernel. "off" (default) is the old
    # path untouched; "shadow" authorizes + audits but never blocks;
    # "on" blocks a denied read before its handler runs. L1 reads only --
    # no Plan/approval friction on the voice fast path.
    ai_v2_read_kernel: str = "off"

    # FIHRIST v2 Phase 3B: shadow wiring for the first L3 write capability
    # (settings.set_single, PREPARE ONLY). "off" (default) is zero behaviour
    # change and is also the kill switch; "shadow" prepares + records a real
    # immutable Plan for one allowlisted setting and executes nothing. There
    # is deliberately no "on" yet -- an unrecognised value raises.
    ai_v2_shadow_write: str = "off"

    # FIHRIST v2 Phase 4A: async approval/shadow runtime (park/decide/
    # expire/re-approve + shadow recording/comparison + UNKNOWN probe
    # hooks). "off" (default) is zero behaviour change and is also the
    # kill switch; "shadow" runs the lifecycle against kernel stores and
    # executes nothing. There is deliberately no "on" yet -- an
    # unrecognised value raises.
    ai_v2_approval_runtime: str = "off"

    # FIHRIST v2 Phase 4B: product import staging, PREPARE ONLY.
    # "off" (default) is zero behaviour change and is also the kill switch;
    # "shadow" stages an import (existing engine validation, ready/isolated
    # separation) and prepares a real immutable L4 Plan for
    # import.session.start, executing nothing and writing no catalog rows.
    # There is deliberately no "on" yet -- an unrecognised value raises.
    ai_v2_product_import_staging: str = "off"

    # FIHRIST v2 Phase 4C: operations purchase-draft, PREPARE ONLY.
    # "off" (default) is zero behaviour change and is also the kill switch;
    # "shadow" prepares a supplier-grouped draft Plan from low-stock
    # balances and executes nothing (no purchase order, no stock move).
    # There is deliberately no "on" yet -- an unrecognised value raises.
    ai_v2_operations_purchase_draft: str = "off"

    # FIHRIST v2 Phase 9B: operations stock-adjustment, PREPARE ONLY.
    # "off" (default) is zero behaviour change and is also the kill
    # switch; "shadow" prepares an exact before/after/delta Plan from a
    # counted quantity against the branch balance and executes nothing
    # (no movement, no stock change). There is deliberately no "on"
    # yet -- an unrecognised value raises.
    ai_v2_operations_stock_adjustment: str = "off"

    # FIHRIST v2 Phase 4D: attach the complete analytics evidence envelope
    # (definition/period/timezone/freshness/filters/evidence/limitations,
    # finding vs recommendation vs action-proposal separated) to governed
    # metric dispatch results. "off" (default) is zero behaviour change;
    # "shadow" builds + validates and logs, returning the original result;
    # "on" attaches it and fails closed without tenant + shop timezone.
    # Read-only L1 either way; an unrecognised value raises.
    ai_v2_analytics_evidence: str = "off"

    # FIHRIST v2 Phase 5A: wire the assistant runtime (AgentRunner, chat +
    # voice one system) to the kernel shadow path per prepared tool call.
    # "off" (default) is zero behaviour change; the global
    # AI_V2_KILL_SWITCH below also forces it off (registry:
    # app/core/v2_flags.py);
    # "shadow" authorizes owner-assistant reads through the kernel and
    # records the decision (would-be denials included), never blocking,
    # altering, or executing anything; the si_memory write intent is
    # recorded as not-yet-shadow-wired. There is deliberately no "on" yet
    # -- an unrecognised value raises before the model call.
    ai_v2_runtime_wiring: str = "off"

    # FIHRIST v2 Phase 7A: the plan-approval decide surface (list/get/
    # decide API + task WAITING_APPROVAL enter/exit + approval expiry
    # worker). "off" (default) is zero behaviour change: the routes
    # answer 404, the expiry worker is not registered, and no task is
    # parked or released. "shadow" exposes the surface over the Phase-6
    # DB stores and executes nothing -- an approval covers a shadow
    # record only, and the approved task queues without a job until an
    # executor exists. It composes with AI_V2_APPROVAL_RUNTIME: BOTH
    # must be "shadow" for a decision to be recorded. There is
    # deliberately no "on" yet -- an unrecognised value raises.
    ai_v2_decide_surface: str = "off"

    # FIHRIST v2 Phase 8A: the L3 settings executor core
    # (settings.set_single only). "off" (default) is zero behaviour
    # change: approve queues no job and no worker handler is
    # registered. "shadow" records a would-execute audit event on
    # approve and queues/executes nothing. "on" queues ONE task job
    # only when the full designed gate passes (decide + approval
    # runtime shadow, L3 settings plan, live hash-bound approval, a
    # registered settings executor, and AI_V2_SETTINGS_EXECUTE=on);
    # the worker re-checks both flags and the kill switch at claim
    # and before submit. "on" alone queues nothing. An unrecognised value
    # raises.
    ai_v2_settings_executor: str = "off"
    # FIHRIST v2 Phase 8B: settings.set_single Execute capability (L3,
    # allowlisted keys only, via the settings domain service). "off"
    # (default) is zero behaviour change: prepare/execute/verify/probe
    # all refuse and nothing is wired into the live assistant. "shadow"
    # prepares/verifies/probes read-only and execute refuses. "on"
    # allows execute of an approved plan through the executor registry,
    # but ONLY together with AI_V2_SETTINGS_EXECUTOR=on (dual-flag
    # gate: either flag off/shadow = no domain write). An
    # unrecognised value raises.
    ai_v2_settings_execute: str = "off"

    # FIHRIST v2 Phase 9A: product prepare-only capabilities
    # (product.plan_update / product.plan_variant_add, L2). "off"
    # (default) is zero behaviour change and is also the kill switch;
    # "shadow" prepares + records an immutable Plan diff against the
    # current catalog snapshot and executes nothing (no catalog write,
    # no executor handler). There is deliberately no "on" yet -- an
    # unrecognised value raises.
    ai_v2_product_prepare: str = "off"

    # FIHRIST v2 Phase 11A: L2 draft-review surface (list/get/review-
    # mark/dismiss prepared L2 drafts on screen; NO approval record,
    # no execute/queue -- L2 stays non-approval-bearing). "off"
    # (default) is zero behaviour change: routes answer 404. "shadow"
    # exposes the surface over ai_plans + kernel audit events and
    # writes only the review/dismiss audit row (dismiss also moves
    # the plan to the terminal dismissed status). There is
    # deliberately no "on" yet -- an unrecognised value raises.
    ai_v2_draft_review: str = "off"

    # FIHRIST v2 Phase 5C: the single kill switch for every ai_v2_* flag
    # above (registry: app/core/v2_flags.py). False (default) = not
    # engaged; True forces every v2 mode to "off" -- shadow and on
    # alike, even over an unrecognised flag value -- at mode resolution
    # and at each prepare/runtime guard. One env var to stop all of v2
    # instead of hunting every flag during an incident.
    ai_v2_kill_switch: bool = False

    # Brand Marketing Publish Gate (modules/marketing/publishing).
    # "off" (default) is zero behaviour change: nothing schedules,
    # no worker registers, no platform adapter is called. "shadow"
    # schedules and runs the pre-publish fact re-check but never
    # calls a platform. "on" publishes through the gate only. The
    # v2 kill switch above also forces this gate off. An
    # unrecognised value raises at mode resolution.
    marketing_publish_gate: str = "off"

    # Brand Marketing workspace (full-screen marketing + embedded chat +
    # Control API). "off" (default) = routes 404, zero behaviour change.
    # "shadow" = reads + activation/plan preparation, no scheduling.
    # "on" = merchant-approved scheduling through the Publish Gate (which
    # has its own flag). The v2 kill switch also forces this off.
    marketing_brand_workspace: str = "off"

    # §35/§36 voice: speech-to-text and text-to-speech are their OWN services.
    #
    # Separate settings rather than a reuse of the chat provider because the
    # model names differ — `whisper-1` and `tts-1` are not chat models — and an
    # operator may point voice at a different vendor. Each credential and base
    # URL FALLS BACK to the primary AI provider's, so a deployment that already
    # configured AI gets voice working without a second key.
    #
    # These fields exist because the previous version read
    # `getattr(settings, "openai_api_key", None)` — a field that has never
    # existed. `extra="ignore"` means even an operator who exported
    # OPENAI_API_KEY got nothing, so the provider factory returned None
    # forever: voice was unreachable in EVERY environment, production included,
    # and it failed silently. A missing field must not be spelled `getattr`.
    ai_stt_api_key: str = ""
    ai_stt_base_url: str = ""
    ai_stt_model: str = "whisper-1"
    ai_tts_api_key: str = ""
    ai_tts_base_url: str = ""
    # Voice previews round 3, 2026-12-07: the preview speaks through this
    # model, and the old default ``gpt-4o-mini-tts`` is NOT a model the
    # Vercel AI Gateway carries — its public ``/v1/models`` catalog lists
    # ``openai/tts-1`` (type ``speech``) and no ``gpt-4o-mini-tts`` at all —
    # so every TTS-backed preview 400d with "model not found" and reported
    # "sample unavailable", including ``marin`` (the default voice) and all
    # 9 voices the agent redesign added. The gateway's ``tts-1`` speaks 9
    # voices (alloy, ash, coral, echo, fable, onyx, nova, sage, shimmer);
    # of the 38-voice catalog only 6 of those are TTS-backed (the other 3
    # of the 9 never appear in the picker), and the remaining 32 voices —
    # ballad, verse, marin, cedar included — preview through the live
    # gateway instead (``_synthesize_preview_realtime`` in the voice
    # router). NOTE: OpenAI deprecates ``gpt-4o-mini-tts`` (and ``tts-1``)
    # on 2027-01-06 — the preview path needs the Realtime migration before
    # then, not just a new default.
    ai_tts_model: str = "tts-1"
    ai_tts_voice: str = "alloy"

    @property
    def stt_api_key(self) -> str:
        """The STT credential: its own, else the primary AI provider's."""
        return self.ai_stt_api_key or self.ai_api_key_primary

    @property
    def stt_base_url(self) -> str:
        return self.ai_stt_base_url or self.ai_base_url_primary or _DEFAULT_OPENAI_BASE_URL

    @property
    def _tts_via_voice_gateway(self) -> bool:
        """True when no explicit TTS config exists but live voice does.

        Voice previews 2026-12-06, V1: the TTS fallback below used to point
        at the PRIMARY AI provider, and production's primary is an LLM-only
        endpoint (``llm.wavespeed.ai``) that serves no ``/audio/speech`` at
        all — so every preview failed before any voice was considered, on
        top of the missing CSRF token in the browser. Voice uses the VOICE
        provider: the Vercel AI Gateway the live calls already speak to.
        (fix/voice-previews-3, 2026-12-07: the gateway itself never served
        ``/audio/speech`` either — probed live, every ``/v1/audio/*`` path
        404s — so voice previews now call the gateway's v4 ``speech-model``
        endpoint directly with the gateway key and no longer use this
        fallback; the general TTS client in conversations/voice.py now
        takes the same v4 path when it resolves through the gateway.)
        An operator who set either explicit ``AI_TTS_*`` field keeps their own vendor.
        """
        return not self.ai_tts_base_url and not self.ai_tts_api_key and bool(self.gpt_live_api_key)

    @property
    def tts_api_key(self) -> str:
        """The TTS credential: its own, else the voice gateway's, else the primary's."""
        if self.ai_tts_api_key:
            return self.ai_tts_api_key
        if self._tts_via_voice_gateway:
            return self.gpt_live_api_key
        return self.ai_api_key_primary

    @property
    def tts_base_url(self) -> str:
        """The TTS base URL: its own, else the voice gateway's, else the primary's."""
        if self.ai_tts_base_url:
            return self.ai_tts_base_url
        if self._tts_via_voice_gateway:
            return _AI_GATEWAY_HTTP_BASE_URL
        return self.ai_base_url_primary or _DEFAULT_OPENAI_BASE_URL

    @property
    def tts_model(self) -> str:
        """The TTS model id, as the resolved provider spells it.

        The gateway routes on creator/model ids (``openai/tts-1``);
        a bare OpenAI name is what direct OpenAI and OpenAI-shaped vendors
        take. An explicitly prefixed id is never prefixed twice.
        """
        model = self.ai_tts_model
        if self._tts_via_voice_gateway and "/" not in model:
            return f"openai/{model}"
        return model

    # Circuit breaker (§47) applied to every external dependency — AI provider,
    # WhatsApp/Telegram, object storage. Tunable so an operator can loosen the
    # threshold without a deploy; the defaults match CircuitBreaker's own.
    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_recovery_seconds: float = 30.0
    circuit_breaker_half_open_successes: int = 2

    # channels
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    telegram_webhook_secret: str = ""
    # Facebook Login for Business (the Meta OAuth connect flow): the dialog
    # authorizes the operator's pages, the callback exchanges the code and
    # stores the PAGE token as the channel credential. The redirect URI must
    # be registered verbatim in Meta → Valid OAuth Redirect URIs.
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_oauth_redirect_uri: str = ""
    # Instagram's own Facebook Login for Business configuration id: it
    # replaces the scope list on the login dialog for Instagram ONLY.
    # Facebook and Messenger keep requesting their scope lists directly, so
    # one configuration can never narrow the other channels' permissions.
    meta_instagram_config_id: str = ""
    # Instagram insights scopes (instagram_manage_insights /
    # instagram_business_manage_insights) are OPTIONAL analytics permissions:
    # requesting one before the Instagram product + permission exist on the
    # Meta app makes Meta reject the WHOLE connect dialog ("Invalid
    # Scopes", live 2026-12-09), blocking core DMs for an analytics tab.
    # Off by default; turn on only after the product/permission/App Review
    # are in place, then reconnect Instagram once to grant it.
    meta_instagram_insights_enabled: bool = False
    # Product search Exact Attribute Engine (2026-12-12): hard structured
    # filters (size/colour/material/season/price/stock/branch/SKU/barcode)
    # in app/modules/catalog/services/exact_attributes.py. OFF by default =
    # no route or agent tool exposes it; the engine is a pure read and the
    # flag gates the future surface, not the library call.
    product_search_exact_attributes_enabled: bool = False

    @field_validator("product_search_exact_attributes_enabled", mode="before")
    @classmethod
    def _exact_search_flag_fails_safe(cls, value: object) -> bool:
        """A misspelled flag value turns the feature OFF, never the service down.

        This flag gates an optional search surface; a typo in its env value
        (``ture``, ``enabled``) must not fail Settings validation and take
        every route with it. Recognised spellings keep their meaning,
        anything else is off and logged.
        """
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "on"}:
                return True
            if lowered in {"0", "false", "no", "off", ""}:
                return False
        logger.warning(
            "PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED=%r is not a recognised "
            "boolean; exact attribute search stays OFF",
            value,
        )
        return False

    # Brand Marketing catalog events (2026-12-12): catalog/pricing/inventory/
    # offers mutations stage outbox events (catalog.product.*, pricing.*,
    # inventory.*, offers.*) and the marketing consumer batches them into one
    # initiative per quiet window. OFF by default = zero behaviour change: no
    # event is staged and the consumer acks-and-skips, so hot paths (every
    # stock movement) pay nothing until HAMED turns this on.
    marketing_catalog_events_enabled: bool = False
    # Debounce for the marketing catalog consumer: a batch flushes after this
    # many quiet seconds with no new catalog event, and never collects longer
    # than the max window (a 200-product import is ONE initiative, not 200).
    marketing_catalog_batch_quiet_seconds: int = 120
    marketing_catalog_batch_max_seconds: int = 900
    # Automatic opportunities from a flushed batch: at most this many
    # ready initiatives are selected per rolling week; the rest stay
    # as deferred inventory. Low-stock opportunity threshold (units).
    marketing_opportunity_weekly_cap: int = 7
    marketing_opportunity_low_stock_threshold: int = 5
    # Brand Marketing media/readiness (2026-12-12): measured product-image
    # facts (dimensions/quality/SHA-256) + per-product marketing readiness.
    # "off" (default) = routes 404, nothing measured or written; "shadow"
    # = readiness reads + measurement reports, persists nothing; "on" =
    # measurements persist. An unrecognised value raises at resolution.
    marketing_media_readiness: str = "off"
    # Brand Marketing activation status, surfaced in the page read models'
    # flag summary. The activation pipeline itself (bake-off, stages,
    # takedown) was recorded dead and removed 2026-12-22; the setting stays
    # so the read model keeps reporting the honest "off" instead of the
    # field silently vanishing. Publishing stays behind
    # marketing_publish_gate + merchant approval.
    marketing_activation: str = "off"
    # PP-OCRv5 Arabic Mobile inside system-workers (2026-12-12): a logical
    # OCR unit in the workers process, ONNX-only inference in one niceness-
    # lowered subprocess, concurrency 1, bounded queue/cache/deadline, and
    # a cgroup memory-headroom gate so it can never OOM the message/webhook
    # pools sharing the 0.2 vCPU / 512 MB container. OFF by default: no
    # engine child, onnxruntime never imported, submit refuses. Output is
    # untrusted evidence (text/confidence/boxes), never store facts. See
    # app/workers/ocr/service.py and docs/PP_OCR_WORKERS.md.
    pp_ocr_enabled: bool = False
    pp_ocr_model_dir: str = "/app/models/pp-ocrv5-arabic-mobile"
    pp_ocr_queue_max: int = 4
    pp_ocr_timeout_seconds: float = 60.0
    pp_ocr_cache_entries: int = 32
    pp_ocr_max_image_bytes: int = 8 * 1024 * 1024
    pp_ocr_child_memory_limit_mb: int = 512
    pp_ocr_min_free_memory_mb: int = 192
    pp_ocr_idle_exit_seconds: float = 60.0
    pp_ocr_det_long_side: int = 736
    # First production caller (app/workers/ocr/product_shadow.py): a
    # scheduler sweep that reads the newest sellable product image per
    # tenant in SHADOW — metrics to the log only, recognised text is
    # neither persisted nor logged, no store fact can change. Needs
    # pp_ocr_enabled too; either flag off = the sweep returns before
    # touching DB/storage/engine. OFF by default.
    pp_ocr_product_shadow_enabled: bool = False
    # Product Intelligence: BM25 + RRF re-ranking of product search over
    # the existing FTS/trigram/exact candidate arms (app/core/
    # product_search_ranking.py). "off" (default) = current search
    # behaviour byte-for-byte; "on" = ranked arm for products. No
    # extension, no migration. An unrecognised value is logged and
    # treated as "off" — a typo must never 500 search.
    product_search_bm25: str = "off"
    # Staged activation allowlist for the unified product search: the two
    # flags above are deployment-wide, so without this flipping Exact on
    # would move global search, the owner assistant AND the customer agent
    # in one step. Only surfaces named here (comma-separated Surface values)
    # leave legacy when a flag is on; the default stages activation on
    # global search alone, and widening is an explicit operator edit after
    # that surface is measured. Unknown names are ignored (logged), never
    # a boot failure; stage nothing with a name matching no surface
    # (env_ignore_empty means an empty value falls back to the default).
    product_search_surfaces: str = "global_search"
    # WhatsApp Embedded Signup uses its OWN Facebook Login for Business
    # configuration with the Embedded Signup login variation and Cloud API
    # product — a page-messaging config id cannot open it.
    meta_whatsapp_config_id: str = ""
    messenger_app_secret: str = ""
    messenger_verify_token: str = ""
    # Instagram Login (the standalone path): its own app id and secret from
    # "Instagram → API setup with Instagram login". Empty id falls back to
    # META_APP_ID, which is right when one app serves both logins; the secret
    # never falls back, because a wrong secret must fail loudly, not silently.
    instagram_app_id: str = ""
    instagram_app_secret: str = ""
    instagram_verify_token: str = ""
    # Email channel webhook (SendGrid bearer / Mailgun HMAC). Empty = the email
    # adapter cannot verify a delivery and rejects ALL of them (fail closed),
    # exactly like every other channel secret above.
    email_webhook_secret: str = ""

    # object storage
    s3_endpoint: str = ""
    s3_region: str = ""
    s3_bucket: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    # Pre-delete tenant data exports (§5): the local directory the
    # offboarding export is written to, recorded on the tenant row as
    # `data_export_path`. A relative value resolves against the backend
    # directory. Supabase Storage integration is a flagged follow-up, not
    # this round — until then the file lives on the app server's disk, and
    # the operator is responsible for backing it up / deleting it with the
    # tenant's retention schedule.
    tenant_export_dir: str = "var/tenant-exports"
    # Supabase Storage S3-compatible credentials are server-side only. Private
    # media is returned through short-lived presigned GET URLs.
    s3_signed_url_ttl_seconds: int = 900
    # Server-side Supabase Storage REST fallback. The service-role key is only
    # used by the API/workers; it must never be exposed to browser code.
    supabase_url: str = ""
    supabase_service_role_key: str = ""

    # outbox relay
    outbox_poll_interval_seconds: float = 0.5
    outbox_batch_size: int = 100
    # G-08: how long an outbox row may sit in 'publishing' before another relay
    # re-queues it. Claim → publish → mark now run in ONE transaction, so a
    # live relay always holds the row's Postgres lock and the reclaim skips it
    # at any age; this lease is the backstop for a row that was durably
    # committed in 'publishing' by something else (an older deployment
    # mid-roll, ops SQL), never the primary guarantee.
    outbox_lease_seconds: float = 300.0
    # Cool-down before a 'failed' row (bus unreachable at publish time) is
    # re-queued, so a Redis outage retries on its own instead of stranding.
    outbox_failed_requeue_seconds: float = 300.0

    # CORS: comma-separated origins, "*" allows all (dev); set explicitly in prod
    cors_origins: str = "*"

    # How many reverse proxies sit between the internet and this process and
    # are trusted to APPEND their peer to X-Forwarded-For. The real client is
    # then the entry N hops from the RIGHT of the chain (middleware._client_ip):
    # everything further left is attacker-injectable. Default 1 covers a single
    # fronting proxy (Vercel / Cloudflare / Railway alone); behind a chain
    # (e.g. Cloudflare → Vercel → app) set 2 — taking the LAST entry there
    # keyed every user to the inner proxy's edge IP and mass-throttled them.
    trusted_proxy_count: int = 1

    # Operator alerts (M6): where "something is broken" is pushed. Empty = off, nothing is sent and
    # nothing is probed. Any chat tool that accepts a JSON POST works (Slack and Discord incoming
    # webhooks, a Telegram relay, an ntfy or Mattermost URL): the body carries both `text` and
    # `content`. The URL is a credential, so it is never logged. The cooldown keeps a flapping
    # failure to ONE message per window; the hourly cap bounds the worst case across all of them.
    ops_alert_webhook_url: str = ""
    ops_alert_cooldown_seconds: int = 900
    ops_alert_max_per_hour: int = 20

    # Internal service credential used by trusted metrics scrapers.
    service_token_internal: str = "change-me-too"

    # Platform impersonation (the owner console entering a tenant as one of
    # its users). Empty = the feature does not exist — every route answers
    # 404 and the secret is never probed. The value is shared ONLY with the
    # owner console's server; the browser never sees it.
    impersonation_platform_token: str = ""

    # Google OAuth for social sign-in. Get these from Google Cloud Console
    # → APIs & Services → Credentials → OAuth 2.0 Client ID (Web application).
    # The redirect URI must include {api_public_base_url}/api/v1/auth/google/callback
    google_client_id: str = ""
    google_client_secret: str = ""

    # Website Platform integration (external presentation plane): per-tenant
    # keys for the catalog exposure endpoint. JSON of tenant_id -> key.
    # The mapping is KEY -> tenant id (the catalog endpoint looks the caller's
    # X-WP-Key up as the dict key).
    # Example: WEBSITE_PLATFORM_TENANT_KEYS='{"wpk-tenant-secret":"<tenant-uuid>"}'
    website_platform_tenant_keys: dict[str, str] = Field(default_factory=dict)

    # Where the external Website Platform lives (API + Studio), used by the
    # website-builder integration module for SSO deep links.
    website_platform_api_url: str = "https://wp-platform-hamedadel7744-9853.vercel.app"
    website_platform_studio_url: str = "https://wp-studio-hamedadel7744-9853.vercel.app"
    website_platform_api_key: str = ""

    # Cloudflare Turnstile (bot protection on the public auth routes). Empty
    # secret = the whole feature is OFF (nothing is enforced, nothing is called),
    # so shipping the code before the keys exist is safe. The SITE key is public
    # and lives in the frontend build (VITE_TURNSTILE_SITE_KEY); only the secret
    # is read here.
    turnstile_secret_key: str = ""
    # Consecutive failed sign-ins for one (ip, email) after which /auth/login
    # also demands a token. Kept below the lockout threshold (5) so a real user
    # who mistypes is asked to prove they are human BEFORE being locked out.
    turnstile_login_after_failures: int = 3

    # Trial-expiry lock. EMPTY = OFF: nothing is locked and the sweep does nothing, so shipping the
    # code changes no tenant. Set to an ISO timestamp (e.g. 2026-12-01T00:00:00+00:00) and only
    # trials that STARTED at or after it are ever locked when they run out unpaid. Trials that began
    # earlier are never touched, by design, rather than by a list of exceptions that would rot.
    trial_lock_starts_at: str = ""

    # Fihrist Sites (the standalone sites platform) is managed from the owner
    # console's "Websites" section. The backend reads/changes ONLY allow-listed
    # tables through app.modules.platform.services.sites_platform.
    # Both empty = the section is switched off.
    sites_platform_supabase_url: str = ""  # https://<ref>.supabase.co
    # Service-role key: opens every merchant's data. The most sensitive secret.
    sites_platform_service_key: str = ""

    # §68: at-rest envelope encryption of Integration.credentials
    # (app.core.secrets.EnvelopeSecretStore). Base64-encoded; must decode to
    # at least 32 bytes. Empty is tolerated ONLY in local/test, where a
    # published dev-only key is used (loudly logged); secure environments
    # refuse to boot without it.
    secrets_master_key: str = ""
    # Comma-separated OLD master keys, kept for decryption only during a
    # rotation grace period (§69: existing rows must not break at switch-over).
    secrets_previous_master_keys: str = ""

    # ------------------------------------------------------------------
    # DELIMITED EDIT (Meta connect flow) — redirect URI derivation only.
    # META_OAUTH_REDIRECT_URI wins when set; otherwise the callback path is
    # derived from the canonical API public base URL (same value the
    # provider webhooks are registered under). No deploy needs a hardcoded
    # personal host, and an empty pair fails loudly in meta_oauth._meta_config.
    # ------------------------------------------------------------------
    @property
    def meta_oauth_redirect_uri_effective(self) -> str:
        explicit = self.meta_oauth_redirect_uri.strip()
        if explicit:
            return explicit
        base = self.api_public_base_url.strip().rstrip("/")
        if base:
            return f"{base}/api/v1/integrations/meta/oauth/callback"
        return ""

    # ------------------------------------------------------------------

    @property
    def is_secure_environment(self) -> bool:
        """True when this deployment must satisfy the production-grade checks.

        Several security behaviours key off `environment` — the OpenAPI schema
        is exposed when it is not "production" (main.py), HSTS is only sent for
        "production" (middleware.py), and the rate limiter is disabled for
        "test". So an unrecognised value must be treated as secure-required.
        """
        return self.environment not in _DEV_ENVIRONMENTS

    @property
    def platform_alert_recipients(self) -> list[str]:
        """The configured alert inboxes, normalised and de-duplicated."""
        seen: list[str] = []
        for part in self.platform_alert_emails.split(","):
            address = part.strip().lower()
            if "@" in address and address not in seen:
                seen.append(address)
        return seen

    @property
    def auth_email_delivery_configured(self) -> bool:
        """Whether the durable auth-email worker is allowed to contact Resend."""
        return bool(
            self.email_delivery_enabled
            and self.resend_api_key.strip()
            and self.email_from.strip()
            and self.frontend_public_url.strip()
        )

    @property
    def fcm_configured(self) -> bool:
        """Whether the FCM HTTP v1 provider may send (gap 5).

        Project id + service-account JSON, both set. The legacy server key
        deliberately does NOT count: it cannot authorize anything since
        Google shut the legacy API down.
        """
        return bool(self.fcm_project_id.strip() and self.fcm_service_account_json.strip())

    @property
    def object_storage_configured(self) -> bool:
        """Whether durable media storage has a complete S3-compatible setup."""
        return all(
            value.strip()
            for value in (
                self.s3_endpoint,
                self.s3_region,
                self.s3_bucket,
                self.s3_access_key_id,
                self.s3_secret_access_key,
            )
        )

    @property
    def supabase_storage_configured(self) -> bool:
        """Whether the server can use the Supabase Storage REST API."""
        return all(
            value.strip()
            for value in (
                self.supabase_url,
                self.supabase_service_role_key,
                self.s3_bucket,
            )
        )

    @property
    def durable_storage_configured(self) -> bool:
        """Whether either supported server-side Storage connection is ready."""
        return self.object_storage_configured or self.supabase_storage_configured

    @property
    def media_scanner_configured(self) -> bool:
        """Whether a clamd endpoint is configured for the ADR-062 media scan."""
        return bool(self.media_scanner_host.strip()) and self.media_scanner_port > 0

    @model_validator(mode="after")
    def _refuse_insecure_configuration(self) -> "Settings":
        """Fail fast (H2, review G-05): refuse insecure settings outside local/test.

        This used to run only when `environment == "production"`, but
        `environment` DEFAULTS to "local". A deploy that forgot to set
        ENVIRONMENT — or misspelled it "prod" — therefore validated nothing and
        would run with the publicly-known default JWT secret while serving the
        OpenAPI schema. Staging was unvalidated too, which defeats the point of
        having a staging environment.

        Inverted so an unrecognised environment fails CLOSED. Production already
        satisfies every one of these checks (it boots today with the stricter
        production branch), so this only adds enforcement where it was missing.
        """
        if not self.is_secure_environment:
            return self

        where = f"in environment {self.environment!r}"
        if self.jwt_secret in _INSECURE_JWT_SECRETS:
            raise ValueError(f"JWT_SECRET must be set {where}")
        # PyJWT warns below 32 bytes for HS256; a short key is brute-forceable
        # offline from a single captured token, so refuse rather than warn.
        if len(self.jwt_secret.encode()) < 32:
            raise ValueError(f"JWT_SECRET must be at least 32 bytes {where}")
        # Both token sides are pinned to HS256 (see security.JWT_ALGORITHM);
        # a deploy that sets something else must not discover it as a
        # full-auth-outage at first request.
        if self.jwt_algorithm != "HS256":
            raise ValueError(f"JWT_ALGORITHM must be HS256 (pinned both sides) {where}")
        # Rotation is optional, but a HALF-configured rotation must not boot:
        # a weak or duplicated previous secret either weakens verification or
        # silently makes the rotation a no-op.
        if self.jwt_secret_previous:
            if len(self.jwt_secret_previous.encode()) < 32:
                raise ValueError(f"JWT_SECRET_PREVIOUS must be at least 32 bytes {where}")
            if self.jwt_secret_previous == self.jwt_secret:
                raise ValueError(f"JWT_SECRET_PREVIOUS must differ from JWT_SECRET {where}")
        if self.trusted_proxy_count < 0:
            raise ValueError(f"TRUSTED_PROXY_COUNT must not be negative {where}")
        if self.service_token_internal in _INSECURE_SERVICE_TOKENS:
            raise ValueError(f"SERVICE_TOKEN_INTERNAL must be set {where}")
        if self.secrets_master_key in _INSECURE_MASTER_KEYS:
            raise ValueError(f"SECRETS_MASTER_KEY must be set {where}")
        # The master key protects every integration credential at rest; a
        # short or non-base64 key would weaken AES-256-GCM to brute-forceable.
        try:
            decoded_master = base64.b64decode(self.secrets_master_key, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"SECRETS_MASTER_KEY must be base64 {where}") from exc
        if len(decoded_master) < 32:
            raise ValueError(f"SECRETS_MASTER_KEY must decode to at least 32 bytes {where}")
        if self.cors_origins.strip() == "*":
            raise ValueError(f"CORS_ORIGINS must not be * {where}")

        s3_values = (
            self.s3_endpoint,
            self.s3_region,
            self.s3_access_key_id,
            self.s3_secret_access_key,
        )
        if any(value.strip() for value in s3_values) and not self.object_storage_configured:
            raise ValueError(
                "S3_ENDPOINT, S3_REGION, S3_BUCKET, S3_ACCESS_KEY_ID and "
                f"S3_SECRET_ACCESS_KEY must be configured together {where}"
            )
        supabase_storage_values = (self.supabase_url, self.supabase_service_role_key)
        if (
            any(value.strip() for value in supabase_storage_values)
            and not self.supabase_storage_configured
        ):
            raise ValueError(
                "SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY and S3_BUCKET must be "
                f"configured together for the Storage REST fallback {where}"
            )
        if self.is_secure_environment and not self.durable_storage_configured:
            raise ValueError(f"durable object storage must be configured {where}")
        if self.object_storage_configured:
            storage_endpoint = urlsplit(self.s3_endpoint)
            if (
                storage_endpoint.scheme not in {"https", "http"}
                or not storage_endpoint.netloc
                or storage_endpoint.username is not None
                or storage_endpoint.password is not None
                or storage_endpoint.query
                or storage_endpoint.fragment
                or (self.is_secure_environment and storage_endpoint.scheme != "https")
            ):
                raise ValueError(f"S3_ENDPOINT must be an HTTPS S3-compatible endpoint {where}")
        if self.supabase_storage_configured:
            storage_url = urlsplit(self.supabase_url)
            if (
                storage_url.scheme not in {"https", "http"}
                or not storage_url.netloc
                or storage_url.username is not None
                or storage_url.password is not None
                or storage_url.path not in {"", "/"}
                or storage_url.query
                or storage_url.fragment
                or (self.is_secure_environment and storage_url.scheme != "https")
            ):
                raise ValueError(f"SUPABASE_URL must be a project HTTPS URL without a path {where}")
        if not 1 <= self.s3_signed_url_ttl_seconds <= 7 * 24 * 60 * 60:
            raise ValueError("S3_SIGNED_URL_TTL_SECONDS must be between 1 and 604800")

        cors_values = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        if not cors_values or "*" in cors_values:
            raise ValueError(f"CORS_ORIGINS must list explicit origins {where}")
        for origin in cors_values:
            parsed_origin = urlsplit(origin)
            if (
                not parsed_origin.netloc
                or parsed_origin.username is not None
                or parsed_origin.password is not None
                or parsed_origin.path
                or parsed_origin.query
                or parsed_origin.fragment
                or parsed_origin.scheme not in {"http", "https"}
                or (self.is_secure_environment and parsed_origin.scheme != "https")
            ):
                raise ValueError(
                    f"CORS_ORIGINS entries must be HTTPS origins in secure environments {where}"
                )

        if self.is_secure_environment and not self.email_delivery_enabled:
            if self.email_delivery_strict:
                raise ValueError(
                    f"EMAIL_DELIVERY_ENABLED must be true in secure environments {where}"
                )
            # Explicit soft-launch opt-out (EMAIL_DELIVERY_STRICT=false): boot
            # without email, LOUDLY — password-reset-by-email is unavailable
            # until the operator sets a Resend key and re-enables it.
            logger.warning(
                "EMAIL_DELIVERY_ENABLED=false in %s — password-reset-by-email "
                "is unavailable (email_delivery_strict=false soft-launch opt-out)",
                self.environment,
            )

        if self.email_delivery_enabled:
            if not self.resend_api_key.strip():
                raise ValueError(
                    f"RESEND_API_KEY is required when email delivery is enabled {where}"
                )
            if not self.email_from.strip() or "@" not in self.email_from:
                raise ValueError(f"EMAIL_FROM must be a verified sender address {where}")
            if any(char in self.email_from for char in "\r\n"):
                raise ValueError(f"EMAIL_FROM must be a single address {where}")
            parsed_frontend_url = urlsplit(self.frontend_public_url)
            if (
                not parsed_frontend_url.netloc
                or parsed_frontend_url.username is not None
                or parsed_frontend_url.password is not None
                or parsed_frontend_url.path not in {"", "/"}
                or parsed_frontend_url.query
                or parsed_frontend_url.fragment
            ):
                raise ValueError(f"FRONTEND_PUBLIC_URL must be an absolute public URL {where}")
            if self.is_secure_environment and parsed_frontend_url.scheme != "https":
                raise ValueError(f"FRONTEND_PUBLIC_URL must use HTTPS {where}")
            if parsed_frontend_url.scheme not in {"http", "https"}:
                raise ValueError(f"FRONTEND_PUBLIC_URL must use HTTP or HTTPS {where}")

        # ADR-062: the media scanner is OPTIONAL — but its absence is a LOUD
        # security state, not a silent one. Without clamd, every durable image
        # stays scan_status="pending" and the runtime vision gate (admitting
        # only "scanned") refuses all customer-image egress: vision is dead,
        # not unsafe. Boot proceeds; the operator must see WHY.
        if not self.media_scanner_configured:
            logger.warning(
                "media_scanner_not_configured environment=%s — no ClamAV clamd "
                "endpoint is set (MEDIA_SCANNER_HOST/MEDIA_SCANNER_PORT); customer "
                "images stay unscanned and vision egress is REFUSED for all of "
                "them (ADR-062 fail-closed). Configure a scanner to enable it.",
                self.environment,
            )

        # DEBUG is NOT a hard failure: it only controls the log level, and
        # refusing to boot over log verbosity would take a running deployment
        # down for a cosmetic problem. It is logged loudly instead.
        if self.debug:
            logger.warning(
                "config.debug_enabled_in_secure_environment environment=%s — set DEBUG=false",
                self.environment,
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

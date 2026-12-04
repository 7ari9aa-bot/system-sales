# Phase 1 deep review — conversations, customers, realtime, notifications, workers

Read-only review (no repo changes) of
`/app/conversations/6b11d896e76a175cd117099e/repo/backend/app/modules/{conversations,customers,realtime,notifications}`
and `backend/app/workers` (+ the `app/core` primitives they depend on: `events/bus.py`, `events/writer.py`,
`lease.py`). Email *sending internals* were skipped as instructed; the notification **delivery worker's**
retry/dedupe envelope was reviewed.

Finding ids start at **F-M-100**. This file is appended incrementally.

**Method / confidence note.** Every finding below was established by reading the exact code path and, where
stated, by a static proof (grep showing the absence of a lock / a fallback). No runtime repro script was
executed for these (read-only, time-boxed shard, single CPU shared with 4 pytest shards); a finding marked
CONFIRMED is one whose defect is provable from the code as quoted, and each carries the test that would turn
it into executable evidence for Phase 3. Nothing here is a guess about behaviour that the quoted code does
not perform.

Context that shaped the review: this module has clearly been through several prior hardening rounds (§22,
§24, §127/ADR-058, §149, §176 …). Webhook signature verification, the ingress replay guard, the worker
consumer-inbox claim, the retry staging path and the realtime SSE tenant filter are all genuinely well
built — each was attacked below and held. **No P0 and no P1 finding was confirmed in this shard.** The
findings that survived are lost-update/at-least-once classes in the *state* layer (unread counter,
scheduler job claim) and throughput/back-pressure classes in the *worker* layer.

---

## F-M-100 | `unread_count` is a read-modify-write with no row lock; mark-read wipes concurrently arrived messages | data integrity / concurrency | P2 | `backend/app/modules/conversations/service.py:291`, `:692`, `:140-153` | CONFIRMED

**Description.** `conversations.unread_count` is the system's *only* read flag (no per-message read marker —
documented at service.py:679-691). It is maintained by loading the ORM row and assigning a Python value:

* increment on inbound: `conversation.unread_count += 1` (service.py:291)
* reset to zero on mark-read: `conversation.unread_count = 0` (service.py:692) and on close (:488)

`ConversationService.get()` (service.py:140-153) is a plain `select(Conversation).where(...)` with **no**
`with_for_update()`, and no SQL-side increment (`UPDATE ... SET unread_count = unread_count + 1`) exists
anywhere.

**Evidence.**
```
service.py:291      conversation.unread_count += 1
service.py:692      conversation.unread_count = 0
service.py:143-150  select(Conversation).where(Conversation.tenant_id == ..., Conversation.id == ...)
$ grep -rn "with_for_update" app/modules/conversations/     -> only outbound_media_service.py:89
$ grep -rn "unread_count *+ *1" app/                        -> no SQL-side increment
```

**Repro (deterministic, two sessions).**
1. Seed conversation C with `unread_count = 0`.
2. Session A: `add_message(C, direction="inbound")` → ORM reads 0, writes 1. Do **not** commit.
3. Session B: `add_message(C, direction="inbound")` → ORM reads 0 (READ COMMITTED, A uncommitted), writes 1. Commit B, commit A.
4. Read `unread_count` → **1**, two unread messages.

Second variant (worse, and the one users hit): agent calls `POST /conversations/{id}/read` (mark_read) while a
webhook worker is committing an inbound message. `mark_read` writes an absolute `0` with no `WHERE
last_message_at <= :seen_at` guard, so the message the agent never saw is marked read. Because there is no
per-message read marker, it can never resurface as unread.

**Impact.** Unread badges undercount on any burst (two webhook workers draining a backlog for the same
customer) and an agent's "mark read" can silently swallow a message that arrived in the same second — a
missed customer message with no UI trace. Inbox list ordering (`ix_conversations_tenant_status_last`) and the
SSE digest (`routers/stream.py:154`) both publish the wrong value, so the client is consistently wrong, not
eventually right.

**Root cause.** Optimistic read-modify-write on a counter in a system that explicitly has no row lock and no
per-message read state.

**Proposed fix.** Increment in SQL: `UPDATE conversations SET unread_count = unread_count + 1 WHERE id=:id AND tenant_id=:t`
(SQLAlchemy `Conversation.unread_count + 1`), or `SELECT ... FOR UPDATE` in `add_message`. Make mark-read a
watermark, not a blind zero: store `last_read_message_id` / `last_read_at` and set
`unread_count = (SELECT count(*) FROM messages WHERE conversation_id=:id AND direction='inbound' AND created_at > :last_read_at)`,
computed inside the same transaction. Close should use the same watermark path.

**Test needed.** `tests/conversations/test_unread_counter.py`: two concurrent sessions incrementing one
conversation (assert 2); mark_read racing an inbound insert (assert the later message is still unread).

---

## F-M-101 | Scheduler runs job side effects inside the claiming transaction, so a crash re-executes a job that already had its effect | worker / at-least-once | P2 | `backend/app/workers/scheduler_worker.py:1034`, `:1054`, `:1013-1030` | CONFIRMED

**Description.** `_drain_tenant` claims due rows with `FOR UPDATE SKIP LOCKED`, sets
`job.status = "processing"` and `job.attempts += 1` **in memory**, then calls the handler **inside the same
transaction** (:1054). Nothing is committed before the handler's side effect. If the process dies (SIGTERM on
deploy, OOM, node loss) after the handler performed an external effect but before COMMIT, the whole
transaction rolls back: `status`, `attempts` and `last_error` revert, the `pg_try_advisory_xact_lock` on
`job.idempotency_key` is released by the rollback, and the next poll re-claims and re-runs the same job with
`attempts` unchanged.

**Evidence.**
```
1034:            job.status = "processing"
1054:                    result = await handler(session, job.tenant_id, job.payload or {})
1013-1017:      .with_for_update(skip_locked=True).limit(10)
1023-1030:      pg_try_advisory_xact_lock(hashtext(:key))   # xact lock: released by ROLLBACK
```
Contrast the deliberate design in `message_worker._deliver` (§129), which commits `queued → sending`
**before** the provider hop precisely so "a crash mid-request leaves an observable in-flight state and a retry
dead-letters instead of resending". The scheduler has no equivalent commit-before-effect step.

**Impact.** At-least-once execution of every scheduler job with an external or partially-committed effect:
`_deliver_password_reset_email` / `_deliver_email_verification_email` (double mail), `_purge_expired_offboarding_tenants`
and `_execute_account_closures` (destructive, irreversible), `_lock_expired_trials`, `_handle_reconcile_payments`,
`_handle_eta_deliver`. Deploy-time SIGTERM is exactly when handlers are mid-flight, so this is not a rare window.

**Root cause.** The claim, the state transition and the effect share one transaction; the retry unit is the
transaction, not the effect.

**Proposed fix.** Two-phase like `message_worker`: (1) claim in tx1 — `SELECT ... FOR UPDATE SKIP LOCKED`,
set `status='processing'`, `attempts+=1`, `claimed_at=now()`, **COMMIT**; (2) run the handler in tx2 and commit
the result; (3) add a stale-`processing` reaper (`claimed_at < now() - lease`) that returns rows to `retrying`
so a crash is recoverable. Handlers must then be idempotent per `job.idempotency_key` (they already carry one).

**Test needed.** `tests/workers/test_scheduler_crash.py`: run a handler that writes an effect then raises
`SystemExit`/simulated kill; assert `attempts == 1` and `status == 'processing'` survive, and that the reaper
re-queues with a duplicate-suppressed effect (handler counts its own invocations).

---

## F-M-102 | Global sweepers have no cross-replica lease: every worker replica runs them | worker / scheduler | P2 (P1 if `system-workers` runs >1 replica) | `backend/app/workers/scheduler_worker.py:937-975` | POTENTIAL

**Description.** `_run_global_sweepers` gates each sweeper only on an **in-process** dict
(`self._global_sweeper_last_run`, :958). There is no `pg_try_advisory_lock`, no Redis lock and no DB row
claim around the global (tenant-independent) jobs — unlike per-tenant jobs, which at least take a
`pg_try_advisory_xact_lock`. N replicas therefore run every global sweeper N times per interval.

**Evidence.**
```
958:            self._global_sweeper_last_run[name] = now_monotonic
959-966:        processed += int(await handler() or 0)
```
plus the sweeper table at :300-303 (`voice.expired_leases`, and the mail/closure sweeps at :121-190), none of
which acquire a distributed lock.

**Why POTENTIAL.** Severity is a deployment fact: it is harmless at exactly one replica and a duplicate-effect
bug at two. `infra/` declares a Northflank `system-workers` service; whether its replica count is 1 or >1 was
not verified in this shard (see `reports/phase1_map_and_inventory.md`). The code offers no protection either way.

**Impact.** Duplicate outbound mail/security notices, double account closures/purges, double trial locks, and
N× load on every sweep query at N replicas — the classic "it worked in staging with one worker" failure.

**Root cause.** Process-local scheduling state used as if it were cluster state.

**Proposed fix.** Wrap each global sweeper in `pg_try_advisory_lock(hashtext('sweeper:'||name))` (or a
`system_leases` row with `holder`/`expires_at`) and skip when not acquired; record `last_run` in the DB so a
newly started replica does not immediately re-run everything.

**Test needed.** `tests/workers/test_global_sweeper_lease.py`: two `SchedulerWorker` instances over one DB,
one tick each; assert each sweeper handler ran exactly once.

---

## F-M-103 | Scheduler enumerates every active tenant on every poll, one session/transaction per tenant | scalability / unbounded query | P2 | `backend/app/workers/scheduler_worker.py:976-999` (also `:229`, `:826`, `:989`) | CONFIRMED

**Description.** `_poll_once` does `select(Tenant.id).where(Tenant.is_active)` with **no limit and no
pagination**, materialises the full list, then opens a `SessionLocal()` + transaction **per tenant** on every
poll — even when no tenant has a due job. `_drain_tenant` then runs `FOR UPDATE SKIP LOCKED ... LIMIT 10` for
that tenant. With `poll_interval` in the low seconds this is O(tenants) round-trips and connection
checkouts per poll.

**Evidence.**
```
989:                (await session.execute(select(Tenant.id).where(Tenant.is_active))).scalars().all()
992:        for tenant_id in tenant_ids:
993:            async with SessionLocal() as session:
```
The same unbounded `select(Tenant.id).where(Tenant.is_active)` shape recurs at :229 (a global sweep) and :826
(bootstrap).

**Impact.** At 5 000 active tenants and a 2 s idle poll the scheduler performs ~2 500 session acquisitions and
~2 500 (mostly empty) queries per second against a pool shared with the API — it will starve request traffic
before it ever becomes slow itself. Also a full-table scan of `tenants` every poll.

**Root cause.** Tenant-major loop used to satisfy `FORCE RLS` on `scheduled_jobs`, with no due-work index and
no "which tenants have work" pre-query.

**Proposed fix.** Add a global, RLS-exempt claim path: query due jobs across tenants with the system role
(`scheduled_jobs` has `run_at`, so an index `(status, run_at)` on the admin/bypass connection), then bind the
GUC per claimed tenant and process in batches; or maintain `tenants_with_due_jobs` via the outbox. At minimum:
`LIMIT` + `ORDER BY run_at` over a due-jobs view and skip tenants with no due row.

**Test needed.** `tests/workers/test_scheduler_poll_cost.py`: seed 200 tenants with 1 due job in one; assert
the poll issues O(1) queries (statement counter), not O(tenants).

---

## F-M-104 | The consumer-inbox claim transaction is held open across the handler's external I/O | worker / resource exhaustion | P2 | `backend/app/workers/base.py:343-375`, `:376-410` | CONFIRMED

**Description.** ADR-058 makes the inbox dedupe a *claim*: `_claim_inbox` opens `SessionLocal()` +
`session.begin()` and takes `pg_try_advisory_xact_lock`, and that transaction stays open across
`await self._run_with_lineage(...)` (:368) — i.e. across the entire handler, which for the webhook ingest
handler includes S3 media download and AI fan-out, and for notification delivery includes the provider HTTP
call. `_close_inbox` commits only afterwards (:371).

**Evidence.**
```
343:            state, session, tx = await self._claim_inbox(dedupe_id)
368:            effect_ran = await self._run_with_lineage(event, dedupe_id, attempts)
371:                await self._close_inbox(*claim, dedupe_id, marker=effect_ran)
```
(`message_worker` is exempt — `_skip_generic_idempotency = True` at message_worker.py:253 — so the worst
offender, the provider send, does **not** hold a claim tx. Every other `StreamWorker` subclass does.)

**Impact.** One pooled DB connection is held idle-in-transaction for the duration of every event's external
work. A burst of slow provider/S3 calls (or one hanging endpoint with a long timeout) exhausts the worker pool,
and because `_INBOX_CONTESTED` deliberately does **not** ack, contention then leaves entries cycling through
the PEL rather than draining. Idle-in-transaction also blocks autovacuum on `processed_events`.

**Root cause.** "Claim and effect in one transaction" chosen for atomic marker semantics, without bounding the
effect's duration or its non-DB work.

**Proposed fix.** Split into (a) a short claim tx that inserts a `processing` row with `claimed_at`/`worker_id`
and commits, (b) the effect, (c) a short completion tx that flips the row to `done` (unique on
`(consumer_name, event_id)`). Add a reaper for `processing` rows older than the lease, and a `lock_timeout` /
`statement_timeout` on the claim session.

**Test needed.** `tests/workers/test_inbox_claim_duration.py`: handler sleeps 2 s; assert the claim connection
is not held (pool `checkedout()` returns to baseline) while the handler runs, and that two workers cannot both
execute the effect.

---

## F-M-105 | `reclaim_stale` discards the XAUTOCLAIM cursor, so stranded entries drain at ≤20 per stream per minute | worker / reliability | P3 | `backend/app/core/events/bus.py:132-151`, `backend/app/workers/base.py:205-208` | CONFIRMED

**Description.** `xautoclaim(..., count=count)` returns `(cursor, entries, deleted)`; the cursor is bound to `_cursor`
and dropped. Each `_run_loop` iteration reclaims at most `count=20` entries and only once per 60 s, so a Redis
restart / mass crash that strands thousands of PEL entries recovers at ~20/min/stream — and the *oldest*
entries are returned first each time, so progress is real but linear.

**Evidence.**
```
bus.py:132   _cursor, entries, _deleted = await self._client.xautoclaim(stream, group, consumer, min_idle_time=min_idle_ms, count=count)
base.py:205  if now - last_reclaim > 60:  ... stale = await self._bus.reclaim_stale(self.stream, self.group, consumer, min_idle_ms=60_000)
```

**Impact.** After a worker outage, backlog recovery is minutes-to-hours instead of seconds; combined with
`min_idle_ms=60_000` a legitimately slow handler (>60 s) is reclaimed and its claim contested repeatedly,
producing `worker.inbox_contended` churn.

**Root cause.** Cursor ignored; single-shot reclaim.

**Proposed fix.** Loop `xautoclaim` until the cursor is `0-0` (bounded by a per-tick budget), and raise
`min_idle_ms` above the slowest handler's expected duration (or make it per-worker: `message_worker` needs a
much larger idle threshold than `webhook` ingest).

**Test needed.** `tests/workers/test_reclaim_backlog.py`: strand 100 entries, one tick of the loop, assert
all 100 are reclaimed (or that the cursor is followed).

---

## F-M-106 | Telegram tenant attribution comes from an unsigned query parameter while one global secret authenticates every bot | webhook authz / tenant binding | P2 | `backend/app/modules/conversations/gateway/telegram.py:56-63`, `:66-69`; `backend/app/modules/conversations/routers/webhooks.py:100`, `:355` | POTENTIAL

**Description.** Telegram updates carry no bot identifier, so the tenant is chosen by
`?tenant_key=<public_key>` from the request **query string**. The query string is *not* covered by the
authenticator: `check_signature` compares only the static `X-Telegram-Bot-Api-Secret-Token` header against
`get_settings().telegram_webhook_secret` — one **deployment-wide** secret shared by every tenant's bot — and
`payload["_query"]` is attached *after* the signature check (webhooks.py:100). The replay digest is
`sha256(raw_body)` and does not include the tenant either.

**Evidence.**
```
telegram.py:66-69   def resolve_tenant_key(self, payload): query = payload.get("_query") or {}; return query.get("tenant_key") or query.get("public_key")
telegram.py:56-63   secret = get_settings().telegram_webhook_secret; compare_digest(provided, secret)
webhooks.py:100     payload["_query"] = dict(request.query_params)     # after check_signature at :80
```

**Why POTENTIAL.** Exploiting it requires the deployment secret (server-side only), so it is not a
remote-unauthenticated hole. The real defects are structural: (a) tenant identity is not bound to the
credential, so one leaked/rotated-wrong secret plus any tenant's `public_key` (semi-public, embedded in their
webhook URL and dashboard) lets an attacker write messages into *any* tenant's inbox; (b) a single global
secret means secret rotation for one bot breaks or authenticates all; (c) a mis-pasted URL silently routes one
merchant's customers into another merchant's inbox.

**Impact.** Cross-tenant message injection / inbox poisoning; no per-tenant blast-radius control.

**Proposed fix.** Derive a per-integration secret at connect time (`secret_token` is chosen by us when calling
`setWebhook`), store it on the integration, and look the tenant up **by the secret that matched** rather than
by the query parameter; or include the tenant key in the HMAC'd material (Telegram cannot sign, so sign the
URL ourselves at registration: `?tenant_key=...&sig=HMAC(tenant_key)` with the per-tenant secret). Keep the
global secret only as a pre-filter.

**Test needed.** `tests/conversations/test_telegram_tenant_binding.py`: correct header + `tenant_key` of
tenant B, body addressed to tenant A's chat → must be rejected (today it is accepted).

---

## F-M-107 | Instagram verification omits the `meta_app_secret` fallback its sibling adapters use | webhook config correctness | P2 | `backend/app/modules/conversations/gateway/instagram.py:101-112` vs `messenger.py:78-91`, `meta_page_events.py:129-137` | CONFIRMED

**Description.** Messenger and the `page` callback both resolve the secret as
`messenger_app_secret or meta_app_secret` (one Meta app signs all of its webhooks — stated in their
docstrings). The Instagram adapter reads **only** `instagram_app_secret`. In a deployment with one Meta app
(the common setup: `meta_app_secret` set, `instagram_app_secret` empty — both default to `""` in
`core/config.py:277,295`) every Instagram webhook fails `check_signature` and is rejected with
`PermissionDeniedError`, i.e. all IG DMs/comments are dropped at the door.

**Evidence.**
```
instagram.py:103-105   secret = get_settings().instagram_app_secret
                       if not secret: return False          # fail closed
messenger.py:82        secret = settings.messenger_app_secret or getattr(settings, "meta_app_secret", "")
config.py:277,295      meta_app_secret: str = ""   instagram_app_secret: str = ""
```
Fail-closed is correct; the defect is the missing fallback, which makes a correctly-configured
single-app deployment silently receive nothing (and the failure is only visible as a
`webhook.bad_signature` diagnostic counter).

**Impact.** Silent total Instagram inbound loss in the single-app configuration; the operator sees "connected"
in the dashboard while `webhook_health` never stamps a delivery. Support cost + lost customer messages.

**Root cause.** Three copies of the same verification rule, drifted apart (the `facebook.py` docstring admits
this exact class of drift was fixed for Facebook).

**Proposed fix.** One shared helper — `meta_webhook_secret(provider)` returning
`provider_secret or messenger_app_secret or meta_app_secret` — used by all four Meta adapters; add
`instagram_app_secret`/`facebook` entries to the diagnostics matrix so an unset secret is a startup warning.

**Test needed.** `tests/conversations/test_meta_signature_matrix.py`: for each of
whatsapp/messenger/instagram/facebook/page, sign with `meta_app_secret` only and assert acceptance.

---

## F-M-108 | Conversation lifecycle has no transition rules; any status may become any other | state machine | P3 | `backend/app/modules/conversations/service.py:438-458`, `:482-489` | CONFIRMED

**Description.** `set_status` validates that the target is *in* `CONVERSATION_STATUSES` and then assigns it
unconditionally (`conversation.status = normalized`). There is no allowed-transition table, no guard against
`closed → waiting_ai`, no check that `waiting_human` requires an assignee, and `close()` (:482) does not
record who/why or prevent a later `set_status("open")` from resurrecting a closed thread. The §156 docstring
describes a lifecycle that the code does not enforce.

**Evidence.**
```
448-455:  normalized = normalize_conversation_status(status)
          if normalized not in CONVERSATION_STATUSES: raise ValidationError(...)
456-458:  conversation = await ConversationService.get(...); conversation.status = normalized
```
`add_message` (:288-291) also never moves the status, so an inbound message on a `paused`/`waiting_human`
conversation leaves the state untouched.

**Impact.** Reopened/closed conversations can be driven into contradictory states by API clients or
automation; SLA and AI auto-reply gating read `status`, so an impossible state silently disables or enables
the AI. No audit of who changed status (the transition is not recorded on the row beyond `updated_at`).

**Root cause.** Status modelled as a free-form string field instead of an explicit FSM.

**Proposed fix.** A `TRANSITIONS: dict[str, frozenset[str]]` table enforced in `set_status` (with `closed`
terminal except for an explicit `reopen()` that also clears `closed_at`/assignee), plus an
`conversation_status_changes` append-only row (from, to, actor, reason).

**Test needed.** `tests/conversations/test_conversation_fsm.py`: parametrised over every (from, to) pair,
assert only the documented transitions succeed.

---

## F-M-109 | Inbox SSE re-queries the DB every 2 s per connected client and authenticates by query-string token | scalability | P3 | `backend/app/modules/conversations/routers/stream.py:120-189` | CONFIRMED

**Description.** `GET /conversations/stream` is a *polling* SSE loop: every 2 s it opens a session, binds the
tenant GUC, runs a 100-row query over `conversations` and hashes the result to decide whether to emit
(`:137-181`). A new connection emits a full 100-conversation snapshot immediately (`last_digest is None`), and
the stream recycles every 300 s (`:137`) so each client re-snapshots 12×/hour. There is no shared fan-out —
the platform already has a Redis-stream gateway (`modules/realtime/router.py`) that does this correctly, but
the inbox does not use it.

**Evidence.**
```
137:            while time.monotonic() - started < 300:   # recycle every 5 minutes
149-162:            rows = (await session.execute(... .limit(100))).all()
181:            await asyncio.sleep(2)
```
Auth: the access token is accepted from `?token=` (`:24-54`) — 30-minute credentials in URLs (proxy logs,
browser history, Referer).

**Impact.** 100 open inboxes = 50 queries/s + 50 session checkouts/s continuously, all returning identical
rows; a 5-minute reconnect storm (deploy) multiplies it. Tenant isolation itself is sound (every query filters
`tenant_id` and binds the GUC), so this is cost, not leakage.

**Root cause.** A per-connection poll instead of subscribing to `conversation.events`/`message.events`.

**Proposed fix.** Serve the inbox stream from the realtime gateway (`_event_stream` with
`streams=conversation.events,message.events`), which already enforces §149 tenant filtering and a clamped
cursor; keep the polling path only as a fallback behind a flag. Require the short-lived `/stream-token`
(`realtime/router.py:208`) instead of a full access token in the query string.

**Test needed.** `tests/conversations/test_inbox_stream_cost.py`: N clients, assert DB query count stays O(1)
per event rather than O(N) per tick.

---

## F-M-110 | Webhook audit rows store the router's per-account sub-envelope, not the signed bytes | auditability | P3 | `backend/app/modules/conversations/routers/webhooks.py:352-380` | CONFIRMED

**Description.** `_ingest_one` writes `WebhookEvent(payload=payload, signature_valid=True, ...)`. For a
batched delivery the router splits first (`split_by_account`) and passes each **reconstructed** part
(`{**payload minus entry, "entry": [{"changes": changes}]}`, plus `payload["_query"]`) — so the row labelled
`signature_valid=True` holds bytes that were never signed and cannot be re-verified. The signed original is
only preserved indirectly, as the sha256 digest in `external_event_id`.

**Evidence.**
```
108-121:  parts = splitter(payload); _ingest_one(..., part, _batch_part_digest(raw, index, ...))
372-380:  pg_insert(WebhookEvent).values(provider=channel, external_event_id=digest, signature_valid=True, payload=payload, ...)
```

**Impact.** Incident response ("what did Meta actually send us, and was it authentic?") is impossible for
batched deliveries; the audit table cannot be used to reproduce or re-verify a disputed delivery, which is the
stated purpose of `WebhookEvent`.

**Root cause.** One column used for both "normalized envelope" and "signed evidence".

**Proposed fix.** Add `raw_body` (or a `raw_sha256` + object-storage pointer for large bodies) and
`part_index`/`account_key` columns; store the untouched bytes for the first part (or once per delivery) and keep
`payload` as the parsed envelope.

**Test needed.** `tests/conversations/test_webhook_audit.py`: two-account batch → assert a stored raw body
whose HMAC matches the delivered signature.

---

## F-M-111 | Deliveries whose tenant cannot be resolved are ACKed and dropped with no durable record or DLQ | data loss | P3 |  `backend/app/modules/conversations/routers/webhooks.py:341-351` | CONFIRMED

**Description.** When `resolve_tenant` and `resolve_account_tenant` both fail, the route logs and returns
`{"ok": True}`. The comment is explicit that `webhook_events` is `FORCE RLS` with `tenant_id = app.tenant_id`,
so a NULL-tenant row cannot be written — meaning the delivery leaves **no** durable trace anywhere (the
diagnostic counter is a Redis/DB aggregate keyed by channel, not the payload). Nothing can be replayed when
the mapping is fixed.

**Evidence.**
```
341-351:  logger.info("webhook.unknown_tenant channel=%s", channel)
          await _flag_untenanted("webhook.unknown_account", channel, {"account_key": str(tenant_key)[:64]})
          return {"ok": True}
```

**Impact.** Real messages are lost in exactly the window they matter: WhatsApp `message_template_status_update`
or `account_update` arriving before the WABA link completes, a phone number re-connected under a new
integration row, or a `public_key` typo in a Telegram URL. The provider will never retry (we returned 200), and
there is nothing to replay. The customer sees a message that "was sent" and never appears.

**Root cause.** The RLS design of `webhook_events` leaves no place for a pre-attribution row, and the code
chose ACK-and-drop over a quarantine.

**Proposed fix.** Add a platform-scoped `webhook_quarantine` table (no tenant_id, system-role only, retention
bounded) storing digest, channel, account key, payload and first/last seen; expose a platform-admin screen to
attribute and replay. Keep the 200 ACK (so the provider does not retry-storm) but stop losing the bytes.

**Test needed.** `tests/conversations/test_webhook_quarantine.py`: unknown account → row in quarantine, and a
replay after linking the integration ingests the message.

---

## F-M-112 | `get_or_create` excludes closed conversations, so a returning customer's thread splits; the first-message race is handled only by a retry | product/data | P3 | `backend/app/modules/conversations/service.py:39-65`; `models.py:61-69` | CONFIRMED

**Description.** `get_or_create` selects `status != "closed"` and otherwise inserts a **new** conversation; the
partial unique index `uq_conversations_open_tenant_customer_channel` (`WHERE status <> 'closed'`) allows
exactly one open row. So the first inbound message after an agent closes a thread opens a *new* conversation
row with an empty history: the operator sees two threads for one customer, and the AI agent (which loads
history per conversation) loses everything said before the close.

**Evidence.**
```
46-58:  select(Conversation).where(..., Conversation.status != "closed")
59-64:  conversation = Conversation(tenant_id=..., customer_id=..., channel=...); session.add(...)
models.py:61-69  Index(..., unique=True, postgresql_where=text("status <> 'closed'"))
```
The concurrent case (two inbound messages, no open row) is *not* pre-locked: both inserts run, the index
rejects one, and the resulting `IntegrityError` is recovered only because the worker retries the whole event
(`already_processed` then short-circuits the first message). Correct, but one wasted attempt per cold thread.

**Impact.** Fragmented customer history (visible in the inbox, and to the AI), duplicated customer context,
misleading per-conversation metrics. Not a data-loss bug — the messages exist, in a different thread.

**Root cause.** "Closed" conflated with "new thread required"; no reopen rule and no `FOR UPDATE` on the
identity row.

**Proposed fix.** Reopen the most recent closed conversation when the inbound arrives inside a configurable
window (or always), and make "new thread" an explicit operator action; take
`pg_advisory_xact_lock(hashtext(tenant||customer||channel))` before the select-then-insert so the cold-thread
race does not depend on a failed transaction.

**Test needed.** `tests/conversations/test_conversation_reopen.py`: close, then inbound → same conversation id
with full history; plus a concurrent-first-message test asserting one row and no `IntegrityError`.

---

## Attack surface checked and found sound (negative results)

Recorded so Phase 4 does not re-litigate these, and so "no finding" is a claim with evidence:

| Area | What was checked | Result |
|---|---|---|
| Meta signature (`/webhooks/{channel}`, `/webhooks/meta/page`) | HMAC-SHA256 over raw body, `sha256=` prefix required, `hmac.compare_digest` on **bytes** (non-ASCII header cannot 500), fail-closed when the secret is empty (`whatsapp.py:98-109`, `messenger.py:78-91`, `meta_page_events.py:123-137`) | Sound |
| WhatsApp verify handshake | Empty `hub.verify_token` no longer equals an empty default; constant-time compare; missing config → reject (`whatsapp.py:82-96`) | Sound |
| Telegram auth | Static secret-token header, fail-closed when unset (`telegram.py:56-63`) — tenant *binding* is the weakness, see F-M-106 | Partial |
| Webchat excluded from the generic webhook route | `_WEBHOOK_CHANNELS` deliberately omits `webchat` because it has no provider signature (`webhooks.py:37-41`); visitor sessions use a tenant+widget-bound visitor token and cross-tenant/cross-widget claims are rejected (`routers/webchat.py:51-57`, `:109-116`) | Sound |
| Inbound replay guard | `pg_insert(WebhookEvent).on_conflict_do_nothing(provider, external_event_id)` + `sha256(raw body)`; duplicate → 200 ACK, no reprocess; batch parts keyed `(raw, index, account_key)` with a deterministic insertion-ordered split (`whatsapp.py:119-152`), so a provider retry of the same delivery re-derives the same digests; `webhook_events` is in `retention_worker`'s `excluded_tables` (`retention_worker.py:322-331`) so the guard never expires | Sound |
| Inbound message dedupe | Tenant-scoped `IdempotencyKey` scope (`ingest.py:178-184`, S3 fix) + `UNIQUE(tenant_id, channel_message_id)` on `messages` (`models.py:114-119`) + permanent `inbound_message_dedupe` | Sound |
| Webhook → work handoff | Durable `WebhookEvent` row + `webhook.ingest` outbox event staged in the **same** transaction; request path ends before parsing/AI (`webhooks.py:390-407`) — no dual-write window, no provider timeout retry storm | Sound |
| Worker ack/retry/DLQ ordering | Retry is *staged through the outbox* with `not_before` **before** the ack (`base.py:551-599`), so SIGTERM during backoff cannot lose a retry (the old fire-and-forget `sleep` bug); permanent domain errors go straight to the DLQ; DLQ publish precedes ack; `_on_dead_letter` runs before routing so a dead message still leaves a customer-visible handover | Sound |
| Worker dedupe | Consumer inbox as a claim (advisory xact lock held across the effect, marker committed atomically with lock release) — no read-then-act window; `_INBOX_CONTESTED` deliberately does **not** ack so the owning worker keeps the entry; `message_worker` opts out and does its own `queued → sending` commit-before-send (`message_worker.py:491-520`) | Sound (cost: F-M-104) |
| Outbound retry policy | Only `FAILED` is retried, never `UNKNOWN` (no double-send); `TRANSIENT_GRAPH_CODES` is a short allow-list of documented temporary codes; the 24-h window and channel policy are re-evaluated on every attempt; budget `(60, 300, 1800)` then permanent failure (`outbound_retry.py`) | Sound |
| Realtime SSE tenant isolation | Envelope-based filter, fail-closed on unparsable frame or missing/mismatched `tenant_id` (`realtime/router.py:381-392`); cursor clamped to a 60 s floor so `?cursor=0-0` cannot replay cross-tenant history; stream token is 5-minute, stream-only, tenant-bound (`:208-225`) | Sound (one nit: F-M-109) |
| Inbox SSE auth | Re-validates user active, `auth_version`, tenant membership and workspace lifecycle on **every** connect, opens its own short session instead of pinning the request-scoped one (`routers/stream.py:24-117`) | Sound |

Two smaller observations that did not merit their own ids:
* `realtime/router.py:446` — `selected = streams if streams else _ALL_STREAMS` does **not** validate the
  `streams` query parameter against `_ALL_STREAMS`, so a client can ask the gateway to XREAD an arbitrary
  Redis stream key. The §149 envelope filter still prevents cross-tenant disclosure (non-envelope entries are
  dropped), so this is defence-in-depth only (P3): validate against the allow-list.
* `webhooks.py:257-300` — `_record_transport_health` does a read-modify-write of the
  `integrations.webhook_health` JSON column on **every** inbound delivery, with no lock, in the same
  transaction as the ingress insert. Concurrent deliveries to one busy number lose `seen_fields` stamps
  (same lost-update class as F-M-100) and serialise on that hot row. Prefer a separate
  `channel_webhook_health` row per (integration, field) upserted with `ON CONFLICT`.

---

## Severity-sorted findings table

| ID | Title | Category | Sev | file:line | Status |
|---|---|---|---|---|---|
| F-M-100 | `unread_count` read-modify-write with no row lock; mark-read wipes concurrently arrived messages | data integrity / concurrency | P2 | `modules/conversations/service.py:291,692,140-153` | CONFIRMED |
| F-M-101 | Scheduler runs job side effects inside the claim transaction → crash re-executes a job that already had its effect | worker / at-least-once | P2 | `workers/scheduler_worker.py:1034,1054,1013-1030` | CONFIRMED |
| F-M-102 | Global sweepers have no cross-replica lease; every replica runs them | worker / scheduler | P2 (P1 if >1 replica) | `workers/scheduler_worker.py:937-975` | POTENTIAL |
| F-M-103 | Scheduler enumerates all active tenants every poll, one session/transaction per tenant | scalability / unbounded query | P2 | `workers/scheduler_worker.py:976-999,229,826` | CONFIRMED |
| F-M-104 | Consumer-inbox claim transaction held open across handler external I/O | worker / resource exhaustion | P2 | `workers/base.py:343-375,376-410` | CONFIRMED |
| F-M-105 | `reclaim_stale` discards the XAUTOCLAIM cursor → stranded PEL drains ≤20/stream/min | worker / reliability | P3 | `core/events/bus.py:132-151`; `workers/base.py:205-208` | CONFIRMED |
| F-M-106 | Telegram tenant binding from an unsigned query param; one global secret for all bots | webhook authz / tenant binding | P2 | `gateway/telegram.py:56-69`; `routers/webhooks.py:100,355` | POTENTIAL |
| F-M-107 | Instagram verification omits the `meta_app_secret` fallback its siblings use → silent total IG inbound loss | webhook config correctness | P2 | `gateway/instagram.py:101-112` vs `messenger.py:78-91` | CONFIRMED |
| F-M-108 | Conversation lifecycle has no transition rules | state machine | P3 | `modules/conversations/service.py:438-458,482-489` | CONFIRMED |
| F-M-109 | Inbox SSE polls the DB every 2 s per client; access token in query string | scalability | P3 | `routers/stream.py:120-189` | CONFIRMED |
| F-M-110 | Webhook audit rows store the reconstructed sub-envelope, not the signed bytes | auditability | P3 | `routers/webhooks.py:352-380` | CONFIRMED |
| F-M-111 | Unattributable deliveries ACKed and dropped with no durable record or DLQ | data loss | P3 | `routers/webhooks.py:341-351` | CONFIRMED |
| F-M-112 | Closed conversations are not reopened → history splits for returning customers | product/data | P3 | `service.py:39-65`; `models.py:61-69` | CONFIRMED |

Counts: **P0 0 · P1 0 · P2 7 (5 CONFIRMED, 2 POTENTIAL) · P3 6 (6 CONFIRMED)** — 13 findings, 11 CONFIRMED, 2 POTENTIAL.

### Fix ordering recommended for Phase 2
1. F-M-100 (user-visible message loss, small diff, no schema change for the SQL-increment half).
2. F-M-101 (commit-before-effect + stale-`processing` reaper; protects destructive sweepers).
3. F-M-107 (one-line fallback; unblocks all Instagram traffic in a single-app deployment).
4. F-M-102 (advisory lock around global sweepers — cheap, removes the multi-replica cliff).
5. F-M-104 / F-M-103 (worker-pool and scheduler cost; larger refactors, schedule together).
6. F-M-106 (per-integration Telegram secret; needs a small migration + reconnect flow).
7. P3s as cleanup, F-M-105 first (one-line cursor loop).

### Limitations of this shard
* Read-only; no repo file touched. No runtime repro was executed for the CONFIRMED findings — each is proven
  from the quoted code, and the "test needed" line is the executable evidence for Phase 3.
* Not reviewed here (other shards own them): `modules/ai`, `voice`, `automation`, `decisions`, `effects`,
  `marketing`, `segments` (F-M-200+), `settings`/`platform`/`analytics` (F-M-300+), and email sending internals
  (excluded by the brief; `workers/notification_delivery_worker.py` was reviewed only for its retry/dedupe
  envelope, which uses the shared `StreamWorker` path and is therefore covered by F-M-101/F-M-104).
* `customers/` was scanned for tenant filters and the Meta OAuth/signup surfaces only at the level needed to
  confirm the conversation/customer join and identity resolution; a dedicated pass over
  `meta_oauth.py`/`meta_whatsapp_signup.py` (1 472 + 1 138 LOC) was not possible in the time box.
* Deployment replica count for `system-workers` was not verified, which is exactly what decides F-M-102's
  severity.

# Pipecat voice on workers — runtime selection, enabling, rollback

Live voice has one env switch, `VOICE_RUNTIME`, read by both Northflank
services (`system-sales` API and `system-workers`):

| Value | Behaviour |
|---|---|
| `off` (**default**) | No live-voice runtime opens a call. Stream tickets are refused (503), the audio socket is refused, GPT-Live previews refuse. Pipecat is never imported. |
| `gpt_live` | The original GPT-Live path, exactly as before. The code was never deleted — this value re-enables it. |
| `pipecat` | Pipecat pipeline inside `system-workers`: Silero VAD (0.2 s pause) → Smart Turn v3 gate (local ONNX, 1.4 s silence ceiling; fixed 0.4 s VAD stop if it cannot build) → Deepgram streaming STT (Nova-3, `ar-EG`, EU endpoint, apparel/shop keyterms) → the same assistant turn as chat (`run_voice_turn`, same tools/memory/permissions, streamed) → Sawtak Arabi TTS (first clause, then sentences, prefetched). No RNNoise before the STT (removed 2026-12-19: stacked suppression smeared consonants). |

An unrecognised value refuses voice loudly; it never falls back to a
runtime nobody chose.

> **Deploy warning:** merging/deploying this code does **not** enable
> Pipecat, and because the default is `off` it also **disables the
> previously live GPT-Live path** (HAMED's decision: GPT-Live stays in
> code, disabled). `VOICE_RUNTIME` must therefore be set explicitly on
> **both** services as part of the deploy — `pipecat` to enable the
> new runtime, `gpt_live` to keep the old one — or live voice stays
> off until someone notices the silence. No secret is set by the code;
> the Sawtak and Deepgram keys remain operator secret-store steps below.

## Why the relay exists

Workers have no public ingress, so the browser keeps its existing door
(ticket-authenticated websocket on the API, PCM16 mono 24 kHz both
ways, same transcript frames). With `VOICE_RUNTIME=pipecat` the API
relays frames over Redis pub/sub (`voice:pipecat:*` channels, one call
per channel pair) to the pipeline in workers and relays answer audio
back. When Northflank is upgraded and voice gets its own service, only
this transport changes; the pipeline does not.

## Resource contract (trial on workers)

- **Concurrency 1** — one live Pipecat call per workers process, fixed
  in code. A second call is refused `busy`, never queued.
- **Memory gate** — a call is refused unless cgroup free memory is at
  least `VOICE_PIPECAT_MIN_FREE_MEMORY_MB` (default 192), so voice can
  never OOM the message/webhook pools sharing the 512 MB container.
  Unknown free memory refuses too (fail closed); setting the floor to
  `0` disables the gate and is only for a genuinely unbounded box.
  The gate is re-read after the pipeline build/start against a 64 MB
  reserve the pools must always keep, and then during the call: two
  consecutive readings under the reserve end the call safely with a
  named `memory_pressure` reason instead of risking an OOM.
- **Lazy imports** — Pipecat/Silero/Smart Turn/onnxruntime load on the
  warm preload (memory-gated) or first accepted call only. With the
  flag off they cost nothing.
- **Failure isolation** — the unit is not a stream pool and not in the
  workers `tasks` list; a voice failure cannot crash-loop the pools.
- **Bounded queues** — caller audio waiting to enter the pipeline
  (~2 s) and paced answer audio (5 s of 20 ms frames) are capped; a
  bound that bites drops/refuses with a log line, never silently and
  never by growing without limit on the 512 MB box. The same
  discipline covers one caller websocket frame (past the 256 KB
  protocol audio cap it is dropped, not split into thousands of Redis
  messages).
- **Claim lock + incarnations** — a Redis `SET NX` per session holding
  `{generation}:{owner_token}`: exactly one workers process owns a
  call if the service ever scales. Each relay connection is a
  generation; channels and control frames are generation-scoped, so a
  reconnect/takeover is a new incarnation the old one's late `ended`
  cannot kill. The owner heartbeats the claim (15 s TTL, renewed every
  5 s, compare-and-act on the token), so a dead workers process frees
  the session in seconds; a newer generation takes over by asking the
  incumbent to close on its own channel. The unit subscribes to the
  call's in-channel before building the pipeline, so a relay
  ready-timeout `close` during a cold build is heard and frees the
  slot instead of holding it until the idle timeout. A finished
  generation is refused with a published `ended` on every topology —
  including the single workers process that ran it — and the check
  runs again after the claim is acquired, so a duplicate that waited
  out the incumbent's whole call cannot resurrect it as a zombie.
  Only the owner *at the marking instant* marks a generation
  finished from the unit side (compare-and-mark under WATCH on the
  claim value), so a duplicate that was refused (or whose owner died
  mid-setup) can still take over when the dead claim lapses, and an
  ex-owner whose claim a successor took during a Redis stall cannot
  poison the successor's live call. The ``ended`` frame rides in
  that same transaction as the finished mark — never one without
  the other — so an ex-owner's teardown cannot close the relay
  serving its successor, and a Redis blip that fails the
  transaction publishes no ``ended`` at all: teardown retries it a
  bounded number of times while still holding the claim, and if
  the bus stays down the relay (which never got an ``ended``) is
  still re-announcing, so a later takeover is legitimate rather
  than a zombie readying a closed call. The one exception is the
  relay giving up meanwhile: ``close()`` (ready timeout, refusal,
  takeover, hangup) marks its own generation finished — same key,
  same TTL — before publishing ``close``, because that frame rides
  pub/sub with no replay and a duplicate acquiring after it passed
  would otherwise find no mark, subscribe too late to see the close,
  and ready a closed call until idle. The mark write is retried a
  bounded number of times before the publish (three attempts, short
  backoff) and once more after it if it still has not landed, so a
  short Redis blip cannot pair a swallowed mark failure with a
  successful publish nobody was subscribed to hear. The mark names
  only the relay's generation and a refusal ``ended`` stays blocked
  while an owner of that generation holds the claim, so it cannot
  kill a live successor; a bus that stays down past the retry bound
  never blocks the close itself. The unit also re-checks finished
  right after subscribing — that final check is fail-closed, so a
  bus error reading the marker there refuses the call by name
  (``relay_unavailable``) instead of building it, while the earlier
  checks stay fail-open so a transient error cannot kill a
  legitimate takeover. The guarantee is that bound, not absolute: a
  close published before the subscription existed is caught by its
  mark, and one published after is heard by the drain, unless the
  outage exhausted every mark retry and the final read then succeeds
  finding no mark. A non-owner refusal (superseded,
  busy, already finished) uses the same atomic ended+mark, aborted
  while an owner of that generation holds the claim. Pub/sub teardown
  always closes the subscription even when unsubscribe fails, so
  reconnect backoff cycles cannot strand pooled connections. The voice Redis client carries a 30 s
  socket timeout (above the unit's 15 s heartbeat): a half-dead
  connection fails a publish in bounded time instead of hanging the
  relay's close, the admission lock, or the call slot, and idle
  pub/sub reads that raise `TimeoutError` resubscribe rather than
  ending anything. The relay heartbeats every 30 s, so
  the 120 s idle bound ends only calls whose API side is actually
  gone — a muted mic or a human handoff sends no PCM by design and
  must not be mistaken for a dead tab. Symmetrically the unit
  heartbeats on the out channel every 15 s and the relay ends the
  call `relay_lost` after 45 s of unit silence, so a workers process
  dying mid-call never leaves the browser talking into a dead
  channel until the lease cap.

## Sawtak Arabi TTS

`POST {SAWTAK_BASE_URL}/audio/speech`, one text chunk per request,
streamed PCM16 24 kHz over one pooled keep-alive client, never
retried. The streamed answer speaks its first clause, then whole
sentences prefetched in parallel with playback, so first audio
leaves while the model is still writing. Interruption — two words
of interim transcript over audible bot speech, sustained speech, or
the interrupt control (one word is a backchannel, «تمام», and does
not stop the answer or the greeting) — cancels the HTTP
stream immediately; Sawtak charges for delivered audio including
partial streams, so cancelled sentences are billed and never retried
blindly. Answer audio is paced out in real time (80 ms frames behind a real
prebuffer), and barge-in/handoff/close flush the paced queue and send
a `playback_stop` frame so the browser discards speech it already
scheduled instead of playing it over the caller — one stop per
interrupted answer, never a burst whose last stop lands after the
next answer starts. A failed or hung publish drops that one frame
(counted, logged, time-bounded); it never kills or hangs the pacer.
The pacer sender is supervised: every loop step is guarded, a
watchdog names a stall (`voice.pipecat_output_stalled`, with
`epoch_frames_sent=0` when an answer never made a sound) and
restarts a dead/stuck sender (`voice.pipecat_output_sender_died` /
`_restarted`) — a flush landing mid-publish used to kill the sender
silently and queue the whole next answer behind it (2026-12-19).
Speech starting while a greeting/answer is still synthesising counts
as speech over the bot (pending chunks), not over silence, and the
sustained-speech interruption reads the true VAD state from the turn
gate, so a backchannel whose stop is held incomplete never
interrupts after it ended. Prefetch and playback share one canonical
spoken text per chunk (a clause «…،» speaks as «….»), so a prefetched
clause is always the one consumed. Provider failures
arrive on Pipecat's `on_pipeline_error` (ErrorFrames travel upstream,
never to a downstream processor): a transient STT failure is spoken
to the caller in فصحى, rate-limited, and the call continues; a
permanent STT failure (rejected key / unusable processor) ends the
call with a named `stt_provider_failed` reason instead of leaving a
deaf call alive; a Sawtak failure ends the call with a named
`tts_provider_failed` reason.
Relay messages are size-capped at the sender — audio split into
bounded messages, large transcript JSON chunked and reassembled — so
nothing is dropped whole at a receiver cap. Per-sentence TTFA,
transcript→first-audio, Smart Turn verdicts (`voice.pipecat_smart_turn`)
and a per-turn latency breakdown (`voice.pipecat_latency`, Pipecat's
`UserBotLatencyObserver` over enabled metrics) are logged — measured,
and the live numbers only exist after a real call with the real key.

Egress: spoken text may carry PUBLIC/INTERNAL only, model
`arabic-tts-1`, recorded in `voice/security/data_egress.py` and checked
per request. Caller audio never goes to Sawtak.

## Deepgram streaming STT

Pipecat's official `DeepgramSTTService`, Nova-3, Egyptian Arabic
(`ar-EG`), interim results on, 300 ms endpointing, apparel/shop
keyterm prompting, punctuation and numerals on, smart formatting
off. `utterance_end_ms` is deliberately unset: Pipecat 1.18's
Deepgram service ignores UtteranceEnd, so it would be dead config —
the safety net is the brain's finalize timeout after the
gate-released VAD stop (which is also what triggers Deepgram's
Finalize). Interim text never starts a turn (it does count words
for barge-in); final chunks accumulate and exactly one turn runs
when the utterance is finalized. First-interim and speech-end→finalized latency are
logged (`voice.pipecat_stt_first_interim`,
`voice.pipecat_transcript_finalized`) without transcript text.

Privacy/cost posture, fixed in code: EU endpoint only
(`https://api.eu.deepgram.com` — the global endpoint has no
data-residency guarantee) and `mip_opt_out=true` on every connection,
so audio/transcripts are not retained for Deepgram's Model
Improvement Program. Request metadata/usage logs still exist under
Deepgram's terms and **no DPA is recorded** in
`voice/security/data_egress.py`: this is a merchant-assistant trial
basis (PUBLIC/INTERNAL), not approval for customer PII at scale.
Streaming bills audio sent to Deepgram, including silence/echo while
the connection is open, and add-ons (diarization, redaction) cost extra — none are enabled;
keyterm prompting is enabled (domain vocabulary only, no tenant data). `AI_STT_*` remains the separate
voice-note transcription config; the live runtime no longer falls
back to it.

## Enabling (operator steps)

1. Put the Sawtak key in the Northflank **secret store** on
   `system-workers` as `SAWTAK_API_KEY`. Never commit it, never paste
   it into chat/logs. Choose a ready voice id from Sawtak's catalog as
   `SAWTAK_VOICE_ID` (same service).
2. Put the Deepgram key in the Northflank **secret store** on
   `system-workers` only as `DEEPGRAM_API_KEY` (a workers-restricted
   secret group; never on the API service, never committed, never
   pasted into chat/logs). `DEEPGRAM_MODEL=nova-3`,
   `DEEPGRAM_LANGUAGE=ar-EG` and the EU `DEEPGRAM_BASE_URL` are the
   only values the code accepts.
3. Set `VOICE_RUNTIME=pipecat` on **both** services (API relays,
   workers run the pipeline) and redeploy/restart both.
4. Trial on a real device: open the voice page, speak, interrupt
   mid-answer. Read `voice.pipecat_*` / `voice.sawtak_tts` logs for
   TTFA, refusals and cancellations.

Missing Sawtak key/voice, missing Deepgram key, a Deepgram
model/language/endpoint outside the reviewed record — or a
`SAWTAK_MODEL` off the egress
allowlist (`arabic-tts-1`) — = calls refused with the named reason
before the call opens, in the workers log
(`voice.pipecat_unit_unavailable`), never a silent call. A
transient transcription failure mid-call is spoken to the caller as
a فصحى failure sentence (rate-limited), never silence; a permanent
one ends the call named `stt_provider_failed`.

## Rollback

Set `VOICE_RUNTIME=gpt_live` on both services to restore the previous
runtime, or `off` to disable live voice entirely. No code change, no
migration, nothing to revert. The GPT-Live voice-picker previews work
again only under `gpt_live` (the catalog is GPT-Live's; the Pipecat
voice is the operator's Sawtak voice id).

## Known trial limits

- One call at a time on workers; a second caller is refused `busy`.
- The answer round streams (first clause → TTS while the model
  writes); tool rounds still precede any speech, so a tool-heavy
  question's first audio waits for its tools. WebRTC transport is a
  deliberate non-goal for now (architectural move); the browser
  websocket + Redis relay remains the carrier.
- Deepgram streaming STT is a merchant-assistant trial: no DPA is
  recorded yet, and Egyptian accuracy/latency must be proven on a
  real call before widening.
- Krisp is not used (licence later); no noise filter runs before the
  STT — browser echo cancellation + gain control only (RNNoise was
  removed 2026-12-19 for smearing consonants). Smart Turn v3's
  Egyptian-Arabic accuracy is unproven until live calls log its
  verdicts (`voice.pipecat_smart_turn`); the 1.4 s ceiling bounds
  a wrong "incomplete".

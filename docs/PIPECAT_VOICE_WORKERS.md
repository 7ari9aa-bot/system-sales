# Pipecat voice on workers — runtime selection, enabling, rollback

Live voice has one env switch, `VOICE_RUNTIME`, read by both Northflank
services (`system-sales` API and `system-workers`):

| Value | Behaviour |
|---|---|
| `off` (**default**) | No live-voice runtime opens a call. Stream tickets are refused (503), the audio socket is refused, GPT-Live previews refuse. Pipecat is never imported. |
| `gpt_live` | The original GPT-Live path, exactly as before. The code was never deleted — this value re-enables it. |
| `pipecat` | Pipecat pipeline inside `system-workers`: RNNoise → Silero VAD → segmented STT (`AI_STT_*`, Arabic) → the same assistant turn as chat (`run_voice_turn`, same tools/memory/permissions) → Sawtak Arabi TTS, sentence by sentence. |

An unrecognised value refuses voice loudly; it never falls back to a
runtime nobody chose.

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
- **Lazy imports** — Pipecat/Silero/RNNoise/onnxruntime load on the
  first accepted call only. With the flag off they cost nothing.
- **Failure isolation** — the unit is not a stream pool and not in the
  workers `tasks` list; a voice failure cannot crash-loop the pools.
- **Claim lock** — a Redis `SET NX` per session: exactly one workers
  process owns a call if the service ever scales.

## Sawtak Arabi TTS

`POST {SAWTAK_BASE_URL}/audio/speech`, one sentence per request,
streamed PCM16 24 kHz. The assistant's answer is split at sentence
boundaries so first audio leaves while later sentences synthesise.
Interruption (VAD barge-in or the interrupt control) cancels the HTTP
stream immediately; Sawtak charges for delivered audio including
partial streams, so cancelled sentences are billed and never retried
blindly. Per-sentence TTFA and transcript→first-audio latency are
logged (`voice.sawtak_tts`, `voice.pipecat_ttfa`) — measured, and the
live TTFA number only exists after a real call with the real key.

Egress: spoken text may carry PUBLIC/INTERNAL only, model
`arabic-tts-1`, recorded in `voice/security/data_egress.py` and checked
per request. Caller audio never goes to Sawtak; STT is the separately
configured `AI_STT_*` provider that already carries voice notes.

## Enabling (operator steps)

1. Put the Sawtak key in the Northflank **secret store** on
   `system-workers` as `SAWTAK_API_KEY`. Never commit it, never paste
   it into chat/logs. Choose a ready voice id from Sawtak's catalog as
   `SAWTAK_VOICE_ID` (same service).
2. Confirm `AI_STT_API_KEY`/`AI_STT_BASE_URL` (or the primary AI
   fallback) resolve on workers — STT reuses that config.
3. Set `VOICE_RUNTIME=pipecat` on **both** services (API relays,
   workers run the pipeline) and redeploy/restart both.
4. Trial on a real device: open the voice page, speak, interrupt
   mid-answer. Read `voice.pipecat_*` / `voice.sawtak_tts` logs for
   TTFA, refusals and cancellations.

Missing key/voice/STT credential = calls refused with the named reason
in the workers log (`voice.pipecat_unit_unavailable`), never a silent
call.

## Rollback

Set `VOICE_RUNTIME=gpt_live` on both services to restore the previous
runtime, or `off` to disable live voice entirely. No code change, no
migration, nothing to revert. The GPT-Live voice-picker previews work
again only under `gpt_live` (the catalog is GPT-Live's; the Pipecat
voice is the operator's Sawtak voice id).

## Known trial limits

- One call at a time on workers; a second caller is refused `busy`.
- No partial/tool-result speech: tool partials were instructions for
  GPT-Live to paraphrase and cannot be read aloud raw, so Sawtak speaks
  the final answer (sentence-chunked). First-audio latency therefore
  includes the full turn until live measurement says otherwise.
- Segmented (per-utterance) STT, not streaming partial transcripts.
- Krisp is not used (licence later); RNNoise is the noise filter.

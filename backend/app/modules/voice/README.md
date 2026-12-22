# voice

The merchant assistant's voice surface: the shop owner asks about his own
shop by talking, in the browser. Sessions and turns are rows; the words land
in the same conversation thread as typed chat.

## The rule that shapes every file

**The runtime never decides permissions.** A session carries a
`SessionCapability` minted by the backend, and every tool call passes the
`ToolGateway` first. The merchant assistant is read-only over one shop; a
prompt that asks for more gets a refusal, because the refusal is in Python,
not in the instructions.

## Layout

| Path | Responsibility |
| --- | --- |
| `routers/sessions.py`, `routers/visual.py` | the HTTP surface: create, interrupt, close, stream; visual-first picture decks |
| `application/session_manager.py` | session state machine, moved by the router |
| `application/browser_call.py`, `application/live_loop.py` | browser call lifecycle and the live turn loop inside the websocket stream |
| `application/assistant_turn.py`, `application/visual_context.py` | one assistant turn over the voice transport; the card on the owner's screen as turn facts |
| `application/session_thread.py`, `application/transcript_sync.py` | thread/turn bookkeeping; writes `voice_turns` rows and messages per turn |
| `application/limits.py`, `application/control_registry.py` | ceilings on live calls per shop and opens per caller; HTTP control commands to the live call |
| `application/call_health.py`, `application/session_reaper.py` | why calls closed, for the platform monitor; closes calls that never reached audio (scheduler sweep) |
| `application/prefetch.py`, `application/client_delegation.py`, `application/transport.py`, `application/voice_profile.py`, `application/session_events.py`, `application/pipecat_relay.py` | context prefetch, client-side tool delegation, transport abstraction, shop persona to provider config, outbox session events, API half of a Pipecat call |
| `runtime/selector.py` | `VOICE_RUNTIME` resolution: off by default, `gpt_live` reversible, `pipecat` on workers |
| `runtime/gpt_live.py`, `runtime/gpt_live_transport.py`, `runtime/livekit.py`, `runtime/stream_ticket.py`, `runtime/pipecat_protocol.py` | the GPT-Live realtime provider and its transport, LiveKit room plumbing, stream tickets, the Redis relay wire to the workers Pipecat unit |
| `security/capabilities.py` | channel capabilities and the `VOICE_TOOLS` table |
| `security/data_egress.py` | what may leave as audio; enforced by `GptLiveConfig` on every session |
| `domain/models.py`, `domain/states.py`, `domain/personas.py` | session and turn models, session states and legal moves, persona defaults |
| `infrastructure/sql_store.py`, `infrastructure/stream_grants.py` | voice session persistence, grants for a stream ticket |

Every module here is on the live path; `tests/voice/test_voice_module_decisions.py`
names what runs each one, and `tests/test_no_dead_modules.py` proves
reachability from the composition roots. The customer-caller layer that used
to sit beside this (inbound calls, DID routing, recording consent, OTP
identity verification, the metric registry and its gateway) was recorded dead
and removed on 2026-12-22 by the owner's decision: the routes serve the shop
owner, and nobody else is on the line.

## Live-voice runtime selection (2026-12-16)

`VOICE_RUNTIME=off|gpt_live|pipecat`, default `off`: no runtime opens a
call until an operator chooses one — so deploying this code without
setting `VOICE_RUNTIME` on both services turns voice off, GPT-Live
included, by design (see the deployment note in
`docs/PIPECAT_VOICE_WORKERS.md`). `gpt_live` is the original GPT-Live
path, kept in code and re-enabled by that env value alone. `pipecat`
runs the Pipecat pipeline in `system-workers` (`app/workers/voice/`:
Silero VAD, Deepgram streaming STT (Nova-3, `ar-EG`, EU
endpoint, `mip_opt_out=true` in code),
the same `run_voice_turn` brain as chat, Sawtak Arabi TTS sentence by
sentence, streamed from the brain's first complete sentence), relayed from this module's websocket over Redis because
workers have no public ingress. Concurrency 1, memory-gated, lazy
imports. Operations: `docs/PIPECAT_VOICE_WORKERS.md`.

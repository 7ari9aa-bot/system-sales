# Brand Marketing clean chat — slice C contract

Frontend slice C (`frontend/src/pages/brandMarketing/chat/*`), built against
the completeness audit of 2026-12-14. This file is the coordination point
for the backend threads slice and the shell/layout slice. The shell (`pages/brandMarketing/BrandMarketingShell.jsx`) mounts
`BrandMarketingChat` full-height as the workspace home with
`showRecents={false}` — the shell sidebar owns «الأخيرة»/بحث and drives
the chat through the route.

## What the UI is

A normal full chat like the FIHRIST agent, marketing-scoped:

- Full-height column, pinned multiline composer (Enter sends,
  Shift+Enter newline), markdown assistant replies, merchant bubbles.
- Persisted threads: new / switch / search / archive (+ restore),
  recents grouped النهارده / امبارح / قبل كده. A thread is created on the
  server at first send, so «محادثة جديدة» never piles up empty threads.
- Context is a human, clearable chip inside the composer
  («البوست: تشكيلة الشتا») — no overlay banner, no raw kind/id anywhere.
- Structured cards inline (decision / confirmation / clarification /
  provenance / status / performance / navigation / request / result /
  refusal / element). Decisions execute only from cards; the card itself
  says free-text «موافق» approves nothing.
- Honest states: shadow mode line («وضع تجريبي — تجهيز ومراجعة بس، مفيش
  نشر ولا جدولة فعلية»), brain-off marked from server provenance
  (`reason: "brain_not_configured"`), threads-surface-absent state with
  retry. No canned intent chips, no templates, no regex routing — the UI
  never sends an `intent`. Attach/mic are omitted until media/voice scope
  opens. Empty states are one quiet line, never a huge card.

## Backend contract the adapter calls (aligned at integration)

Base: `/marketing/workspace/chat` (same flag + apparel + plan gates as the
rest of the workspace; writes need `marketing:write`). This is slice A's
landed contract; `chatApi.js` is aligned to it exactly:

| Call | Request | Response |
|---|---|---|
| `POST /threads` | `{title?, client_key?}` | thread |
| `GET /threads?search=&status=&limit=` | — | `{threads, mode, brain_configured}` newest first; archived view = server-side `status=archived` filter; `brain_configured` drives the honest brain-off composer/empty state |
| `GET /threads/{id}` | — | thread |
| `PATCH /threads/{id}` | `{title?}` rename / `{status:"archived"|"active"}` archive/restore | thread |
| `GET /threads/{id}/messages?before_seq=&limit=` | — | `{thread, messages}` oldest→newest; full page ⇒ maybe more |
| `POST /threads/{id}/messages` | `{message, context:{screen:"chat", selected:{kind,id,revision,spec_hash}|null}, idempotency_key}` | `{thread, merchant_message, assistant_message, body, cards, provenance, replayed}` |

Message: `{id, thread_id, sequence_no, role: "merchant"|"assistant", body,
status, cards: [], context, provenance, created_at}`. Cards keep the
existing vocabulary from `chat_control`. Idempotency: same key in the same
thread replays the stored turn. Brain off ⇒ assistant message persisted
with `provenance.reason = "brain_not_configured"`. Free text is never an
approval. Card execution reuses `POST /marketing/workspace/posts/{spec_id}/decision`
(with `expected_revision` + `expected_spec_hash` from the card's full
preview; the server refuses a stale card and the card disables after a
decision) and `POST /marketing/control/confirm`. A server-failed turn
stays failed and retries as a new turn with a fresh idempotency key;
brain-off/clarification notices are labelled system notices, never
model speech, and never enter later brain history as assistant turns.
No fallback to the one-shot
endpoint, no fake/local recents.

## Integration props (for the shell slice)

```jsx
<BrandMarketingChat
  mode={workspace.mode}              // "shadow" | "on" — drives the honest shadow line
  enabled={marketingAllowed}         // false ⇒ renders nothing, fires no API
  initialThreadId={threadIdFromRoute}
  onThreadChange={(id) => navigate(id ? `/brand-marketing/chat/${id}` : "/brand-marketing/chat")}
  context={selected}                 // {kind, id, label?, revision?, spec_hash?} — label is display-only
  onClearContext={() => setSelected(null)}
  onNavigate={(card) => /* shell routing for navigation cards */}
  onActivity={() => /* optional: refresh queue counts after a decision */}
  showRecents={true}                 // false when the shell sidebar owns recents
/>
```

The parent must give it a full-height box (`h-full min-h-0` chain); the
component fills it and pins the composer. `RecentsList` is exported
separately so the shell sidebar can render «الأخيرة» itself and drive the
chat through `initialThreadId`/`onThreadChange`. Copy is hard-coded
Arabic in-file, matching the existing BrandMarketing surface convention
(the workspace is Arabic-first; `marketing-i18n.jsx` is the public site).

For tests/screenshots a fake client with the `chatApi` shape can be
injected via the `client` prop; production code never ships mock data.

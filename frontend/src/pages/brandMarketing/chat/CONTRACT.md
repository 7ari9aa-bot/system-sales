# Brand Marketing clean chat — slice C contract

Frontend slice C (`frontend/src/pages/brandMarketing/chat/*`), built against
the completeness audit of 2026-12-14. This file is the coordination point
for the backend threads slice and the shell/layout slice. Nothing here is
wired into routing yet: the shell slice mounts `BrandMarketingChat` inside
its full-height workspace layout (that mount is what makes this code live;
until then it is exercised by rendered tests + mocked screenshots only).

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

## Backend contract the adapter calls

Base: `/marketing/workspace/chat` (same flag + apparel + plan gates as the
rest of the workspace; writes need `marketing:write`).

| Call | Request | Response (adapter also accepts bare arrays / flat shapes) |
|---|---|---|
| `POST /threads` | `{title?}` | thread `{id, title, status, created_at, updated_at}` |
| `GET /threads?q=&archived=&limit=` | — | `{items: [thread + last_message_preview]}` newest first; `q` searches title + message text; `archived=true` lists archive |
| `GET /threads/{id}` | — | thread |
| `GET /threads/{id}/messages?before=&limit=` | — | `{items: [message], has_more}` oldest→newest within the page; `before` = oldest loaded message id |
| `POST /threads/{id}/messages` | `{message, context:{screen:"chat", selected:{kind,id,revision,spec_hash}\|null}, idempotency_key}` + `Idempotency-Key` header | `{user_message, assistant_message:{id, role, body, cards[], provenance, created_at}, thread}` |
| `POST /threads/{id}/archive` | `{archived: bool}` | thread |

Message: `{id, role: "merchant"|"assistant", body, cards: [], provenance,
created_at, idempotency_key?}`. Cards keep the existing vocabulary from
`chat_control` (decision cards carry `spec_id`, `revision`, `actions[]`;
confirmation cards carry `confirmation_token`, `expires_at`, `preview`).

Requirements on the backend slice:

- Tenant + user isolation, apparel/plan gating identical to the workspace;
  a thread id from another tenant is a 404, never a leak.
- Idempotency: same `idempotency_key` in the same thread returns the
  stored turn, no second model call, no duplicate messages. The UI reuses
  the key verbatim on retry.
- History fed to the brain is the backend's bounded-history job; the UI
  sends only the new message + structured context.
- Brain off ⇒ assistant message still persisted with
  `provenance.reason = "brain_not_configured"` and the honest body (the
  current one-shot behaviour), never canned copy.
- Free text is never an approval: no parsing of «موافق» etc. anywhere.
- Title: server-derived (first message or brain) is fine; the UI falls
  back to `last_message_preview`, then «محادثة بدون عنوان».

Already-existing endpoints reused as-is for card execution:
`POST /marketing/workspace/posts/{spec_id}/decision` and
`POST /marketing/control/confirm`.

## Adapter TODO (backend differs today)

Main `ae8033b8` has **no thread entity**: only one-shot
`POST /marketing/workspace/chat {message, intent, context}` returning
`{body, cards, provenance, context}`, with messages in one undivided
tenant thread (`marketing_chat_messages`). Until the backend threads
slice lands:

- `chatApi` calls the contract above and gets 404; the UI shows the
  honest unavailable state. **No fallback** to the one-shot endpoint and
  **no fake/local recents** — merging this slice live before the backend
  threads slice would replace a working one-shot chat with a dead screen,
  so merge order is: backend threads first (or same release), then shell
  mounts this chat and the old chat tab + intent chips are deleted.
- If the backend lands with different paths/shapes, only `chatApi.js`
  (+ its tests) changes; components consume normalized shapes from
  `chatModel.js`.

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

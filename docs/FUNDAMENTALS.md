# Fundamentals / الأساسيات

Rules that are not up for discussion. They are not guidelines, they are the shape of the
system: a change that breaks one of them is wrong even if it looks finished. Each rule names
the check that enforces it, because a rule nothing checks is a rule that will be broken.

> **القواعد دي أساسيات وممنوع تتخالف.** لو تعديل خالف واحدة منها يبقى التعديل غلط حتى لو
> شكله خلص. وكل قاعدة مكتوب جنبها الفحص اللي بيمنع كسرها، لأن قاعدة مفيش حاجة بتحرسها
> هي قاعدة هتتكسر.

---

## 1. The interface is built on what the backend actually serves

**الواجهة تتبني على اللي موجود في الباك إند. ممنوع يكون فيه صفحات أو بيانات غير مدعومة في
الباك إند.**

The backend is the only source of truth. A screen, a table, a field, a button or a chart that
the backend cannot answer for does not exist in the product — it is not "coming later with a
placeholder", it is a lie the customer pays for. There are exactly three honest responses when a
screen has no backend behind it:

1. **Build the backend first**, then the screen that reads it.
2. **Hide or delete the screen** until the backend exists. Hidden code is cheap; a broken page
   costs trust.
3. **Say so out loud** in the review note, with the endpoint that is missing, so the gap is a
   known debt instead of a surprise in front of a customer.

What this forbids in practice:

- A page whose data comes from a hardcoded array, a mock file, or a `Math.random()` while the
  real endpoint does not exist.
- A frontend calling a path the backend never registered (`/catalog/categories` when the route
  is `/categories`, `/automation` when no automation router exists). A wrong path is not a small
  typo: it is a 404 the user reads as "the system is broken".
- A field rendered from a response key the API does not return, defaulted to `0` or `—` so the
  screen looks populated. An empty number is a claim.
- A settings page for a feature that has no route, no service and no table.

**Enforced by** `frontend/src/lib/backendContract.test.js`: it reads the committed OpenAPI lock
(`desktop/openapi.lock.json`), extracts every path the frontend actually sends, and fails when
one of them is not a route the backend serves. Regenerate the lock whenever the backend changes
(`desktop/scripts/…`, see `desktop/README.md`), or the check passes against yesterday's API.

**Consequence for the sector rule.** A sector application shows only what its own modules serve.
If the apparel application has no supply-chain module, the supply-chain screen is not hidden by
a flag, it has no backend to talk to and must not be in the interface. Same for platform settings
(automation, data retention, governance, developer keys): they belong to the platform console,
and the shop never sees them.

---

## 2. Ownership follows the business fact, not the file

Every business fact about the shop — its products, stock, sales, customers, prices, branches —
belongs to the apparel application. Identity, subscriptions, security, infrastructure and
external providers are not the shop's property: they belong to the platform that hosts it, or to
a shared integration. Service ownership and data ownership are separate questions: the WhatsApp
engine is shared, the conversation with a particular customer is the shop's operational data.

---

## 3. The chosen application decides the workspace

The application a customer picks at signup determines their dashboard, their settings and their
features. Nothing is shown to a shop that its application did not install and its plan did not
license: the shell (`GET /api/v1/applications/shell`) is the single answer, and both the menu and
the Settings Center read it.

---

## 4. Never write to the database outside a service

Routers call services, services own the writes, events leave through the outbox in the same
transaction. Migrations are a release step, not a startup side effect: a container must never
migrate the production schema on boot.

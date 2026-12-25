# Sales OS — Conversational Commerce Platform

Multi-tenant SaaS: unified messaging (WhatsApp / Instagram / Messenger / Telegram / Webchat),
AI agents, commerce (products / inventory / orders / payments), marketing attribution,
analytics, and automation — on the production-first architecture defined in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

> **New to the codebase (or an AI assistant)?** Read [AGENTS.md](AGENTS.md) first. Every backend
> module also has its own `README.md`.

## Repository layout

```
system-sales/
├── backend/          FastAPI modular monolith (Core API + Domain + Workers)
│   ├── app/
│   │   ├── core/     config, db, redis, tenancy, security, events (bus + outbox)
│   │   ├── modules/  one folder per business module (see below)
│   │   └── workers/  stream worker runtime + worker pools
│   ├── migrations/   Alembic migrations
│   ├── scripts/      operational scripts; scripts/dev/ holds local-only helpers
│   └── tests/
├── frontend/         React + Vite SPA (dashboard / inbox / cashier / settings)
├── desktop/          Tauri desktop app
├── infra/            docker-compose (local), deployment templates
├── docs/             start at docs/README.md (index of every document)
└── .github/          CI
```

Backend modules (`backend/app/modules/`): `identity`, `privacy`, `voice`,
`customers`, `conversations`, `realtime`, `notifications`, `catalog`, `inventory`,
`purchasing`, `orders`, `pos` (cashier), `expenses`, `imports` (merchant data import), `billing`, `marketing`,
`segments`, `analytics`, `automation`, `effects`, `activity`,
`pricing` (price lists, tiers, offers and the quote), `operations`, `settings`, `website`, `platform`, `einvoice`, `customer_accounts` (credit sales and deposits ledger), `taxation` (business tax identity and tax classes), `applications`, and `ai` (agents, tools, model configs).
Imports between modules are ratcheted by `tests/test_module_boundaries.py`.

## Golden rules (short version)

1. **PostgreSQL + Domain = the only source of truth.** LLM, Redis, and the
   frontend never own business truth.
2. **All mutations flow through Application/Domain services** — never raw SQL from
   AI or external automation tools.
3. **Events are emitted via the Outbox** inside the same transaction as the change.
4. **Redis is transport, not truth** — durable state lives in Postgres first.
5. **Tenant isolation is enforced twice**: app-layer authorization + Postgres RLS.

## Local quickstart

Versions are pinned to what CI runs: **Python 3.13** (`backend/.python-version`;
3.12 also installs, but the OpenAPI lock only regenerates identically under
3.13 — see AGENTS.md) and **Node 22** (`frontend/.nvmrc`). Backend
dependencies install against `backend/constraints.txt`, the exact closure CI
verifies; installing without it resolves newer versions than the suite was
checked against.

```bash
# 1) infra (postgres 17 + redis)
docker compose -f infra/docker-compose.yml up -d

# 2) backend: install, migrate, provision (roles + RLS), seed a demo shop
cd backend
python3.13 -m venv .venv && .venv/bin/pip install -e ".[dev]" -c constraints.txt
cp ../.env.example .env                      # adjust if needed
.venv/bin/alembic upgrade head
.venv/bin/python scripts/provision.py        # idempotent
.venv/bin/python scripts/seed_demo.py        # idempotent demo tenant
.venv/bin/uvicorn app.main:app --reload      # API on :8000

# 3) frontend (second terminal)
cd frontend && npm ci && npm run dev         # web app on :3000

# 4) health checks, then log in at http://localhost:3000
curl http://localhost:8000/healthz
curl http://localhost:8000/readyz
# demo login seeded above: demo@salesos-demo.com / Demo-1234
# (or register a fresh shop at http://localhost:3000/register)
```

## Tests

```bash
# backend (needs Postgres + Redis; DB tests skip silently without them —
# a skip passed nothing). One command with an ephemeral stack:
make test-db                                 # extra args: ARGS="tests/test_x.py -q"
# or against the compose stack above:
cd backend && ENVIRONMENT=test .venv/bin/pytest -q

# frontend
cd frontend && npm run lint && npm test      # unit/guard tests (Vitest)
npm run test:e2e                             # Playwright, needs a running stack
```

Page control files for the four main surfaces (homepage, customers, orders,
inbox) live in [docs/pages/](docs/pages/): read the page's file before
touching it.

## Status

The documentation index is [docs/README.md](docs/README.md). The original build map is
kept for history in [docs/archive/BUILD_PLAN.md](docs/archive/BUILD_PLAN.md).

## WhatsApp Cloud API

The WhatsApp webhook and outbound delivery run in FastAPI and its worker
runtime. Provider setup, callback address, required environment variables, and
the per-tenant integration contract are documented in
[docs/archive/WHATSAPP_FASTAPI.md](docs/archive/WHATSAPP_FASTAPI.md) (and [docs/channels/whatsapp.md](docs/channels/whatsapp.md)).

Telegram channel connection is verified and its webhook is registered by the
backend. Production must set `API_PUBLIC_BASE_URL` to the canonical HTTPS API
origin and `TELEGRAM_WEBHOOK_SECRET` to a 16–256-character value using only
letters, digits, `_` and `-`. The callback URL uses that configured origin
rather than a request's Host header. Existing Telegram connections created
before bot identity verification will require a one-time verification after
the migration before message reception resumes.

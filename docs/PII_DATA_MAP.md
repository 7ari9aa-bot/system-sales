# PII / Data Lifecycle Map (spec §131)

Every location where customer data lives, its classification, and its
deletion/retention behavior. Deletion propagation order follows §172.

| Store | Data | Classification | Retention | Deletion behavior |
|---|---|---|---|---|
| PostgreSQL `customers` | name, phone, email, address | PII primary | life of tenant | tombstone (deleted_at/by/reason) + merged redirect |
| `customer_identities` | channel handles | PII | life of tenant | cascade on customer delete; remapped on merge |
| `messages` | conversation content | PII | policy (default 365d) | retention worker; content_type provider_metadata kept minimal |
| `attachments` | media (S3 keys) | PII (media) | policy | storage delete + row delete |
| `memories` | AI memory content | PII (derived) | policy/expires_at | HARD DELETE on customer deletion (DeletionService step 2) |
| `knowledge_items/chunks` | business knowledge | internal | until superseded | re-index on version change; tenant-scoped delete |
| `orders/payments` | transactional | financial (keep) | legal retention | never hard-delete; tombstone/refund state |
| `audit_logs` | before/after minimum | sensitive | policy (§66 minimum-necessary) | never deletes identity beyond need |
| `ai_usage` | tokens/cost — NO content | metrics | 13 months | retention worker |
| EventLog | IDs + minimal payload | minimal | policy | retention worker |
| Outbox | transient payload | minimal | cleaned after publish + window | relay cleanup |
| Redis Streams | transport only | none persisted | maxlen + TTL | loss is harmless (§163) |
| Search index | derived fields | derived | rebuildable | deletable per customer (§131) |
| Vector store | embeddings | derived | rebuildable | deletable per customer |
| Backups | full DB copy | full | declared window (§70) | expires with backup rotation — documented, not individually editable |
| Logs (structlog) | no raw PII by default | minimal | short | request_id correlation only |
| `integrations.credentials` | channel tokens / secrets | sensitive / creds | life of integration | encrypted via EnvelopeSecretStore; cascade on integration delete |
| `model_configs` | tenant provider keys | sensitive / creds | life of tenant | encrypted via EnvelopeSecretStore; deleted on tenant offboarding |
| `security_events` | actor ID, IP, user-agent | security audit | 90 days | retention worker via guarded `purge_expired_security_events` (fe2026122503); no raw passwords ever recorded |
| `webhook_events` | raw provider payload | transient external | 30 days platform default / merchant policy wins | retention worker purge |
| `user_mfa_secrets` | TOTP seeds, backup codes | sensitive / auth | life of user | encrypted at rest; hard-deleted on MFA disable or user delete |
| `refresh_tokens` | token hashes, family | auth transient | expires_at | revoked on logout; dead rows deleted by retention worker 30 days after revoke/expiry |
| `visitor_events` | persistent visitor id (browser localStorage) + session id, page paths (no query string), click labels (phone/email scrubbed at ingest), performance/error events, user-agent, salted IP hash; linked to the tenant on signup (`signup_visitor_id`) | pseudonymous telemetry | 90 days | retention worker via guarded `purge_expired_visitor_events` (fe2026122505); disclosed on the Privacy page |

## Deletion propagation order (§172)
1. customers tombstone (this service)
2. memories hard delete
3. messages retention path
4. derived: search/vector (rebuildable — flagged)
5. audit: minimum-necessary entries preserved
6. events: privacy.customer_deleted (internal workers and registered integrations react)
7. backups: covered by rotation window (documented RPO)

## Rules
- Events carry IDs + minimal metadata, never full PII payloads.
- Logs: structlog emits request ids and statuses; message bodies are never
  logged by default.
- Any NEW store added to the system MUST be appended to this map + wired into
  DeletionService (ADR-017).

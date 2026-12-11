# Product import staging — PREPARE ONLY (v2 Phase 4, Team B)

Flag: `AI_V2_PRODUCT_IMPORT_STAGING` (`Settings.ai_v2_product_import_staging`),
default **`off`** = zero behaviour change (returns `None` before touching the
extractor, catalog port, stores, or audit). `shadow` = stage + prepare plan,
zero catalog writes. There is no `on`: an unrecognised value raises, because
this phase has no execute path. Kill switch = flag back to `off`.

## Flow

```
IntakeRef (server-issued, opaque)
  -> ExtractionPort        (imports.reader / imports.paste, existing engine)
  -> ExistingCatalogPort   (imports.lookup read-model, tenant-scoped)
  -> stage_workbook()      (imports.validation pure validators, same as
                            Import Center preview/run + staging-only checks)
  -> StagingReport         (ready | skipped | duplicate | missing |
                            conflict | invalid, preview_hash, exceptions)
  -> ShadowPreparer        (immutable L4 Plan for import.session.start,
                            shadow execution record, executes NOTHING)
```

- Ready rows prepare even when other rows are stuck; stuck rows are isolated
  and named in the plan `exceptions` (capped at 50 + remainder count).
- A plan is prepared only when the column mapping is merchant-confirmed, no
  required column is unmapped, at least one row is ready, and opening-stock
  rows have `inventory:write`. Otherwise the report is staged with
  `plan=None` and named reasons — never a plan on a guessed mapping.
- The plan binds the exact ready set via `preview_hash` (scope + read-set)
  and the catalog snapshot digest as `data_version`. Any row/mapping/policy
  change is a different hash and needs fresh approval. L4: explicit approval,
  15m TTL, screen confirm on voice (kernel policy), probe by idempotency key
  against import session/row status.
- File content is untrusted data: cells can never create a plan, change the
  duplicate policy, or widen permissions. Tenant/workspace/user/permissions
  are server-injected; model-supplied copies are refused. Only server-set
  origin `merchant_request` may prepare.
- Tenant fail-closed: missing tenant/user/workspace, wrong skill, or missing
  `products:write` refuses before extraction. Cross-tenant store reads see
  nothing.
- Idempotent + resumable: staging key = tenant + task + step + intake
  fingerprint. Re-preparing returns the stored record (no re-extraction, no
  second plan); same key with different operands is refused. Checkpoint hook
  fires after each persisted stage (`accepted -> validated -> plan_prepared |
  staged`) for the task engine; a failing hook fails closed and resume
  continues from the persisted record.

## Staging-only checks (beyond the engine validators)

- Two different SKUs claiming the same product+colour+size intersection
  (`duplicate_variant_combo`) — the engine only checks the pair without SKU.
- Colour/size longer than the catalog option-value column (127).
- A product this file would create with no valid variant
  (`product_without_variants`); metadata-only updates of existing products
  stay ready.
- Warnings (not blockers): cost above price, variant without colour/size,
  ready variants without images, ignored columns/sheets.
- Customers sheet is refused as out of scope, never silently imported.
  Note: the import service's `KNOWN_SHEETS` currently drops Item Codes at
  session creation; staging validates that sheet, and execute wiring must
  reconcile this before any Item Codes plan can run.

## Coordinator integration hooks (deliberately not done here)

1. Register `build_import_contract()` in `kernel/seed.py` (shared registry —
   not edited by this team) and drop the local staging registry.
2. Wire the runtime call behind the same flag, injecting
   `ReaderExtractionPort`/`PasteExtractionPort` (artifact resolvers own
   storage + authorization) and `LookupCatalogPort` with a tenant-bound
   (RLS) session provider, plus the DB-backed plan/execution stores.
3. Persist `StagingStore` in the DB (tenant-scoped, RLS, unique
   tenant+idempotency key, offboarding manifest entry in the same change).
4. Execute phase (later, separate approval): approve -> start the existing
   import session bound to `preview_hash` -> verify counts/refs read-back.
   Compensation capability `import.session.compensate` is declared in the
   contract, not built.
5. `image_zip` / `photo` extraction ports (intake kinds reserved; unwired
   kinds refuse today).

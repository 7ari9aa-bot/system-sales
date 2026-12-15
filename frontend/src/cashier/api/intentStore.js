/**
 * Cashier entry point for the shared intent store (lib/intentStore.js).
 * The implementation moved to lib/ so non-cashier clients (goods receipts in
 * supplyChainApi) keep the same one-key-per-intention rule without importing
 * the cashier bundle; this re-export keeps every existing import working.
 */
export { createIntentStore, fingerprint, newIntentKey } from "@/lib/intentStore";

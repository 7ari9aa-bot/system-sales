/**
 * Vitest setup: preload both i18n dictionaries.
 *
 * Production loads only the active language dictionary (main.jsx awaits it
 * before first render). Suites render I18nProvider synchronously —
 * renderToStaticMarkup and forceLang="ar" included — so both dictionaries
 * must be in memory before any test file runs, or assertions would see
 * fallback strings instead of the real copy.
 */
import { loadDictionary } from "@/lib/i18n";

await Promise.all([loadDictionary("en"), loadDictionary("ar")]);

if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
}

// @vitest-environment jsdom
/**
 * Live-review round 3: /cashier/returns was fully Arabic in English mode
 * (settings returns was fixed in round 2; the cashier surface was missed).
 * This guard pins:
 *  - the converted returns surface + its shared chrome carry no hardcoded
 *    Arabic UI text (comments, t(key, "arabic fallback") and the named
 *    Arabic halves of lang pairs are the only exceptions);
 *  - those components actually render English under forceLang="en";
 *  - every cashier.* dictionary key exists in both dictionaries with
 *    non-Arabic English;
 *  - a ratchet over the WHOLE cashier: the audit found ~2,100 distinct
 *    hardcoded Arabic strings across products/POS/sales/expenses/
 *    suppliers/labels/shifts/reports/... (see round-3 log). That is a
 *    multi-round translation programme, not one page; the count may
 *    only go DOWN from the baseline, never up.
 */
import React from "react";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ar from "./ar";
import en from "./en";
import ReturnHeaderBar from "@/cashier/components/returns/ReturnHeaderBar";
import ReturnActionsBar from "@/cashier/components/returns/ReturnActionsBar";
import ReturnTotalsBar from "@/cashier/components/returns/ReturnTotalsBar";
import ReturnSettlementBar from "@/cashier/components/returns/ReturnSettlementBar";
import ReturnItemsTable from "@/cashier/components/returns/ReturnItemsTable";
import ReturnOriginalTable from "@/cashier/components/returns/ReturnOriginalTable";
import PendingRefundsPanel from "@/cashier/components/returns/PendingRefundsPanel";
import ReturnLogFilters from "@/cashier/components/returns/ReturnLogFilters";
import ExchangeInvoiceSearch from "@/cashier/components/exchanges/ExchangeInvoiceSearch";
import { GateMessage, ReadOnlyBanner, StartDay } from "@/cashier/components/pos/WorkingSessionGate";

const ARABIC = /[؀-ۿ]/;
const SRC = join(process.cwd(), "src");

/** Arabic outside comments and t(key, "fallback") / _fallback lines. */
function hardcodedArabic(relPath, allow = []) {
  const src = readFileSync(join(SRC, relPath), "utf8");
  const hits = [];
  let inBlock = false;
  src.split("\n").forEach((line, i) => {
    const s = line.trim();
    if (inBlock) {
      if (s.includes("*/")) inBlock = false;
      return;
    }
    if (s.startsWith("/*") && !s.includes("*/")) { inBlock = true; return; }
    if (s.startsWith("//") || s.startsWith("*")) return;
    if (!ARABIC.test(line)) return;
    if (/\bt\("[^"]+",/.test(line) || line.includes("_fallback")) return;
    if (allow.some((re) => re.test(line))) return;
    hits.push(`${relPath}:${i + 1}: ${s.slice(0, 120)}`);
  });
  return hits;
}

const CONVERTED = [
  "cashier/components/returns/ReturnActionsBar.jsx",
  "cashier/components/returns/ReturnTotalsBar.jsx",
  "cashier/components/returns/ReturnReasonSelect.jsx",
  "cashier/components/returns/ReturnSettlementBar.jsx",
  "cashier/components/returns/ReturnHeaderBar.jsx",
  "cashier/components/returns/ReturnLogFilters.jsx",
  "cashier/components/returns/ReturnItemsTable.jsx",
  "cashier/components/returns/ReturnOriginalTable.jsx",
  "cashier/components/returns/returnLogColumns.jsx",
  "cashier/routes/_authed/returns.log.jsx",
  "cashier/components/exchanges/ExchangeInvoiceSearch.jsx",
  "cashier/components/exchanges/QtyStepper.jsx",
  "cashier/components/ui-kit/ConfirmDialog.jsx",
  "cashier/components/ui-kit/FilterPanel.jsx",
  "cashier/components/ui-kit/DataTable.jsx",
];

describe("converted cashier returns surface carries no hardcoded Arabic UI", () => {
  it("returns + shared chrome files are clean", () => {
    const hits = CONVERTED.flatMap((f) => hardcodedArabic(f));
    expect(hits).toEqual([]);
  });

  it("pending refunds + returns page + gate are clean apart from lang-pair Arabic halves", () => {
    // METHOD_LABEL is the Arabic half of the method pair (English comes
    // from cashier.returns.method.*); asInvoice's default is the Arabic
    // fallback the page overrides with t(); GATE_MESSAGES.ar and the
    // till/start-day Arabic strings are the Arabic halves of lang pairs.
    expect(hardcodedArabic("cashier/components/returns/PendingRefundsPanel.jsx", [/METHOD_LABEL =/])).toEqual([]);
    expect(hardcodedArabic("cashier/routes/_authed/returns.index.jsx", [/cashCustomer =/])).toEqual([]);
    expect(
      hardcodedArabic("cashier/components/pos/WorkingSessionGate.jsx", [
        /الدرج الرئيسي/,
        /عُدّ النقدية/,
        /^\s+(needs_setup|forbidden|unauthorized|loadFailed|retry|setupAction):/,
      ]),
    ).toEqual([]);
  });

  it("every cashier.* key exists in both dictionaries, English non-Arabic", () => {
    const arKeys = Object.keys(ar).filter((k) => k.startsWith("cashier."));
    const enKeys = Object.keys(en).filter((k) => k.startsWith("cashier."));
    expect(arKeys.sort()).toEqual(enKeys.sort());
    expect(arKeys.length).toBeGreaterThan(150);
    for (const key of enKeys) expect(en[key], key).not.toMatch(ARABIC);
  });
});

const renderEn = (node) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <I18nProvider forceLang="en">
        <MemoryRouter>{node}</MemoryRouter>
      </I18nProvider>
    </QueryClientProvider>,
  );

const LINE = {
  key: "v1", barcode: "SKU-1", name: "Test Shirt", size: "L", color: "Red",
  returnQty: 1, maxQty: 2, qty: 2, alreadyReturned: 0, unitNet: 100, total: 200,
  condition: "sellable", restock: null,
};

describe("returns surface renders English", () => {
  it("header, actions, totals, settlement, tables, pending, search, filters, gate", () => {
    // Production: the provider syncs data-lang during render; forceLang
    // subtrees do not, so set it the way an English session carries it.
    document.documentElement.setAttribute("data-lang", "en");
    const html = [
      renderEn(<ReturnHeaderBar employee="Owner" />),
      renderEn(<ReturnActionsBar canComplete hasDraft onComplete={() => {}} onCancel={() => {}} />),
      renderEn(<ReturnTotalsBar totals={{ pieces: 1, value: 100 }} />),
      renderEn(
        <ReturnSettlementBar
          value={100} restock onRestockChange={() => {}}
          reasons={["size", "defect"]} reason={null} onReasonChange={() => {}}
          lines={[{ returnQty: 1, condition: "damaged" }]}
        />,
      ),
      renderEn(
        <ReturnItemsTable
          lines={[LINE]} totals={{ pieces: 1, value: 100 }}
          onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} onCondition={() => {}}
        />,
      ),
      renderEn(
        <ReturnOriginalTable
          invoice={{ number: "POS-1" }} lines={[LINE]} totals={{ pieces: 1, value: 100 }}
          onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}}
        />,
      ),
      renderEn(
        <PendingRefundsPanel
          sessionId="s1"
          pending={[{ refund_id: "r1", method: "card", amount: 50, order_number: "POS-1" }]}
        />,
      ),
      renderEn(
        <ExchangeInvoiceSearch
          term="" onTermChange={() => {}} onSubmit={() => {}} error=""
          invoice={null} matches={[]} onPick={() => {}} onClear={() => {}}
          quickPicks={[{ id: "1", number: "POS-1", customerName: "Cash customer", pieces: 2 }]}
        />,
      ),
      renderEn(
        <ReturnLogFilters term="" onTerm={() => {}} from="" onFrom={() => {}} to="" onTo={() => {}} onReset={() => {}} />,
      ),
      renderEn(<ReadOnlyBanner register={{ name: "main till" }} />),
      renderEn(<StartDay register={{ name: "main till" }} onStart={() => {}} pending={false} error="" />),
      renderEn(<GateMessage state={{ status: "needs_setup" }} />),
    ].join("\n");
    expect(html).toContain("Record a return");
    expect(html).toContain("Approve return");
    expect(html).toContain("Return items");
    expect(html).toContain("Original invoice");
    expect(html).toContain("Confirm refund");
    expect(html).toContain("Search for the original invoice");
    expect(html).toContain("Start the day");
    // No Arabic chrome anywhere. (User data in this fixture is English;
    // the currency sign follows the UI language too.)
    expect(html).not.toMatch(ARABIC);
  });
});

/** Distinct hardcoded Arabic strings across the whole cashier, comments
 *  and t() fallbacks excluded — the round-3 audit ratchet. */
function cashierArabicBaseline() {
  const found = new Set();
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) { walk(path); continue; }
      if (!/\.(jsx|js)$/.test(name) || name.includes(".test.")) continue;
      let txt = readFileSync(path, "utf8");
      txt = txt.replace(/\/\/[^\n]*/g, "").replace(/\/\*[\s\S]*?\*\//g, "");
      txt = txt.replace(/\bt\("[^"]+",\s*"(?:[^"\\]|\\.)*"\)/g, "t()");
      // L("key", "fallback") / localize(t, "key", "fallback") are the same
      // dictionary-backed pattern with a prefixed key (activity log).
      txt = txt.replace(/\bL\("[^"]+",\s*"(?:[^"\\]|\\.)*"(?:\s*,\s*\{[^}]*\})?\)/g, "L()");
      txt = txt.replace(/\blocalize\(t,\s*"[^"]+",\s*"(?:[^"\\]|\\.)*"\)/g, "localize()");
      txt = txt.replace(/_fallback:\s*"(?:[^"\\]|\\.)*"/g, "");
      for (const m of txt.matchAll(/["'`]([^"'`\n]*[؀-ۿ][^"'`\n]*)["'`]/g)) found.add(m[1].trim());
      for (const m of txt.matchAll(/>([^<>{}]*[؀-ۿ][^<>{}]*)</g)) found.add(m[1].trim());
    }
  };
  walk(join(SRC, "cashier"));
  found.delete("");
  return found.size;
}

describe("whole-cashier Arabic ratchet (round-3 audit)", () => {
  it("hardcoded Arabic strings never grow past the audited baseline", () => {
    // Baseline measured 2026-12-08 after the returns conversion. Lower
    // it as surfaces are translated; never raise it.
    const BASELINE = 2147; // re-measured 2026-12-24: L()/localize() dictionary fallbacks excluded like t(); ratchet from here
    expect(cashierArabicBaseline()).toBeLessThanOrEqual(BASELINE);
  });
});

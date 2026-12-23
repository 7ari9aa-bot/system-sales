// @vitest-environment jsdom
/**
 * Brand Marketing i18n guard: the surface was Arabic-only with a
 * hardcoded dir="rtl". Every frontend-owned string now carries an
 * Arabic/English pair; this pins that (a) no pair's English side is
 * Arabic, (b) no Arabic UI string is left outside a pair / label map /
 * comment, (c) no hardcoded rtl remains, and (d) the chat actually
 * renders English + LTR under an English provider while staying
 * Arabic by default without one.
 */
import React from "react";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import BrandMarketingChat from "./chat/BrandMarketingChat";
import { errorAr, groupRecents, statusAr, threadTitle } from "./chat/chatModel";
import { ar, channelAr, fmtDay } from "./shared";

const here = path.dirname(fileURLToPath(import.meta.url));
const ARABIC = /[\u0600-\u06FF]/;

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(js|jsx)$/.test(name) && !name.includes(".test.")) out.push(full);
  }
  return out;
}

afterEach(cleanup);

describe("brand marketing i18n", () => {
  it("every bm() pair has Arabic source and non-Arabic English", () => {
    const bad = [];
    let pairs = 0;
    for (const file of walk(here)) {
      const text = readFileSync(file, "utf8");
      for (const m of text.matchAll(/bm\(lang, "((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)"\)/g)) {
        pairs += 1;
        if (!ARABIC.test(m[1]) || ARABIC.test(m[2])) bad.push(`${path.basename(file)}: ${m[0]}`);
      }
    }
    expect(pairs).toBeGreaterThan(300);
    expect(bad).toEqual([]);
  });

  it("no hardcoded rtl and no Arabic UI string outside pairs/maps/comments", () => {
    const offenders = [];
    for (const file of walk(here)) {
      const text = readFileSync(file, "utf8");
      const lines = text.split("\n");
      // Character ranges of bm(lang, …) calls (balanced parens), so
      // multi-line pair copy is not flagged as hardcoded Arabic.
      const bmRanges = [];
      for (const m of text.matchAll(/bm\(lang,/g)) {
        let depth = 0;
        for (let j = m.index + 2; j < text.length; j += 1) {
          if (text[j] === "(") depth += 1;
          else if (text[j] === ")") {
            depth -= 1;
            if (depth === 0) {
              bmRanges.push([m.index, j]);
              break;
            }
          }
        }
      }
      let offset = 0;
      lines.forEach((line, i) => {
        const lineStart = offset;
        offset += line.length + 1;
        const s = line.trim();
        const isComment =
          s.startsWith("//") || s.startsWith("*") || s.startsWith("/*") || s.startsWith("{/*");
        if (!isComment && line.includes('dir="rtl"'))
          offenders.push(`${path.basename(file)}:${i + 1} dir=rtl`);
        if (!ARABIC.test(line)) return;
        if (isComment) return;
        if (bmRanges.some(([a, b]) => lineStart >= a && lineStart <= b)) return;
        if (line.includes("bm(lang,")) return;
        if (/^\w+: "/.test(s) || s.includes("labelAr:")) return; // label maps, EN twins beside them
        if (s.includes("test(message)") || s.includes("test(msg)")) return; // Arabic-detection regex
        offenders.push(`${path.basename(file)}:${i + 1} ${s.slice(0, 100)}`);
      });
    }
    expect(offenders).toEqual([]);
  });

  it("label/date/error helpers follow the language", () => {
    expect(statusAr("in_review", "en")).toBe("Awaiting your review");
    expect(statusAr("in_review")).toBe("بانتظار مراجعتك");
    expect(ar("published", "en")).toBe("Published");
    expect(channelAr("facebook", "en")).toBe("Facebook");
    expect(threadTitle({}, "en")).toBe("Untitled conversation");
    expect(groupRecents([{ id: "1", updated_at: new Date().toISOString() }], new Date(), "en")[0].label).toBe("Today");
    expect(errorAr({ status: 404 }, undefined, "en")).toContain("not activated");
    expect(errorAr({ status: 500, message: "خطأ من الخادم" }, "fallback", "en")).toBe("fallback");
    expect(fmtDay("2026-12-23T10:00:00Z", "en")).not.toMatch(ARABIC);
    expect(fmtDay(null, "en")).toBe("Not set");
  });

  it("chat renders English and LTR under an English provider", async () => {
    const client = {
      listThreads: vi.fn(async () => ({ threads: [], brainConfigured: true, mode: "on" })),
      listMessages: vi.fn(async () => ({ messages: [], hasMore: false })),
    };
    render(
      <I18nProvider forceLang="en">
        <BrandMarketingChat mode="on" client={client} />
      </I18nProvider>,
    );
    const box = await screen.findByTestId("bm-composer-input");
    expect(box.getAttribute("placeholder")).toBe("Write your marketing request…");
    expect(screen.getByTestId("bm-chat").getAttribute("dir")).toBe("ltr");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "New conversation" })).toBeTruthy(),
    );
  });
});

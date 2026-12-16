import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "@/lib/i18n";
import MemorySection, { autoSaveMode, autoSaveValue } from "./MemorySection";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async () => ({ notes: [], enabled: false, max_notes: 50, max_chars: 500 })),
  apiUrl: (path) => `https://api.test${path}`,
}));

const assistant = { id: "a1", kind: "sales_intelligence", name: "مساعد المتجر", version: 3 };

function clientWith(ownerMemory) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["owner-memory"], ownerMemory);
  return client;
}

const html = (agent, ownerMemory) =>
  renderToStaticMarkup(
    <QueryClientProvider client={clientWith(ownerMemory)}>
      <I18nProvider forceLang="ar">
        <MemorySection agent={agent} canSave onSave={vi.fn()} />
      </I18nProvider>
    </QueryClientProvider>,
  );

const tenantOff = { notes: [], enabled: false, max_notes: 50, max_chars: 500 };

describe("auto-save choice (Cost M3) — inherit is a real third state", () => {
  it("treats NULL as inherit, not ON, and shows the tenant's effective value", () => {
    expect(autoSaveMode(null)).toBe("inherit");
    expect(autoSaveMode(undefined)).toBe("inherit");
    expect(autoSaveMode(true)).toBe("on");
    expect(autoSaveMode(false)).toBe("off");
    // Inherit round-trips as NULL, so it stays reachable after a save.
    expect(autoSaveValue("inherit")).toBe(null);
    expect(autoSaveValue("on")).toBe(true);
    expect(autoSaveValue("off")).toBe(false);

    const out = html({ ...assistant, memory_auto_save: null }, tenantOff);
    expect(out).toContain("يتبع إعداد المتجر");
    expect(out).toContain("إعداد المتجر الحالي: متوقف");
    expect(out.match(/aria-checked="true"/g)).toHaveLength(1);
  });

  it("shows ON/OFF as their own states, with no inherit line", () => {
    const out = html({ ...assistant, memory_auto_save: true }, tenantOff);
    expect(out).not.toContain("إعداد المتجر الحالي");
    expect(out).toContain("مفعّل");
  });
});

describe("memory section split (M7) — two save models, two cards", () => {
  it("keeps the auto-save toggle in its own card and the list in another", () => {
    const out = html({ ...assistant, memory_auto_save: true }, tenantOff);
    expect(out).toContain('data-testid="agent-memory-autosave"');
    expect(out).toContain('data-testid="agent-memory"');
    expect(out).toContain("قائمة الذاكرة");
    expect(out).toContain("تُحفظ فوراً");
  });

  it("says memory belongs to the store assistant on the reply-agent tab", () => {
    const out = html({ ...assistant, kind: "customer", memory_auto_save: true }, tenantOff);
    expect(out).toContain("تخص مساعد المتجر فقط");
    expect(out).not.toContain('data-testid="agent-memory-autosave"');
  });
});

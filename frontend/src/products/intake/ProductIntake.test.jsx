import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import ProductIntake from "./ProductIntake";

// الشاشة نفسها بتترسم SSR زي باقي اختبارات المشروع (بيئة الاختبار node، مفيش jsdom).
// التفاعل — الانتقال بين الخطوات، قراءة سطر المقاسات، والتحقق — بيتقاس في intakeDraft.test.js
// على دوال نقية، فالشاشة هنا بتتحرس على الشكل والمسارات اللي بتفتحها.

vi.mock("@/cashier/api/useCatalogWrite", () => ({
  useCreateProduct: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

vi.mock("@/cashier/api/useShopOptions", () => ({
  SHOP_SEASONS_KEY: ["shop-seasons"],
  useShopSeasons: () => ({ seasons: ["صيفي", "شتوي", "ربيعي", "خريفي", "طوال العام"] }),

  useShopOptions: () => ({
    options: { colours: [{ name: "أسود", hex: "#111" }], sizeSets: { clothing: ["S", "M"] } },
  }),
}));

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

vi.mock("@/lib/i18n", () => ({ useI18n: () => ({ lang: "ar" }) }));

function draw() {
  const qc = new QueryClient();
  return renderToStaticMarkup(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <ProductIntake />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("the mobile intake screen", () => {
  it("opens on the name-and-price step with the next action, not the save", () => {
    const html = draw();
    expect(html).toContain('data-testid="product-intake"');
    expect(html).toContain('data-testid="product-intake-step-1"');
    expect(html).toContain('data-testid="product-intake-next"');
    expect(html).not.toContain('data-testid="product-intake-save"');
    // حقول الخطوة الأولى موجودة، والخطوات التانية لسه مش مرسومة
    expect(html).toContain('data-testid="product-intake-name"');
    expect(html).toContain('data-testid="product-intake-price"');
    expect(html).not.toContain('data-testid="product-intake-step-2"');
  });

  it("is built for one thumb: a phone-width column, no desktop table", () => {
    const html = draw();
    expect(html).toContain("max-w-md");
    expect(html).toContain("min-h-[100dvh]");
    // جدول اللون × المقاس بتاع الديسكتوب مالوش مكان على الموبايل.
    expect(html).not.toContain("<table");
    // شريط الحفظ/التالي ثابت تحت الإبهام.
    expect(html).toContain("fixed inset-x-0 bottom-0");
  });

  it("follows the shop language for direction and copy", () => {
    const html = draw();
    expect(html).toContain('dir="rtl"');
    expect(html).toContain("إدخال منتج سريع");
    expect(html).toContain("الاسم والسعر");
  });

  it("shows progress through the three steps", () => {
    const html = draw();
    const bars = html.match(/rounded-full bg-\[var\(--ds-(action|line)\)\]/g) ?? [];
    // ثلاثة أشرطة: واحد مضاء واتنين لسه
    expect(bars.length).toBeGreaterThanOrEqual(3);
  });
});

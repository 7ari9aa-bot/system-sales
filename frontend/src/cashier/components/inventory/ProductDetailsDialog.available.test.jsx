import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

// The dialog is a Radix portal; render its content directly so the markup can be inspected.
vi.mock("@/cashier/components/ui/dialog", () => ({
  Dialog: ({ children }) => <div>{children}</div>,
  DialogContent: ({ children }) => <div>{children}</div>,
  DialogHeader: ({ children }) => <div>{children}</div>,
  DialogTitle: ({ children }) => <h2>{children}</h2>,
  DialogDescription: ({ children }) => <div>{children}</div>,
}));

import ProductDetailsDialog from "./ProductDetailsDialog";

const draw = (product) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ProductDetailsDialog product={product} open onOpenChange={() => {}} />
      </MemoryRouter>
    </QueryClientProvider>,
  );

const product = (variant) => ({
  id: "p1",
  name: "قميص كتان",
  variants: [{ id: "v1", color: "أسود", size: "M", sellPrice: 250, threshold: 2, status: "in", ...variant }],
});

// «الرصيد المتوفر» لازم يكون اللي التل يقدر يبيعه. العمود كان بيطبع on_hand، فمقاس عليه حجز
// لطلب مفتوح كان بيقرا ٥ متاح والكاشير بيرفض يبيع ٢ منهم.
describe("the availability column counts only what can be sold", () => {
  it("prints the sellable number, not the shelf number, and says how many are held", () => {
    const html = draw(product({ stock: 5, reserved: 2, available: 3 }));
    expect(html).toContain(">3<");
    expect(html).toContain("2 محجوز من 5");
  });

  it("says nothing about holds when nothing is held", () => {
    const html = draw(product({ stock: 4, reserved: 0, available: 4 }));
    expect(html).not.toContain("محجوز من");
  });

  it("still reads a row that carries only a shelf number", () => {
    expect(draw(product({ stock: 6 }))).toContain(">6<");
  });
});

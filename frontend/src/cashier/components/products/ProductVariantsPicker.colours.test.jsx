// @vitest-environment jsdom
/**
 * D27 (settings round 2): the backend palette is the single source of
 * colours. Adding a colour in the product form used to PUT the browser's
 * own list over the palette the owner built in settings; the quick
 * swatches were a third hardcoded list with a stale beige (#E8DCB8) the
 * backend had already corrected to #D6C3A5; and the browser kept its own
 * list in localStorage. These tests pin the fix: a new colour is merged
 * one at a time (never a whole-list replace), the old browser list is
 * migrated into the backend once and its key dropped, and the quick
 * swatches come from the backend palette.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProductVariantsPicker from "./ProductVariantsPicker";

vi.setConfig({ testTimeout: 120000 });

const saveShopColours = vi.fn().mockResolvedValue(undefined);

vi.mock("@/cashier/api/useShopOptions", () => ({
  SHOP_OPTIONS_KEY: ["shop-options"],
  useShopOptions: () => ({
    options: {
      colours: [
        { name: "أسود", hex: "#18181B" },
        { name: "بيج", hex: "#D6C3A5" },
        { name: "كحلي", hex: "#1E3A8A" },
      ],
      sizeSets: { clothing: ["S", "M", "L"] },
    },
  }),
}));

vi.mock("@/cashier/api/catalogApi", () => ({
  catalogApi: { saveShopColours: (...args) => saveShopColours(...args) },
}));

const KEY = "fihrist_custom_colors";
const props = {
  colors: [],
  sizes: ["M"],
  presetSizes: ["S", "M", "L"],
  canGenerate: true,
  onToggleColor: () => {},
  onToggleSize: () => {},
  onGenerate: () => {},
};

function draw() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ProductVariantsPicker {...props} />
    </QueryClientProvider>
  );
}

beforeEach(() => {
  saveShopColours.mockClear();
  localStorage.removeItem(KEY);
});

afterEach(() => {
  cleanup();
  localStorage.removeItem(KEY);
});

describe("the backend palette is the single source of colours", () => {
  it("adding a colour merges just that colour, never the whole list", async () => {
    draw();
    fireEvent.click(screen.getByText("إضافة لون مخصص"));
    fireEvent.change(screen.getByPlaceholderText(/مثال: كشمير/), {
      target: { value: "موف هادئ" },
    });
    fireEvent.click(screen.getByText("حفظ واستخدام هذا اللون"));
    await waitFor(() =>
      expect(saveShopColours).toHaveBeenCalledWith([
        { name: "موف هادئ", hex: "#A45A2A" },
      ])
    );
    // One merge call, one colour: the owner's palette is never replaced
    // with whatever this browser happened to hold.
    expect(saveShopColours).toHaveBeenCalledTimes(1);
  });

  it("the old browser list is migrated into the backend once, then dropped", async () => {
    localStorage.setItem(
      KEY,
      JSON.stringify([{ name: "زيتي قديم", hex: "#526343" }])
    );
    draw();
    await waitFor(() =>
      expect(saveShopColours).toHaveBeenCalledWith([
        { name: "زيتي قديم", hex: "#526343" },
      ])
    );
    await waitFor(() => expect(localStorage.getItem(KEY)).toBeNull());
  });

  it("re-adding an existing colour in another spelling selects it, never duplicates it", async () => {
    const onToggleColor = vi.fn();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ProductVariantsPicker {...props} onToggleColor={onToggleColor} />
      </QueryClientProvider>
    );
    fireEvent.click(screen.getByText("إضافة لون مخصص"));
    fireEvent.change(screen.getByPlaceholderText(/مثال: كشمير/), {
      target: { value: "  أسود  " },
    });
    fireEvent.click(screen.getByText("حفظ واستخدام هذا اللون"));
    await waitFor(() => expect(onToggleColor).toHaveBeenCalledWith("أسود"));
    expect(saveShopColours).not.toHaveBeenCalled();
    expect(screen.getAllByText("أسود")).toHaveLength(1);
  });

  it("quick swatches come from the backend palette, stale beige included", () => {
    draw();
    fireEvent.click(screen.getByText("إضافة لون مخصص"));
    const beige = screen.getByTitle("بيج");
    // #D6C3A5 is the backend's beige; the old hardcoded list said #E8DCB8.
    expect(beige.style.backgroundColor).toBe("rgb(214, 195, 165)");
    expect(document.body.innerHTML).not.toContain("232, 220, 184");
  });
});

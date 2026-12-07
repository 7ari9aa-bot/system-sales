// @vitest-environment jsdom
/**
 * G12, W4 phase 2: the third axis is not only generated — a custom
 * combination added by hand must carry a third value too, and the matrix
 * header must state the 500-combination intake cap where the merchant
 * builds the rows. Before this, the "add custom combination" form had no
 * third input at all, so a hand-added row on a three-axis product lost
 * the axis entirely.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import VariantsMatrix from "./VariantsMatrix";

const rows = [
  {
    id: "row-1",
    color: "أسود",
    size: "M",
    third: "32",
    thirdAxis: "الطول",
    sku: "SKU-1",
    barcode: "",
    sellPrice: 450,
    stock: 0,
  },
];

function draw(props = {}) {
  const onAddRow = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <VariantsMatrix
        rows={rows}
        onChange={() => {}}
        onRemoveRow={() => {}}
        onAddRow={onAddRow}
        onGenerate={() => {}}
        onGenerateBarcodes={() => {}}
        defaultSell={450}
        {...props}
      />
    </QueryClientProvider>
  );
  return { onAddRow };
}

afterEach(() => cleanup());

describe("VariantsMatrix third axis", () => {
  it("the custom-combination form offers the third value and passes it through", () => {
    const { onAddRow } = draw({ thirdAxis: "الطول" });
    fireEvent.click(screen.getByText("إضافة تركيبة خاصة"));
    fireEvent.change(screen.getByPlaceholderText("اسم اللون (مثال: كشمير)"), {
      target: { value: "كشمير" },
    });
    fireEvent.change(screen.getByPlaceholderText("المقاس (مثال: سنتين)"), {
      target: { value: "L" },
    });
    fireEvent.change(screen.getByPlaceholderText("قيمة الطول"), { target: { value: "34" } });
    fireEvent.click(screen.getByText("إضافة التركيبة"));
    expect(onAddRow).toHaveBeenCalledWith({ color: "كشمير", size: "L", third: "34" });
  });

  it("without a third axis the form stays colour × size", () => {
    draw();
    fireEvent.click(screen.getByText("إضافة تركيبة خاصة"));
    expect(screen.queryByPlaceholderText(/قيمة/)).toBeNull();
  });

  it("the header states the intake cap beside the live count", () => {
    draw({ thirdAxis: "الطول" });
    expect(screen.getByText(/الحد 500 تركيبة/)).toBeTruthy();
  });
});

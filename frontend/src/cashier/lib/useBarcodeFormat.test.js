import { describe, expect, it } from "vitest";
import { shapeLabelSettings } from "./useBarcodeFormat";

describe("shapeLabelSettings", () => {
  it("reads the shop's saved label size and show-price", () => {
    expect(
      shapeLabelSettings({
        "print.barcode_format": { value: "qr" },
        "print.label_size": { value: "50x30" },
        "print.label_show_price": { value: false },
        "print.label_show_shop": { value: false },
      }),
    ).toEqual({ format: "qr", labelSize: "50x30", showPrice: false, showShop: false });
  });

  it("falls back to what label printing always opened on", () => {
    expect(shapeLabelSettings(null)).toEqual({ format: "auto", labelSize: "38x25", showPrice: true, showShop: true });
    expect(shapeLabelSettings({ "print.label_size": { value: "huge" } }).labelSize).toBe("38x25");
  });
});

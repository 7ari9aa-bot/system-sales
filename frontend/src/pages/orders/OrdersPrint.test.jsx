// @vitest-environment jsdom
import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PrintableSection } from "./OrdersPrint";

// Extracted from Orders.jsx (maintainer ratchet): the print-only section
// renders exactly what the page loaded, honestly labelled as loaded.
describe("orders printable section (extracted)", () => {
  it("renders nothing when no print was asked for", () => {
    const { container } = render(
      <PrintableSection kind={null} isAr stage={{ labelAr: "الكل", labelEn: "All" }} rows={[]} detail={null} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it("prints the loaded queue rows with the loaded-only caveat", () => {
    render(
      <PrintableSection
        kind="queue"
        isAr={false}
        stage={{ labelAr: "الكل", labelEn: "All" }}
        rows={[{ id: "o1", number: "#101", customer_name: "Sara", pieces_count: 2, status: "pending", grand_total: "300", currency: "EGP" }]}
        detail={null}
      />,
    );
    expect(screen.getByText(/Loaded orders shown only \(1\)/)).toBeTruthy();
    expect(screen.getByText("#101")).toBeTruthy();
    expect(screen.getByText("Sara")).toBeTruthy();
  });

  it("prints a COD label with the amount due on delivery", () => {
    render(
      <PrintableSection
        kind="label"
        isAr={false}
        stage={{ labelAr: "الكل", labelEn: "All" }}
        rows={[]}
        detail={{ order: { number: "#102", customer_name: "Mona", customer_phone: "0100", shipping_address: null, grand_total: "500", net_collected: "100", currency: "EGP" } }}
      />,
    );
    expect(screen.getByText(/COD label · #102/)).toBeTruthy();
    expect(screen.getByText(/Due on delivery:/)).toBeTruthy();
  });
});

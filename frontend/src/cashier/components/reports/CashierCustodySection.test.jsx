import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import CashierCustodySection from "./CashierCustodySection";

const rows = [
  {
    cashier_user_id: "u-1", shifts: 5, counted_shifts: 5,
    expected_cash: "10000.00", counted_cash: "9850.00", net_variance: "-150.00",
    shortage_total: "200.00", overage_total: "50.00",
    shifts_with_variance: 2, approved_variances: 1,
  },
  {
    cashier_user_id: null, shifts: 1, counted_shifts: 0,
    expected_cash: "0.00", counted_cash: "0.00", net_variance: "0.00",
    shortage_total: "0.00", overage_total: "0.00",
    shifts_with_variance: 0, approved_variances: 0,
  },
];

describe("cashier custody section", () => {
  it("names cashiers, shows shortage/overage and totals the rows shown", () => {
    const html = renderToStaticMarkup(<CashierCustodySection rows={rows} names={{ "u-1": "سارة" }} />);
    expect(html).toContain("عهدة الكاشير");
    expect(html).toContain("سارة");
    expect(html).toContain("كاشير غير معروف");
    expect(html).toContain("200.00");
    expect(html).toContain("9,850.00");
  });

  it("says so when no shift closed in the period", () => {
    expect(renderToStaticMarkup(<CashierCustodySection rows={[]} />)).toContain("لا ورديات مقفلة");
  });
});

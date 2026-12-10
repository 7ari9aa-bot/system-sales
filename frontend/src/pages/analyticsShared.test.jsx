// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { PeriodBar, customRangeError } from "./analyticsShared";

afterEach(cleanup);

describe("customRangeError", () => {
  const today = "2026-12-10";
  it("accepts a valid past range", () => {
    expect(customRangeError("2026-12-01", "2026-12-10", today)).toBeNull();
  });
  it("rejects incomplete, malformed, reversed, over-long and future ranges", () => {
    expect(customRangeError("", "2026-12-10", today)).toBe("incomplete");
    expect(customRangeError("2026-02-30", "2026-12-10", today)).toBe("invalid");
    expect(customRangeError("2026-12-10", "2026-12-01", today)).toBe("order");
    expect(customRangeError("2025-01-01", "2026-12-10", today)).toBe("tooLong");
    expect(customRangeError("2026-12-01", "2026-12-11", today)).toBe("future");
  });
});

describe("PeriodBar custom validation", () => {
  it("disables apply and explains when the end is before the start", () => {
    render(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <PeriodBar period="custom" custom={{ since: "2026-12-10", until: "2026-12-01" }}
            setPeriod={vi.fn()} data={null} />
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(screen.getByRole("button", { name: "اعرض" }).disabled).toBe(true);
    expect(screen.getByRole("alert").textContent).toContain("قبل تاريخ النهاية");
  });

  it("enables apply for a valid range", () => {
    const setPeriod = vi.fn();
    render(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <PeriodBar period="custom" custom={{ since: "2026-12-01", until: "2026-12-02" }}
            setPeriod={setPeriod} data={null} />
        </I18nProvider>
      </MemoryRouter>,
    );
    const apply = screen.getByRole("button", { name: "اعرض" });
    expect(apply.disabled).toBe(false);
    fireEvent.click(apply);
    expect(setPeriod).toHaveBeenCalledWith("custom", { since: "2026-12-01", until: "2026-12-02" });
  });
});

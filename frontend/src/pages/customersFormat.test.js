import { describe, expect, it } from "vitest";
import { IMPORT_REASONS, customerChannelLabels, customerMetrics, fmtCount, formatArabicDate } from "./customersFormat";
import { channelLabel, formatDate, orderStatusLabel } from "@/components/customers/customerDrawerFormat";

describe("customers formatting helpers (extracted)", () => {
  it("formats counts and dates, dash for missing/invalid", () => {
    expect(fmtCount(12345)).toBe("12,345");
    expect(fmtCount(null)).toBe("0");
    expect(formatArabicDate(null, true)).toBe("—");
    expect(formatArabicDate("not-a-date", false)).toBe("—");
    expect(formatArabicDate("2026-12-25", false)).toContain("2026");
    expect(formatDate(null)).toBe("—");
    expect(formatDate("2026-12-25T10:00:00Z", "en")).toContain("2026");
  });

  it("labels channels/statuses in the merchant language, raw fallback", () => {
    expect(channelLabel("whatsapp", true)).toBe("واتساب");
    expect(channelLabel("whatsapp", false)).toBe("WhatsApp");
    expect(channelLabel("smoke_signal", true)).toBe("smoke_signal");
    expect(orderStatusLabel("confirmed", "ar")).toBe("مؤكّد");
    expect(orderStatusLabel("future_status", "ar")).toBe("future_status");
  });

  it("metrics round lifetime values and stay null until summary lands", () => {
    expect(customerMetrics(null)).toBeNull();
    expect(customerMetrics({
      total: 3, active: 2, blocked: 1, vip: 1,
      total_lifetime_value: "100.6", average_lifetime_value: "x",
    })).toEqual({ total: 3, active: 2, blocked: 1, totalLtv: 101, avgLtv: 0, vips: 1 });
    expect(customerChannelLabels(true).webchat).toBe("شات الموقع");
    expect(customerChannelLabels(false).webchat).toBe("Web chat");
  });

  it("import reasons cover the three server codes in both languages", () => {
    for (const code of ["missing_name", "invalid_contact", "duplicate"]) {
      expect(IMPORT_REASONS[code].ar).toBeTruthy();
      expect(IMPORT_REASONS[code].en).toBeTruthy();
    }
  });
});

// @vitest-environment jsdom
// UX-pass Part 1, findings 3+4+9 (Worker C): plan step information,
// clickable terms/privacy, and the 6-box verification code entry.
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import PlanChoice from "./PlanChoice";
import CodeBoxes from "./CodeBoxes";

afterEach(cleanup);

const PLANS = [
  { code: "starter", name: "Starter", custom_price: false, description_ar: "للمتاجر الناشئة", description_en: "For new stores", features: { max_users: 3, channels: ["whatsapp", "webchat"], ai_agents: 1 }, prices: [{ interval: "month", price: 0, currency: "EGP" }] },
  { code: "pro", name: "Pro", custom_price: false, description_ar: "للمتاجر المتنامية", description_en: "For growing stores", features: { max_users: 15, channels: ["whatsapp", "instagram"], ai_agents: 10 }, prices: [{ interval: "month", price: 1500, currency: "EGP" }] },
  { code: "enterprise", name: "Enterprise", custom_price: true, description_ar: "للعمليات الكبيرة — تسعير مخصص", description_en: "Custom", features: { max_users: null, channels: "*", ai_agents: null }, prices: [{ interval: "month", price: 0, currency: "EGP" }] },
];

describe("PlanChoice (finding 4)", () => {
  it("shows Arabic name, price, limits, description and trial per plan", () => {
    render(<PlanChoice plans={PLANS} status="ready" selected="pro" onSelect={() => {}} locale="ar" country="EG" />);
    expect(screen.getByText(/الاحترافية/)).toBeTruthy();
    expect(screen.getByText(/للمتاجر المتنامية/)).toBeTruthy();
    expect(screen.getAllByText(/ج\.م/).length).toBeGreaterThan(0);
    expect(screen.getByText(/15 مستخدمًا|١٥ مستخدمًا/)).toBeTruthy();
    expect(screen.getAllByText(/تجربة مجانية 14 يوماً|تجربة مجانية ١٤ يوماً/).length).toBeGreaterThan(0);
    // Enterprise: pure Arabic, no mixed "باقة Enterprise ... Starter"
    expect(screen.getByText(/الشركات الكبيرة/)).toBeTruthy();
    expect(screen.getByText(/عبر المبيعات/)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/باقة Enterprise/);
  });
  it("selecting a card reports the plan code", () => {
    const onSelect = vi.fn();
    render(<PlanChoice plans={PLANS} status="ready" selected="starter" onSelect={onSelect} locale="ar" country="EG" />);
    fireEvent.click(screen.getByRole("radio", { name: /الاحترافية/ }));
    expect(onSelect).toHaveBeenCalledWith("pro");
  });
  it("loading/error never blocks signup or invents a price", () => {
    const onRetry = vi.fn();
    render(<PlanChoice plans={null} status="error" selected="starter" onSelect={() => {}} locale="ar" country="EG" onRetry={onRetry} />);
    expect(screen.getAllByRole("radio").length).toBe(5);
    expect(document.body.textContent).not.toMatch(/ج\.م/);
    fireEvent.click(screen.getByRole("button", { name: /حاول مرة أخرى/ }));
    expect(onRetry).toHaveBeenCalled();
  });
});

describe("CodeBoxes (finding 9)", () => {
  const boxes = () => screen.getAllByLabelText(/الرقم \d من 6/);
  it("renders 6 boxes, auto-advances, and reports the joined code", () => {
    const onChange = vi.fn();
    const { rerender } = render(<CodeBoxes value="" onChange={onChange} locale="ar" />);
    expect(boxes()).toHaveLength(6);
    fireEvent.change(boxes()[0], { target: { value: "1" } });
    expect(onChange).toHaveBeenCalledWith("1");
    expect(document.activeElement).toBe(boxes()[1]);
    rerender(<CodeBoxes value="1" onChange={onChange} locale="ar" />);
    fireEvent.change(boxes()[1], { target: { value: "2" } });
    expect(onChange).toHaveBeenCalledWith("12");
  });
  it("paste of the whole code fills every box", () => {
    const onChange = vi.fn();
    render(<CodeBoxes value="" onChange={onChange} locale="ar" />);
    fireEvent.paste(boxes()[0], { clipboardData: { getData: () => "123 456" } });
    expect(onChange).toHaveBeenCalledWith("123456");
  });
  it("autofill into the first box (6 digits at once) distributes", () => {
    const onChange = vi.fn();
    render(<CodeBoxes value="" onChange={onChange} locale="ar" />);
    fireEvent.change(boxes()[0], { target: { value: "654321" } });
    expect(onChange).toHaveBeenCalledWith("654321");
  });
  it("backspace on an empty box steps back and clears the previous digit", () => {
    const onChange = vi.fn();
    render(<CodeBoxes value="12" onChange={onChange} locale="ar" />);
    boxes()[2].focus();
    fireEvent.keyDown(boxes()[2], { key: "Backspace" });
    expect(onChange).toHaveBeenCalledWith("1");
    expect(document.activeElement).toBe(boxes()[1]);
  });
  it("non-digits are ignored", () => {
    const onChange = vi.fn();
    render(<CodeBoxes value="" onChange={onChange} locale="ar" />);
    fireEvent.change(boxes()[0], { target: { value: "a" } });
    expect(onChange).not.toHaveBeenCalledWith(expect.stringContaining("a"));
  });
});

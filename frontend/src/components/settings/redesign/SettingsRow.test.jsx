/**
 * Dense-row primitives — failing-first.
 *
 * Research §2 row grammar: label left, current value in grey on the right + chevron for a
 * drill-in, toggle inline for a boolean, one helper line only where ambiguous; rows
 * compact 48px rows, hairlines between rows, full content width. NO cards, NO
 * one-card-per-setting. Save rules (§3.5): autosave toggles show a quiet "✓ تم الحفظ";
 * explicit save bar only for receipt/tax + cashier PIN changes.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import {
  SettingsGroup,
  SettingsRow,
  SettingsToggleRow,
  SettingsSavedPill,
  SettingsSaveBar,
} from "./SettingsRow";

const render = (node) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <MemoryRouter>{node}</MemoryRouter>
    </I18nProvider>,
  );

describe("SettingsGroup", () => {
  test("renders the section header and a hairline-separated group, not a card per setting", () => {
    const html = render(
      <SettingsGroup title="بيانات المحل">
        <SettingsRow label="اسم المحل" value="بوتيك النور" />
      </SettingsGroup>,
    );
    expect(html).toContain("بيانات المحل");
    expect(html).toContain("اسم المحل");
    expect(html).toContain("بوتيك النور");
    expect(html).not.toMatch(/card/i);
  });
});

describe("SettingsRow", () => {
  test("drill-in row: label left, grey value right, chevron", () => {
    const html = render(
      <SettingsRow label="العملة" value="جنيه مصري" helper="تتحدد من بلد المحل" onClick={() => {}} />,
    );
    expect(html).toContain("العملة");
    expect(html).toContain("جنيه مصري");
    expect(html).toContain("تتحدد من بلد المحل");
    expect(html).toContain("<button");
    // A chevron, not text decoration: an svg marks the drill-in.
    expect(html).toContain("<svg");
  });

  test("a row with a control renders the control, not a value + chevron", () => {
    const html = render(
      <SettingsRow label="اسم المحل">
        <input defaultValue="بوتيك النور" aria-label="اسم المحل" />
      </SettingsRow>,
    );
    expect(html).toContain("بوتيك النور");
    expect(html).not.toContain("<svg");
  });

  test("rows are compact but tall enough for a finger at the till (min-height 48px class)", () => {
    const html = render(<SettingsRow label="اسم المحل" value="بوتيك النور" />);
    expect(html).toMatch(/min-h-\[48px\]|rs-row/);
  });
});

describe("SettingsToggleRow", () => {
  test("renders label + helper + an inline switch in the checked state", () => {
    const html = render(
      <SettingsToggleRow
        label="السعر المعروض شامل الضريبة؟"
        helper="السعر اللي العميل شايفه هو اللي هيدفعه."
        checked
        onChange={() => {}}
      />,
    );
    expect(html).toContain("السعر المعروض شامل الضريبة؟");
    expect(html).toContain("السعر اللي العميل شايفه هو اللي هيدفعه.");
    expect(html).toContain('type="checkbox"');
    expect(html).toContain("checked");
  });

  test("a disabled toggle renders disabled, never a dead-looking switch", () => {
    const html = render(
      <SettingsToggleRow label="خيار مقفول" checked={false} onChange={() => {}} disabled />,
    );
    expect(html).toContain("disabled");
  });
});

describe("SettingsSavedPill", () => {
  test("shows the quiet saved confirmation only when visible", () => {
    expect(render(<SettingsSavedPill visible />)).toContain("تم الحفظ");
    expect(render(<SettingsSavedPill visible={false} />)).not.toContain("تم الحفظ");
  });
});

describe("SettingsSaveBar", () => {
  test("explicit-save bar: message + save + discard, hidden until there are changes", () => {
    const onSave = vi.fn();
    const onDiscard = vi.fn();
    const html = render(
      <SettingsSaveBar visible message="عندك تغييرات لم تُحفظ." onSave={onSave} onDiscard={onDiscard} />,
    );
    expect(html).toContain("عندك تغييرات لم تُحفظ.");
    expect(html).toContain("حفظ التغييرات");
    expect(html).toContain("تجاهل");
    expect(render(<SettingsSaveBar visible={false} onSave={onSave} onDiscard={onDiscard} />)).not.toContain(
      "حفظ التغييرات",
    );
  });
});

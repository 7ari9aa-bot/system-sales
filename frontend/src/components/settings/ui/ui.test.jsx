/**
 * The settings design system, failing-first:
 * - raw server codes never reach the screen verbatim (humanize);
 * - money is grouped with a space before its currency (formatMoney);
 * - dates render in the UI language (formatDay);
 * - every manifest section maps to exactly one scope (scopeForSection/Path);
 * - the primitives render their variants and disabled states.
 *
 * Rendered with renderToStaticMarkup (node env, like the other settings
 * tests); Arabic assertions use I18nProvider forceLang="ar".
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { humanizeValue, formatMoney, formatDay } from "./humanize";
import { ScopeBadge, scopeForSection, scopeForPath } from "./ScopeBadge";
import SettingsButton from "./SettingsButton";
import SettingsCard from "./SettingsCard";
import Field from "./SettingsField";
import SettingsToggle from "./SettingsToggle";
import { SettingsTextInput, SettingsSelect } from "./SettingsInputs";
import EmptyState from "./SettingsEmptyState";
import SettingsNotice from "./SettingsNotice";
import SaveBar from "./SettingsSaveBar";

const render = (node, lang) =>
  renderToStaticMarkup(<I18nProvider forceLang={lang}>{node}</I18nProvider>);

describe("humanizeValue", () => {
  test("turns server codes into readable labels", () => {
    expect(humanizeValue("ai_agents")).toBe("AI Agents");
    expect(humanizeValue("past_due")).toBe("Past Due");
    expect(humanizeValue("done")).toBe("Done");
    expect(humanizeValue("retail")).toBe("Retail");
    expect(humanizeValue("apparel")).toBe("Apparel");
    expect(humanizeValue("sales_intelligence")).toBe("Sales Intelligence");
    expect(humanizeValue("business.vertical")).toBe("Business.vertical");
  });

  test("booleans read as words, in both languages", () => {
    expect(humanizeValue(true)).toBe("Yes");
    expect(humanizeValue(false)).toBe("No");
    expect(humanizeValue(true, true)).toBe("نعم");
    expect(humanizeValue(false, true)).toBe("لا");
    expect(humanizeValue("true")).toBe("Yes");
  });

  test("nothing renders as an em dash, numbers as themselves", () => {
    expect(humanizeValue(null)).toBe("—");
    expect(humanizeValue(undefined)).toBe("—");
    expect(humanizeValue("")).toBe("—");
    expect(humanizeValue(0)).toBe("0");
    expect(humanizeValue(1)).toBe("1");
  });
});

describe("formatMoney", () => {
  test("groups the digits and puts a space before the currency", () => {
    expect(formatMoney("1200.00", "EGP")).toBe("1,200.00 EGP");
    expect(formatMoney(124820, "EGP")).toBe("124,820 EGP");
    expect(formatMoney("450", "EGP")).toBe("450 EGP");
  });

  test("Arabic money uses the Arabic currency name, bidi-isolated (never 0.00 EGP)", () => {
    const ar = formatMoney("590.00", "EGP", "ar");
    expect(ar).toContain("ج.م.");
    expect(ar).not.toContain("EGP");
    expect(ar.startsWith("\u2066")).toBe(true);
    expect(ar.endsWith("\u2069")).toBe(true);
  });

  test("without a currency it only groups", () => {
    expect(formatMoney(124820)).toBe("124,820");
  });
});

describe("formatDay", () => {
  test("renders the day in the UI language, not the market locale", () => {
    expect(formatDay("2026-12-06T10:00:00Z", "en")).toBe("6 Dec 2026");
    const ar = formatDay("2026-12-06T10:00:00Z", "ar");
    expect(ar).toContain("2026");
    expect(ar).not.toContain("Dec");
    // Bidi isolate + logical order day-month-year: never «2026 ديسمبر 19».
    expect(ar.startsWith("\u2066")).toBe(true);
    expect(ar.indexOf("6")).toBeLessThan(ar.indexOf("ديسمبر"));
    expect(ar.indexOf("ديسمبر")).toBeLessThan(ar.indexOf("2026"));
  });

  test("an empty date is a dash, never a throw", () => {
    expect(formatDay(null)).toBe("—");
    expect(formatDay("")).toBe("—");
  });
});

describe("scope mapping (map §4.1)", () => {
  test("personal is section 01 only", () => {
    expect(scopeForSection("profile")).toBe("personal");
  });

  test("workspace owns the org/billing boundary", () => {
    for (const slug of ["workspace", "team", "channels", "billing"]) {
      expect(scopeForSection(slug), slug).toBe("workspace");
    }
  });

  test("everything operational is the store", () => {
    for (const slug of ["store", "locations", "einvoice", "pos"]) {
      expect(scopeForSection(slug), slug).toBe("store");
    }
  });

  test("an unknown section has no scope, never a wrong one", () => {
    expect(scopeForSection("nope")).toBeNull();
    expect(scopeForSection(null)).toBeNull();
  });

  test("scopeForPath follows the route, including unlisted screens", () => {
    expect(scopeForPath("/settings")).toBe("personal");
    expect(scopeForPath("/settings/notifications")).toBe("personal");
    expect(scopeForPath("/settings/preferences")).toBeNull();
    expect(scopeForPath("/settings/workspace/data")).toBe("workspace");
    expect(scopeForPath("/settings/billing/current-plan")).toBe("workspace");
    expect(scopeForPath("/settings/store/brand-identity")).toBe("store");
    expect(scopeForPath("/settings/agents")).toBe("store");
    expect(scopeForPath("/settings/all")).toBeNull();
    expect(scopeForPath("/settings/nope")).toBeNull();
  });
});

describe("ScopeBadge", () => {
  test("shows the scope in both languages", () => {
    expect(render(<ScopeBadge scope="store" />)).toContain("Store");
    expect(render(<ScopeBadge scope="store" />, "ar")).toContain("المتجر");
    expect(render(<ScopeBadge scope="workspace" />, "ar")).toContain("مساحة العمل");
    expect(render(<ScopeBadge scope="personal" />)).toContain("Personal");
  });

  test("carries the scope as data, and nothing when there is none", () => {
    expect(render(<ScopeBadge scope="workspace" />)).toContain('data-scope="workspace"');
    expect(render(<ScopeBadge scope={null} />)).toBe("");
  });
});

describe("SettingsButton", () => {
  test("renders every variant with its label", () => {
    for (const variant of ["primary", "secondary", "danger", "ghost"]) {
      expect(render(<SettingsButton variant={variant}>Go</SettingsButton>)).toContain("Go");
    }
  });

  test("a disabled button is disabled in the markup, not just dimmed", () => {
    const html = render(
      <SettingsButton disabled>
        Save
      </SettingsButton>
    );
    expect(html).toContain("disabled");
  });
});

describe("SettingsCard", () => {
  test("renders header, body and footer", () => {
    const html = render(
      <SettingsCard title="Plan" desc="What you pay" footer="Billed monthly">
        <p>Body</p>
      </SettingsCard>
    );
    expect(html).toContain("Plan");
    expect(html).toContain("What you pay");
    expect(html).toContain("Body");
    expect(html).toContain("Billed monthly");
  });
});

describe("Field", () => {
  test("label, hint and error each have their place", () => {
    const html = render(
      <Field label="Name" hint="Shown to customers" error="">
        <input />
      </Field>
    );
    expect(html).toContain("Name");
    expect(html).toContain("Shown to customers");
    const err = render(
      <Field label="Name" error="Required">
        <input />
      </Field>
    );
    expect(err).toContain("Required");
    expect(err).toContain('role="alert"');
    expect(err).not.toContain("Shown to customers");
  });

  test("htmlFor links the label to its control", () => {
    const html = render(
      <Field label="Email" htmlFor="email">
        <input id="email" />
      </Field>
    );
    expect(html).toContain('for="email"');
  });
});

describe("SettingsToggle", () => {
  test("renders its label and a checked switch", () => {
    const html = render(
      <SettingsToggle label="Auto-renew" hint="Renews at period end" checked onCheckedChange={() => {}} />
    );
    expect(html).toContain("Auto-renew");
    expect(html).toContain("Renews at period end");
    expect(html).toContain("checked");
  });

  test("a disabled toggle is disabled in the markup", () => {
    const html = render(<SettingsToggle label="X" checked={false} disabled onCheckedChange={() => {}} />);
    expect(html).toContain("disabled");
  });
});

describe("SettingsInputs", () => {
  test("a text input renders at its pinned width", () => {
    const html = render(<SettingsTextInput aria-label="Name" value="" onChange={() => {}} />);
    expect(html).toContain("w-[260px]");
  });

  test("a select renders its trigger and placeholder without crashing", () => {
    const html = render(
      <SettingsSelect
        value=""
        onValueChange={() => {}}
        options={["retail", "apparel"]}
        placeholder="Choose…"
      />
    );
    expect(html).toContain("Choose…");
  });

  test("a select carries its testid on the trigger", () => {
    const html = render(
      <SettingsSelect value="retail" onValueChange={() => {}} options={["retail"]} testId="pick-one" />
    );
    expect(html).toContain('data-testid="pick-one"');
  });
});

describe("EmptyState", () => {
  test("title and description, no bare 'nothing here'", () => {
    const html = render(<EmptyState title="Nothing yet" desc="Records appear here once created." />);
    expect(html).toContain("Nothing yet");
    expect(html).toContain("Records appear here once created.");
  });
});

describe("SaveBar", () => {
  test("hidden while the page is clean", () => {
    expect(
      render(<SaveBar visible={false} hasDirectChanges onSave={() => {}} />)
    ).toBe("");
  });

  test("dirty shows Reset, Preview and Save", () => {
    const html = render(
      <SaveBar
        visible
        dirty
        hasDirectChanges
        onReset={() => {}}
        onPreview={() => {}}
        onSave={() => {}}
      />
    );
    expect(html).toContain("settings-save-bar");
    expect(html).toContain("You have unsaved changes");
    expect(html).toContain("Reset");
    expect(html).toContain("Preview");
    expect(html).toContain("Save");
  });

  test("clean but approval-gated shows the request button and no unsaved claim", () => {
    const html = render(
      <SaveBar visible dirty={false} hasApprovalChanges hasDirectChanges={false} onRequestChange={() => {}} />
    );
    expect(html).toContain("settings-save-bar");
    expect(html).not.toContain("You have unsaved changes");
    expect(html).not.toContain(">Save<");
    expect(html).toContain("Request change");
  });

  test("no direct changes means no Save button — approval-only pages ask instead", () => {
    const html = render(
      <SaveBar visible hasApprovalChanges hasDirectChanges={false} onRequestChange={() => {}} />
    );
    expect(html).not.toContain(">Save<");
    expect(html).toContain("Request change");
  });

  test("Arabic copy when the UI is Arabic", () => {
    const html = render(
      <SaveBar visible dirty hasDirectChanges onSave={() => {}} />,
      "ar"
    );
    expect(html).toContain("لديك تغييرات غير محفوظة");
    expect(html).toContain("حفظ");
  });
});

describe("SettingsNotice", () => {
  test("every tone renders its message with the right role", () => {
    for (const tone of ["error", "success", "info", "warning"]) {
      const html = render(<SettingsNotice tone={tone}>Heads up</SettingsNotice>);
      expect(html).toContain("Heads up");
    }
    expect(render(<SettingsNotice tone="error">Bad</SettingsNotice>)).toContain('role="alert"');
    expect(render(<SettingsNotice tone="success">Good</SettingsNotice>)).toContain('role="status"');
  });

  test("nothing renders when there is nothing to say", () => {
    expect(render(<SettingsNotice tone="error">{""}</SettingsNotice>)).toBe("");
    expect(render(<SettingsNotice tone="error">{null}</SettingsNotice>)).toBe("");
  });
});

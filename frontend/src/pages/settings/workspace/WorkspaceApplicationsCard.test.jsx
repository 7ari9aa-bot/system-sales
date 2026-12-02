/**
 * «التطبيقات في هذا النشاط»: الحكم وسببه، مش قائمة من عندنا.
 *
 * اللي بيتحرس عليه هنا هو اللي بيبان للمستخدم: تطبيق البوابة فاتحاه بيظهر
 * «متاح»، وتطبيق مقفول بيظهر سببه بالعربي/الإنجليزي، وسبب جديد على الواجهة
 * بيظهر بكوده بدل ما يتألّف له وصف، والتفصيل اللي في السبب (زي اسم القطاع)
 * بيوصل للنص. الاختبارات دي هي إثبات «الصفوف بتظهر لما البوابة مفتوحة» من غير
 * ما نحتاج جلسة حقيقية في متصفح.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { ApplicationList, reasonLabel, splitReason } from "./WorkspaceApplicationsCard";

const en = {
  "workspace.apps.allowed": "Available",
  "workspace.apps.empty": "No applications in this release.",
  "workspace.apps.reason.not_entitled": "Not included in your subscription",
  "workspace.apps.reason.not_installed": "In your subscription, not installed in this business",
  "workspace.apps.reason.installation_setup_required": "Setup is not finished",
  "workspace.apps.reason.industry_not_supported": "Not available for the {detail} sector",
  "workspace.apps.reason.dependency_inactive": "Needs {detail} to be running",
  "workspace.apps.reason.allowed_unprovisioned": "Available — this business has not finished setup",
};

/** نفس دالة الترجمة بتاعة التطبيق: قاموس، ومفتاح ناقص يرجّع الـfallback. */
function translator(dict) {
  return (key, varsOrFallback) => {
    let text = dict[key];
    if (text == null) {
      text = typeof varsOrFallback === "string" ? varsOrFallback : key;
    }
    if (varsOrFallback && typeof varsOrFallback === "object") {
      text = text.replace(/\{(\w+)\}/g, (_, name) =>
        varsOrFallback[name] != null ? String(varsOrFallback[name]) : `{${name}}`
      );
    }
    return text;
  };
}

const render = (applications, { lang = "en", dict = en } = {}) =>
  renderToStaticMarkup(
    <I18nProvider>
      <ApplicationList applications={applications} lang={lang} t={translator(dict)} />
    </I18nProvider>
  );

const APPAREL = { key: "apparel", title_ar: "تطبيق الملابس", title_en: "Apparel", category: "retail" };
const LEDGER = { key: "ledger", title_ar: "دفتر الحسابات", title_en: "Ledger", category: "finance" };

describe("ApplicationList", () => {
  test("an open gate lists every application as available", () => {
    const html = render([
      { ...APPAREL, allowed: true, reason: "allowed" },
      { ...LEDGER, allowed: true, reason: "allowed_unprovisioned" },
    ]);
    expect(html).toContain("Apparel");
    expect(html).toContain("Ledger");
    // صفّين، والاتنين متاحين — مفيش قفل على واحد البوابة فاتحاه
    expect(html.match(/Available/g)).toHaveLength(2);
    expect(html).not.toContain("Not included in your subscription");
  });

  test("a closed gate says why, in the language of the screen", () => {
    const html = render([
      { ...APPAREL, allowed: false, reason: "not_entitled" },
      { ...LEDGER, allowed: false, reason: "not_installed" },
    ]);
    expect(html).toContain("Not included in your subscription");
    expect(html).toContain("In your subscription, not installed in this business");
    expect(html).not.toContain(">Available<");
  });

  test("the Arabic titles are used when the screen is Arabic", () => {
    const html = render([{ ...APPAREL, allowed: true, reason: "allowed" }], {
      lang: "ar",
      dict: { "workspace.apps.allowed": "متاح" },
    });
    expect(html).toContain("تطبيق الملابس");
    expect(html).toContain("متاح");
    expect(html).not.toContain("Apparel");
  });

  test("an unknown reason is shown as its code, never invented", () => {
    const html = render([{ ...APPAREL, allowed: false, reason: "brand_new_gate" }]);
    expect(html).toContain("brand_new_gate");
    expect(html).not.toContain("Not included in your subscription");
  });

  test("an empty release says so instead of an empty card", () => {
    expect(render([])).toContain("No applications in this release.");
  });
});

describe("reasonLabel", () => {
  test("a reason with a detail passes it into the sentence", () => {
    expect(reasonLabel("industry_not_supported:restaurants", translator(en))).toBe(
      "Not available for the restaurants sector"
    );
    expect(reasonLabel("dependency_inactive:apparel", translator(en))).toBe(
      "Needs apparel to be running"
    );
  });

  test("a detail on an unknown reason keeps both parts visible", () => {
    expect(reasonLabel("weird_gate:detail", translator(en))).toBe("weird_gate (detail)");
  });

  test("no reason means no label, not a stray dash", () => {
    expect(reasonLabel("", translator(en))).toBe("");
    expect(reasonLabel(null, translator(en))).toBe("");
  });

  test("splitReason keeps a colon inside the detail", () => {
    expect(splitReason("dependency_inactive:a:b")).toEqual({
      code: "dependency_inactive",
      detail: "a:b",
    });
  });
});

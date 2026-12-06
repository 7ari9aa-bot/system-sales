/**
 * Enum options show labels, not stored codes.
 *
 * The business-profile page showed "done" / "retail" / "apparel" in its dropdowns —
 * the registry stores codes and the field rendered the code itself. The labels live
 * in the i18n dicts under `settings.enum.<key>.<value>`; this pins both the mapping
 * and that every value the registry can return on that page has a label in both
 * languages.
 */
import { describe, expect, test } from "vitest";
import ar from "@/lib/i18n/ar";
import en from "@/lib/i18n/en";
import { enumOptionLabel, isValidHexColor } from "./SettingField";

// The dictionary-backed translator, like the app's `t` with a plain-string fallback —
// strict to one dictionary, so a missing Arabic label cannot hide behind English.
const tFor = (dict) => (key, fallback) => dict[key] ?? fallback;

// The enum keys on the business-profile page, with the values the registry allows
// for each (registry.py: business.type / business.vertical / business.setup_state /
// organization.default_language).
const ENUMS = {
  "business.type": ["retail", "fnb", "services", "wholesale"],
  "business.vertical": ["general", "apparel", "pharmacy", "restaurant"],
  "business.setup_state": ["done", "not_started", "skipped"],
  "organization.default_language": ["ar", "en"],
};

describe("enumOptionLabel", () => {
  test("every allowed value has an Arabic label that is not the raw code", () => {
    for (const [key, values] of Object.entries(ENUMS)) {
      for (const value of values) {
        const label = enumOptionLabel({ key }, value, tFor(ar));
        expect(label, `ar label for ${key}=${value}`).toBeTruthy();
        expect(label).not.toBe(value);
      }
    }
  });

  test("every allowed value has an English label that is not the raw code", () => {
    for (const [key, values] of Object.entries(ENUMS)) {
      for (const value of values) {
        const label = enumOptionLabel({ key }, value, tFor(en));
        expect(label, `en label for ${key}=${value}`).toBeTruthy();
        expect(label).not.toBe(value);
      }
    }
  });

  test("the reported raw values now read as Arabic", () => {
    const t = tFor(ar);
    expect(enumOptionLabel({ key: "business.setup_state" }, "done", t)).toBe("تم");
    expect(enumOptionLabel({ key: "business.type" }, "retail", t)).toBe("تجزئة");
    expect(enumOptionLabel({ key: "business.vertical" }, "apparel", t)).toBe("ملابس");
  });

  test("a value with no label yet falls back to the code itself, never blank", () => {
    const t = tFor(ar);
    expect(enumOptionLabel({ key: "business.type" }, "teleport", t)).toBe("teleport");
    expect(enumOptionLabel({ key: "business.type" }, "", t)).toBe("");
    expect(enumOptionLabel({ key: "business.type" }, null, t)).toBe("");
  });
});

describe("isValidHexColor", () => {
  test("empty means no custom colour, a full HEX is valid, anything else is not", () => {
    expect(isValidHexColor("")).toBe(true);
    expect(isValidHexColor("#2563EB")).toBe(true);
    expect(isValidHexColor("#25")).toBe(false);
    expect(isValidHexColor("red")).toBe(false);
    expect(isValidHexColor("#GGGGGG")).toBe(false);
  });
});

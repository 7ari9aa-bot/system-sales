import { describe, expect, it } from "vitest";
import { avatarColor, initialsOf } from "./accountAvatar";

describe("initialsOf", () => {
  it("takes the first two name parts", () => {
    expect(initialsOf({ full_name: "Hamed Adel", email: "h@example.com" })).toBe("HA");
  });

  it("falls back to the email local part when no name is stored", () => {
    expect(initialsOf({ full_name: "   ", email: "7amedadel7@gmail.com" })).toBe("7A");
    expect(initialsOf({ email: "sally.m@x.com" })).toBe("SM");
  });

  it("never returns an empty string — an avatar with nothing in it reads as broken", () => {
    expect(initialsOf({})).toBe("؟");
    expect(initialsOf(null)).toBe("؟");
  });

  it("takes the first two letters of a one-part name", () => {
    expect(initialsOf({ full_name: "مريم" })).toBe("مر");
    expect(initialsOf({ full_name: "Hamed" })).toBe("HA");
  });
});

describe("initialsOf with a brand name", () => {
  it("derives the initial from the brand name, not the email or the person's name", () => {
    // The avatar belongs to the STORE: "متجر اختبار لونا" starts with "م",
    // where the old derivation from the person ("لونا اختبار") or the email
    // local part gave "ل"/"لا"/"LF" instead.
    expect(
      initialsOf(
        { full_name: "لونا اختبار", email: "luna.fihrist.test.20261206@example.com" },
        "متجر اختبار لونا",
      ),
    ).toBe("م");
    expect(initialsOf({ full_name: "Hamed Adel", email: "h@example.com" }, "Funny Baby")).toBe(
      "F",
    );
  });

  it("falls back to the person's name, then the email, when there is no brand name", () => {
    expect(initialsOf({ full_name: "Hamed Adel", email: "h@example.com" })).toBe("HA");
    expect(initialsOf({ email: "sally.m@x.com" })).toBe("SM");
    expect(initialsOf({})).toBe("؟");
  });
});

describe("avatarColor", () => {
  it("is stable for the same seed", () => {
    expect(avatarColor("h@example.com")).toBe(avatarColor("h@example.com"));
  });

  it("stays inside the readable palette", () => {
    for (const seed of ["a@x.com", "b@x.com", "7amedadel7@gmail.com", "", "—"]) {
      expect(avatarColor(seed)).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it("separates different accounts instead of painting everyone the same", () => {
    const colors = new Set(
      ["a@x.com", "b@x.com", "c@x.com", "d@x.com", "e@x.com", "f@x.com", "g@x.com", "h@x.com"].map(
        avatarColor,
      ),
    );
    expect(colors.size).toBeGreaterThan(1);
  });

  it("ignores case so the same address never gets two colors", () => {
    expect(avatarColor("H@Example.com")).toBe(avatarColor("h@example.com"));
  });
});

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { cn } from "@/cashier/lib/utils";
import { buttonVariants } from "@/cashier/components/ui/button";
import { gateMessage, gateView, setupAction, startButtonLook, startDayParts, tillLabel } from "./WorkingSessionGate";

describe("gateMessage", () => {
  it.each([
    ["needs_setup", "لم يتم تجهيز الكاشير"],
    ["forbidden", "ليست لديك صلاحية"],
    ["unauthorized", "انتهت الجلسة"],
  ])("%s", (status, text) => expect(gateMessage({ status })).toContain(text));

  it("an error shows plain words, never the raw server string", () => {
    expect(gateMessage({ status: "error", message: "boom" })).toContain("تعذّر تحميل الكاشير");
    expect(gateMessage({ status: "error", message: "boom" })).not.toContain("boom");
    expect(gateMessage({ status: "error" })).toContain("تعذّر تحميل الكاشير");
    expect(gateMessage(undefined)).toContain("تعذّر تحميل الكاشير");
  });
});

describe("the start-of-day gate", () => {
  it("exports the opening-balance screen the sales, returns and exchange screens depend on", async () => {
    const mod = await import("./WorkingSessionGate");
    expect(typeof mod.StartDay).toBe("function");
    expect(typeof mod.default).toBe("function");
  });

  it("offers the read-only logs from the start-day card, so reading never needs a shift", () => {
    const src = readFileSync(new URL("./WorkingSessionGate.jsx", import.meta.url), "utf8");
    expect(src).toContain('to="/cashier/sales"');
    expect(src).toContain('to="/cashier/returns/log"');
    expect(src).toContain('to="/cashier/exchanges/log"');
  });
});

describe("read-only mode: history without an open drawer", () => {
  it("the gate renders its children with a null session when the day has not started", () => {
    const src = readFileSync(new URL("./WorkingSessionGate.jsx", import.meta.url), "utf8");
    expect(src).toContain("allowReadOnly");
    expect(src).toContain('children({ session: null, register: state.register })');
    expect(src).toContain("ReadOnlyBanner");
    expect(src).toContain('data-testid="read-only-banner"');
  });

  it("the returns screen opts into read-only mode and keeps completion behind an open shift", () => {
    const src = readFileSync(new URL("../../routes/_authed/returns.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("<WorkingSessionGate allowReadOnly>");
    expect(src).toContain("useReturnableSales(session?.id)");
    expect(src).toContain("useReturnPolicy(session?.id)");
    expect(src).toContain("!!session");
    expect(src).toContain("if (!canComplete || busy || !session) return;");
    expect(src).toContain("readOnly={!session}");
  });

  it("the exchanges screen opts into read-only mode too, with the same guards", () => {
    const src = readFileSync(new URL("../../routes/_authed/exchanges.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("<WorkingSessionGate allowReadOnly>");
    expect(src).toContain("useReturnableSales(session?.id)");
    expect(src).toContain("useReturnPolicy(session?.id)");
    expect(src).toContain("!!session && !!invoice");
    expect(src).toContain("if (busy || !session) return;");
    expect(src).toContain("readOnly={!session}");
  });

  it("the banner names the money, not 'replies', and says confirming a pending refund needs the day", () => {
    const src = readFileSync(new URL("./WorkingSessionGate.jsx", import.meta.url), "utf8");
    expect(src).toContain("المبالغ المعلقة على البطاقات");
    expect(src).not.toContain("الردود المعلقة");
    expect(src).toContain("تأكيد رد معلّق");
  });

  it("the returnable-sales and return-policy hooks work with no session at all", () => {
    const src = readFileSync(new URL("../../api/usePosSale.js", import.meta.url), "utf8");
    expect(src).toContain("fetchReturnableSales");
    expect(src).toContain('sessionId ?? "all"');
    expect(src).toContain("returnPolicyTenant");
    // The old session gate made both hooks return nothing without a shift, which emptied
    // the quick picks and hid the reason dropdown on the read-only screens.
    const returnable = src.slice(
      src.indexOf("export function useReturnableSales"),
      src.indexOf("export function useReceiptSearch"),
    );
    expect(returnable).not.toContain("enabled: Boolean(sessionId)");
    const policy = src.slice(
      src.indexOf("export function useReturnPolicy"),
      src.indexOf("export function useCustomerSearch"),
    );
    expect(policy).not.toContain("enabled: Boolean(sessionId)");
  });
});

describe("first use of a shop: nobody is told to 'ask the manager' when there may be none", () => {
  it("the message says what to do, not who to ask", () => {
    const msg = gateMessage({ status: "needs_setup" });
    expect(msg).toContain("لم يتم تجهيز الكاشير");
    expect(msg).not.toContain("اطلب من المدير");
  });

  it("offers a way forward: set up and start the day from the shifts page", () => {
    expect(setupAction({ status: "needs_setup" })).toEqual({ label: "تجهيز الكاشير وبدء اليوم", to: "/cashier/shifts" });
  });

  it("offers nothing for states that setting up cannot fix", () => {
    expect(setupAction({ status: "forbidden" })).toBeNull();
    expect(setupAction({ status: "unauthorized" })).toBeNull();
    expect(setupAction({ status: "error" })).toBeNull();
    expect(setupAction(undefined)).toBeNull();
  });
});

describe("tillLabel", () => {
  it.each([["Main till"], ["main till"], ["  MAIN TILL  "], ["Main"], ["main"]])(
    "the factory name %j reads as Arabic",
    (name) => expect(tillLabel({ name })).toBe("الدرج الرئيسي"),
  );

  it("a name a person typed is shown exactly as typed", () => {
    expect(tillLabel({ name: "درج الدور الأول" })).toBe("درج الدور الأول");
    expect(tillLabel({ name: "Main till 2" })).toBe("Main till 2");
  });

  it("no till or an empty name shows nothing, never the word undefined", () => {
    expect(tillLabel(null)).toBe("");
    expect(tillLabel(undefined)).toBe("");
    expect(tillLabel({})).toBe("");
    expect(tillLabel({ name: "   " })).toBe("");
    expect(tillLabel({ name: null })).toBe("");
  });
});

describe("startDayParts", () => {
  it("the closing dot travels with the till name so it cannot sit on its own line", () => {
    const { lead, tail } = startDayParts({ name: "Main till" });
    expect(tail).toBe(" (الدرج الرئيسي).");
    expect(lead.endsWith(".")).toBe(false);
  });

  it("a till with no name still ends the sentence with a dot", () => {
    expect(startDayParts({}).tail).toBe(".");
    expect(startDayParts(null).tail).toBe(".");
  });

  it("a name the owner typed is kept inside the brackets", () => {
    expect(startDayParts({ name: "درج الدور الأول" }).tail).toBe(" (درج الدور الأول).");
  });
});

describe("startButtonLook", () => {
  it("while waiting for the number the button keeps a visible fill, border and text colour", () => {
    const { className } = startButtonLook(true);
    expect(className).toContain("bg-orange-200");
    expect(className).toContain("border-orange-500");
    expect(className).toContain("text-orange-950");
    expect(className).toContain("disabled:opacity-100");
  });

  it("while waiting it is tall and bold enough to read as the main button of the card", () => {
    const { className } = startButtonLook(true);
    expect(className).toContain("h-11");
    expect(className).toContain("font-bold");
    expect(className).toContain("border-2");
  });

  it("carries the stable class the stylesheet styles, so the reset cannot leave it as floating text", () => {
    expect(startButtonLook(true).className).toContain("pos-start-day");
    expect(startButtonLook(true).className).toContain("pos-start-day--waiting");
    expect(startButtonLook(false).className).toContain("pos-start-day");
    expect(startButtonLook(false).className).not.toContain("pos-start-day--waiting");
  });

  it("once it can be pressed it uses the normal primary look, with no waiting colours", () => {
    const { className } = startButtonLook(false);
    expect(className).toBe("pos-start-day w-full");
    expect(className).not.toContain("orange");
  });
});

describe("the waiting start button after the real class merge", () => {
  const merged = (waiting) =>
    cn(buttonVariants({ className: startButtonLook(waiting).className })).split(/\s+/);

  it("loses the half-faded base look and the primary fill, so it is not washed out", () => {
    const c = merged(true);
    expect(c).not.toContain("disabled:opacity-50");
    expect(c).not.toContain("bg-primary");
    expect(c).toContain("bg-orange-200");
    expect(c).toContain("disabled:opacity-100");
  });

  it("when it can be pressed it keeps the normal primary look and the base fade rule", () => {
    const c = merged(false);
    expect(c).toContain("bg-primary");
    expect(c).toContain("disabled:opacity-50");
  });
});

describe("the start button stylesheet", () => {
  const css = readFileSync(new URL("../../cashier.css", import.meta.url), "utf8");

  const rule = (selector) => {
    const at = css.indexOf(selector);
    return at === -1 ? "" : css.slice(at, css.indexOf("}", at));
  };

  it("gives the waiting button a real fill, border and readable text, not just utilities", () => {
    const block = rule(".cashier-root .pos-start-day--waiting");
    expect(block).toContain("background-color");
    expect(block).toContain("border-color");
    expect(block).toContain("color");
    expect(block).toContain("opacity: 1");
  });

  it("keeps the pressable button filled with the primary colour", () => {
    const block = rule(".cashier-root .pos-start-day {");
    expect(block).toContain("background-color: hsl(var(--primary))");
    expect(block).toContain("border: 2px solid hsl(var(--primary))");
    expect(block).toContain("min-height: 44px");
  });
});

// UX pass Part 2, finding 11: the POS flashed "لم يتم تجهيز الكاشير بعد"
// even though the day had started. The working-session query caches for 60s;
// on arrival with a cached blocking answer (needs_setup / needs_opening)
// whose refetch is in flight, isLoading is false, so the gate asserted the
// stale state until the refetch landed. Blocking assertions must wait for
// the authoritative answer; an open till stays usable during a refetch.
describe("gateView: a stale blocking answer never flashes while it is being re-read", () => {
  it("first load is loading", () => {
    expect(gateView({ isLoading: true, isFetching: true, data: undefined })).toBe("loading");
  });

  it.each(["needs_setup", "needs_opening", "choose", "forbidden", "unauthorized", "error"])(
    "cached %s + refetch in flight is loading, not the assertion",
    (status) => {
      expect(gateView({ isLoading: false, isFetching: true, data: { status } })).toBe("loading");
    },
  );

  it.each(["needs_setup", "needs_opening", "choose", "forbidden", "error"])(
    "settled %s is shown as itself",
    (status) => {
      expect(gateView({ isLoading: false, isFetching: false, data: { status } })).toBe(status);
    },
  );

  it("an open till stays open during a background refetch (no blanking the till)", () => {
    expect(gateView({ isLoading: false, isFetching: true, data: { status: "open" } })).toBe("open");
  });

  it("no data and no fetch is an error, never a silent setup claim", () => {
    expect(gateView({ isLoading: false, isFetching: false, data: undefined, error: new Error("down") })).toBe("error");
  });
});

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { StatusCard, TillsTable, connectionState, tillIsSendable } from "./EtaConnectionPanel";
import { identityMissing, profileDivergences } from "./EtaIdentityPanel";
import { ReceiptsView, formatHoursLeft } from "./EtaReceiptsPanel";
import ar from "@/lib/i18n/ar";

const t = (key, vars) => {
  let str = ar[key] ?? key;
  if (vars) str = str.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? `{${k}}`));
  return str;
};

describe("tillIsSendable", () => {
  it("needs an active till with credentials", () => {
    expect(tillIsSendable({ status: "active", credentials_configured: true })).toBe(true);
    expect(tillIsSendable({ status: "active", credentials_configured: false })).toBe(false);
    expect(tillIsSendable({ status: "suspended", credentials_configured: true })).toBe(false);
    expect(tillIsSendable(null)).toBe(false);
  });
});

describe("connectionState", () => {
  it("off stays off whatever the tills say", () => {
    expect(
      connectionState({ state: "off", reasons: [] }, [{ status: "active", credentials_configured: true }]),
    ).toEqual({ state: "off", reasons: [] });
  });

  it("a blocked readiness stays blocked", () => {
    expect(
      connectionState(
        { state: "blocked", reasons: ["الرقم الضريبي (9 أرقام)"] },
        [{ status: "active", credentials_configured: true }],
      ),
    ).toEqual({ state: "blocked", reasons: ["الرقم الضريبي (9 أرقام)"] });
  });

  it("running with no sendable till is blocked by the missing till", () => {
    expect(connectionState({ state: "running", reasons: [] }, [])).toEqual({
      state: "blocked",
      reasons: ["noTill"],
    });
    expect(
      connectionState(
        { state: "running", reasons: [] },
        [{ status: "active", credentials_configured: false }],
      ),
    ).toEqual({ state: "blocked", reasons: ["noTill"] });
  });

  it("running with a sendable till is running", () => {
    expect(
      connectionState(
        { state: "running", reasons: [] },
        [{ status: "active", credentials_configured: true }],
      ),
    ).toEqual({ state: "running", reasons: [] });
  });
});

describe("StatusCard and TillsTable", () => {
  it("the status card carries its state for the eye and the test", () => {
    const html = renderToStaticMarkup(
      <StatusCard status={{ state: "running", reasons: [] }} t={t} />,
    );
    expect(html).toContain('data-state="running"');
    expect(html).toContain("الإيصال الإلكتروني يعمل");
  });

  it("a blocked card lists the missing till in words", () => {
    const html = renderToStaticMarkup(
      <StatusCard status={{ state: "blocked", reasons: ["noTill"] }} t={t} />,
    );
    expect(html).toContain("لا يوجد جهاز مسجل ببيانات اعتماد بعد");
  });

  it("a till shows its environment and whether it is configured, never a secret", () => {
    const html = renderToStaticMarkup(
      <TillsTable
        tills={[
          {
            id: "1",
            device_name: "Cairo POS",
            device_serial: "POS-1",
            status: "active",
            environment: "preprod",
            credentials_configured: true,
            notification_key_configured: false,
          },
        ]}
        t={t}
      />,
    );
    expect(html).toContain("Cairo POS");
    expect(html).toContain("POS-1");
    expect(html).toContain("تجريبي (preprod)");
    expect(html).toContain("مضبوطة");
    expect(html).toContain("غير مضبوطة");
    expect(html).not.toContain("SECRET");
  });

  it("an empty shop gets a friendly message, not a blank table", () => {
    expect(renderToStaticMarkup(<TillsTable tills={[]} t={t} />)).toContain(
      "لا توجد أجهزة مسجلة بعد",
    );
  });
});

describe("profileDivergences", () => {
  const profile = {
    tax_registration_number: "123456789",
    legal_name: "متجر القاهرة",
    trade_name: "القاهرة",
    branch_code: "12",
    activity_code: "4771",
    governorate: "القاهرة",
    city: "مدينة نصر",
    street: "شارع عباس العقاد",
    building_number: "14",
  };
  const registry = {
    "business.tax_id": "123456789",
    "business.legal_name": "متجر القاهرة",
    "business.trade_name": "القاهرة",
    "einvoice.branch_code": "12",
    "einvoice.activity_code": "4771",
    "einvoice.branch_governate": "القاهرة",
    "einvoice.branch_region_city": "مدينة نصر",
    "einvoice.branch_street": "شارع عباس العقاد",
    "einvoice.branch_building_number": "14",
  };

  it("matching values do not diverge", () => {
    expect(profileDivergences(profile, registry)).toEqual([]);
  });

  it("a differing branch code is named", () => {
    expect(
      profileDivergences(profile, { ...registry, "einvoice.branch_code": "99" }),
    ).toEqual(["branch_code"]);
  });

  it("the '0' placeholder and an empty value are the same missing branch", () => {
    expect(
      profileDivergences({ ...profile, branch_code: "0" }, { ...registry, "einvoice.branch_code": "" }),
    ).toEqual([]);
    expect(
      profileDivergences({ ...profile, branch_code: "" }, { ...registry, "einvoice.branch_code": "0" }),
    ).toEqual([]);
  });

  it("no profile means nothing to compare", () => {
    expect(profileDivergences(null, registry)).toEqual([]);
  });
});

describe("identityMissing", () => {
  it("adds the placeholder branch code to the server's list", () => {
    expect(identityMissing({ branch_code: "0" }, ["الرقم الضريبي"])).toEqual([
      "الرقم الضريبي",
      "branch_code",
    ]);
    expect(identityMissing({ branch_code: "12" }, [])).toEqual([]);
    expect(identityMissing({ branch_code: "" }, [])).toEqual(["branch_code"]);
  });
});

describe("formatHoursLeft", () => {
  it("says nothing without a deadline, and names the end of one", () => {
    expect(formatHoursLeft(null, t)).toBe("");
    expect(formatHoursLeft(0, t)).toBe("انتهت المهلة");
    expect(formatHoursLeft(0.5, t)).toBe("أقل من ساعة");
  });

  it("counts whole days and hours", () => {
    expect(formatHoursLeft(5, t)).toBe("5h");
    expect(formatHoursLeft(48, t)).toBe("2d");
    expect(formatHoursLeft(50, t)).toBe("2d 2h");
  });
});

describe("ReceiptsView", () => {
  const SUMMARY = {
    total: 4,
    accepted: 2,
    waiting: 0,
    retrying: 0,
    rejected: 2,
    fix_now: 2,
    urgent: 1,
    expired: 0,
    needs_attention: 2,
  };
  const draw = (receipts, over = {}) =>
    renderToStaticMarkup(
      <ReceiptsView summary={SUMMARY} receipts={receipts} total={receipts.length} group="" t={t} {...over} />,
    );
  const receipt = (o) => ({
    id: "x",
    invoice_number: "R-1",
    status: "reported",
    attention: "ok",
    hours_left: null,
    errors: [],
    ...o,
  });

  it("shows the counters, what needs the owner first", () => {
    const html = draw([]);
    expect(html.indexOf('data-card="needs_attention"')).toBeLessThan(html.indexOf('data-card="accepted"'));
    expect(html).toContain("تحتاج إجراءً منك");
  });

  it("a refused receipt shows why and how long is left", () => {
    const html = draw([
      receipt({ status: "rejected", attention: "urgent", hours_left: 16, errors: ["ItemCode invalid"] }),
    ]);
    expect(html).toContain('data-attention="urgent"');
    expect(html).toContain("رفضتها المصلحة");
    expect(html).toContain("16h");
    expect(html).toContain("ItemCode invalid");
  });

  it("an expired one says a late-submission request is needed, with no countdown", () => {
    const html = draw([receipt({ status: "rejected", attention: "expired", hours_left: 0 })]);
    expect(html).toContain("يلزم تقديم طلب متأخر");
    expect(html).not.toContain("الوقت المتبقي للتصحيح");
  });

  it("an accepted receipt is quiet: no deadline, no warning", () => {
    const html = draw([receipt({})]);
    expect(html).toContain("قبلتها المصلحة");
    expect(html).not.toContain("الوقت المتبقي");
  });

  it("an empty shop gets a friendly message, not a blank page", () => {
    expect(draw([])).toContain("لا توجد إيصالات هنا");
  });

  it("the chosen filter is marked selected", () => {
    const html = draw([], { group: "rejected" });
    // Filter chips are pressed buttons, not a fake tablist (ds unification).
    expect(html).toMatch(/aria-pressed="true"[^>]*>مرفوضة/);
    expect(html).not.toContain('role="tablist"');
  });

  it("says when the list is cut short", () => {
    expect(
      renderToStaticMarkup(
        <ReceiptsView summary={SUMMARY} receipts={[receipt({})]} total={250} group="" t={t} />,
      ),
    ).toContain("نعرض 1 من 250");
  });
});

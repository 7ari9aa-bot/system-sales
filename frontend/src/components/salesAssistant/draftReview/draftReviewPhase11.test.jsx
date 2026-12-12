// @vitest-environment jsdom
/**
 * Phase 11 Team B — L2 draft review card/queue (mock data, flag OFF).
 * Pins the Team D S1 frontend invariants: review is not approval (no
 * approve/reject/apply affordance or wording), dismiss is the only
 * write and is hash-bound, shadow-era drafts never render, stored-plan
 * operands only (machine summary hidden), exact-count honesty, and
 * flag OFF renders/fetches nothing.
 */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import DraftReviewCard from "./DraftReviewCard";
import DraftReviewQueue from "./DraftReviewQueue";
import {
  classifyDraftReviewError,
  draftReviewCardEnabled,
  normalizeDraftReview,
} from "./draftReviewContract";
import { deriveDraftState, orderDraftQueue } from "./draftReviewView";

const NOW = Date.parse("2026-12-12T00:00:00Z");
const HASH = "0123456789abcdef".repeat(4);

const payload = ({ capability, changes, exceptions = [], scope = {}, ...rest }) => ({
  review_id: "rev-11",
  plan_id: "plan-11",
  task_id: "task-11-abcdef",
  task_status: "waiting_review",
  changes_hash: HASH,
  capability,
  risk: "l2_draft",
  status: "pending_review",
  channel: "voice",
  created_at: "2026-12-11T23:50:00Z",
  expires_at: "2026-12-12T00:50:00Z",
  is_expired: false,
  currency: "EGP",
  executed: false,
  ...rest,
  plan: {
    plan_id: "plan-11",
    status: "prepared",
    summary: `${capability}: machine summary with raw ids prod-9`,
    changes_hash: HASH,
    scope,
    exceptions,
    risk: "l2_draft",
    capability,
    created_at: "2026-12-11T23:50:00Z",
    expires_at: "2026-12-12T00:50:00Z",
    changes,
  },
});

const purchase = () =>
  payload({
    capability: "purchase.plan_draft",
    exceptions: ["missing_supplier:prod-9"],
    changes: [
      {
        entity: "purchase_draft_line",
        entity_id: "sup-1:prod-9",
        field: "suggested_quantity",
        before: null,
        after: 12,
        amount_minor: 45000,
        quantity: 12,
      },
    ],
  });

const wrap = (node) => render(<I18nProvider forceLang="ar">{node}</I18nProvider>);

afterEach(cleanup);

describe("Phase 11 draft review — contract (fail-closed)", () => {
  it("flag defaults OFF, only exactly \"1\" enables", () => {
    expect(draftReviewCardEnabled({})).toBe(false);
    expect(draftReviewCardEnabled({ VITE_FIHRIST_V2_DRAFT_REVIEW_CARD: "true" })).toBe(false);
    expect(draftReviewCardEnabled({ VITE_FIHRIST_V2_DRAFT_REVIEW_CARD: "1" })).toBe(true);
  });

  it("normalizes the expected shape and defensive aliases", () => {
    const data = normalizeDraftReview(purchase());
    expect(data.status).toBe("pending-review");
    expect(data.dismissable).toBe(true);
    expect(data.taskStatus).toBe("waiting_review");
    const alias = normalizeDraftReview({
      ...purchase(),
      review_id: undefined,
      request_id: "req-9",
      status: "prepared",
    });
    expect(alias.reviewId).toBe("req-9");
    expect(alias.status).toBe("pending-review");
  });

  it("refuses non-L2, import, executed, queued, shadow and hash-mismatch payloads", () => {
    expect(normalizeDraftReview(payload({ capability: "import.session.start", changes: [] }))).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), risk: "l3" })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), executed: true })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), execution_queued: true })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), mode: "shadow" })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), era: "shadow" })).toBeNull();
    const mismatch = purchase();
    mismatch.plan = { ...mismatch.plan, changes_hash: "f".repeat(64) };
    expect(normalizeDraftReview(mismatch)).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), status: "approved" })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), status: "rejected" })).toBeNull();
  });

  it("drift is detected from flag or data_version mismatch", () => {
    expect(normalizeDraftReview({ ...purchase(), drifted: true }).drifted).toBe(true);
    expect(
      normalizeDraftReview({
        ...purchase(),
        prepared_data_version: "v1",
        current_data_version: "v2",
      }).drifted,
    ).toBe(true);
    expect(normalizeDraftReview(purchase()).drifted).toBe(false);
  });

  it("classifies errors, 404 first", () => {
    expect(classifyDraftReviewError({ status: 404 })).toBe("not_found");
    expect(classifyDraftReviewError({ status: 410, code: "draft_expired" })).toBe("expired");
    expect(classifyDraftReviewError({ status: 409, code: "draft_hash_mismatch" })).toBe("hash_mismatch");
    expect(classifyDraftReviewError({ status: 500 })).toBe("generic");
  });
});

describe("Phase 11 draft review — card", () => {
  it("renders Arabic capability, task row, money and exception; no approval wording", () => {
    const data = normalizeDraftReview(purchase());
    const { container } = wrap(<DraftReviewCard data={data} now={NOW} onDismiss={vi.fn()} />);
    const text = container.textContent;
    expect(text).toContain("مسودة للمراجعة");
    expect(text).toContain("مسودة طلب شراء");
    expect(text).toContain("مستنية مراجعتك");
    expect(text).toContain("مهمة المساعد");
    expect(text).toContain("450");
    // Money is bidi-isolated by formatCurrency (EGP here, ج.م in ar locale).
    expect(text).toMatch(/\u2068(EGP|ج\.م) 450\u2069/);
    expect(text).toContain("من غير مورّد");
    expect(text).toContain("تجاهل المسودة");
    expect(text).not.toContain("machine summary");
    // Review is not approval: no approve/reject/apply vocabulary at all.
    for (const banned of ["موافقة", "وافق", "ارفض", "رفضت", "تنفيذ", "يتنفذ", "اعتماد"]) {
      expect(text).not.toContain(banned);
    }
    expect(screen.getByRole("button", { name: /تجاهل المسودة/ }).className).toContain("min-h-12");
  });

  it("stock exception wording carries no apply/execute promise on a draft", () => {
    const data = normalizeDraftReview(
      payload({
        capability: "stock.adjustment_prepare",
        exceptions: ["quarantine_clamped_on_apply:15->16"],
        changes: [
          { entity: "inventory_balance", entity_id: "var-1", field: "on_hand",
            before: 17, after: 15, amount_minor: null, quantity: -2 },
        ],
      }),
    );
    const { container } = wrap(<DraftReviewCard data={data} now={NOW} onDismiss={vi.fn()} />);
    expect(container.textContent).toContain("الكمية أقل من المحجوز للفحص");
    expect(container.textContent).not.toContain("تنفيذ");
  });

  it("all four L2 capabilities render their Arabic labels", () => {
    const caps = [
      ["product.plan_update", "تعديل بيانات منتج"],
      ["product.plan_variant_add", "إضافة لون ومقاس لمنتج"],
      ["purchase.plan_draft", "مسودة طلب شراء"],
      ["stock.adjustment_prepare", "تسوية مخزون بالجرد"],
    ];
    for (const [capability, label] of caps) {
      const data = normalizeDraftReview(payload({ capability, changes: [] }));
      const { container, unmount } = wrap(
        <DraftReviewCard data={data} now={NOW} onDismiss={vi.fn()} />,
      );
      expect(container.textContent).toContain(label);
      unmount();
    }
  });

  it("dismiss needs a confirm step, then shows the dismissed state", async () => {
    const data = normalizeDraftReview(purchase());
    const onDismiss = vi.fn(async () => ({ ...data, status: "dismissed" }));
    wrap(<DraftReviewCard data={data} now={NOW} onDismiss={onDismiss} />);
    fireEvent.click(screen.getByRole("button", { name: /تجاهل المسودة/ }));
    expect(onDismiss).not.toHaveBeenCalled();
    expect(screen.getByText(/تتجاهل المسودة دي/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /أيوه، تجاهلها/ }));
    await waitFor(() => expect(screen.getByText(/تجاهلت المسودة دي/)).toBeTruthy());
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("dismiss failure keeps the draft and says so honestly", async () => {
    const data = normalizeDraftReview(purchase());
    const onDismiss = vi.fn(async () => {
      throw { status: 500 };
    });
    wrap(<DraftReviewCard data={data} now={NOW} onDismiss={onDismiss} />);
    fireEvent.click(screen.getByRole("button", { name: /تجاهل المسودة/ }));
    fireEvent.click(screen.getByRole("button", { name: /أيوه، تجاهلها/ }));
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect(screen.getByRole("alert").textContent).toContain("المسودة لسه زي ما هي");
  });

  it("terminal states render without a dismiss button", () => {
    for (const [status, label] of [
      ["dismissed", "تجاهلت المسودة دي"],
      ["expired", "انتهت مدة المسودة دي"],
      ["superseded", "اتبدلت بمسودة أحدث"],
    ]) {
      const data = normalizeDraftReview({ ...purchase(), status });
      const { container, unmount } = wrap(<DraftReviewCard data={data} now={NOW} />);
      expect(container.textContent).toContain(label);
      expect(screen.queryByRole("button", { name: /تجاهل المسودة/ })).toBeNull();
      unmount();
    }
  });

  it("pending past expiry is expired on screen; drift is labelled", () => {
    const expired = normalizeDraftReview({
      ...purchase(),
      expires_at: "2026-12-11T23:59:00Z",
    });
    expect(deriveDraftState(expired, NOW)).toBe("expired");
    const drifted = normalizeDraftReview({ ...purchase(), drifted: true });
    const { container } = wrap(<DraftReviewCard data={drifted} now={NOW} onDismiss={vi.fn()} />);
    expect(container.textContent).toContain("القيمة اتغيرت من وقت التجهيز");
    expect(container.textContent).toContain("اتجهزت");
  });

  it("loading, empty and error states", () => {
    const loading = wrap(<DraftReviewCard data={null} loading />);
    expect(loading.container.textContent).toContain("بنحمّل المسودات");
    loading.unmount();
    const empty = wrap(<DraftReviewCard data={null} />);
    expect(empty.container.textContent).toContain("مفيش مسودات مستنية مراجعتك");
    empty.unmount();
    const onRetry = vi.fn();
    const errored = wrap(<DraftReviewCard data={null} error={{ status: 500 }} onRetry={onRetry} />);
    expect(errored.container.textContent).toContain("مش قادرين نعرض المسودة دي بأمان");
    fireEvent.click(screen.getByRole("button", { name: /حاول تاني/ }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("Phase 11 draft review — queue", () => {
  it("flag OFF renders nothing and fetches nothing", () => {
    const fetchQueue = vi.fn(async () => ({ items: [], truncated: false, dropped: 0 }));
    const { container } = wrap(<DraftReviewQueue enabled={false} fetchQueue={fetchQueue} />);
    expect(container.innerHTML).toBe("");
    expect(fetchQueue).not.toHaveBeenCalled();
  });

  it("default mount (flag unset) renders nothing", () => {
    const { container } = wrap(<DraftReviewQueue />);
    expect(container.innerHTML).toBe("");
  });

  it("404 from a dark backend is silent", async () => {
    const fetchQueue = vi.fn(async () => {
      throw { status: 404, code: "not_found" };
    });
    const { container } = wrap(<DraftReviewQueue enabled fetchQueue={fetchQueue} now={NOW} />);
    await waitFor(() => expect(container.innerHTML).toBe(""));
  });

  it("real errors show the error card with retry", async () => {
    const fetchQueue = vi.fn(async () => {
      throw { status: 500 };
    });
    wrap(<DraftReviewQueue enabled fetchQueue={fetchQueue} now={NOW} />);
    await waitFor(() =>
      expect(screen.getByText(/مش قادرين نعرض المسودة دي بأمان/)).toBeTruthy(),
    );
  });

  it("lists pending first by expiry, counts pending, warns on truncation", async () => {
    const later = normalizeDraftReview({
      ...purchase(),
      review_id: "rev-later",
      expires_at: "2026-12-12T02:00:00Z",
    });
    const sooner = normalizeDraftReview(purchase());
    const done = normalizeDraftReview({
      ...purchase(),
      review_id: "rev-done",
      status: "dismissed",
    });
    expect(orderDraftQueue([done, later, sooner], NOW).map((i) => i.reviewId)).toEqual([
      "rev-11",
      "rev-later",
      "rev-done",
    ]);
    const fetchQueue = vi.fn(async () => ({
      items: [later, sooner],
      truncated: true,
      dropped: 0,
    }));
    const { container } = wrap(<DraftReviewQueue enabled fetchQueue={fetchQueue} now={NOW} />);
    await waitFor(() => expect(screen.getByText(/مسودات مستنية مراجعتك/)).toBeTruthy());
    expect(container.textContent).toContain("2 مسودة");
    expect(container.textContent).toContain("فيه مسودات تانية مش ظاهرة");
    expect(container.querySelectorAll('[data-testid="draft-review-card"]')).toHaveLength(2);
    expect(container.querySelectorAll('[data-testid="draft-review-task-row"]')).toHaveLength(2);
  });
});

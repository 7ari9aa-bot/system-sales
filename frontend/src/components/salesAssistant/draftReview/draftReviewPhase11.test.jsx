// @vitest-environment jsdom
/**
 * Phase 11 Team B — L2 draft review card/queue (mock data, flag OFF).
 * Pins the Team D S1 frontend invariants against the REAL Team A
 * backend shape (reconciled at integration): review is not approval
 * (no approve/reject/apply affordance or wording), review-mark and
 * dismiss are the only writes and are hash-bound, shadow-era drafts
 * render only as explicitly draft-only cards, stored-plan operands
 * only (machine summary hidden), exact-count honesty, and flag OFF
 * renders/fetches nothing.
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

// Exact Team A card shape (kernel/draft_review.py card_out).
const payload = ({ capability, changes, exceptions = [], scope = {}, ...rest }) => ({
  plan_id: "plan-11",
  tenant_id: "tenant-11",
  workspace_id: "ws-11",
  task_id: "task-11-abcdef",
  task_status: "waiting_input",
  capability,
  risk: "l2_draft",
  approval_kind: "none",
  approval_status: "not_requested_l2_draft",
  status: "prepared",
  state: "prepared",
  reviewable: true,
  is_expired: false,
  reviewed_by_user_id: null,
  reviewed_at: null,
  dismissed_by_user_id: null,
  dismissed_at: null,
  changes_hash: HASH,
  prepared_at: "2026-12-11T23:50:00Z",
  operands_as_of: "2026-12-11T23:50:00Z",
  drift_checked: false,
  drift_detected: null,
  prepare_era: "shadow",
  draft_only: true,
  apply_available: false,
  amount_minor_total: null,
  quantity_total: null,
  created_at: "2026-12-11T23:50:00Z",
  expires_at: "2026-12-12T00:50:00Z",
  currency: "EGP",
  executed: false,
  execution_queued: false,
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

  it("normalizes the real backend shape (plan_id, state, task row)", () => {
    const data = normalizeDraftReview(purchase());
    expect(data.planId).toBe("plan-11");
    expect(data.status).toBe("pending-review");
    expect(data.reviewed).toBe(false);
    expect(data.dismissable).toBe(true);
    expect(data.taskStatus).toBe("waiting_review");
    expect(data.driftChecked).toBe(false);
    // Reviewed mark: still pending-review and dismissible.
    const reviewed = normalizeDraftReview({
      ...purchase(),
      state: "reviewed",
      reviewed_at: "2026-12-11T23:55:00Z",
    });
    expect(reviewed.status).toBe("pending-review");
    expect(reviewed.reviewed).toBe(true);
    expect(reviewed.dismissable).toBe(true);
    // Legacy plan with no task row: honest null, still renders.
    expect(normalizeDraftReview({ ...purchase(), task_status: null }).taskStatus).toBeNull();
  });

  it("refuses non-L2, import, executed, queued and unsafe payloads", () => {
    expect(normalizeDraftReview(payload({ capability: "import.session.start", changes: [] }))).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), risk: "l3_internal_write" })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), executed: true })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), execution_queued: true })).toBeNull();
    // Shadow era without the draft-only stamps, or with apply open.
    expect(normalizeDraftReview({ ...purchase(), draft_only: false })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), apply_available: true })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), prepare_era: "live" })).toBeNull();
    // An approval claiming to exist is not this surface.
    expect(normalizeDraftReview({ ...purchase(), approval_kind: "single" })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), approval_status: "pending" })).toBeNull();
    // Claimable/approval task statuses on an L2 draft are a lie.
    for (const task_status of ["queued", "running", "waiting_approval", "completed", "failed"]) {
      expect(normalizeDraftReview({ ...purchase(), task_status })).toBeNull();
    }
    const mismatch = purchase();
    mismatch.plan = { ...mismatch.plan, changes_hash: "f".repeat(64) };
    expect(normalizeDraftReview(mismatch)).toBeNull();
    const wrongPlan = purchase();
    wrongPlan.plan = { ...wrongPlan.plan, plan_id: "plan-other" };
    expect(normalizeDraftReview(wrongPlan)).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), status: "approved", state: "prepared" })).toBeNull();
    expect(normalizeDraftReview({ ...purchase(), status: "rejected", state: "rejected" })).toBeNull();
  });

  it("drift honesty: detected label, unchecked is not fresh", () => {
    expect(normalizeDraftReview({ ...purchase(), drift_detected: true, drift_checked: true }).drifted).toBe(true);
    const unchecked = normalizeDraftReview(purchase());
    expect(unchecked.drifted).toBe(false);
    expect(unchecked.driftChecked).toBe(false);
  });

  it("classifies errors, 404 first", () => {
    expect(classifyDraftReviewError({ status: 404 })).toBe("not_found");
    expect(classifyDraftReviewError({ status: 409, code: "draft_not_reviewable" })).toBe("conflict");
    expect(classifyDraftReviewError({ status: 422, code: "validation_error" })).toBe("validation");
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
    expect(text).toContain("بانتظار مراجعتك");
    expect(text).toContain("مهمة المساعد");
    expect(text).toContain("450");
    // Money is bidi-isolated by formatCurrency (EGP here, ج.م in ar locale).
    expect(text).toMatch(/\u2068(EGP|ج\.م) 450\u2069/);
    expect(text).toContain("دون مورّد");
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

  it("review-mark keeps the draft pending and dismissible", async () => {
    const data = normalizeDraftReview(purchase());
    const onReview = vi.fn(async () => ({ ...data, reviewed: true }));
    const { container } = wrap(
      <DraftReviewCard data={data} now={NOW} onDismiss={vi.fn()} onReview={onReview} />,
    );
    expect(container.textContent).toContain("لم تُراجع مرة أخرى");
    fireEvent.click(screen.getByRole("button", { name: /علّمت أنني راجعتها/ }));
    await waitFor(() => expect(screen.getByText("راجعتها")).toBeTruthy());
    expect(onReview).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: /تجاهل المسودة/ })).toBeTruthy();
  });

  it("dismiss needs a confirm step, then shows the dismissed state", async () => {
    const data = normalizeDraftReview(purchase());
    const onDismiss = vi.fn(async () => ({ ...data, status: "dismissed" }));
    wrap(<DraftReviewCard data={data} now={NOW} onDismiss={onDismiss} />);
    fireEvent.click(screen.getByRole("button", { name: /تجاهل المسودة/ }));
    expect(onDismiss).not.toHaveBeenCalled();
    expect(screen.getByText(/هل تتجاهل هذه المسودة؟/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /نعم، تجاهلها/ }));
    await waitFor(() => expect(screen.getByText(/تجاهلت هذه المسودة/)).toBeTruthy());
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("dismiss failure keeps the draft and says so honestly", async () => {
    const data = normalizeDraftReview(purchase());
    const onDismiss = vi.fn(async () => {
      throw { status: 500 };
    });
    wrap(<DraftReviewCard data={data} now={NOW} onDismiss={onDismiss} />);
    fireEvent.click(screen.getByRole("button", { name: /تجاهل المسودة/ }));
    fireEvent.click(screen.getByRole("button", { name: /نعم، تجاهلها/ }));
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect(screen.getByRole("alert").textContent).toContain("المسودة ما زالت كما هي");
  });

  it("terminal states render without a dismiss button", () => {
    for (const [status, label] of [
      ["dismissed", "تجاهلت هذه المسودة"],
      ["expired", "انتهت مدة هذه المسودة"],
      ["superseded", "استُبدلت هذه المسودة بمسودة أحدث"],
    ]) {
      const raw = purchase();
      raw.status = status;
      raw.state = status;
      raw.reviewable = false;
      raw.task_status = status === "dismissed" ? "cancelled" : status === "expired" ? "expired" : "waiting_input";
      raw.plan = { ...raw.plan, status };
      const data = normalizeDraftReview(raw);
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
    const drifted = normalizeDraftReview({ ...purchase(), drift_detected: true, drift_checked: true });
    const { container } = wrap(<DraftReviewCard data={drifted} now={NOW} onDismiss={vi.fn()} />);
    expect(container.textContent).toContain("تغيّرت القيمة منذ وقت التجهيز");
    expect(container.textContent).toContain("جُهّزت");
  });

  it("loading, empty and error states", () => {
    const loading = wrap(<DraftReviewCard data={null} loading />);
    expect(loading.container.textContent).toContain("جارٍ تحميل المسودات");
    loading.unmount();
    const empty = wrap(<DraftReviewCard data={null} />);
    expect(empty.container.textContent).toContain("لا توجد مسودات بانتظار مراجعتك");
    empty.unmount();
    const onRetry = vi.fn();
    const errored = wrap(<DraftReviewCard data={null} error={{ status: 500 }} onRetry={onRetry} />);
    expect(errored.container.textContent).toContain("لا نستطيع عرض هذه المسودة بأمان");
    fireEvent.click(screen.getByRole("button", { name: /حاول مرة أخرى/ }));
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
      expect(screen.getByText(/لا نستطيع عرض هذه المسودة بأمان/)).toBeTruthy(),
    );
  });

  it("lists pending first by expiry, counts pending, warns on truncation", async () => {
    const laterRaw = purchase();
    laterRaw.plan_id = "plan-later";
    laterRaw.plan = { ...laterRaw.plan, plan_id: "plan-later" };
    laterRaw.expires_at = "2026-12-12T02:00:00Z";
    const later = normalizeDraftReview(laterRaw);
    const sooner = normalizeDraftReview(purchase());
    const doneRaw = purchase();
    doneRaw.plan_id = "plan-done";
    doneRaw.status = "dismissed";
    doneRaw.state = "dismissed";
    doneRaw.reviewable = false;
    doneRaw.task_status = "cancelled";
    doneRaw.plan = { ...doneRaw.plan, plan_id: "plan-done", status: "dismissed" };
    const done = normalizeDraftReview(doneRaw);
    expect(orderDraftQueue([done, later, sooner], NOW).map((i) => i.planId)).toEqual([
      "plan-11",
      "plan-later",
      "plan-done",
    ]);
    const fetchQueue = vi.fn(async () => ({
      items: [later, sooner],
      truncated: true,
      dropped: 0,
    }));
    const { container } = wrap(<DraftReviewQueue enabled fetchQueue={fetchQueue} now={NOW} />);
    await waitFor(() => expect(screen.getByText(/مسودات بانتظار مراجعتك/)).toBeTruthy());
    expect(container.textContent).toContain("2 مسودة");
    expect(container.textContent).toContain("توجد مسودات أخرى غير ظاهرة");
    expect(container.querySelectorAll('[data-testid="draft-review-card"]')).toHaveLength(2);
    expect(container.querySelectorAll('[data-testid="draft-review-task-row"]')).toHaveLength(2);
  });
});

describe("Phase 12 drift recheck — card labels", () => {
  it("normalizes clean/drifted/failed distinctly; inconsistent is unchecked", () => {
    const clean = normalizeDraftReview({
      ...purchase(),
      drift_checked: true,
      drift_detected: false,
      drift_checked_at: "2026-12-12T00:01:00Z",
      drifted_scope_ids: [],
      drift_check_reason: null,
    });
    expect(clean.driftChecked).toBe(true);
    expect(clean.drifted).toBe(false);
    const failed = normalizeDraftReview({
      ...purchase(),
      drift_checked: false,
      drift_detected: null,
      drift_check_reason: "reader_failed",
    });
    expect(failed.driftChecked).toBe(false);
    expect(failed.driftCheckReason).toBe("reader_failed");
    const inconsistent = normalizeDraftReview({
      ...purchase(),
      drift_checked: true,
      drift_detected: null,
    });
    expect(inconsistent.driftChecked).toBe(false);
    expect(inconsistent.drifted).toBe(false);
  });

  it("clean and failed labels render distinctly from unchecked", () => {
    const clean = normalizeDraftReview({
      ...purchase(),
      drift_checked: true,
      drift_detected: false,
    });
    const a = wrap(<DraftReviewCard data={clean} now={NOW} />);
    expect(a.container.textContent).toContain("ما زالت كما جُهّزت تمامًا");
    a.unmount();
    const failed = normalizeDraftReview({
      ...purchase(),
      drift_check_reason: "reader_failed",
    });
    const b = wrap(<DraftReviewCard data={failed} now={NOW} />);
    expect(b.container.textContent).toContain("لم نستطع مراجعة القيمة الآن");
    b.unmount();
  });

  it("opening details fetches the detail recheck once and merges drift only", async () => {
    const data = normalizeDraftReview({ ...purchase(), drift_check_reason: "detail_only" });
    const detail = normalizeDraftReview({
      ...purchase(),
      drift_checked: true,
      drift_detected: true,
      drifted_scope_ids: ["var-1@wh-1"],
    });
    const onFetchDetail = vi.fn(async () => detail);
    const { container } = wrap(
      <DraftReviewCard data={data} now={NOW} onFetchDetail={onFetchDetail} />,
    );
    expect(onFetchDetail).not.toHaveBeenCalled();
    expect(container.textContent).toContain("لم تُراجع مرة أخرى");
    fireEvent.click(screen.getByRole("button", { name: /عرض كل البنود/ }));
    await waitFor(() =>
      expect(container.textContent).toContain("تغيّرت القيمة منذ وقت التجهيز"),
    );
    expect(onFetchDetail).toHaveBeenCalledTimes(1);
    expect(onFetchDetail).toHaveBeenCalledWith("plan-11");
  });

  it("detail fetch failure is the failed label, never clean", async () => {
    const data = normalizeDraftReview({ ...purchase(), drift_check_reason: "detail_only" });
    const onFetchDetail = vi.fn(async () => {
      throw { status: 500 };
    });
    const { container } = wrap(
      <DraftReviewCard data={data} now={NOW} onFetchDetail={onFetchDetail} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /عرض كل البنود/ }));
    await waitFor(() =>
      expect(container.textContent).toContain("لم نستطع مراجعة القيمة الآن"),
    );
    expect(container.textContent).not.toContain("ما زالت كما جُهّزت تمامًا");
  });
});

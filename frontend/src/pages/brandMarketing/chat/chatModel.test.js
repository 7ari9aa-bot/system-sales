import { describe, expect, it } from "vitest";
import {
  contextLabel,
  contextSelection,
  errorAr,
  groupRecents,
  isBrainOffMessage,
  isThreadsUnavailable,
  mergeMessages,
  normalizeMessage,
  normalizeMessages,
  normalizeThreads,
  systemNoticeLabel,
  threadTitle,
} from "./chatModel";

describe("brand marketing chat model", () => {
  it("groups recents into today / yesterday / older, newest first", () => {
    const now = new Date("2026-12-14T18:00:00");
    const threads = normalizeThreads({
      items: [
        { id: "old", title: "قديمة", updated_at: "2026-12-10T10:00:00" },
        { id: "today", title: "اليوم", updated_at: "2026-12-14T09:00:00" },
        { id: "yday", title: "أمس", updated_at: "2026-12-13T23:00:00" },
      ],
    });
    expect(threads.map((t) => t.id)).toEqual(["today", "yday", "old"]);
    const groups = groupRecents(threads, now);
    expect(groups.map((g) => g.label)).toEqual(["اليوم", "أمس", "أقدم من ذلك"]);
    expect(groups[0].threads[0].id).toBe("today");
  });

  it("context chip label is human and never carries the raw id or kind", () => {
    const label = contextLabel({ kind: "spec", id: "9f3-secret-id", label: "تشكيلة الشتا" });
    expect(label).toBe("منشور: تشكيلة الشتا");
    expect(label).not.toContain("9f3-secret-id");
    expect(label).not.toContain("spec");
    expect(contextLabel({ kind: "mystery", id: "x1" })).toBe("عنصر محدد");
    expect(contextLabel(null)).toBeNull();
  });

  it("wire selection strips the display label", () => {
    expect(
      contextSelection({ kind: "spec", id: 42, label: "منشور", revision: 3, spec_hash: "h" }),
    ).toEqual({ kind: "spec", id: "42", revision: 3, spec_hash: "h" });
    expect(contextSelection({ label: "منشور" })).toBeNull();
    expect(contextSelection(null)).toBeNull();
  });

  it("merge replaces the optimistic bubble by idempotency key, no duplicates", () => {
    const current = [
      { id: "local-k1", role: "merchant", body: "جهز منشور", status: "pending", idempotency_key: "k1", cards: [] },
    ];
    const merged = mergeMessages(current, [
      { id: "m1", role: "merchant", body: "جهز منشور", status: "sent", idempotency_key: "k1", cards: [] },
      { id: "m2", role: "assistant", body: "تمام", status: "sent", idempotency_key: null, cards: [] },
      { id: "m2", role: "assistant", body: "تمام", status: "sent", idempotency_key: null, cards: [] },
    ]);
    expect(merged.map((m) => m.id)).toEqual(["m1", "m2"]);
    expect(merged[0].status).toBe("sent");
  });

  it("normalizes message roles and drops id-less rows", () => {
    const rows = normalizeMessages({
      items: [
        { id: 1, role: "user", content: "أهلا" },
        { role: "assistant", body: "بدون معرف" },
        { id: 2, role: "assistant", body: "رد", cards: [{ kind: "status", title: "الحالة" }] },
      ],
    });
    expect(rows).toHaveLength(2);
    expect(rows[0].role).toBe("merchant");
    expect(rows[1].cards[0].kind).toBe("status");
  });

  it("thread title falls back to preview, then a plain label", () => {
    expect(threadTitle({ title: "حملة الشتا" })).toBe("حملة الشتا");
    expect(threadTitle({ last_message_preview: "جهز منشور للجواكت" })).toBe("جهز منشور للجواكت");
    expect(threadTitle({})).toBe("محادثة بدون عنوان");
  });

  it("errors are Arabic-only and 404/501 mean the surface is unavailable", () => {
    expect(errorAr({ status: 404 })).toContain("غير مفعَّل");
    expect(errorAr({ status: 500, message: "Internal Server Error: boom" })).not.toContain("boom");
    expect(errorAr({ status: 422, message: "اكتب سبب التعديل الأول" })).toBe("اكتب سبب التعديل الأول");
    expect(isThreadsUnavailable({ status: 404 })).toBe(true);
    expect(isThreadsUnavailable({ status: 501 })).toBe(true);
    expect(isThreadsUnavailable({ status: 500 })).toBe(false);
  });

  it("brain-off is read from provenance, not from copy", () => {
    expect(isBrainOffMessage({ provenance: { reason: "brain_not_configured" } })).toBe(true);
    expect(isBrainOffMessage({ body: "عقل التسويق غير مفعَّل", provenance: null })).toBe(false);
  });

  it("server failed status survives normalization and merge", () => {
    const failed = normalizeMessage({ id: "a1", role: "assistant", body: "وقع", status: "failed" });
    expect(failed.status).toBe("failed");
    expect(normalizeMessage({ id: "a2", role: "assistant", body: "تمام", status: "completed" }).status)
      .toBe("sent");
    const merged = mergeMessages(
      [{ id: "a1", role: "assistant", body: "…", status: "pending", cards: [] }],
      [failed],
    );
    expect(merged[0].status).toBe("failed");
  });

  it("system notices are labelled by provenance, model replies are not", () => {
    expect(systemNoticeLabel({ role: "assistant", provenance: { reason: "brain_not_configured" } }))
      .toContain("تنبيه من النظام");
    expect(systemNoticeLabel({ role: "assistant", provenance: { reason: "element_ambiguous" } }))
      .toContain("تنبيه من النظام");
    expect(systemNoticeLabel({ role: "assistant", provenance: { model: "brain-1" } })).toBeNull();
    expect(systemNoticeLabel({ role: "merchant", provenance: { reason: "brain_not_configured" } }))
      .toBeNull();
  });
});

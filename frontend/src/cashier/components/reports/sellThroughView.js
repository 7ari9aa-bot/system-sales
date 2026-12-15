/**
 * What the sell-through tab draws, as plain data: the columns, the totals row and the sentences the
 * shopkeeper acts on. No React here, so every rule is tested by calling it.
 *
 * The question this answers is "which size is running out and which one sits". So a size is read
 * three ways from its share sold: running out (most of it sold, little left), sitting (a lot left,
 * little sold), or in between. The cut-offs are display hints only and are named constants here; the
 * numbers themselves come from the server and are never recomputed.
 */
import { fmtInt } from "@/cashier/lib/format";
import { variantLabel } from "@/cashier/components/reports/profitView";
import { localize } from "@/cashier/lib/reportText";

export { errorKind } from "@/cashier/components/reports/profitView";

/** At or above this share sold a size is nearly gone. */
export const RUNNING_OUT_FROM = 70;
/** At or below this share sold, with stock left, a size is sitting on the shelf. */
export const SITTING_UNTIL = 20;

/** The share as text, or a dash when there is nothing to be a share of. */
export function shareLabel(share) {
  if (share === null || share === undefined) return "—";
  const text = Number(share).toFixed(1);
  return `${text === "-0.0" ? "0.0" : text}٪`;
}

/**
 * "out" (running out), "sitting", or "" for a size in between. A size with nothing left is "out"
 * only when it sold; a size with nothing sold and nothing left has no share and is neither.
 */
export function stockState(row) {
  const share = row?.share;
  if (share === null || share === undefined) return "";
  if (share >= RUNNING_OUT_FROM) return "out";
  if (share <= SITTING_UNTIL && Number(row?.unitsOnHand) > 0) return "sitting";
  return "";
}

export const STATE_TEXT = { out: "قارب على النفاد", sitting: "راكد", "": "" };

/** The bar width, clamped to 0..100 so a bad figure can never draw outside its cell. */
export function barWidth(share) {
  if (share === null || share === undefined) return 0;
  return Math.max(0, Math.min(100, Number(share) || 0));
}

export function sellThroughColumns(t) {
  return [
    {
      key: "variant",
      header: localize(t, "cashier.reports.col.item", "الصنف"),
      tone: () => "main",
      text: (r) => variantLabel(r, t).title,
      sub: (r) =>
        [variantLabel(r, t).detail, r.smallSample ? localize(t, "cashier.reports.smallSample", "عيّنة صغيرة") : ""]
          .filter(Boolean)
          .join(" • "),
    },
    { key: "season", header: localize(t, "cashier.reports.col.season", "الموسم"), tone: () => "muted", text: (r) => r.season || "—" },
    { key: "sold", header: localize(t, "cashier.reports.col.sold", "المُباع"), align: "center", tone: () => "", text: (r) => fmtInt(r.unitsSold) },
    {
      key: "onHand",
      header: localize(t, "cashier.reports.col.onHand", "المتبقي"),
      align: "center",
      tone: (r) => (Number(r.unitsOnHand) === 0 && Number(r.unitsSold) > 0 ? "loss" : ""),
      text: (r) => fmtInt(r.unitsOnHand),
    },
    {
      key: "share",
      header: localize(t, "cashier.reports.col.shareSold", "نسبة ما بيع"),
      align: "center",
      tone: (r) => (stockState(r) === "out" ? "strong" : "muted"),
      text: (r) => shareLabel(r.share),
      bar: (r) => barWidth(r.share),
    },
    {
      key: "state",
      header: localize(t, "cashier.reports.col.state", "الحالة"),
      align: "center",
      tone: (r) => (stockState(r) === "out" ? "loss" : "muted"),
      text: (r) => localize(t, stockState(r) === "out" ? "cashier.reports.stateOut" : "cashier.reports.stateSitting", STATE_TEXT[stockState(r)]),
    },
  ];
}

/** The totals row, keyed by the same column keys so ReportTable lays it out under the rows. */
export function sellThroughTotalsRow(totals, t) {
  if (!totals) return null;
  return {
    variant: localize(t, "cashier.reports.total", "الإجمالي"),
    season: "",
    sold: fmtInt(totals.unitsSold),
    onHand: fmtInt(totals.unitsOnHand),
    share: shareLabel(totals.share),
    state: "",
  };
}

/** How many sizes are running out and how many sit, for the line above the table. */
export function stateCounts(rows = []) {
  let out = 0;
  let sitting = 0;
  for (const r of rows ?? []) {
    const s = stockState(r);
    if (s === "out") out += 1;
    else if (s === "sitting") sitting += 1;
  }
  return { out, sitting };
}

export function sellThroughSummary(rows = [], t) {
  const { out, sitting } = stateCounts(rows);
  const parts = [];
  if (out > 0) parts.push(localize(t, "cashier.reports.sellSummaryOut", "{n} مقاس قارب على النفاد", { n: fmtInt(out) }));
  if (sitting > 0) parts.push(localize(t, "cashier.reports.sellSummarySitting", "{n} مقاس راكد", { n: fmtInt(sitting) }));
  return parts.join(" • ");
}

/** The notice shown INSTEAD of the table when the request failed; null when there is nothing to say. */
export function sellThroughErrorNotice(error, kind, t) {
  if (!error) return null;
  if (kind === "forbidden" || kind === "unauthorized") {
    return {
      kind,
      tone: "forbidden",
      message: localize(t, "cashier.reports.sellForbidden", "تقرير نسبة البيع يتضمن تكلفة الشراء، فهو لصاحب المتجر، ولا يراه المدير إلا إذا سمح صاحب المتجر بذلك من إعدادات المستخدمين. اطلبه من صاحب المتجر إن كنت تحتاجه."),
    };
  }
  if (kind === "offline") {
    return { kind, tone: "failed", message: localize(t, "cashier.reports.offline", "تعذّر الوصول إلى الخادم. تأكد من الاتصال وأعد المحاولة.") };
  }
  return { kind, tone: "failed", message: localize(t, "cashier.reports.sellLoadFailed", "تعذّر تحميل تقرير نسبة البيع. حاول مرة أخرى.") };
}

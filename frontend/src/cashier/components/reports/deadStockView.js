/**
 * What the dead-stock tab draws, as plain data. The rule this file keeps: an unknown cost is shown
 * as unknown (a dash and a warning), NEVER as zero. A size that ties up money we cannot price is the
 * one the owner most needs to look at, and "0" would tell them it costs nothing to keep.
 */
import { fmtInt } from "@/cashier/lib/format";
import { moneyCell, variantLabel } from "@/cashier/components/reports/profitView";
import { localize } from "@/cashier/lib/reportText";

export { errorKind } from "@/cashier/components/reports/profitView";

/** Days since the last sale as text: a number of days, or "لم يُبع" for a size that never sold. */
export function sinceLabel(row, t) {
  if (row?.daysSinceSale === null || row?.daysSinceSale === undefined) return localize(t, "cashier.reports.neverSold", "لم يُبع");
  return localize(t, "cashier.reports.days", "{n} يوم", { n: fmtInt(row.daysSinceSale) });
}

/** The value at cost, or a dash when the cost is unknown. Never "0.00" for an unknown cost. */
export function valueLabel(row) {
  return row?.costKnown && row?.value !== null && row?.value !== undefined ? moneyCell(row.value) : "—";
}

export function deadStockColumns(t) {
  return [
    {
      key: "variant",
      header: localize(t, "cashier.reports.col.item", "الصنف"),
      tone: () => "main",
      text: (r) => variantLabel(r, t).title,
      sub: (r) => variantLabel(r, t).detail,
    },
    { key: "season", header: localize(t, "cashier.reports.col.season", "الموسم"), tone: () => "muted", text: (r) => r.season || "—" },
    { key: "onHand", header: localize(t, "cashier.reports.col.onHand", "المتبقي"), align: "center", tone: () => "", text: (r) => fmtInt(r.unitsOnHand) },
    {
      key: "since",
      header: localize(t, "cashier.reports.col.sinceSale", "من آخر بيع"),
      align: "center",
      tone: (r) => (r.daysSinceSale === null ? "loss" : "muted"),
      text: (r) => sinceLabel(r, t),
      sub: (r) =>
        r.daysOnShelf === null || r.daysOnShelf === undefined
          ? ""
          : localize(t, "cashier.reports.onShelfSub", "على الرف من {n} يوم", { n: fmtInt(r.daysOnShelf) }),
    },
    {
      key: "value",
      header: localize(t, "cashier.reports.col.valueAtCost", "قيمته بالتكلفة"),
      align: "end",
      tone: (r) => (r.costKnown ? "strong" : "loss"),
      text: (r) => valueLabel(r),
    },
  ];
}

/** The totals row. The value is the KNOWN part only; the warning says when it is not the whole. */
export function deadStockTotalsRow(totals, t) {
  if (!totals) return null;
  return {
    variant: localize(t, "cashier.reports.total", "الإجمالي"),
    season: "",
    onHand: fmtInt(totals.unitsOnHand),
    since: "",
    value: moneyCell(totals.value),
  };
}

/**
 * The warning when some sizes have no booked cost, or null when every cost is known. Only the
 * server's own "complete" counts: a missing flag is not a promise, so it also warns.
 */
export function costGapWarning(totals, t) {
  if (!totals) return null;
  const n = Number(totals.withoutCost) || 0;
  if (totals.costIsComplete === true && n === 0) return null;
  if (n > 0) {
    return localize(t, "cashier.reports.deadCostGap", "القيمة الإجمالية ناقصة: {n} مقاس ما له تكلفة شراء مسجّلة، فلم يُحتسب في الرقم. سجّل فواتير الشراء وستكتمل.", { n: fmtInt(n) });
  }
  return localize(t, "cashier.reports.deadCostGapSome", "القيمة الإجمالية قد تكون ناقصة: ليست كل المقاسات لها تكلفة شراء مسجّلة.");
}

/** The header sentence: how long counts as dead. null when the server did not say. */
export function deadStockHeader(days, t) {
  return days ? localize(t, "cashier.reports.deadHeader", "مقاسات فيها رصيد ولم تُبع منذ {n} يوم أو أكثر", { n: fmtInt(days) }) : null;
}

/** The notice shown INSTEAD of the table when the request failed; null when there is nothing to say. */
export function deadStockErrorNotice(error, kind, t) {
  if (!error) return null;
  if (kind === "forbidden" || kind === "unauthorized") {
    return {
      kind,
      tone: "forbidden",
      message: localize(t, "cashier.reports.deadForbidden", "تقرير المخزون الراكد يتضمن تكلفة الشراء، فهو لصاحب المتجر، ولا يراه المدير إلا إذا سمح صاحب المتجر بذلك من إعدادات المستخدمين. اطلبه من صاحب المتجر إن كنت تحتاجه."),
    };
  }
  if (kind === "offline") {
    return { kind, tone: "failed", message: localize(t, "cashier.reports.offline", "تعذّر الوصول إلى الخادم. تأكد من الاتصال وأعد المحاولة.") };
  }
  return { kind, tone: "failed", message: localize(t, "cashier.reports.deadLoadFailed", "تعذّر تحميل تقرير المخزون الراكد. حاول مرة أخرى.") };
}

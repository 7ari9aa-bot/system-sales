/**
 * What the stock-age tab draws, as plain data: the age buckets with their value at cost,
 * then the oldest sizes by name. Unknown cost is a dash and a warning, never zero -- the
 * same rule as dead stock, because it is the same money.
 */
import { fmtInt } from "@/cashier/lib/format";
import { moneyCell, variantLabel } from "@/cashier/components/reports/profitView";
import { valueLabel } from "@/cashier/components/reports/deadStockView";
import { localize } from "@/cashier/lib/reportText";

export { errorKind } from "@/cashier/components/reports/profitView";

/** A bucket's shop-language name: "من 31 إلى 60 يوم" as the server bounded it. */
export function bucketLabel(bucket, t) {
  if (!bucket) return "—";
  if (bucket.toDays === null || bucket.toDays === undefined) {
    return localize(t, "cashier.reports.bucketOver", "أكثر من {n} يوم", { n: fmtInt(bucket.fromDays - 1) });
  }
  if (bucket.fromDays === 0) {
    return localize(t, "cashier.reports.bucketUpTo", "حتى {n} يوم", { n: fmtInt(bucket.toDays) });
  }
  return localize(t, "cashier.reports.bucketRange", "من {a} إلى {b} يوم", {
    a: fmtInt(bucket.fromDays),
    b: fmtInt(bucket.toDays),
  });
}

export function stockAgeBucketColumns(t) {
  return [
    { key: "bucket", header: localize(t, "cashier.reports.col.age", "عمر الرف"), tone: () => "main", text: (r) => bucketLabel(r, t) },
    { key: "variants", header: localize(t, "cashier.reports.col.sizes", "المقاسات"), align: "center", tone: () => "", text: (r) => fmtInt(r.variants) },
    { key: "onHand", header: localize(t, "cashier.reports.col.onHand", "المتبقي"), align: "center", tone: () => "", text: (r) => fmtInt(r.unitsOnHand) },
    {
      key: "value",
      header: localize(t, "cashier.reports.col.valueAtCost", "قيمته بالتكلفة"),
      align: "end",
      tone: (r) => (r.costIsComplete ? "strong" : "loss"),
      text: (r) => moneyCell(r.value),
      sub: (r) =>
        r.withoutCost > 0
          ? localize(t, "cashier.reports.withoutCostSub", "{n} مقاس من غير تكلفة", { n: fmtInt(r.withoutCost) })
          : "",
    },
  ];
}

export function stockAgeBucketTotalsRow(totals, t) {
  if (!totals) return null;
  return {
    bucket: localize(t, "cashier.reports.total", "الإجمالي"),
    variants: fmtInt(totals.variants),
    onHand: fmtInt(totals.unitsOnHand),
    value: moneyCell(totals.value),
  };
}

export function stockAgeColumns(t) {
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
      key: "age",
      header: localize(t, "cashier.reports.col.daysOnShelf", "على الرف من"),
      align: "center",
      tone: (r) => (Number(r.daysOnShelf) > 90 ? "loss" : "muted"),
      text: (r) =>
        r.daysOnShelf === null || r.daysOnShelf === undefined
          ? "—"
          : localize(t, "cashier.reports.days", "{n} يوم", { n: fmtInt(r.daysOnShelf) }),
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

/** The warning when some sizes have no booked cost; only the server's "complete" silences it. */
export function stockAgeCostWarning(totals, t) {
  if (!totals) return null;
  const n = Number(totals.withoutCost) || 0;
  if (totals.costIsComplete === true && n === 0) return null;
  if (n > 0) {
    return localize(t, "cashier.reports.ageCostGap", "القيمة الإجمالية ناقصة: {n} مقاس ما له تكلفة شراء مسجّلة، فلم يُحتسب في الرقم. سجّل فواتير الشراء وستكتمل.", { n: fmtInt(n) });
  }
  return localize(t, "cashier.reports.ageCostGapSome", "القيمة الإجمالية قد تكون ناقصة: ليست كل المقاسات لها تكلفة شراء مسجّلة.");
}

/** The notice shown INSTEAD of the tables when the request failed. */
export function stockAgeErrorNotice(error, kind, t) {
  if (!error) return null;
  if (kind === "forbidden" || kind === "unauthorized") {
    return {
      kind,
      tone: "forbidden",
      message: localize(t, "cashier.reports.ageForbidden", "تقرير عمر المخزون يتضمن تكلفة الشراء، فهو لصاحب المتجر، ولا يراه المدير إلا إذا سمح صاحب المتجر بذلك من إعدادات المستخدمين. اطلبه من صاحب المتجر إن كنت تحتاجه."),
    };
  }
  if (kind === "offline") {
    return { kind, tone: "failed", message: localize(t, "cashier.reports.offline", "تعذّر الوصول إلى الخادم. تأكد من الاتصال وأعد المحاولة.") };
  }
  return { kind, tone: "failed", message: localize(t, "cashier.reports.ageLoadFailed", "تعذّر تحميل تقرير عمر المخزون. حاول مرة أخرى.") };
}

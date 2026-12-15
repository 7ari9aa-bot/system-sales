/**
 * What the reorder tab draws, as plain data: sizes at or under the shop's own level, how
 * fast they are leaving, and how many days what is left covers. A small sample reads
 * "بيع قليل" where a cover number would go -- the server refused to guess, and the screen
 * does not guess either.
 */
import { fmtInt } from "@/cashier/lib/format";
import { variantLabel } from "@/cashier/components/reports/profitView";
import { branchLabel, localize } from "@/cashier/lib/reportText";

export { errorKind } from "@/cashier/components/reports/profitView";

/** Days of cover as text, or the small-sample refusal in shop words. */
export function coverLabel(row, t) {
  if (row?.daysOfCover === null || row?.daysOfCover === undefined) {
    return localize(t, "cashier.reports.smallSample", "عيّنة صغيرة");
  }
  if (row.daysOfCover === 0) return localize(t, "cashier.reports.coverOut", "نفد");
  return localize(t, "cashier.reports.coverDays", "يكفي {n} يوم", {
    n: Number(row.daysOfCover).toFixed(1),
  });
}

/** Selling rate as text: pieces per day over the window, or the refusal. */
export function velocityLabel(row, t) {
  if (row?.velocityPerDay === null || row?.velocityPerDay === undefined) {
    return localize(t, "cashier.reports.velocityUnknown", "مبيعات قليلة للحكم");
  }
  return localize(t, "cashier.reports.velocityPerDay", "{n} قطعة/يوم", {
    n: Number(row.velocityPerDay).toFixed(2),
  });
}

export function reorderColumns(t) {
  return [
    {
      key: "variant",
      header: localize(t, "cashier.reports.col.item", "الصنف"),
      tone: () => "main",
      text: (r) => variantLabel(r, t).title,
      sub: (r) => [variantLabel(r, t).detail, branchLabel(r.branch, t)].filter(Boolean).join(" • "),
    },
    {
      key: "onHand",
      header: localize(t, "cashier.reports.col.onHand", "المتبقي"),
      align: "center",
      tone: (r) => (r.status === "out" ? "loss" : "strong"),
      text: (r) => fmtInt(r.unitsOnHand),
      sub: (r) =>
        localize(t, "cashier.reports.reorderLevelSub", "الحد {n}", { n: fmtInt(r.reorderLevel) }) +
        (r.levelSource === "shop_default"
          ? localize(t, "cashier.reports.levelShopDefault", " (حد المحل العام)")
          : ""),
    },
    {
      key: "velocity",
      header: localize(t, "cashier.reports.col.velocity", "سرعة البيع"),
      align: "center",
      tone: () => "muted",
      text: (r) => velocityLabel(r, t),
      sub: (r) =>
        localize(t, "cashier.reports.netSoldWindow", "باع {n} صافي في الفترة", {
          n: fmtInt(r.netUnitsSoldWindow),
        }),
    },
    {
      key: "cover",
      header: localize(t, "cashier.reports.col.cover", "التغطية"),
      align: "center",
      tone: (r) => (r.status === "out" || (r.daysOfCover !== null && r.daysOfCover <= 7) ? "loss" : ""),
      text: (r) => coverLabel(r, t),
    },
    {
      key: "suggested",
      header: localize(t, "cashier.reports.col.suggested", "اطلب على الأقل"),
      align: "center",
      tone: () => "strong",
      text: (r) => fmtInt(r.suggestedQuantity),
    },
  ];
}

export function reorderTotalsRow(totals, t) {
  if (!totals) return null;
  return {
    variant: localize(t, "cashier.reports.total", "الإجمالي"),
    onHand: "",
    velocity: "",
    cover: "",
    suggested: fmtInt(totals.suggestedUnits),
  };
}

/** The line above the table: how many alerts, how many already out, how many stay quiet. */
export function reorderSummary(totals, windowDays, t) {
  if (!totals) return "";
  const parts = [
    localize(t, "cashier.reports.reorderSummaryAlerts", "{n} مقاس عند الحد أو تحته", {
      n: fmtInt(totals.alerts),
    }),
  ];
  if (totals.outOfStock > 0) {
    parts.push(
      localize(t, "cashier.reports.reorderSummaryOut", "منها {n} نفد تمامًا", {
        n: fmtInt(totals.outOfStock),
      }),
    );
  }
  if (windowDays) {
    parts.push(
      localize(t, "cashier.reports.reorderSummaryWindow", "سرعة البيع من آخر {n} يوم", {
        n: fmtInt(windowDays),
      }),
    );
  }
  if (totals.quietVariants > 0) {
    parts.push(
      localize(t, "cashier.reports.reorderSummaryQuiet", "{n} مقاس حدّه صفر، فلا تنبيه له", {
        n: fmtInt(totals.quietVariants),
      }),
    );
  }
  return parts.join(" • ");
}

/** The notice shown INSTEAD of the table when the request failed. */
export function reorderErrorNotice(error, kind, t) {
  if (!error) return null;
  if (kind === "forbidden" || kind === "unauthorized") {
    return {
      kind,
      tone: "forbidden",
      message: localize(t, "cashier.reports.reorderForbidden", "تنبيه إعادة الطلب لصاحب المتجر والمدير، ولا يراه المدير إلا إذا سمح صاحب المتجر بذلك من إعدادات المستخدمين. اطلبه من صاحب المتجر إن كنت تحتاجه."),
    };
  }
  if (kind === "offline") {
    return { kind, tone: "failed", message: localize(t, "cashier.reports.offline", "تعذّر الوصول إلى الخادم. تأكد من الاتصال وأعد المحاولة.") };
  }
  return { kind, tone: "failed", message: localize(t, "cashier.reports.reorderLoadFailed", "تعذّر تحميل تنبيه إعادة الطلب. حاول مرة أخرى.") };
}

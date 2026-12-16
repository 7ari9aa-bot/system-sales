/**
 * What the profit report draws, as plain data: the columns, the cells of a row, the totals row, and
 * the one warning the books demand. Kept out of the .jsx so every rule here can be tested by calling
 * it, with no React and no Radix Select in the way.
 *
 * Two things are deliberately NOT smoothed over:
 *  - a loss-making item has a negative profit and a negative margin, and it must read as a loss;
 *  - a sale whose cost the ledger could not cover carries no cost, so the profit is too high.
 *    The server says how many pieces that is (units_without_cost / cost_is_complete); this file
 *    turns that into a sentence the shopkeeper can act on, and never hides it in a footnote.
 */
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { marginLabel } from "@/cashier/api/profitReport";
import { branchLabel, localize } from "@/cashier/lib/reportText";

/** Money for a cell. fmtMoney alone: it keeps the minus INSIDE the bidi isolate with the
 *  amount and pins ج.م in that order -- a minus prefixed outside the isolate jumped to the
 *  far side of the cell in RTL and the sign read as م.ج (live review). A loss that rounds
 *  to nothing reads 0.00, never -0.00. */
export function moneyCell(value) {
  return fmtMoney(Number(value) || 0);
}

/** The profit cell is the one a shopkeeper scans first, so a loss is marked for the red class. */
export const isLoss = (row) => Number(row?.profit) < 0;

/**
 * The variant cell: the model, with colour and size under it. A variant with no model still gets a
 * readable label instead of an empty cell, and a missing colour/size is left out rather than
 * printed as a bare " / ".
 */
export function variantLabel(row, t) {
  const model = String(row?.model ?? "").trim();
  const parts = [row?.colour, row?.size].map((v) => String(v ?? "").trim()).filter(Boolean);
  return { title: model || localize(t, "cashier.reports.unnamedItem", "بند بلا اسم"), detail: parts.join(" / ") };
}

/**
 * The units cell: sold, and returned when anything came back. A return is why a row's revenue is
 * lower than its sales, so it is shown next to the sold count instead of being folded in.
 */
export function unitsText(row, t) {
  const sold = fmtInt(row?.unitsSold);
  const back = Number(row?.unitsReturned) || 0;
  return back > 0 ? `${sold} ${localize(t, "cashier.reports.returnedParen", "(مرتجع {n})", { n: fmtInt(back) })}` : sold;
}

/** The row marker for a cost that is an estimate: a return gave back an averaged cost, not a booked one. */
export const estimateMark = (row) => (row?.costIsEstimate ? "≈" : "");

/**
 * The columns of the table, as data: each cell's TEXT and the TONE it is drawn in. No React here,
 * so a test can ask a column what it would print for a loss-making row without rendering anything.
 * Keys match profitTotalsRow() so ReportTable lays the totals row under the same columns.
 *
 * Tones: "main" (the model), "strong" (a figure that matters), "muted" (a secondary figure),
 * "loss" (red: a negative figure the shopkeeper must see as a loss), "" (plain).
 */
export function profitColumns(t) {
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
    { key: "material", header: localize(t, "cashier.reports.col.material", "الخامة"), tone: () => "muted", text: (r) => r.material || "—" },
    { key: "units", header: localize(t, "cashier.reports.col.pieces", "القطع"), align: "center", tone: () => "", text: (r) => unitsText(r, t) },
    { key: "revenue", header: localize(t, "cashier.reports.col.revenue", "الإيراد"), align: "end", tone: () => "", text: (r) => moneyCell(r.revenue) },
    { key: "cost", header: localize(t, "cashier.reports.col.cost", "التكلفة"), align: "end", tone: () => "muted", text: (r) => moneyCell(r.cost) },
    {
      key: "profit",
      header: localize(t, "cashier.reports.col.profit", "الربح"),
      align: "end",
      tone: (r) => (isLoss(r) ? "loss" : "strong"),
      text: (r) => moneyCell(r.profit),
      mark: estimateMark,
    },
    {
      key: "margin",
      header: localize(t, "cashier.reports.col.margin", "الهامش"),
      align: "center",
      tone: (r) => (isLoss(r) ? "loss" : ""),
      text: (r) => marginLabel(r.margin),
    },
  ];
}

/**
 * The warning the books require, or null when every sold piece had a real cost.
 * The count is the larger of the server's total and the sum over the rows: never added twice, and
 * never understated when the totals object is missing.
 */
export function costWarning(totals, rows = [], t) {
  const fromTotals = Number(totals?.unitsWithoutCost) || 0;
  const fromRows = (rows ?? []).reduce((sum, r) => sum + (Number(r?.unitsWithoutCost) || 0), 0);
  const pieces = Math.max(fromTotals, fromRows);
  if (totals?.costIsComplete !== false && pieces === 0) return null;
  if (pieces > 0) {
    return localize(t, "cashier.reports.costWarning", "ربح أعلى من الحقيقة: {n} قطعة بيعت دون تكلفة شراء مسجّلة، فتكلفتها محسوبة صفرًا. سجّل فواتير الشراء وسيُصحَّح الرقم.", { n: fmtInt(pieces) });
  }
  return localize(t, "cashier.reports.costWarningSome", "ربح أعلى من الحقيقة: ليست كل القطع المباعة لها تكلفة شراء مسجّلة. سجّل فواتير الشراء وسيُصحَّح الرقم.");
}

/**
 * What a return's cost really is. The ledger books no cost on a return, so the report gives back an
 * ESTIMATE: the sale's average cost per unit times the pieces that came back. A figure that is an
 * estimate must never look like a booked one, so the shopkeeper is told, next to the table.
 * Null when nothing came back.
 */
export function returnCostNotice(totals, t) {
  const pieces = Number(totals?.unitsReturned) || 0;
  if (pieces <= 0) return null;
  const shelved = Number(totals?.unitsReturnedToShelf) || 0;
  const gone = Math.max(0, pieces - shelved);
  const byState = CONDITION_WORDS(totals?.returnedByCondition, t);
  const baseText = localize(t, "cashier.reports.returnCostNotice", "تكلفة المرتجعات مقدّرة: {n} قطعة رجعت، وتكلفتها محسوبة بمتوسط تكلفة البيع، لأن المخزن لا يسجّل تكلفة على المرتجع.", { n: fmtInt(pieces) });
  return baseText + (gone > 0 ? localize(t, "cashier.reports.returnCostSplit", " منها {shelved} عادت إلى المخزن (وأُعيدت تكلفتها) و{gone} أُزيلت (وبقيت تكلفتها على المحل).", { shelved: fmtInt(shelved), gone: fmtInt(gone) }) : "") + (byState ? localize(t, "cashier.reports.returnConditions", " الحالات: {states}.", { states: byState }) : "");
}

/** "sellable 2، damaged 1" in the shop's words, for the note under the table. */
function CONDITION_WORDS(byCondition, t) {
  const words = {
    sellable: "سليمة",
    quarantine: "تحت الفحص",
    damaged: "تالفة",
    writeoff: "شطب",
    supplier: "للمورد",
    unstated: "من غير حالة",
  };
  return Object.entries(byCondition ?? {})
    .filter(([, units]) => Number(units) > 0)
    .map(([state, units]) => `${localize(t, `cashier.reports.condition.${state}`, words[state] ?? state)} ${fmtInt(units)}`)
    .join("، ");
}

/**
 * Why a request failed, as the screen needs to tell it. No permission is a different message from
 * a network failure: telling a till operator "try again" when they may not see cost and profit
 * would be advice that never works.
 */
export function errorKind(error) {
  const status = Number(error?.status);
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  // A real 0 is the api layer's own network/timeout code. An error with no status at all is not a
  // network failure, and telling the owner "check your connection" would send them to the wrong place.
  if (status === 0) return "offline";
  return "failed";
}

/**
 * The notice the profit tab shows INSTEAD of a table when the request failed: null when there is
 * nothing to say. The no-permission answer is not an error to retry — it names who can open the
 * report, because a cashier seeing "try again" would try forever.
 */
export function profitErrorNotice(error, t) {
  if (!error) return null;
  const kind = errorKind(error);
  if (kind === "forbidden" || kind === "unauthorized") {
    return {
      kind,
      tone: "forbidden",
      message: localize(t, "cashier.reports.profitForbidden", "تقرير الربح يتضمن تكلفة الشراء وأرباح المتجر، فهو لصاحب المتجر، ولا يراه المدير إلا إذا سمح صاحب المتجر بذلك من إعدادات المستخدمين. اطلبه من صاحب المتجر إن كنت تحتاجه."),
    };
  }
  if (kind === "offline") {
    return { kind, tone: "failed", message: localize(t, "cashier.reports.offline", "تعذّر الوصول إلى الخادم. تأكد من الاتصال وأعد المحاولة.") };
  }
  return { kind, tone: "failed", message: localize(t, "cashier.reports.profitLoadFailed", "تعذّر تحميل تقرير الربح. حاول مرة أخرى.") };
}

/** The totals row, keyed by the same column keys so ReportTable lays it out under the rows. */
export function profitTotalsRow(totals, t) {
  if (!totals) return null;
  return {
    variant: localize(t, "cashier.reports.total", "الإجمالي"),
    season: "",
    material: "",
    units: fmtInt(totals.unitsSold),
    revenue: moneyCell(totals.revenue),
    cost: moneyCell(totals.cost),
    profit: moneyCell(totals.profit),
    margin: marginLabel(totals.margin),
  };
}

/** The sentence under the table: what the figures are made of, so a number is never just a number. */
export function profitFootnote(totals, rows = [], t) {
  const notes = [];
  if (totals) notes.push(localize(t, "cashier.reports.profitFootnote", "الإيراد بعد الخصومات والمرتجعات، والتكلفة من شرائح الشراء الفعلية (متوسط متحرك)."));
  const estimated = (rows ?? []).filter((r) => r?.costIsEstimate).length;
  if (estimated > 0) notes.push(localize(t, "cashier.reports.profitFootnoteEst", "≈ {n} صنف أُعيد بتكلفة تقديرية: المرتجع الذي عاد إلى المخزن يأخذ متوسط تكلفة البيع.", { n: fmtInt(estimated) }));
  return notes.join(" ");
}

/**
 * One rollup cut's columns (product / size / colour / branch): the same money columns as the
 * variant table, so a cut reads exactly like the rows it sums. A missing label is said out
 * loud -- an unknown branch or an unrecorded size is never dressed as a real name.
 */
export function rollupLabel(row, cut, t) {
  const label = String(row?.label ?? "").trim();
  if (label) return cut === "branch" ? branchLabel(label, t) : label;
  if (cut === "branch") return localize(t, "cashier.reports.unknownBranch", "فرع غير معروف");
  if (cut === "size") return localize(t, "cashier.reports.noSize", "من غير مقاس");
  if (cut === "colour") return localize(t, "cashier.reports.noColour", "من غير لون");
  return localize(t, "cashier.reports.unnamedItem", "بند بلا اسم");
}

export function profitRollupColumns(cut, t) {
  const headers = {
    product: localize(t, "cashier.reports.col.product", "المنتج"),
    size: localize(t, "cashier.reports.col.size", "المقاس"),
    colour: localize(t, "cashier.reports.col.colour", "اللون"),
    branch: localize(t, "cashier.reports.col.branch", "الفرع"),
  };
  return [
    {
      key: "label",
      header: headers[cut] ?? headers.product,
      tone: () => "main",
      text: (r) => rollupLabel(r, cut, t),
      sub: (r) => (r.smallSample ? localize(t, "cashier.reports.smallSample", "عيّنة صغيرة") : ""),
    },
    { key: "units", header: localize(t, "cashier.reports.col.pieces", "القطع"), align: "center", tone: () => "", text: (r) => unitsText(r, t) },
    { key: "revenue", header: localize(t, "cashier.reports.col.revenue", "الإيراد"), align: "end", tone: () => "", text: (r) => moneyCell(r.revenue) },
    { key: "cost", header: localize(t, "cashier.reports.col.cost", "التكلفة"), align: "end", tone: () => "muted", text: (r) => moneyCell(r.cost) },
    {
      key: "profit",
      header: localize(t, "cashier.reports.col.profit", "الربح"),
      align: "end",
      tone: (r) => (isLoss(r) ? "loss" : "strong"),
      text: (r) => moneyCell(r.profit),
    },
    {
      key: "margin",
      header: localize(t, "cashier.reports.col.margin", "الهامش"),
      align: "center",
      tone: (r) => (isLoss(r) ? "loss" : ""),
      text: (r) => marginLabel(r.margin),
    },
  ];
}

export function profitRollupTotalsRow(totals, t) {
  if (!totals) return null;
  return {
    label: localize(t, "cashier.reports.total", "الإجمالي"),
    units: fmtInt(totals.unitsSold),
    revenue: moneyCell(totals.revenue),
    cost: moneyCell(totals.cost),
    profit: moneyCell(totals.profit),
    margin: marginLabel(totals.margin),
  };
}

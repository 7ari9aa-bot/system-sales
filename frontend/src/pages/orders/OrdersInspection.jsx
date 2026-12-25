import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";

/**
 * Returned-pieces work: shop receipt + inspection.
 *
 * Door-refused pieces are still with the courier — they were NOT
 * restocked at the door. ``awaiting_receipt`` is the chase/book-in
 * queue; receiving books them into quarantine, and only then does
 * inspection (sellable releases, damaged stays held) apply. The
 * queue is server-stated (GET /orders/returns/inspection-queue);
 * actions re-read it after the server answers.
 */

const btn =
  "inline-flex h-8 items-center justify-center rounded-[8px] border border-border px-3 text-[13px] font-semibold hover:border-primary disabled:opacity-50";

export function returnLineState(line) {
  const quantity = Number(line?.quantity || 0);
  const received = line?.received_quantity == null ? quantity : Number(line.received_quantity || 0);
  const inspected = Number(line?.inspected_quantity || 0);
  return {
    awaitingReceipt: Math.max(quantity - received, 0),
    awaitingInspection:
      line?.condition === "sellable" ? 0 : Math.max(received - inspected, 0),
  };
}

export function InspectionQueuePanel({ canAct, refreshKey = 0 }) {
  const t = useT();
  const [queue, setQueue] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      setQueue(await api("/orders/returns/inspection-queue"));
    } catch {
      setQueue(null);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  if (!queue) return null;
  const receipt = queue.awaiting_receipt || [];
  const inspection = queue.awaiting_inspection || [];
  if (!receipt.length && !inspection.length && !notice && !error) return null;

  const act = async (key, path, body, doneKey) => {
    setBusy(key);
    setError("");
    try {
      await api(path, { method: "POST", body });
      setNotice(t(doneKey));
      await load();
    } catch (e) {
      setError(e?.message || "");
    } finally {
      setBusy("");
    }
  };

  const row = (entry, actions) => (
    <li
      key={`${entry.return_id}-${entry.order_item_id}`}
      className="flex flex-wrap items-center gap-2 rounded-[10px] border border-border px-3 py-2 text-[13px]"
    >
      <Link to={`/orders?order=${entry.order_id}`} className="font-semibold text-primary underline">
        {entry.order_number}
      </Link>
      <span className="min-w-0 flex-1 truncate">{entry.title}</span>
      <span>{t("orders.inspection.pieces", { n: entry.quantity })}</span>
      {canAct ? actions(entry) : null}
    </li>
  );

  return (
    <section aria-label={t("orders.inspection.queueTitle")} className="mb-4">
      <h2 className="text-[15px] font-bold">{t("orders.inspection.queueTitle")}</h2>
      {error ? <p className="mt-1 text-[13px] text-destructive">{error}</p> : null}
      {notice ? <p className="mt-1 text-[13px]">{notice}</p> : null}
      {receipt.length > 0 && (
        <>
          <h3 className="mt-2 text-[13px] font-semibold text-muted-foreground">
            {t("orders.inspection.awaitingReceipt")}
          </h3>
          <ul className="mt-1 space-y-1.5">
            {receipt.map((entry) =>
              row(entry, (e) => (
                <button
                  type="button"
                  className={btn}
                  disabled={busy === `receive-${e.return_id}-${e.order_item_id}`}
                  onClick={() =>
                    act(
                      `receive-${e.return_id}-${e.order_item_id}`,
                      `/orders/${e.order_id}/returns/${e.return_id}/receive`,
                      { lines: [{ order_item_id: e.order_item_id, quantity: e.quantity }] },
                      "orders.inspection.receivedOk"
                    )
                  }
                >
                  {t("orders.inspection.receive")}
                </button>
              ))
            )}
          </ul>
        </>
      )}
      {inspection.length > 0 && (
        <>
          <h3 className="mt-2 text-[13px] font-semibold text-muted-foreground">
            {t("orders.inspection.awaitingInspection")}
          </h3>
          <ul className="mt-1 space-y-1.5">
            {inspection.map((entry) =>
              row(entry, (e) => (
                <>
                  <button
                    type="button"
                    className={btn}
                    disabled={busy === `inspect-${e.return_id}-${e.order_item_id}`}
                    onClick={() =>
                      act(
                        `inspect-${e.return_id}-${e.order_item_id}`,
                        `/orders/${e.order_id}/returns/${e.return_id}/inspect`,
                        {
                          lines: [
                            {
                              order_item_id: e.order_item_id,
                              quantity: e.quantity,
                              outcome: "sellable",
                            },
                          ],
                        },
                        "orders.inspection.inspectedOk"
                      )
                    }
                  >
                    {t("orders.inspection.sellable")}
                  </button>
                  <button
                    type="button"
                    className={btn}
                    disabled={busy === `inspect-${e.return_id}-${e.order_item_id}`}
                    onClick={() =>
                      act(
                        `inspect-${e.return_id}-${e.order_item_id}`,
                        `/orders/${e.order_id}/returns/${e.return_id}/inspect`,
                        {
                          lines: [
                            {
                              order_item_id: e.order_item_id,
                              quantity: e.quantity,
                              outcome: "damaged",
                            },
                          ],
                        },
                        "orders.inspection.inspectedOk"
                      )
                    }
                  >
                    {t("orders.inspection.damaged")}
                  </button>
                </>
              ))
            )}
          </ul>
        </>
      )}
    </section>
  );
}

/** Record a partial door refusal on a shipped order. */
export function DoorOutcomeForm({ order, onDone }) {
  const t = useT();
  const [qtys, setQtys] = useState({});
  const [collected, setCollected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const lines = (order.items || [])
    .filter((item) => Number(qtys[item.id] || 0) > 0)
    .map((item) => ({ order_item_id: item.id, quantity: Number(qtys[item.id]) }));
  const totalQty = (order.items || []).reduce((sum, item) => sum + Number(item.quantity || 0), 0);
  const refusedQty = lines.reduce((sum, line) => sum + line.quantity, 0);
  const canSubmit = lines.length > 0 && refusedQty < totalQty && !busy && !done;

  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      await api(`/orders/${order.id}/door-outcome`, {
        method: "POST",
        body: {
          returned_lines: lines,
          collected_amount: collected.trim() ? Number(collected) : null,
          idempotency_key:
            globalThis.crypto?.randomUUID?.() || `door-${Date.now()}-${Math.random()}`,
        },
      });
      setDone(true);
      onDone?.();
    } catch (e) {
      setError(e?.message || "");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="mt-6" aria-label={t("orders.door.title")}>
      <h2 className="text-[15px] font-bold">{t("orders.door.title")}</h2>
      <p className="mt-1 text-[13px] leading-5 text-muted-foreground">{t("orders.door.hint")}</p>
      <ul className="mt-2 space-y-1.5">
        {(order.items || []).map((item) => (
          <li key={item.id} className="flex flex-wrap items-center gap-2 text-[13px]">
            <span className="min-w-0 flex-1 truncate">{item.title}</span>
            <input
              type="number"
              min="0"
              max={item.quantity}
              value={qtys[item.id] || ""}
              aria-label={`${t("orders.door.refusedQty")} — ${item.title}`}
              onChange={(e) =>
                setQtys((prev) => ({
                  ...prev,
                  [item.id]: Math.min(
                    Number(item.quantity || 0),
                    Math.max(0, Number(e.target.value) || 0)
                  ),
                }))
              }
              className="w-20 rounded-[8px] border border-border bg-background px-2 py-1.5 text-center"
            />
          </li>
        ))}
      </ul>
      <label className="mt-2 block text-[13px] font-medium">
        {t("orders.door.collected")}
        <input
          type="number"
          min="0"
          step="0.01"
          value={collected}
          onChange={(e) => setCollected(e.target.value)}
          className="mt-1 block w-44 rounded-[8px] border border-border bg-background px-2 py-1.5"
        />
      </label>
      {error ? <p className="mt-1 text-[13px] text-destructive">{error}</p> : null}
      {done ? <p className="mt-1 text-[13px]">{t("orders.door.done")}</p> : null}
      <button type="button" className={`${btn} mt-2`} disabled={!canSubmit} onClick={submit}>
        {t("orders.door.submit")}
      </button>
    </section>
  );
}

/** Per-return actions inside the order detail returns history. */
export function ReturnInspectionActions({ orderId, entry, canAct, onDone }) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lines = (entry?.lines || []).map((line) => ({ line, ...returnLineState(line) }));
  const awaitingReceipt = lines.filter((l) => l.awaitingReceipt > 0);
  const awaitingInspection = lines.filter((l) => l.awaitingInspection > 0);
  if (!awaitingReceipt.length && !awaitingInspection.length) return null;

  const act = async (path, body) => {
    setBusy(true);
    setError("");
    try {
      await api(path, { method: "POST", body });
      onDone?.();
    } catch (e) {
      setError(e?.message || "");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-2 space-y-1.5">
      {awaitingReceipt.length > 0 && (
        <p className="text-[13px] text-warning">{t("orders.inspection.doorWaiting")}</p>
      )}
      {awaitingInspection.length > 0 && awaitingReceipt.length === 0 && (
        <p className="text-[13px] text-muted-foreground">
          {t("orders.inspection.awaitingInspectLine")}
        </p>
      )}
      {error ? <p className="text-[13px] text-destructive">{error}</p> : null}
      {canAct &&
        awaitingReceipt.map(({ line, awaitingReceipt: qty }) => (
          <div key={line.order_item_id} className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 truncate text-[13px]">
              {line.title} · {t("orders.inspection.pieces", { n: qty })}
            </span>
            <button
              type="button"
              className={btn}
              disabled={busy}
              onClick={() =>
                act(`/orders/${orderId}/returns/${entry.id}/receive`, {
                  lines: [{ order_item_id: line.order_item_id, quantity: qty }],
                })
              }
            >
              {t("orders.inspection.receive")}
            </button>
          </div>
        ))}
      {canAct &&
        awaitingInspection.map(({ line, awaitingInspection: qty }) => (
          <div key={line.order_item_id} className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 truncate text-[13px]">
              {line.title} · {t("orders.inspection.pieces", { n: qty })}
            </span>
            <button
              type="button"
              className={btn}
              disabled={busy}
              onClick={() =>
                act(`/orders/${orderId}/returns/${entry.id}/inspect`, {
                  lines: [
                    { order_item_id: line.order_item_id, quantity: qty, outcome: "sellable" },
                  ],
                })
              }
            >
              {t("orders.inspection.sellable")}
            </button>
            <button
              type="button"
              className={btn}
              disabled={busy}
              onClick={() =>
                act(`/orders/${orderId}/returns/${entry.id}/inspect`, {
                  lines: [
                    { order_item_id: line.order_item_id, quantity: qty, outcome: "damaged" },
                  ],
                })
              }
            >
              {t("orders.inspection.damaged")}
            </button>
          </div>
        ))}
    </div>
  );
}

/**
 * المخازن والأرفف — every warehouse the shop owns and the shelf locations inside it.
 *
 * A clothes shop does keep stock somewhere: a back room, a shelf, a rack. What it does not keep
 * is a warehouse network with bin-level routing. So this page shows exactly the two things the
 * backend answers — `GET /inventory/warehouses` and
 * `GET /inventory/warehouses/{id}/locations` — and nothing derived by hand.
 */
import { useCallback, useEffect, useState } from "react";
import { MapPin, RefreshCw, Warehouse } from "lucide-react";
import { api } from "@/lib/api";

export default function InventoryLocationsPage() {
  const [warehouses, setWarehouses] = useState([]);
  const [shelves, setShelves] = useState({});
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      const list = await api("/inventory/warehouses");
      const rows = Array.isArray(list) ? list : [];
      setWarehouses(rows);
      const pairs = await Promise.all(
        rows.map(async (w) => {
          const locs = await api(`/inventory/warehouses/${w.id}/locations`).catch(() => null);
          return [w.id, Array.isArray(locs) ? locs : null];
        })
      );
      setShelves(Object.fromEntries(pairs));
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="mx-auto max-w-5xl p-4" dir="rtl">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-bold text-[#3B3A36]">المخازن والأرفف</h1>
          <p className="mt-1 text-[12px] text-[#7A766C]">
            كل مخزن في متجرك، والأرفف المسجّلة جواه. الأرقام كلها من المخزون الفعلي.
          </p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-1.5 rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-[12px] font-medium text-[#3B3A36]"
        >
          <RefreshCw className="h-4 w-4" /> تحديث
        </button>
      </header>

      {loading && <p className="text-[12px] text-[#7A766C]">جاري تحميل المخازن…</p>}
      {failed && !loading && (
        <p className="rounded-xl border border-[#F3D6D1] bg-[#FDF3F1] p-3 text-[12px] text-[#C0392B]">
          مقدرناش نقرا المخازن من السيرفر. جرّب تحديث الصفحة.
        </p>
      )}
      {!loading && !failed && warehouses.length === 0 && (
        <p className="rounded-xl border border-[#EBE7DF] bg-white p-4 text-[12px] text-[#7A766C]">
          مفيش مخزن مسجّل على المتجر لسه. أول مخزن بيتعمل تلقائيًا مع أول حركة مخزون.
        </p>
      )}

      <div className="space-y-3">
        {warehouses.map((w) => (
          <section key={w.id} className="rounded-xl border border-[#EBE7DF] bg-white p-4">
            <div className="flex items-center gap-2">
              <Warehouse className="h-4 w-4 text-[#E8761A]" />
              <span className="text-sm font-bold text-[#3B3A36]">{w.name}</span>
              {w.code && <span className="text-[11px] text-[#7A766C]">({w.code})</span>}
            </div>
            {w.address && <p className="mt-1 text-[11px] text-[#7A766C]">{w.address}</p>}
            <div className="mt-3">
              <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-[#7A766C]">
                <MapPin className="h-3.5 w-3.5" /> الأرفف
              </div>
              {shelves[w.id] === null && (
                <p className="text-[11px] text-[#7A766C]">مقدرناش نقرا أرفف المخزن ده.</p>
              )}
              {Array.isArray(shelves[w.id]) && shelves[w.id].length === 0 && (
                <p className="text-[11px] text-[#7A766C]">مفيش أرفف مسجّلة في المخزن ده.</p>
              )}
              {Array.isArray(shelves[w.id]) && shelves[w.id].length > 0 && (
                <ul className="flex flex-wrap gap-1.5">
                  {shelves[w.id].map((loc) => (
                    <li
                      key={loc.id}
                      className="rounded-lg border border-[#EBE7DF] bg-[#FBFAF7] px-2 py-1 text-[11px] text-[#3B3A36]"
                    >
                      {loc.code || loc.name || loc.id}
                      {loc.zone ? ` · ${loc.zone}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

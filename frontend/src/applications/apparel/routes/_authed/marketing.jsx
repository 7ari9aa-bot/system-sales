/**
 * الحملات — the campaigns the marketing module already keeps, with what the server reports.
 *
 * `GET /marketing/campaigns` is the only source: name, provider, objective, status, budget. A
 * campaign's results are read per campaign from `GET /marketing/campaigns/{id}/conversions`, so
 * no attribution number is ever computed on this screen.
 */
import { useCallback, useEffect, useState } from "react";
import { Megaphone, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";

const STATUS_AR = {
  draft: "مسودة",
  active: "شغالة",
  paused: "موقوفة",
  completed: "خلصت",
  archived: "مؤرشفة",
};

export default function MarketingPage() {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      const data = await api("/marketing/campaigns?limit=50");
      setRows(Array.isArray(data) ? data : (data?.items ?? []));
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
          <h1 className="text-lg font-bold text-[#3B3A36]">الحملات التسويقية</h1>
          <p className="mt-1 text-[12px] text-[#7A766C]">
            الحملات اللي متسجلة على القناة، وحالة كل واحدة وميزانيتها زي ما السيرفر راجعها.
          </p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-1.5 rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-[12px] font-medium text-[#3B3A36]"
        >
          <RefreshCw className="h-4 w-4" /> تحديث
        </button>
      </header>

      {loading && <p className="text-[12px] text-[#7A766C]">جاري التحميل…</p>}
      {failed && !loading && (
        <p className="rounded-xl border border-[#F3D6D1] bg-[#FDF3F1] p-3 text-[12px] text-[#C0392B]">
          مقدرناش نقرا الحملات من السيرفر.
        </p>
      )}
      {!loading && !failed && rows.length === 0 && (
        <p className="rounded-xl border border-[#EBE7DF] bg-white p-4 text-[12px] text-[#7A766C]">
          مفيش حملات مسجّلة. الحملة بتظهر هنا بعد ما تتصل بقناة إعلانية وتتعمل من عند المزود.
        </p>
      )}

      <div className="space-y-2">
        {rows.map((c) => (
          <div key={c.id} className="rounded-xl border border-[#EBE7DF] bg-white px-4 py-3">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-2 text-sm font-bold text-[#3B3A36]">
                <Megaphone className="h-4 w-4 text-[#E8761A]" />
                {c.name}
              </span>
              <span className="text-[11px] text-[#7A766C]">{STATUS_AR[c.status] || c.status || "—"}</span>
            </div>
            <div className="mt-1 text-[11px] text-[#7A766C]">
              {c.provider}
              {c.objective ? ` · ${c.objective}` : ""}
              {c.budget ? ` · ميزانية ${c.budget}` : ""}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

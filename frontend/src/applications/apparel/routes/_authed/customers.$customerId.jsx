/**
 * ملف العميل — one customer in one round trip, from `GET /customers/{id}/360`.
 *
 * The server composes the profile, orders, payments, conversations, tasks and a merged timeline;
 * the page only lays them out. That is why there is no arithmetic here: a customer's balance is
 * what the backend says it is.
 */
import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { RefreshCw, UserRound } from "lucide-react";
import { api } from "@/lib/api";

export default function CustomerFilePage() {
  const { customerId } = useParams();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      setData(await api(`/customers/${customerId}/360`));
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, [customerId]);

  useEffect(() => {
    load();
  }, [load]);

  const profile = data?.profile || data?.customer || null;

  return (
    <div className="mx-auto max-w-5xl p-4" dir="rtl">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-bold text-[#3B3A36]">
            {profile?.name || profile?.full_name || "ملف العميل"}
          </h1>
          <p className="mt-1 text-[12px] text-[#7A766C]">
            بيانات العميل ومشترياته ومرتجعاته ومحادثاته ورصيده، كلها من السيرفر.
          </p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-1.5 rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-[12px] font-medium text-[#3B3A36]"
        >
          <RefreshCw className="h-4 w-4" /> تحديث
        </button>
      </header>

      {loading && <p className="text-[12px] text-[#7A766C]">جاري تحميل الملف…</p>}
      {failed && !loading && (
        <p className="rounded-xl border border-[#F3D6D1] bg-[#FDF3F1] p-3 text-[12px] text-[#C0392B]">
          مقدرناش نقرا ملف العميل ده.
        </p>
      )}

      {!loading && !failed && data && (
        <div className="space-y-3">
          <section className="rounded-xl border border-[#EBE7DF] bg-white p-4">
            <div className="flex items-center gap-2 text-[11px] font-medium text-[#7A766C]">
              <UserRound className="h-4 w-4" /> البيانات
            </div>
            <div className="mt-2 grid grid-cols-2 gap-2 text-[12px] text-[#3B3A36]">
              <div>التليفون: {profile?.phone || "—"}</div>
              <div>البريد: {profile?.email || "—"}</div>
              <div>الرصيد: {profile?.balance ?? data?.balance ?? "—"}</div>
              <div>عدد الأوردرات: {Array.isArray(data.orders) ? data.orders.length : "—"}</div>
            </div>
          </section>

          <section className="rounded-xl border border-[#EBE7DF] bg-white p-4">
            <div className="mb-2 text-[11px] font-medium text-[#7A766C]">آخر الأوردرات</div>
            {Array.isArray(data.orders) && data.orders.length > 0 ? (
              <ul className="space-y-1">
                {data.orders.map((o) => (
                  <li key={o.id} className="text-[12px] text-[#3B3A36]">
                    {o.number || o.id} · {o.status || "—"} · {o.total ?? "—"} {o.currency || ""}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[11px] text-[#7A766C]">مفيش أوردرات مسجّلة للعميل ده.</p>
            )}
          </section>

          <section className="rounded-xl border border-[#EBE7DF] bg-white p-4">
            <div className="mb-2 text-[11px] font-medium text-[#7A766C]">المحادثات</div>
            {Array.isArray(data.conversations) && data.conversations.length > 0 ? (
              <ul className="space-y-1">
                {data.conversations.map((c) => (
                  <li key={c.id} className="text-[12px] text-[#3B3A36]">
                    {c.channel || "—"} · {c.status || "—"}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[11px] text-[#7A766C]">مفيش محادثات مسجّلة.</p>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

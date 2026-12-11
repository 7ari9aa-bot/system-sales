import { Image } from "@/cashier/components/ui/image";
import { INVENTORY_STATUS, fmtInt, fmtMoneyShort } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";

const STATUS_TONE = { in: "text-emerald-700", low: "text-amber-700", out: "text-rose-700" };

// بطاقة منتج واحدة: صورة، الاسم، شارة التوفر، الكود، والسعر والرصيد وعدد التركيبات.
export default function ProductCard({ product, onOpen }) {
  const status = INVENTORY_STATUS[product.statusValue] ?? INVENTORY_STATUS.in;

  return (
    <button
      type="button"
      onClick={() => onOpen(product)}
      className="flex cursor-pointer flex-col overflow-hidden rounded-2xl border border-border bg-card text-start shadow-[0_1px_3px_rgba(59,58,54,.06)] transition-[border-color,box-shadow] [transition-duration:250ms] hover:border-primary hover:shadow-[0_10px_24px_-12px_rgba(232,118,26,.35)] focus-visible:border-primary focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
    >
      {product.image ? (
        <Image src={product.image} alt={product.name} className="aspect-[4/3] w-full bg-[#EDE9E0] object-cover" />
      ) : (
        // No product photo is stored yet: show a plain placeholder, never somebody else's picture.
        <div aria-hidden="true" className="flex h-24 w-full items-center justify-center bg-[#EDE9E0] text-4xl font-bold text-[#B8B2A4] sm:h-28">
          {String(product.name ?? "").trim().charAt(0)}
        </div>
      )}

      <div className="flex flex-col gap-3 p-3.5">
        <div className="flex items-center justify-between gap-3">
          <span className="min-w-0 line-clamp-2 text-[15px] font-semibold leading-snug" title={product.name}>{product.name}</span>
          <span
            className={cn(
              "shrink-0 whitespace-nowrap rounded-full border border-border bg-muted px-2.5 py-1 text-[11px] font-semibold",
              STATUS_TONE[product.statusValue] ?? "text-foreground",
            )}
          >
            {status.label}
          </span>
        </div>

        <span className="num break-all text-[11px] leading-relaxed text-muted-foreground"><bdi>{product.sku}</bdi></span>
        {product.matchedOnly && (
          <span className="w-fit max-w-full whitespace-nowrap rounded-full bg-[#fff1e6] px-2 py-0.5 text-[10.5px] font-bold text-[#B45309]">
            المطابق للبحث فقط
          </span>
        )}

        <div className="grid grid-cols-3 gap-3 border-t border-[#EFEBE2] pt-2.5">
          <Cell label="السعر" value={fmtMoneyShort(product.price)} />
          {/* «الرصيد» على البطاقة معناه اللي يت sold: المحجوز لطلبات مفتوحة مش متاح. */}
          <Cell label={product.matchedOnly ? "رصيد المطابق فقط" : "الرصيد"} value={fmtInt(product.available ?? product.stock)} />
          <Cell label={product.matchedOnly ? "تركيبات مطابقة فقط" : "التركيبات"} value={fmtInt(product.variantsCount)} />
        </div>
      </div>
    </button>
  );
}

function Cell({ label, value }) {
  return (
    <span className="flex flex-col gap-0.5 text-[10px] text-muted-foreground">
      {label}
      <b className="num text-[14px] font-semibold text-foreground">{value}</b>
    </span>
  );
}
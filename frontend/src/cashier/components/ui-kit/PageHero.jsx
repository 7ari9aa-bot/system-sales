import { Image } from "@/cashier/components/ui/image";

// شريط عنوان الشاشة: كارت نص منفصل وصورة بمقاسها الطبيعي جنبه —
// لا بانوراما مظللة ولا قصّ (طلب HAMED: الصور ترجع زي ما كانت).
export default function PageHero({ image, imageAlt, title, description, children }) {
  return (
    <header className="mb-5 flex shrink-0 flex-col gap-4 print:hidden sm:flex-row sm:items-stretch">
      <div className="flex min-w-0 flex-1 flex-col justify-center gap-3 rounded-2xl border border-border bg-card px-5 py-4 shadow-card sm:px-7 lg:flex-row lg:items-center lg:justify-between lg:gap-6">
        <div className="min-w-0">
          <h1 className="font-heading text-[17px] font-bold leading-snug text-foreground sm:text-[19px]">{title}</h1>
          {description && <p className="mt-1.5 max-w-[580px] text-[12.5px] leading-relaxed text-muted-foreground">{description}</p>}
        </div>
        {children && <div className="flex flex-wrap items-center gap-2 lg:shrink-0">{children}</div>}
      </div>
      {image ? (
        <Image src={image} alt={imageAlt} className="h-[150px] w-full shrink-0 rounded-2xl border border-border object-contain shadow-card sm:w-[280px]" />
      ) : null}
    </header>
  );
}

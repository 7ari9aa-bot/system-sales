import { Image } from "@/cashier/components/ui/image";

// شريط عنوان الشاشة كامل العرض: لون هوية ثابت، عنوان واضح، وصف قصير، وأزرار الإجراءات.
// لا صورة مولّدة ولا تدرّج زخرفي (P5). الصورة تُعرض فقط إن مرّرها المستدعي صراحة.
export default function PageHero({ image, imageAlt, title, description, children }) {
  return (
    <header className="relative min-h-[132px] overflow-hidden bg-[#33302A]">
      {image && (
        <>
          <Image src={image} alt={imageAlt} fittingType="fill" loading="eager" fetchPriority="high" decoding="async" className="absolute inset-0 h-full w-full" />
          <div className="absolute inset-0 bg-[#33302A]/70" />
        </>
      )}
      <div className="relative flex min-h-[132px] flex-col justify-center gap-3 px-5 py-5 sm:px-7 lg:flex-row lg:items-center lg:justify-between lg:gap-6">
        <div className="min-w-0">
          <h1 className="font-heading text-[22px] font-bold leading-snug text-white">{title}</h1>
          {description && <p className="mt-1.5 line-clamp-2 max-w-[620px] text-[13px] leading-relaxed text-[#EDE6D8]">{description}</p>}
        </div>
        {children && <div className="flex flex-wrap items-center gap-2 lg:shrink-0">{children}</div>}
      </div>
    </header>
  );
}

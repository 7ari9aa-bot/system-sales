import { Image } from "@/cashier/components/ui/image";

// شريط عنوان الشاشة: صورة خلفية مع تظليل داكن، عنوان ووصف، وأزرار الإجراءات.
// على الشاشات الصغيرة يترتب المحتوى عموديًا حتى لا تُقتطع الأزرار.
export default function PageHero({ image, imageAlt, title, description, children, compact = false }) {
  return (
    <header className={`relative overflow-hidden bg-[linear-gradient(270deg,#8a7a63,#c9b896)] ${compact ? "min-h-[92px]" : "min-h-[150px]"}`}>
      <Image src={image} alt="" aria-hidden="true" fittingType="fill" loading="eager" fetchPriority="high" decoding="async" className="absolute inset-0 h-full w-full" />
      <div className="absolute inset-0 bg-[linear-gradient(270deg,rgba(51,50,46,0.88),rgba(51,50,46,0.55)_60%,rgba(51,50,46,0.25))]" />

      <div className={`relative flex flex-col justify-center gap-3 px-5 sm:px-7 lg:flex-row lg:items-center lg:justify-between lg:gap-6 ${compact ? "min-h-[92px] py-3" : "min-h-[150px] py-5"}`}>
        <div className="min-w-0">
          <h1 className="font-heading text-[22px] font-bold leading-snug text-white">{title}</h1>
          {description && <p className="mt-1.5 line-clamp-2 max-w-[620px] text-[13px] leading-relaxed text-[#EDE6D8]">{description}</p>}
        </div>

        {children && <div className="flex flex-wrap items-center gap-2 lg:shrink-0">{children}</div>}
      </div>
    </header>
  );
}

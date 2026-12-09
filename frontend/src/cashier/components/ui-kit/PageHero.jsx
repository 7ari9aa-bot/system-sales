import { Image } from "@/cashier/components/ui/image";

// شريط عنوان الشاشة: صورة خلفية مع تظليل داكن، عنوان ووصف، وأزرار الإجراءات.
// على الشاشات الصغيرة يترتب المحتوى عموديًا حتى لا تُقتطع الأزرار.
// الصورة خارجية (base44): لو فشلت، التدرّج اللي وراها بيبان بدل بلاطة سودا/أيقونة مكسورة (D-10).
export default function PageHero({ image, imageAlt, title, description, children }) {
  return (
    <header className="relative overflow-hidden bg-[#2A2622] print:hidden">
      {image ? <Image src={image} alt={imageAlt} fittingType="fill" className="absolute inset-0 h-full w-full object-cover" onError={(e) => { e.currentTarget.style.display = "none"; }} /> : null}
      <div className="absolute inset-0 bg-black/60" />

      <div className="relative z-10 flex flex-col justify-center gap-3 px-4 py-4 sm:px-7 lg:flex-row lg:items-center lg:justify-between lg:gap-6">
        <div className="min-w-0">
          <h1 className="font-heading text-xl font-bold leading-snug text-white drop-shadow-xs sm:text-[22px]">{title}</h1>
          {description && <p className="mt-1 max-w-[640px] text-xs leading-relaxed text-[#F3EFE6] drop-shadow-xs">{description}</p>}
        </div>

        {children && <div className="flex flex-wrap items-center gap-2.5 lg:shrink-0">{children}</div>}
      </div>
    </header>
  );
}

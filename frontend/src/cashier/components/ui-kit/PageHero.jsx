import { useState } from "react";
import { Image } from "@/cashier/components/ui/image";

// شريط عنوان الشاشة: صورة خلفية مع تظليل داكن، عنوان ووصف، وأزرار الإجراءات.
// على الشاشات الصغيرة يترتب المحتوى عموديًا حتى لا تُقتطع الأزرار.
// الصورة خارجية (base44): لو فشلت، التدرّج اللي وراها بيبان بدل بلاطة سودا/أيقونة مكسورة (D-10).
export default function PageHero({ image, imageAlt, title, description, children }) {
  const [imageFailed, setImageFailed] = useState(false);
  return (
    <header className="relative overflow-hidden bg-[linear-gradient(270deg,#2A2622_0%,#3B342C_55%,#57493A_100%)]">
      {!imageFailed && (
        <Image src={image} alt={imageAlt} fittingType="fill" className="absolute inset-0 h-full w-full object-cover" onError={() => setImageFailed(true)} />
      )}
      <div className="absolute inset-0 bg-black/55" />
      <div className="absolute inset-0 bg-[linear-gradient(270deg,rgba(35,32,28,0.92)_0%,rgba(35,32,28,0.82)_50%,rgba(35,32,28,0.68)_100%)]" />

      <div className="relative z-10 flex flex-col justify-center gap-3 px-4 py-4 sm:px-7 lg:flex-row lg:items-center lg:justify-between lg:gap-6">
        <div className="min-w-0">
          <h1 className="font-heading text-[20px] font-bold leading-snug text-white drop-shadow-xs sm:text-[22px]">{title}</h1>
          {description && <p className="mt-1 max-w-[640px] text-[12.5px] leading-relaxed text-[#F3EFE6] drop-shadow-xs">{description}</p>}
        </div>

        {children && <div className="flex flex-wrap items-center gap-2.5 lg:shrink-0">{children}</div>}
      </div>
    </header>
  );
}

// شريط عنوان الشاشة المضغوط (قاعدة بلا فراغات): عنوان ووصف سطر واحد وأزرار،
// بلا صورة مخزون 150px قبل أي بيانات وبلا اعتماد على صورة خارجية.
export default function PageHero({ title, description, children }) {
  return (
    <header className="border-b border-[#DED8CD] bg-[#33322E] print:hidden">
      <div className="flex flex-col justify-center gap-2 px-3 py-2.5 sm:px-4 lg:flex-row lg:items-center lg:justify-between lg:gap-4">
        <div className="min-w-0">
          <h1 className="font-heading text-[16px] font-bold leading-snug text-white">{title}</h1>
          {description && <p className="mt-0.5 max-w-[720px] truncate text-[12px] leading-relaxed text-[#F3EFE6]">{description}</p>}
        </div>
        {children && <div className="flex flex-wrap items-center gap-2 lg:shrink-0">{children}</div>}
      </div>
    </header>
  );
}

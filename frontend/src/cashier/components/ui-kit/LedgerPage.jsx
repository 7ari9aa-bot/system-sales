// هيكل شاشات الجداول: خلفية رملية، شريط عنوان، ومنطقة محتوى مضبوطة الهوامش.
export default function LedgerPage({ hero, children }) {
  return (
    <div className="-mx-2 -my-2 min-h-[calc(100vh-1rem)] bg-[#F7F5F0] pb-2 text-[#33322E] sm:-mx-3">
      {hero}
      <div className="px-2 sm:px-3">{children}</div>
    </div>
  );
}
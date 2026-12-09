// هيكل شاشات الجداول: محتوى مالئ للشاشة، فواصل 3px فقط، بلا فراغ سفلي.
export default function LedgerPage({ hero, children }) {
  return (
    <div className="flex h-full flex-col gap-[3px] bg-background text-foreground">
      {hero}
      <div className="flex min-h-0 flex-1 flex-col gap-[3px] [&>*]:min-h-0">{children}</div>
    </div>
  );
}

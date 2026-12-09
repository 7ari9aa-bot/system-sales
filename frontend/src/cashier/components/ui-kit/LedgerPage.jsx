// هيكل شاشات الجداول: هيدر بصورة مستقل، ثم مناطق محتوى منفصلة بوضوح.
// الفواصل بين المناطق 3px فقط (قاعدة بلا فراغات)، والفصل البصري يأتي من
// حدّ وسطح كل منطقة وحشوها الداخلي — لا من فراغات كبيرة ولا من التصاق المحتوى.
export default function LedgerPage({ hero, children }) {
  return (
    <div className="flex h-full flex-col gap-[3px] bg-muted text-foreground">
      {hero}
      <div className="flex min-h-0 flex-1 flex-col gap-[3px] px-[3px] pb-[3px] [&>*]:min-h-0">{children}</div>
    </div>
  );
}

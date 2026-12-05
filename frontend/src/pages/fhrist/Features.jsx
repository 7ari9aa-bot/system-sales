import React from 'react'
import {
  Layers3, ShoppingCart, RotateCcw, WifiOff, Boxes, ClipboardCheck,
  TrendingUp, Truck, Undo2, Receipt, MessagesSquare, UserRound, HeartHandshake,
  Bot, LineChart, Coins, BellRing, ShieldCheck, Store,
} from 'lucide-react'
import { c, tx, DetailHero, SectionIntro, FeatureGrid } from '@/components/fihrist/Shared'

// Every card below names something the system actually does (audit §1/§2
// and the dashboard tour): POS shifts/vault/Z Close and card-refund RRN,
// returns/exchanges, variant matrix + barcode labels, inventory
// movements/stocktake/valuation/sell-through, suppliers/purchases/supplier
// returns/expenses, customer 360 + LTV, profit reports, AI token usage,
// audit log. Nothing here is invented; each card links to the page that
// explains that area.
const groups = [
  {
    kicker: c('البيع في المحل', 'Selling in store'),
    title: c('كاشير يعرف الوردية والخزنة.', 'A cashier that knows shifts and the drawer.'),
    body: c('بيع سريع، ورديات، وتقفيل يومي.', 'Fast checkout, shifts, and a daily close.'),
    items: [
      { icon: ShoppingCart, title: c('كاشير سريع وورديات', 'Fast cashier and shifts'), body: c('افتح وردية، بِع، واقفل اليومية بمطابقة النقدية وتقرير Z.', 'Open a shift, sell, and close the day reconciling cash with a Z report.'), href: '/download' },
      { icon: RotateCcw, title: c('مرتجعات واستبدال', 'Returns and exchanges'), body: c('أرجع صنفًا أو استبدله، مع رد مبلغ البطاقة برقم مرجعي للاسترجاع (RRN).', 'Return or exchange an item, with card refunds tracked by retrieval reference number (RRN).'), href: '/download' },
      { icon: WifiOff, title: c('بيع دون اتصال وأجهزة', 'Offline sales and hardware'), body: c('كاشير يعمل دون اتصال، مع طابعات إيصالات وقارئات باركود وأدراج نقدية.', 'A cashier that works offline, with receipt printers, barcode scanners, and cash drawers.'), href: '/download' },
    ],
  },
  {
    kicker: c('المنتجات والمخزون', 'Products and inventory'),
    title: c('كل مقاس ولون له رصيد وسعر وباركود.', 'Every size and colour has its own stock, price, and barcode.'),
    body: c('مخزون مربوط بالمبيعات.', 'Inventory tied to sales.'),
    items: [
      { icon: Boxes, title: c('مصفوفة المتغيرات', 'Variant matrix'), body: c('أنشئ المقاسات والألوان كمخزون مستقل بسعر وكمية وباركود لكل منها.', 'Create sizes and colours as separate stock units, each with its own price, quantity, and barcode.'), href: '/product' },
      { icon: ClipboardCheck, title: c('حركات مخزون وجرد', 'Stock movements and stocktake'), body: c('سجّل كل حركة دخول وخروج، واعمل جردًا يطابق الفعلي مع المسجل.', 'Record every stock movement, and run a stocktake that reconciles actual counts with recorded ones.'), href: '/product' },
      { icon: TrendingUp, title: c('تقييم ومعدل بيع', 'Valuation and sell-through'), body: c('اعرف قيمة مخزونك وتكلفة القطعة، وما يتحرك من المنتجات وما يتوقف.', 'See what your stock is worth and what sells through versus what stalls.'), href: '/product' },
    ],
  },
  {
    kicker: c('المشتريات والمصروفات', 'Purchasing and expenses'),
    title: c('من أمر الشراء إلى حساب المورد.', 'From purchase order to supplier account.'),
    body: c('مشتريات وموردون ومصروفات.', 'Purchases, suppliers, and expenses.'),
    items: [
      { icon: Truck, title: c('أوامر شراء واستلام', 'Purchase orders and receiving'), body: c('اطلب بالدستة أو القطعة لكل مقاس ولون، واستلم بضغطة زر وحدّث الأرصدة.', 'Order by dozen or piece per size and colour, receive in one step, and update stock.'), href: '/product' },
      { icon: Undo2, title: c('مرتجعات موردين', 'Supplier returns'), body: c('أرجع البضاعة للمورد وتابع حسابه وما له وما عليه.', 'Return goods to the supplier and follow what is owed each way.'), href: '/product' },
      { icon: Receipt, title: c('مصروفات المتجر', 'Store expenses'), body: c('سجّل مصروفات المتجر لتظهر في تقارير الربح.', 'Record store expenses so they show up in profit reports.'), href: '/product' },
    ],
  },
  {
    kicker: c('العملاء والمحادثات', 'Customers and conversations'),
    title: c('عميل واحد، سجل واحد.', 'One customer, one record.'),
    body: c('محادثات وسجل وقيمة.', 'Conversations, record, and value.'),
    items: [
      { icon: MessagesSquare, title: c('صندوق محادثات موحد', 'Unified inbox'), body: c('واتساب وماسنجر وإنستجرام وتيليجرام وشات الموقع في قائمة واحدة.', 'WhatsApp, Messenger, Instagram, Telegram, and web chat in a single list.'), href: '/conversations' },
      { icon: UserRound, title: c('سجل عميل 360°', '360° customer record'), body: c('محادثاته وطلباته ومنتجاته وملاحظاته في صفحة واحدة.', 'Conversations, orders, products, and notes on one page.'), href: '/context' },
      { icon: HeartHandshake, title: c('قيمة العميل (LTV)', 'Customer lifetime value'), body: c('اعرف من اشترى ومن توقف، وقيمة كل عميل لمتجرك.', 'See who bought, who went quiet, and what each customer is worth to your store.'), href: '/context' },
    ],
  },
  {
    kicker: c('الذكاء الاصطناعي والتقارير', 'AI and reports'),
    title: c('مساعدة تقرأ بيانات متجرك.', 'Assistance that reads your store data.'),
    body: c('مساعدان وتقارير.', 'Two assistants and reports.'),
    items: [
      { icon: Bot, title: c('مساعد العملاء', 'Customer assistant'), body: c('يجيب عن أسئلة السعر والتوفر والاختيارات اعتمادًا على بيانات المتجر.', 'Answers price, availability, and option questions from your store data.'), href: '/assistant' },
      { icon: Coins, title: c('استهلاك توكن الذكاء الاصطناعي', 'AI token usage'), body: c('تابع استهلاك التوكن لكل مساعد وكل فترة.', 'Follow token usage per assistant and per period.'), href: '/assistant' },
      { icon: LineChart, title: c('تقارير أرباح ومبيعات', 'Profit and sales reports'), body: c('قارن الفترات وحركة المنتجات ونتائج القنوات، واقرأ الربح بعد المصروفات.', 'Compare periods, product movement, and channel results, and read profit after expenses.'), href: '/assistant' },
    ],
  },
  {
    kicker: c('المتابعة والأمان', 'Follow-up and security'),
    title: c('لا محادثة بلا مسؤول، ولا تغيير بلا سجل.', 'No conversation without an owner, no change without a record.'),
    body: c('متابعة وصلاحيات وتدقيق.', 'Follow-up, permissions, and audit.'),
    items: [
      { icon: BellRing, title: c('قواعد متابعة وتذكيرات', 'Follow-up rules and reminders'), body: c('ذكّر الفريق بمهام المتابعة والتذكيرات التي تحددها.', 'Remind the team of the follow-up tasks and reminders you set.'), href: '/automation' },
      { icon: ShieldCheck, title: c('صلاحيات وسجل تدقيق', 'Permissions and audit log'), body: c('حدد من يرى ماذا ويفعل ماذا، وراجع سجل تدقيق الأنشطة.', 'Decide who sees and does what, and review an audit log of activities.'), href: '/security' },
      { icon: Store, title: c('فروع ومواقع', 'Branches and locations'), body: c('أدر فروعًا متعددة بمخزون وصلاحيات لكل فرع.', 'Run multiple branches with stock and permissions per branch.'), href: '/security' },
    ],
  },
]

export default function Features({ locale }) {
  return (
    <>
      <DetailHero
        locale={locale}
        kicker={c('الميزات', 'Features')}
        title={c('كل ما يدير متجرك، في مكان واحد.', 'Everything that runs your store, in one place.')}
        body={c('كاشير ومخزون ومشتريات ومحادثات وعملاء وذكاء اصطناعي وتقارير — مربوطة بمسار بيع واحد من سؤال العميل إلى المتابعة.', 'Cashier, inventory, purchasing, conversations, customers, AI, and reports — connected in one sales journey from a customer question to follow-up.')}
        icon={Layers3}
        footLabel={c('الميزات', 'Features')}
        numbered={false}
        steps={[
          c('كاشير ومخزون', 'Cashier and inventory'),
          c('محادثات وعملاء', 'Conversations and customers'),
          c('مشتريات ومصروفات', 'Purchasing and expenses'),
          c('ذكاء اصطناعي وتقارير', 'AI and reports'),
          c('متابعة وأمان', 'Follow-up and security'),
        ]}
      />
      {groups.map((group) => (
        <section className="section section-features" key={group.kicker.ar}>
          <div className="container">
            <SectionIntro
              kicker={tx(group.kicker, locale)}
              title={tx(group.title, locale)}
              body={tx(group.body, locale)}
            />
            <FeatureGrid items={group.items} locale={locale} />
          </div>
        </section>
      ))}
    </>
  )
}

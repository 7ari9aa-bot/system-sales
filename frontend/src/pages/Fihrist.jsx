import React, { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight, Check, Database, Globe2, Inbox, Layers3, Menu, MessageCircle, Moon, Network, Search, ShieldCheck,
  Settings, ShoppingCart, SlidersHorizontal, Sparkles, Sun, Target, Users, Workflow as WorkflowIcon, X, Zap,
} from 'lucide-react'
// Every marketing subpage is its own lazy chunk: the landing (home) must
// not download Pricing/MobileApp/apps/legal/blog/solutions code it never
// renders. Static imports here made one 604KB-raw Fihrist chunk for every
// public route (measured 2026-12-09); home stays eager in this file.
const lazyPage = (load) => React.lazy(load)
const Product = lazyPage(() => import('@/pages/fhrist/Product'))
const Features = lazyPage(() => import('@/pages/fhrist/Features'))
const Conversations = lazyPage(() => import('@/pages/fhrist/Conversations'))
const Context = lazyPage(() => import('@/pages/fhrist/Context'))
const Assistant = lazyPage(() => import('@/pages/fhrist/Assistant'))
const Automation = lazyPage(() => import('@/pages/fhrist/Automation'))
const Pricing = lazyPage(() => import('@/pages/fhrist/Pricing'))
const Security = lazyPage(() => import('@/pages/fhrist/Security'))
const Privacy = lazyPage(() => import('@/pages/fhrist/Privacy'))
const Terms = lazyPage(() => import('@/pages/fhrist/Terms'))
const DataDeletion = lazyPage(() => import('@/pages/fhrist/DataDeletion'))
const Support = lazyPage(() => import('@/pages/fhrist/Support'))
const ContactSales = lazyPage(() => import('@/pages/fhrist/ContactSales'))
const MobileApp = lazyPage(() => import('@/pages/fhrist/MobileApp'))
const ApplicationsHub = lazyPage(() => import('@/pages/fhrist/ApplicationsHub'))
const ApparelAppPage = lazyPage(() => import('@/pages/fhrist/ApparelAppPage'))
const RestaurantsAppPage = lazyPage(() => import('@/pages/fhrist/RestaurantsAppPage'))
const PharmaciesAppPage = lazyPage(() => import('@/pages/fhrist/PharmaciesAppPage'))
const InteractiveBackground = React.lazy(() => import('@/components/InteractiveBackground'))
const Spotlight = React.lazy(() => import('@/components/Spotlight'))
import HeroRelationCanvas from '@/components/HeroRelationCanvas'
import { useTheme } from '@/lib/themeContext'
const SolutionPage = lazyPage(() => import('@/pages/fhrist/Solutions'))
const SolutionsIndex = lazyPage(() => import('@/pages/fhrist/Solutions').then((m) => ({ default: m.SolutionsIndex })))
const BlogPost = lazyPage(() => import('@/pages/fhrist/Blog'))
const BlogIndex = lazyPage(() => import('@/pages/fhrist/Blog').then((m) => ({ default: m.BlogIndex })))
import { BLOG_META, BLOG_INDEX, SOLUTIONS_META, SOLUTIONS_INDEX } from '@/lib/public-meta'
import { RootRedirect, MarketAutoSwitch } from '@/components/fihrist/CountrySelector'
const WaitlistLanding = lazyPage(() => import('@/components/fihrist/WaitlistLanding').then((m) => ({ default: m.WaitlistLanding })))
import { localizePath, localizeHtmlLinks } from '@/lib/locale-paths'
import { routeForPath, resolveLocalizedPath, absoluteUrl } from '@/lib/public-seo-routes.mjs'

const c = (ar, en) => ({ ar, en })
const tx = (copy, locale) => copy[locale]

const navItems = [
  { href: '/product', label: c('المنصة', 'Platform') },
  { href: '/apps', label: c('التطبيقات', 'Applications') },
  { href: '/conversations', label: c('المحادثات', 'Conversations') },
  { href: '/assistant', label: c('المساعد الذكي', 'AI assistant') },
  { href: '/download', label: c('تنزيل البرامج', 'Downloads') },
  { href: '/solutions', label: c('الحلول', 'Solutions') },
  { href: '/blog', label: c('المدونة', 'Blog') },
  { href: '/pricing', label: c('الأسعار', 'Pricing') },
  { href: '/security', label: c('الأمان', 'Security') },
]

const pageFromPath = () => routeForPath(window.location.pathname)?.key || 'home'
const localeFromPath = () => resolveLocalizedPath(window.location.pathname).locale

export const pageMeta = {
  home: c('FIHRIST | نظام تشغيل المبيعات للمتاجر', 'FIHRIST | Sales Operating System for Stores'),
  product: c('منصة FIHRIST لربط دورة البيع وإدارة المبيعات', 'FIHRIST Sales Platform for a Connected Sales Cycle'),
  features: c('ميزات FIHRIST: كاشير ومخزون ومحادثات وتقارير', 'FIHRIST Features: POS, Inventory, Inbox and Reports'),
  conversations: c('محادثات العملاء في نظام مبيعات FIHRIST', 'Customer Conversations and Sales Context | FIHRIST'),
  context: c('سياق العميل والطلب والمخزون مع FIHRIST', 'Customer, Order, and Inventory Context | FIHRIST'),
  assistant: c('مساعد العملاء وتحليل المبيعات في FIHRIST', 'Customer Assistant and Sales Analysis | FIHRIST'),
  automation: c('متابعة المبيعات والتذكيرات في FIHRIST', 'Sales Follow-up Rules and Reminders | FIHRIST'),
  pricing: c('خطط وأسعار FIHRIST لنظام إدارة المبيعات', 'FIHRIST Sales Management Plans and Pricing'),
  security: c('الأمان وصلاحيات الوصول في منصة FIHRIST', 'Security and Access Controls for Sales Teams | FIHRIST'),
  privacy: c('سياسة الخصوصية واستخدام بيانات FIHRIST', 'FIHRIST Privacy Policy and Data Use'),
  terms: c('شروط استخدام منصة FIHRIST لإدارة المبيعات', 'FIHRIST Sales Platform Terms of Use'),
  'data-deletion': c('تعليمات حذف بياناتك من منصة FIHRIST', 'How to Delete Your Data from FIHRIST'),
  'contact-sales': c('تواصل مع فريق مبيعات FIHRIST للاستفسارات', 'Contact the FIHRIST Sales Team | FIHRIST'),
  support: c('دعم FIHRIST لإدارة المبيعات ومتابعة العملاء', 'FIHRIST Support for Sales and Customer Follow-up'),
  download: c('تحميل برامج كاشير FIHRIST | ديسكتوب وموبايل ونقاط البيع', 'Download FIHRIST POS Apps | Desktop & Mobile Hardware'),
  apps: c('تطبيقات القطاعات المتخصصة | ملابس ومطاعم وصيدليات', 'Industry Applications | Apparel, Food & Pharmacy | FIHRIST'),
  'apps-apparel': c('تطبيق قطاع ومتاجر الملابس والأزياء | كاشير ومقاسات ومخزون', 'Apparel & Fashion POS | Size Matrix & Inventory | FIHRIST'),
  'apps-restaurants': c('تطبيق قطاع المطاعم والكافيهات | قريباً في فهرست', 'Restaurants & Cafes System | Coming Soon | FIHRIST'),
  'apps-pharmacies': c('تطبيق قطاع الصيدليات والمستلزمات الطبية | قريباً في فهرست', 'Pharmacies & Healthcare System | Coming Soon | FIHRIST'),
  // The root no longer asks anything: it resolves the visitor's market and
  // moves them there, so the tab title must not promise a picker.
  selector: c('FIHRIST | نظام تشغيل المبيعات للمتاجر', 'FIHRIST | Sales OS for Stores'),
  'waitlist:ae': c('FIHRIST الإمارات | قريباً نظام تشغيل المبيعات للمتاجر', 'FIHRIST UAE | Sales Operating System Coming Soon'),
  'waitlist:qa': c('FIHRIST قطر | قريباً نظام تشغيل المبيعات للمتاجر', 'FIHRIST Qatar | Sales Operating System Coming Soon'),
}

export const pageDescription = {
  home: c('يربط FIHRIST محادثات العملاء بالمنتجات والطلبات والمبيعات والمخزون، مع أدوات لمتابعة الأداء وتحديد الخطوة التالية.', 'FIHRIST connects customer conversations with products, orders, sales, and inventory, with tools for follow-up and store performance insights.'),
  product: c('تربط منصة FIHRIST محادثات العملاء بالمنتجات والطلبات والمبيعات والمخزون لمتابعة مسار البيع في مكان واحد.', 'Explore the FIHRIST platform for connecting customer conversations with products, orders, sales, and inventory in one sales journey.'),
  features: c('استكشف كل ميزات FIHRIST: كاشير وورديات، مخزون ومتغيرات، مشتريات وموردون، محادثات وعملاء، ذكاء اصطناعي وتقارير.', 'Explore every FIHRIST feature: POS and shifts, inventory and variants, purchasing and suppliers, inbox and customers, AI and reports.'),
  conversations: c('اجمع محادثات Messenger وInstagram وفيسبوك وTelegram وشات الموقع مع بيانات العميل والمنتج والطلب في مكان واحد — وWhatsApp قريبًا.', 'Connect Messenger, Instagram, Facebook, Telegram, and web chat with customer, product, and order details in one place — WhatsApp coming soon.'),
  context: c('اربط بيانات العميل والمنتجات والطلبات والمبيعات والمخزون حتى يتمكن الفريق من مراجعة ما حدث وتحديد الخطوة التالية.', 'Connect customer, product, order, sales, and inventory details so your team can review what happened and decide what comes next.'),
  assistant: c('عند تفعيله، يجيب مساعد العملاء عن الأسئلة اعتمادًا على بيانات المتجر، بينما يساعد مساعد تحليل المبيعات على فهم الأداء.', 'When enabled, the customer assistant answers questions using store data, while the sales-analysis assistant helps explain performance.'),
  automation: c('نظّم التذكيرات وقواعد المتابعة داخل FIHRIST، واربط الطلبات والمحادثات بالخطوة التالية دون فقدان السياق.', 'Organize reminders and follow-up rules in FIHRIST, connecting conversations and orders to a clear next step.'),
  pricing: c('تعرّف على خطط وأسعار FIHRIST، وتواصل مع الفريق لمعرفة الخيارات التي تناسب احتياجات متجرك وفريقك.', 'Explore FIHRIST plans and pricing, and contact the team to discuss options for your store and team.'),
  security: c('تعرّف على كيفية تنظيم الوصول وصلاحيات الفريق ومراجعة سجل النشاط عند استخدام منصة FIHRIST.', 'Learn how FIHRIST organizes access, team permissions, and activity records across the sales platform.'),
  privacy: c('اقرأ سياسة الخصوصية لمعرفة المعلومات التي تستخدمها FIHRIST، وكيفية التعامل معها وإدارة طلباتك.', 'Read the privacy policy to learn what information FIHRIST uses, how it is handled, and how to manage your requests.'),
  terms: c('راجع شروط استخدام FIHRIST لإدارة حسابات الفريق ومحادثات العملاء والطلبات ومتابعة المبيعات.', 'Review the terms for using FIHRIST to manage team accounts, customer conversations, orders, and sales follow-up.'),
  'data-deletion': c('تعرّف على طريقة حذف بياناتك التي وصلت إلى FIHRIST عبر فيسبوك أو إنستجرام، وما الذي يحدث بعد طلب الحذف.', 'Learn how to delete the data that reached FIHRIST through Facebook or Instagram, and what happens after you request deletion.'),
  'contact-sales': c('تواصل مع فريق FIHRIST لمناقشة احتياجاتك في محادثات العملاء والطلبات والمخزون وقراءة أداء المبيعات.', 'Contact the FIHRIST team to discuss customer conversations, orders, inventory, and sales performance insights.'),
  support: c('اعثر على إرشادات استخدام FIHRIST لمتابعة المحادثات والمنتجات والطلبات وتحديد الخطوة التالية لفريقك.', 'Find practical guidance for using FIHRIST to follow conversations, products, and orders and choose your team’s next step.'),
  download: c('حمل برامج كاشير فهرست لنقاط البيع على الكمبيوتر والموبايل. كاشير سريع، بيع دون اتصال، ودعم طابعات الإيصالات وقارئات الباركود وأدراج النقدية.', 'Download Fihrist POS apps for Desktop & Mobile. Fast cashier, offline sales, barcode scanners, cash drawers, and thermal receipt printing.'),
  apps: c('حلول وأنظمة متخصصة لكل قطاع تجاري: الملابس والأزياء، المطاعم والكافيهات، الصيدليات والمستلزمات الطبية.', 'Specialized industry POS and ERP solutions for apparel, restaurants, and pharmacies.'),
  'apps-apparel': c('نظام كاشير ومخزون ومبيعات متكامل لمتاجر الملابس: مصفوفة المقاسات والألوان، باركود لكل قطعة، بيع أوفلاين، وربط إنستجرام وماسنجر — وواتساب قريبًا.', 'Integrated fashion POS, size-color variant matrix, unique barcode per size, offline cashier, Instagram and Messenger chat commerce — WhatsApp coming soon.'),
  'apps-restaurants': c('منظومة تشغيل وإدارة المطاعم: شاشات المطابخ KDS، إدارة الطاولات، تكلفة الوجبات، ومنيو QR إلكتروني.', 'All-in-one restaurant system: KDS, table floor management, recipe costing, and digital menus.'),
  'apps-pharmacies': c('نظام صيدلي ذكي: تتبع الصلاحيات والتشغيلات، بدائل الأدوية، مطابقة الفوترة والباركود الدوائي، ومطالبات التأمين.', 'Precision pharmacy platform: batch/expiry tracking, drug substitutes, insurance claims, and barcode POS.'),
  selector: c('نظام تشغيل المبيعات للمتاجر: محادثات، منتجات، طلبات، مخزون، ومبيعات في مكان واحد — بأسعار وميزات سوقك تلقائيًا.', 'The sales operating system for stores: conversations, products, orders, inventory and sales in one place — with your market pricing and features.'),
  'waitlist:ae': c('منصة FIHRIST قادمة قريباً إلى دولة الإمارات العربية المتحدة. سجّل في قائمة الانتظار للحصول على وصول مبكر.', 'FIHRIST platform is coming soon to the UAE. Join the waitlist for exclusive early access.'),
  'waitlist:qa': c('منصة FIHRIST قادمة قريباً إلى دولة قطر. سجّل في قائمة الانتظار لتكون أول من ينضم للمنصة.', 'FIHRIST platform is coming soon to Qatar. Join the waitlist for exclusive early access.'),
}

const solutionMeta = (key, kind) => {
  if (key === 'blog') return BLOG_INDEX[kind]
  if (key?.startsWith('post:')) return BLOG_META[key.slice('post:'.length)]?.[kind]
  if (key === 'solutions') return SOLUTIONS_INDEX[kind]
  if (key?.startsWith('solution:')) return SOLUTIONS_META[key.slice('solution:'.length)]?.[kind]
  return null
}
export const metaFor = (key, kind) => solutionMeta(key, kind) || (kind === 'title' ? pageMeta : pageDescription)[key]

function KineticHeadline({ locale }) {
  const words = locale === 'ar' ? ['البيع.'] : ['sale.']
  const [index, setIndex] = useState(0)
  useEffect(() => { const timer = window.setInterval(() => setIndex((value) => (value + 1) % words.length), 2600); return () => window.clearInterval(timer) }, [words.length])
  return <h1>{tx(c('من محادثة العميل إلى', 'From customer conversation to'), locale)} <span className="kinetic-slot">{words.map((w, i) => <span key={w} className={i === index ? 'kinetic-word on' : 'kinetic-word'} aria-hidden={i !== index}>{w}</span>)}</span><br/>{tx(c('في مسار واحد.', 'in one connected journey.'), locale)}</h1>
}

function Reveal({ children, className = '' }) {
  const ref = React.useRef(null)
  useEffect(() => {
    const element = ref.current
    if (!element) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || element.getBoundingClientRect().top <= window.innerHeight) { element.classList.add('reveal-in'); return }
    element.classList.add('reveal-pre')
    const observer = new IntersectionObserver(([entry]) => { if (entry.isIntersecting) { element.classList.add('reveal-in'); observer.disconnect() } }, { threshold: 0.1 })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return <div ref={ref} className={`reveal ${className}`}>{children}</div>
}

function ThemeIcon({ theme }) {
  return theme === 'dark' ? <Sun size={16} aria-hidden="true" /> : <Moon size={16} aria-hidden="true" />
}

function Logo({ compact = false }) {
  return <a className="brand" href="/" aria-label="FIHRIST home"><img src="/fihrist-mark.svg" alt="" /><span className={compact ? 'sr-only' : ''}>FIHRIST</span></a>
}

function Button({ children, href = '#', kind = 'primary', icon = true }) {
  return <a className={`btn btn-${kind}`} href={href} data-testid={`link-${String(typeof children === 'string' ? children : href).slice(0, 18).replace(/\s+/g, '-').toLowerCase()}`}>{children}{icon && <ArrowRight className="dir-arrow" size={16} aria-hidden="true" />}</a>
}

function DemoBadge({ locale = 'ar' }) { return <span className="demo-badge"><span className="demo-dot" /> {tx(c('معاينة توضيحية', 'Illustrative preview'), locale)}</span> }

function ProductFrame({ variant = 'inbox', locale }) {
  const isAr = locale === 'ar'
  const [activeThread, setActiveThread] = useState(0)
  const [filter, setFilter] = useState('all')
  const [approved, setApproved] = useState(false)
  const [paused, setPaused] = useState(false)
  const threadData = isAr ? [
    ['محادثة جديدة', 'العميل يسأل عن المقاس والتوفر.', 'استفسار عن المنتج'],
    ['طلب جديد', 'أرسل تفاصيل المنتج المتاحة.', 'طلب جديد'],
    ['متابعة العميل', 'لم يصلنا رد بعد.', 'متابعة'],
  ] : [
    ['New conversation', 'Customer asks about size and availability.', 'Product question'],
    ['New order', 'Sent the available product details.', 'New order'],
    ['Customer follow-up', 'No reply yet.', 'Follow-up'],
  ]
  useEffect(() => { if (variant !== 'inbox' || paused) return; if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return; const timer = window.setInterval(() => setActiveThread((value) => (value + 1) % threadData.length), 4500); return () => window.clearInterval(timer) }, [variant, threadData.length, paused])
  const visibleThreads = filter === 'all' ? threadData : filter === 'priority' ? threadData.slice(0, 2) : threadData.slice(1)
  const active = threadData[activeThread] || threadData[0]
  return <div className={`product-frame product-${variant}`} dir="ltr" role="img" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)} onFocus={() => setPaused(true)} onBlur={() => setPaused(false)} aria-label={isAr ? 'لقطة تجريبية من واجهة FIHRIST' : 'Illustrative FIHRIST product interface'}>
    <div className="product-topbar"><div className="window-dots"><i/><i/><i/></div><span className="product-url">FIHRIST / {variant}</span><span className="product-live"><span/> {isAr ? 'معاينة' : 'Preview'}</span></div>
    <div className="product-body">
      <aside className="product-rail"><div className="rail-mark">F</div><Inbox size={17}/><Users size={17}/><Target size={17}/><WorkflowIcon size={17}/><SettingsIcon /></aside>
      <div className="product-main" dir="ltr">
        <div className="product-heading"><div><span className="eyebrow-mini">{variant === 'inbox' ? (isAr ? 'المحادثات / اليوم' : 'INBOX / TODAY') : variant.toUpperCase()}</span><h3>{variant === 'inbox' ? (isAr ? 'المحادثات المهمة اليوم' : 'Priority conversations') : variant === 'assistant' ? (isAr ? 'اقتراحات المساعد' : 'Assistant suggestions') : variant === 'automation' ? (isAr ? 'متابعة العميل' : 'Customer follow-up') : (isAr ? 'سجل العميل' : 'Customer record')}</h3></div><span className="avatar">{isAr ? 'أ' : 'A'}</span></div>
        {variant === 'inbox' && <><div className="demo-toolbar"><div className="demo-search"><Search size={13}/><span>{isAr ? 'ابحث في المحادثات...' : 'Search conversations...'}</span></div><div className="demo-tabs">{[['all', isAr ? 'الكل' : 'All'], ['priority', isAr ? 'مهم' : 'Priority'], ['unread', isAr ? 'غير مقروء' : 'Unread']].map(([key, label]) => <button key={key} className={filter === key ? 'active' : ''} onClick={() => { setFilter(key); setActiveThread(0) }}>{label}</button>)}</div><button type="button" className="demo-filter" aria-label={isAr ? 'تصفية' : 'Filter'} onClick={() => { const order = ['all', 'priority', 'unread']; setFilter(order[(order.indexOf(filter) + 1) % order.length]); setActiveThread(0) }}><SlidersHorizontal size={13}/></button></div><div className="inbox-layout"><div className="thread-list">{visibleThreads.map(([name, preview], visibleIndex) => { const i = filter === 'unread' ? visibleIndex + 1 : visibleIndex; return ( <button className={`thread ${i === activeThread ? 'active' : ''}`} key={name} onClick={() => setActiveThread(i)} aria-pressed={i === activeThread}><span className={`thread-avatar ${i === 1 ? 'gray' : i === 2 ? 'sand' : ''}`}>{name[0]}</span><span><b>{name}</b><small>{preview}</small></span><em>{i === activeThread ? (isAr ? 'الآن' : 'now') : `${i + 1}${isAr ? 'س' : 'h'}`}</em></button>)})}</div><div className="conversation"><div className="bubble customer">{active[1]}<small>10:42</small></div><div className="bubble ai"><Sparkles size={13}/>{isAr ? `سؤال العميل: ${active[2]} + خطوة تالية مقترحة` : `Customer request: ${active[2]} + suggested next step`}<small>{isAr ? 'مساعدة ذكية' : 'AI assistance'}</small></div><div className="conversation-footer"><span className="tag teal">{active[2]}</span><span className="tag">{isAr ? 'التالي: أرسل تفاصيل المنتج المتاحة' : 'Next: send the available product details'}</span></div></div></div></>}
         {variant !== 'inbox' && <div className="detail-layout"><div className="detail-card"><div className="detail-line"><span className="detail-icon teal"><Sparkles size={15}/></span><span><b>{variant === 'assistant' ? (isAr ? 'ملخص المحادثة' : 'Conversation summary') : variant === 'automation' ? (isAr ? 'الخطوة التالية' : 'Next action') : (isAr ? 'سياق موثوق' : 'Trusted context')}</b><small>{variant === 'assistant' ? (isAr ? 'العميل يسأل عن المقاس والتوفر.' : 'Customer asks about size and availability.') : variant === 'automation' ? (isAr ? 'أنشئ مهمة متابعة عند الحاجة.' : 'Create a follow-up task when needed.') : (isAr ? 'آخر طلب، المالك، ومصدر البيانات.' : 'Last order, owner, and data source.')}</small></span></div><div className="detail-line"><span className="detail-icon sand"><Database size={15}/></span><span><b>{isAr ? 'المصدر' : 'Source'}</b><small>{isAr ? 'محادثة العميل · متاحة للفريق' : 'Customer conversation · available to your team'}</small></span></div><div className="detail-actions"><button onClick={() => setApproved(true)} className={approved ? 'is-approved' : ''}><Check size={14}/> {approved ? (isAr ? 'تمت المراجعة' : 'Reviewed') : (isAr ? 'مراجعة المحادثة' : 'Review conversation')}</button><button type="button" className="muted" onClick={() => setApproved(false)}>{isAr ? 'تعديل' : 'Edit'}</button></div></div><div className="score-card"><span className="score-label">{isAr ? 'سياق البيع' : 'Sales context'}</span><strong>{isAr ? 'مرتبط' : 'Linked'}</strong><div className="score-bar"><i/></div><small>{isAr ? 'محادثة · منتج · طلب' : 'Conversation · product · order'}</small></div></div>}
      </div>
    </div>
  </div>
}
function SettingsIcon(){ return <Settings className="rail-settings" size={17} aria-hidden="true" /> }

function CommandPalette({ locale, onClose }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const panelRef = React.useRef(null)
  const openerRef = React.useRef(null)
  const commands = [
    ...navItems,
    { href: '/context', label: c('السياق', 'Context') },
    { href: '/automation', label: c('الأتمتة', 'Automation') },
    { href: '/contact-sales', label: c('تواصل مع المبيعات', 'Contact sales') },
    { href: '/support', label: c('الدعم', 'Support') },
  ]
  const filtered = commands.filter((item) => `${item.label.ar} ${item.label.en}`.toLowerCase().includes(query.toLowerCase()))
  const country = resolveLocalizedPath(window.location.pathname).country ?? undefined
  useEffect(() => { setActive(0) }, [query])
  useEffect(() => {
    openerRef.current = document.activeElement
    return () => { openerRef.current?.focus?.() }
  }, [])
  const onKeyDown = (event) => {
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive((v) => Math.min(v + 1, filtered.length - 1)) }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActive((v) => Math.max(v - 1, 0)) }
    else if (event.key === 'Enter' && filtered[active]) {
      event.preventDefault()
      window.location.assign(localizePath(filtered[active].href, locale, country))
    } else if (event.key === 'Tab') {
      const focusables = panelRef.current?.querySelectorAll('input, a[href]')
      if (!focusables?.length) return
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
    }
  }
  return <div className="command-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <section ref={panelRef} className="command-panel" role="dialog" aria-modal="true" aria-label={locale === 'ar' ? 'بحث سريع' : 'Quick search'} onKeyDown={onKeyDown}>
      <div className="command-heading"><Search size={17}/><input autoFocus value={query} onChange={(event) => setQuery(event.target.value)} placeholder={locale === 'ar' ? 'ابحث في FIHRIST...' : 'Search FIHRIST...'} aria-label={locale === 'ar' ? 'ابحث في الصفحات' : 'Search pages'} data-testid="input-command-search"/><kbd>ESC</kbd></div>
      <div className="command-results">{filtered.map((item, i) => <a href={localizePath(item.href, locale, country)} key={item.href} className={i === active ? 'active' : ''} onMouseEnter={() => setActive(i)} onClick={onClose} data-testid={`link-command-${item.href.slice(1).replace('/', '-')}`}><span>{tx(item.label, locale)}</span><ArrowRight className="dir-arrow" size={15}/></a>)}{filtered.length === 0 && <p className="command-empty">{locale === 'ar' ? 'لا توجد نتائج مطابقة.' : 'No matching pages.'}</p>}</div>
      <div className="command-foot"><span>{locale === 'ar' ? 'تنقل سريع بين مسارات المنتج' : 'Quick navigation across product paths'}</span><span>⌘ K</span></div>
    </section>
  </div>
}

function Header({ locale, setLocale, theme, toggleTheme }) {
  const [open, setOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)
  const [authed, setAuthed] = useState(false)
  const [commandOpen, setCommandOpen] = useState(false)
  useEffect(() => { const onScroll = () => setScrolled(window.scrollY > 8); onScroll(); window.addEventListener('scroll', onScroll, { passive: true }); setAuthed(/(?:^|;\s*)csrf_token=/.test(document.cookie)); return () => window.removeEventListener('scroll', onScroll) }, [])
  useEffect(() => { const onKey = (event) => { if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); setCommandOpen(true) } if (event.key === 'Escape') setCommandOpen(false) }; window.addEventListener('keydown', onKey); return () => window.removeEventListener('keydown', onKey) }, [])
  return <><header className={`site-header ${scrolled ? 'is-scrolled' : ''}`}><div className="container header-inner"><Logo/><nav id="site-primary-navigation" className={open ? 'nav open' : 'nav'} aria-label={locale === 'ar' ? 'التنقل الرئيسي' : 'Primary navigation'}>{navItems.map(item => <a key={item.href} href={item.href}>{tx(item.label, locale)}</a>)}<div className="mobile-nav-actions">{authed ? <a href="/dashboard">{tx(c('فتح التطبيق','Open app'), locale)}</a> : <><a href="/login">{tx(c('تسجيل الدخول','Sign in'), locale)}</a><a href="/register">{tx(c('ابدأ الآن','Start now'), locale)}</a></>}</div></nav><div className="header-actions"><button className="theme-switch" onClick={toggleTheme} aria-label={locale === 'ar' ? 'تبديل الوضع' : 'Toggle theme'} title={locale === 'ar' ? 'تبديل الوضع' : 'Toggle theme'} data-testid="button-toggle-theme"><ThemeIcon theme={theme}/></button><button className="lang-switch" onClick={() => setLocale(locale === 'ar' ? 'en' : 'ar')} aria-label={locale === 'ar' ? 'تغيير اللغة' : 'Switch language'} data-testid="button-toggle-language"><Globe2 size={15}/><span>{locale === 'ar' ? 'EN' : 'عربي'}</span></button>{authed ? <Button href="/dashboard" kind="primary">{tx(c('فتح التطبيق','Open app'), locale)}</Button> : <><a className="login-link" href="/login">{tx(c('تسجيل الدخول','Sign in'), locale)}</a><Button href="/register" kind="primary">{tx(c('ابدأ الآن','Start now'), locale)}</Button></>}<button className="menu-button" onClick={() => setOpen(!open)} aria-label={open ? (locale === 'ar' ? 'إغلاق القائمة' : 'Close menu') : (locale === 'ar' ? 'فتح القائمة' : 'Open menu')} aria-expanded={open} aria-controls="site-primary-navigation" data-testid="button-toggle-menu">{open ? <X/> : <Menu/>}</button></div></div></header>{commandOpen && <CommandPalette locale={locale} onClose={() => setCommandOpen(false)}/>}</>
}

function Workflow({ locale, compact = false }) {
  const steps = locale === 'ar' ? ['ابدأ من سؤال العميل','اربط العميل بالمنتج','سجّل الطلب والبيع','حدّث المخزون بما بيع وما بقي','تابع الخطوة التالية واقرأ الأداء'] : ['Start with a customer question','Connect the customer and product','Record the order and sale','Update inventory with what sold and what remains','Follow up and review performance']
  const descs = locale === 'ar' ? ['رسالة من إحدى قنوات التواصل المدعومة','سجل العميل وتفاصيل المنتج المتاحة أمام الفريق','اربط الطلب بالمحادثة وسجّل المنتج والاختيار والكمية التي بيعت','تعرّف على ما بيع وما بقي في المخزون','استخدم تذكيرًا أو قاعدة متابعة؛ وتساعد بيانات المتجر على قراءة الأداء'] : ['A message arrives through a supported channel','Customer context and available product details are at hand','Connect the order to the conversation and record the product, option, and quantity sold','See what sold and what remains in inventory','Use a reminder or follow-up rule; store data also supports performance insights']
  return <div className={`workflow ${compact ? 'compact' : ''}`}>{steps.map((step, i) => <div className="workflow-step" key={step}><span className="step-number">0{i + 1}</span><span>{step}</span>{!compact && <small className="step-desc">{descs[i]}</small>}{i < steps.length - 1 && <span className="step-line"/>}</div>)}</div>
}

function SectionIntro({ kicker, title, body = null, align = 'center' }) { return <Reveal className={`section-intro align-${align}`}><span className="kicker">{kicker}</span><h2>{title}</h2>{body && <p>{body}</p>}</Reveal> }

const features = [
  { icon: MessageCircle, title: c('محادثات العملاء والسياق', 'Customer conversations and context'), body: c('اجمع رسائل Messenger وInstagram وفيسبوك وTelegram ومحادثة الموقع مع سجل العميل — وWhatsApp قريبًا، ما يزال يُجهَّز من جانب Meta. عند تفعيله، يجيب مساعد العملاء تلقائيًا عن الأسئلة استنادًا إلى بيانات المتجر، ويستطيع الفريق متابعة المحادثة والتدخل عند الحاجة.', 'Bring Messenger, Instagram, Facebook, Telegram, and web chat together with customer context — WhatsApp is coming soon, still being set up on Meta’s side. When enabled, the customer assistant answers questions automatically using store data, and your team can follow the conversation and step in when needed.') },
  { icon: Database, title: c('المنتج والطلب والمخزون', 'Products, orders, and stock'), body: c('اربط السعر والصورة والاختيارات بالطلب، وسجّل الكمية التي بيعت من كل اختيار لتعرف ما بقي. يعرّف رمز QR الصنف ويربطه بتسجيل البيع وحركة المخزون، مع صلاحيات للفريق.', 'Connect prices, images, and options to orders, and record what sold from each option to see what remains. QR codes identify each item and link it to its sales and inventory records, with team permissions.') },
  { icon: Zap, title: c('متابعة وتحليل للمبيعات', 'Follow-up and sales analysis'), body: c('تغذي بيانات الطلبات والمبيعات والمخزون قراءة أداء المتجر. قارن الفترات وحركة المنتجات ونتائج القنوات، ونظّم المتابعة داخل FIHRIST، بينما يساعد مساعد تحليل المبيعات على شرح ما تدعمه البيانات.', 'Orders, sales, and inventory records inform the view of store performance. Compare periods, product movement, and channel results, organize follow-up within FIHRIST, and let the sales-analysis assistant explain what the data supports.') },
  { icon: ShoppingCart, title: c('الكاشير والمشتريات والمالية', 'Cashier, purchasing, and finance'), body: c('كاشير بورديات وخزنة وتقفيل يومي، ومرتجعات واستبدال مع رد مبلغ البطاقة برقم مرجعي، وأوامر شراء ومرتجعات موردين ومصروفات تظهر في تقارير الربح.', 'A cashier with shifts, a drawer, and a daily close; returns and exchanges with card refunds tracked by reference; purchase orders, supplier returns, and expenses that feed profit reports.') },
]

function FeatureGrid({ locale }) { return <div className="feature-grid">{features.map(({icon: Icon, title, body}) => <Reveal className="reveal-cell" key={title.ar}><article className="feature-card"><span className="icon-tile"><Icon size={20}/></span><h3>{tx(title, locale)}</h3><p>{tx(body, locale)}</p><a href="/product">{tx(c('استكشف القدرة','Explore capability'), locale)} <ArrowRight className="dir-arrow" size={15}/></a></article></Reveal>)}</div> }

function DemoProof({ locale }) { return <section className="section section-proof"><div className="container proof-grid"><div><DemoBadge locale={locale}/><h2>{tx(c('كل خطوة تحمل ما تحتاجه الخطوة التالية.', 'Each step carries what the next one needs.'), locale)}</h2><p>{tx(c('تنتقل بيانات المحادثة والمنتج والطلب إلى سجل البيع والمخزون، وتمنح التاجر أساسًا أوضح لقراءة الأداء والمتابعة.', 'Conversation, product, and order details carry into sales and inventory records, giving merchants a clearer basis for performance insight and follow-up.'), locale)}</p><Button href="/product" kind="secondary">{tx(c('استكشف المنصة','Explore the platform'), locale)}</Button></div><ProductFrame locale={locale} variant="assistant"/></div></section> }

function Home({ locale }) { return <><section className="hero"><div className="hero-bg-canvas"><HeroRelationCanvas/></div><div className="container hero-grid"><div className="hero-copy"><span className="eyebrow"><span/> FIHRIST</span><KineticHeadline locale={locale}/><p className="hero-lede">{tx(c('FIHRIST يربط محادثات العملاء بالمنتجات والطلبات والمبيعات والمخزون. عند تفعيله، يجيب مساعد العملاء تلقائيًا عن الأسئلة اعتمادًا على بيانات المتجر، ويساعد مساعد تحليل المبيعات التاجر على قراءة الأداء.', 'FIHRIST connects customer conversations with products, orders, sales, and inventory. When enabled, the customer assistant automatically answers questions using store data, while the merchant sales-analysis assistant helps review performance.'), locale)}</p><div className="hero-actions"><Button href="/register">{tx(c('ابدأ الآن','Start now'), locale)}</Button><Button href="/contact-sales" kind="secondary">{tx(c('تحدث مع فريقنا','Talk to our team'), locale)}</Button></div><ChannelChips locale={locale}/><div className="hero-note"><ShieldCheck size={16}/><span>{tx(c('تنتقل المعلومات من محادثة العميل إلى الطلب والبيع والمخزون والمتابعة.', 'Information carries from the customer conversation through the order and sale to inventory and follow-up.'), locale)}</span></div></div><div className="hero-visual"><span className="hero-visual-label"><span className="demo-dot"/>{tx(c('مسار البيع مترابط', 'A connected sales journey'), locale)}</span></div></div></section><section className="section section-workflow"><div className="container"><SectionIntro kicker={tx(c('السرد في سطر واحد','The story in one line'), locale)} title={tx(c('من سؤال العميل إلى متابعة المتجر.', 'From a customer question to store follow-up.'), locale)} body={tx(c('تنتقل معلومات العميل والمنتج والطلب إلى البيع والمخزون، ثم تساعدك على قراءة ما حدث وتحديد المتابعة.', 'Customer, product, and order details carry through to sales and inventory, then help you review what happened and plan follow-up.'), locale)}/><Workflow locale={locale}/><div className="workflow-caption"><span className="caption-line"/><span>{tx(c('عميل ← محادثة ← منتج ← طلب ← بيع ← مخزون ← متابعة ورؤية', 'Customer → conversation → product → order → sale → inventory → follow-up and insight'), locale)}</span><span className="caption-line"/></div></div></section><BeforeAfter locale={locale}/><section className="section section-features"><div className="container"><SectionIntro kicker={tx(c('المنصة','The platform'), locale)} title={tx(c('من المحادثة إلى إدارة المتجر.', 'From customer conversation to store operations.'), locale)} body={tx(c('مساعدة للعملاء، تشغيل المنتجات والطلبات والمخزون، وقراءة الأداء والمتابعة.', 'Customer assistance, connected product, order, and inventory operations, and performance insights and follow-up.'), locale)}/><FeatureGrid locale={locale}/></div></section><ScenarioDemo locale={locale}/><DemoProof locale={locale}/><section className="section section-audience"><div className="container"><SectionIntro kicker={tx(c('مسارات مختلفة، أساس واحد','Different paths, one foundation'), locale)} title={tx(c('ابدأ من المشكلة التي تراها كل يوم.', 'Start with the problem you see every day.'), locale)}/><div className="audience-grid"><AudienceCard icon={Users} title={c('فرق المبيعات','Sales teams')} body={c('متابعة محادثات العملاء وربط طلباتهم بالمنتجات والخطوة التالية.', 'Follow customer conversations and connect requests to products and next steps.')} href="/conversations" locale={locale}/><AudienceCard icon={Layers3} title={c('أصحاب المتاجر ومديروها','Store owners and managers')} body={c('تابع المبيعات والطلبات والمخزون، وافهم حركة المنتجات ونتائج قنوات البيع من بيانات المتجر.', 'Track sales, orders, and inventory, and understand product movement and sales-channel performance from your store data.')} href="/product" locale={locale}/><AudienceCard icon={Network} title={c('فرق المتجر والعمليات','Store and operations teams')} body={c('ربط المنتجات والطلبات والمبيعات والمخزون مع صلاحيات تناسب مسؤوليات الفريق.', 'Connect products, orders, sales, and inventory with access suited to team responsibilities.')} href="/security" locale={locale}/></div></div></section><Faq locale={locale}/></> }
function AudienceCard({icon: Icon, title, body, href, locale}) { return <Reveal className="reveal-cell"><a className="audience-card" href={href}><span className="icon-tile"><Icon size={20}/></span><h3>{tx(title, locale)}</h3><p>{tx(body, locale)}</p><span className="card-arrow"><ArrowRight className="dir-arrow" size={17}/></span></a></Reveal> }

function App() {
  // The URL decides the language: /en/... is English, everything else Arabic.
  // (A saved preference must never override the URL, or crawlers and shared
  // links would see a different language than the address promises.)
  const [locale, setLocaleState] = useState(localeFromPath)
  const setLocale = (next) => {
    if (next === locale) return
    try { window.localStorage.setItem('fh_locale', next); window.localStorage.setItem('fihrist.locale', next) } catch {}
    const { basePath, country } = resolveLocalizedPath(window.location.pathname)
    window.location.assign(`${localizePath(basePath, next, country ?? undefined)}${window.location.search}${window.location.hash}`)
  }
  // One theme system for the whole product: marketing reads the same
  // salesos.theme preference as the dashboard/auth (via ThemeProvider,
  // which resolves 'system' against the OS and follows OS/storage changes).
  // The old marketing-only fh_theme key is migrated once below and removed;
  // nothing is written on mount, so an OS preference is never frozen into an
  // explicit choice the user did not make.
  const { theme: themePreference, resolvedTheme: theme, setTheme } = useTheme()

  useEffect(() => {
    try {
      const legacy = window.localStorage.getItem('fh_theme')
      if (!legacy) return
      window.localStorage.removeItem('fh_theme')
      // An explicit dashboard choice wins; only a still-'system' preference
      // (no explicit choice yet) adopts the old marketing toggle.
      if ((legacy === 'dark' || legacy === 'light') && themePreference === 'system') {
        setTheme(legacy)
      }
    } catch {}
    // Run once on mount: themePreference is the value at first render.
  }, [setTheme])
  const [page, setPage] = useState(pageFromPath())

  useEffect(() => {
    const onPop = () => { setPage(pageFromPath()); setLocaleState(localeFromPath()) }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    document.documentElement.lang = locale
    document.documentElement.dir = 'ltr' // constant marketing frame (product decision); lang still tracks locale
    try {
      window.localStorage.setItem('fh_locale', locale)
    } catch {}

    const title = tx(metaFor(page, 'title') || pageMeta.home, locale)
    const description = tx(metaFor(page, 'description') || pageDescription.home, locale)
    document.title = title

    const setMetaContent = (selector, content) => {
      const element = document.querySelector(selector)
      if (element) element.setAttribute('content', content)
    }

    setMetaContent('meta[name="description"]', description)
    setMetaContent('meta[property="og:title"]', title)
    setMetaContent('meta[property="og:description"]', description)
    setMetaContent('meta[name="twitter:title"]', title)
    setMetaContent('meta[name="twitter:description"]', description)

    const canonicalPath = window.location.pathname.replace(/\/+$/, '') || '/'
    const canonicalUrl = absoluteUrl(canonicalPath)
    const canonical = document.querySelector('link[rel="canonical"]')
    if (canonical) canonical.setAttribute('href', canonicalUrl)
    setMetaContent('meta[property="og:url"]', canonicalUrl)
    setMetaContent('meta[property="og:locale"]', locale === 'ar' ? 'ar_EG' : 'en_US')
    // Keep every link on the page inside the current language.
    localizeHtmlLinks(document.getElementById('root'), locale, resolveLocalizedPath(window.location.pathname).country ?? undefined)
  }, [locale, theme, page])

  const pageComponents = {
    product: Product,
    features: Features,
    apps: ApplicationsHub,
    'apps-apparel': ApparelAppPage,
    'apps-restaurants': RestaurantsAppPage,
    'apps-pharmacies': PharmaciesAppPage,
    conversations: Conversations,
    context: Context,
    assistant: Assistant,
    automation: Automation,
    pricing: Pricing,
    security: Security,
    privacy: Privacy,
    terms: Terms,
    'data-deletion': DataDeletion,
    'contact-sales': ContactSales,
    support: Support,
    download: MobileApp,
  }
  const PageComponent = pageComponents[page]
  const content = useMemo(() => {
    if (page === 'selector') return <RootRedirect />
    if (page.startsWith('waitlist:')) return <WaitlistLanding />
    if (page === 'blog') return <BlogIndex locale={locale}/>
    if (page.startsWith('post:')) return <BlogPost slug={page.slice('post:'.length)} locale={locale}/>
    if (page === 'solutions') return <SolutionsIndex locale={locale}/>
    if (page.startsWith('solution:')) return <SolutionPage slug={page.slice('solution:'.length)} locale={locale}/>
    return page === 'home' || !PageComponent ? <Home locale={locale}/> : <PageComponent locale={locale}/>
  }, [locale, page, PageComponent]); return <div className={`app ${theme === 'dark' ? 'theme-dark' : ''}`} data-theme={theme} data-lang={locale}><MarketAutoSwitch/><React.Suspense fallback={null}><InteractiveBackground/><Spotlight/></React.Suspense><Header locale={locale} setLocale={setLocale} theme={theme} toggleTheme={() => setTheme(theme === 'dark' ? 'light' : 'dark')}/><main className="route-shell" key={page}><React.Suspense fallback={<div className="route-loading" role="status" aria-label={locale === 'ar' ? 'جارٍ التحميل' : 'Loading'} />}>{content}</React.Suspense></main><footer className="site-footer"><div className="container footer-center"><div className="footer-brand-large"><img src="/fihrist-mark.svg" alt="" /><span>FIHRIST</span></div><p className="footer-tagline">{tx(c('نظام مبيعات يربط المحادثات بالمنتجات والطلبات والمبيعات والمخزون والمتابعة والرؤية.', 'A sales system connecting conversations with products, orders, sales, inventory, follow-up, and insight.'), locale)}</p><nav className="footer-nav-links"><a href="/product">{tx(c('المنصة','Platform'), locale)}</a><a href="/features">{tx(c('الميزات','Features'), locale)}</a><a href="/apps">{tx(c('التطبيقات','Applications'), locale)}</a><a href="/download">{tx(c('تنزيل البرامج','Download POS'), locale)}</a><a href="/conversations">{tx(c('المحادثات','Conversations'), locale)}</a><a href="/automation">{tx(c('التذكيرات والمتابعة','Reminders & follow-up'), locale)}</a><a href="/security">{tx(c('الأمان','Security'), locale)}</a><a href="/privacy">{tx(c('الخصوصية','Privacy'), locale)}</a><a href="/terms">{tx(c('الشروط','Terms'), locale)}</a><a href="/data-deletion">{tx(c('حذف البيانات','Data deletion'), locale)}</a><a href="/blog">{tx(c('المدونة','Blog'), locale)}</a><a href="/support">{tx(c('الدعم','Support'), locale)}</a><a href="/contact-sales">{tx(c('المبيعات','Sales'), locale)}</a></nav><nav className="footer-nav-links footer-solutions" aria-label={tx(c('الحلول','Solutions'), locale)}>{Object.entries(SOLUTIONS_META).map(([slug, page]) => <a key={slug} href={`/solutions/${slug}`}>{tx(page.kicker, locale)}</a>)}</nav><div className="footer-bottom"><span>© 2026 FIHRIST</span><span><a href="mailto:support@fihrist.world">support@fihrist.world</a></span><span>{tx(c('الواجهة المعروضة مثال توضيحي لمسار العمل.', 'The interface shown is an illustrative view of the workflow.'), locale)}</span></div></div></footer></div> }

function ChannelChips({ locale }) {
  return <div className="channel-chips"><span>{tx(c('القنوات','Channels'), locale)}</span>{['Messenger','Instagram','Facebook','Telegram', locale === 'ar' ? 'شات الموقع' : 'Web chat', locale === 'ar' ? 'WhatsApp — قريبًا' : 'WhatsApp — soon'].map((n) => <b key={n}><i/>{n}</b>)}</div>
}

function BeforeAfter({ locale }) {
  const messy = [[24,30,150,-6],[150,96,170,5],[30,160,140,-3],[200,178,130,6],[236,26,120,4]]
  return <section className="section section-ba"><div className="container">
    <SectionIntro kicker={tx(c('قبل وبعد','Before & after'), locale)} title={tx(c('الفرق بين محادثة منفصلة ومسار بيع واضح.', 'The difference between a disconnected conversation and a clear sales journey.'), locale)}/>
    <div className="ba-grid">
      <figure className="ba-card"><svg viewBox="0 0 400 230" role="img" aria-label={tx(c('رسائل مبعثرة','Scattered messages'), locale)}>{messy.map(([x,y,w,r],i) => <g key={i} transform={`rotate(${r} ${x+w/2} ${y+18})`}><rect x={x} y={y} width={w} height="36" rx="8" className="ba-bubble"/><rect x={x+12} y={y+10} width={w*0.6} height="5" rx="2.5" className="ba-line"/><rect x={x+12} y={y+21} width={w*0.35} height="5" rx="2.5" className="ba-line"/></g>)}{[[366,70],[110,214],[330,140]].map(([x,y],i) => <g key={i}><circle cx={x} cy={y} r="13" className="ba-warn"/><text x={x} y={y+5} textAnchor="middle" className="ba-q">{locale === 'ar' ? '؟' : '?'}</text></g>)}</svg>
        <figcaption><b>{tx(c('بدون نظام','Without a system'), locale)}</b><span>{tx(c('المحادثات موزعة بين قنوات مختلفة، وقد تضيع المسؤولية والسياق بين خطوة وأخرى.','Conversations can be spread across channels, making ownership and context harder to follow.'), locale)}</span></figcaption></figure>
      <figure className="ba-card ba-after"><svg viewBox="0 0 400 230" role="img" aria-label={tx(c('مسار منظم','An organized path'), locale)}>{[0,1,2].map((i) => <g key={i} transform={`translate(20 ${22+i*68})`}><circle cx="18" cy="18" r="16" className="ba-avatar"/><rect x="48" y="2" width="120" height="32" rx="8" className="ba-bubble"/><path d="M176 18h56" className="ba-arrow"/><rect x="240" y="2" width="90" height="32" rx="8" className="ba-chip"/><circle cx="356" cy="18" r="11" className="ba-ok"/><path d="M351 18l4 4 7-8" className="ba-tick"/></g>)}</svg>
        <figcaption><b>{tx(c('مع FIHRIST','With FIHRIST'), locale)}</b><span>{tx(c('رسالة ← عميل ← منتج ← طلب ← بيع ← مخزون ← خطوة تالية.','Message → customer → product → order → sale → inventory → next step.'), locale)}</span></figcaption></figure>
    </div></div></section>
}

function ScenarioDemo({ locale }) {
  const [tab, setTab] = useState(0)
  const [ok, setOk] = useState(false)
  const items = [
    { tab: c('السعر والتوفر','Price and availability'), ch: 'Facebook', msg: c('هل هذا المنتج متوفر؟ وما سعره؟','Is this product available? What is the price?'), f: [[c('طلب العميل','Customer request'), c('السعر والتوفر','Price and availability')],[c('معلومات المنتج','Product details'), c('السعر والتوفر المسجلان','Listed price and availability')],[c('الخطوة التالية','Next step'), c('مراجعة المعلومات المتاحة','Check available information')]], reply: c('سأتحقق من بيانات المنتج المتاحة وأشاركك السعر والتوفر.','I’ll check the available product details and share the price and availability.'), next: c('سجّل الطلب إذا اختار العميل المنتج','Record an order if the customer chooses the product') },
    { tab: c('العثور على منتج بصورة','Find a product from a photo'), ch: 'Messenger', msg: c('أرسلت صورة. عندكم منتج قريب منها؟','I sent a photo. Do you have something like it?'), f: [[c('طلب العميل','Customer request'), c('صورة أرسلها العميل','Photo shared by the customer')],[c('معلومات المنتج','Product details'), c('منتجات ذات صلة بالصورة وبيانات المنتجات المسجلة','Relevant products based on the shared image and listed product data')],[c('الخطوة التالية','Next step'), c('مراجعة النتائج والتفاصيل المتاحة','Review results and available details')]], reply: c('سأبحث في صور المنتجات المسجلة وأشاركك أقرب الخيارات المتاحة.','I’ll check the product images on record and share the closest available options.'), next: c('راجع تفاصيل المنتج والاختيارات المتاحة','Review product details and available options') },
    { tab: c('الاختيارات المتاحة','Available options'), ch: 'Instagram', msg: c('ما الاختيارات المتاحة لهذا المنتج؟','What options are available for this product?'), f: [[c('طلب العميل','Customer request'), c('الاختيارات المتاحة','Available options')],[c('معلومات المنتج','Product details'), c('الاختيارات المسجلة للمنتج','Options listed for the product')],[c('الخطوة التالية','Next step'), c('مشاركة التفاصيل المتاحة','Share available details')]], reply: c('سأراجع اختيارات المنتج المسجلة وأشاركك المتاح منها.','I’ll check the product options listed and share what is available.'), next: c('تابع اختيار العميل وسجّل الطلب عند تأكيده','Follow the customer’s choice and record the order when confirmed') },
  ]
  const s = items[tab]
  const steps = [
    { title: c('العميل يكتب','Customer writes'), node: <div className="scn-bubble"><small>{s.ch}</small>{tx(s.msg, locale)}</div> },
    { title: c('معلومات المنتج المتاحة','Available product details'), node: <dl>{s.f.map(([k, v]) => <div key={k.en}><dt>{tx(k, locale)}</dt><dd>{tx(v, locale)}</dd></div>)}</dl> },
    { title: c('مساعد العملاء يجيب عند تفعيله','Customer assistant answers when enabled'), node: <><div className="scn-bubble ai"><small>{tx(c('مساعد ذكي','AI'), locale)}</small>{tx(s.reply, locale)}</div><div className="scn-actions"><button className={ok ? 'is-approved' : ''} onClick={() => setOk(true)}><Check size={14}/> {ok ? tx(c('تمت المراجعة','Reviewed'), locale) : tx(c('مراجعة المحادثة','Review conversation'), locale)}</button><button type="button" className="muted" onClick={() => setOk(false)}>{tx(c('تعديل','Edit'), locale)}</button></div></> },
    { title: c('الخطوة التالية','Next step'), node: <><p>{tx(s.next, locale)}</p><span className="tag teal">{ok ? tx(c('تمت المراجعة','Reviewed'), locale) : tx(c('إجابة تلقائية · متابعة عند الحاجة','Automatic answer · follow-up when needed'), locale)}</span></> },
  ]
  return <section className="section section-scenario"><div className="container">
    <SectionIntro kicker={tx(c('رسالة من العميل','A customer message'), locale)} title={tx(c('من سؤال العميل إلى خطوة في دورة البيع.', 'From a customer question to the next step in a sale.'), locale)} body={tx(c('شاهد كيف يرتبط سؤال العميل بمعلومات المنتج والطلب، وكيف يكمل المسار إلى تسجيل البيع ومتابعة المخزون.', 'See how a customer question connects to product and order details, and how the journey continues through recording sales and tracking inventory.'), locale)}/>
    <div className="scn-tabs" role="tablist">{items.map((it, i) => <button key={it.ch} role="tab" aria-selected={i === tab} className={i === tab ? 'active' : ''} onClick={() => { setTab(i); setOk(false) }}>{tx(it.tab, locale)}</button>)}</div>
    <div className="scn-grid">{steps.map((st, i) => <Reveal className="reveal-cell" key={i}><article className="scn-step"><span className="scn-num">0{i + 1}</span><h3>{tx(st.title, locale)}</h3>{st.node}</article></Reveal>)}</div>
    <div className="scn-note"><DemoBadge locale={locale}/></div></div></section>
}

function Faq({ locale }) {
  const qa = [
    [c('هل يجيب المساعد الذكي على أسئلة العملاء؟','Can AI answer customer questions?'), c('نعم. عند تفعيله، يجيب مساعد العملاء عن الأسئلة اعتمادًا على بيانات المتجر. ويستطيع الفريق متابعة المحادثة والتدخل عندما تحتاج الحالة إلى قرار.', 'Yes. When enabled, the customer assistant answers questions using your store data. Your team can follow the conversation and step in when a decision is needed.')],
    [c('ما القنوات التي يدعمها FIHRIST؟','Which channels does FIHRIST support?'), c('Messenger وInstagram وفيسبوك (صفحة) وTelegram ومحادثة الموقع متاحة الآن. WhatsApp قريبًا — ربطه ما يزال يُجهَّز من جانب Meta، وسنفعّله فور افتتاحه دون أن تحتاج إلى فعل شيء من جديد.', 'Messenger, Instagram, Facebook (page), Telegram, and web chat are available today. WhatsApp is coming soon — its linking is still being set up on Meta’s side, and it switches on as soon as it opens with nothing for you to redo.')],
    [c('هل يساعد في العثور على منتج؟','Can it help find a product?'), c('يساعد في فهم ما يبحث عنه العميل، والبحث في المنتجات المسجلة من وصفه أو الصورة التي يشاركها، ثم مراجعة السعر والتوفر والاختيارات المتاحة.', 'It helps understand what a customer needs, search listed products from a description or shared photo, and check available prices, stock, and options.')],
    [c('كيف يساعد المساعد الذكي التاجر؟','How does AI help merchants?'), c('يحلل مساعد المبيعات بيانات الطلبات والمبيعات والمخزون، ويقارن الأداء وحركة المنتجات والقنوات. تظل البيانات مصدر الأرقام، ولا يجزم المساعد بسبب لا تدعمه.', 'The sales-analysis assistant uses order, sales, and inventory data to compare performance, product movement, and channels. The data remains the source of the numbers; the assistant does not assert unsupported causes.')],
    [c('من أين أبدأ؟','Where do I start?'), c('ابدأ بالمحادثة والمنتج والطلب، ثم سجّل البيع وتابع ما بقي في المخزون. من هذه البيانات تظهر صورة أوضح للأداء والخطوة التالية.', 'Start with the conversation, product, and order, then record the sale and track what remains in stock. Those records provide a clearer view of performance and the next step.')],
  ]
  return <section className="section section-faq"><div className="container faq-wrap">
    <SectionIntro kicker={tx(c('أسئلة شائعة','FAQ'), locale)} title={tx(c('قبل أن تسأل.', 'Before you ask.'), locale)}/>
    {qa.map(([q, a]) => <details className="faq-item" key={q.en}><summary><span>{tx(q, locale)}</span></summary><p>{tx(a, locale)}</p></details>)}
  </div></section>
}

function Fihrist() {
  return <App />
}

export default Fihrist

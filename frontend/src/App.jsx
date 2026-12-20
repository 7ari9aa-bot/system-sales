import { Suspense, useEffect, useState } from 'react';
// Every route chunk retries its import before surfacing a failure:
// one transient chunk GET used to crash the whole app to the root
// boundary and auto-reload (see lib/routeResilience).
import { lazyWithRetry as lazy } from '@/lib/routeResilience';
import { isMarketingPath, legacyMarketingTarget, DASHBOARD_ROUTE_PREFIXES, AUTH_ROUTE_PREFIXES, CHECKOUT_ROUTE_PREFIXES } from '@/lib/routeKind';
import { BrowserRouter as Router, Route, Routes, Navigate, useLocation, useParams } from 'react-router-dom';
const PageNotFound = lazy(() => import('./lib/PageNotFound'));
import { LanguageProvider } from '@/lib/marketing-i18n';
const ScrollToTop = lazy(() => import('./components/ScrollToTop'));
const DashboardLayout = lazy(() => import('@/components/dashboard/DashboardLayout'));
const AppProviders = lazy(() => import('@/components/AppProviders'));
import { CountryProvider } from '@/lib/CountryContext';
import { ThemeProvider } from '@/lib/themeContext';
const ProtectedRoute = lazy(() => import('@/components/ProtectedRoute'));
import AppShellSkeleton from '@/components/AppShellSkeleton';
const VisitorTracker = lazy(() => import('@/components/VisitorTracker'));
import { ALL_LOCALIZED_ROUTES } from '@/lib/public-seo-routes.mjs';
const Fihrist = lazy(() => import('@/pages/Fihrist'));
const Login = lazy(() => import('@/pages/Login'));
const Register = lazy(() => import('@/pages/Register'));
const ForgotPassword = lazy(() => import('@/pages/ForgotPassword'));
const ResetPassword = lazy(() => import('@/pages/ResetPassword'));
const VerifyEmail = lazy(() => import('@/pages/VerifyEmail'));
const AcceptInvitation = lazy(() => import('@/pages/AcceptInvitation'));
const Home = lazy(() => import('@/pages/Home'));
const DesignSystem = lazy(() => import('@/pages/DesignSystem'));
const Inbox = lazy(() => import('@/pages/Inbox'));
const InstagramLayout = lazy(() => import('@/pages/instagram/InstagramLayout'));
const InstagramDirectPage = lazy(() => import('@/pages/instagram/InstagramDirectPage'));
const InstagramActivityPage = lazy(() => import('@/pages/instagram/InstagramActivityPage'));
const InstagramProfilePage = lazy(() => import('@/pages/instagram/InstagramProfilePage'));
const InstagramUserPage = lazy(() => import('@/pages/instagram/InstagramUserPage'));
const InstagramSettingsPage = lazy(() => import('@/pages/instagram/InstagramSettingsPage'));
const FacebookLayout = lazy(() => import('@/pages/facebook/FacebookLayout'));
const FacebookPostsPage = lazy(() => import('@/pages/facebook/FacebookPostsPage'));
const FacebookMessagesRedirect = lazy(() => import('@/pages/facebook/FacebookMessagesRedirect'));
const FacebookActivityPage = lazy(() => import('@/pages/facebook/FacebookActivityPage'));
const FacebookInsightsPage = lazy(() => import('@/pages/facebook/FacebookInsightsPage'));
const FacebookReelsPage = lazy(() => import('@/pages/facebook/FacebookReelsPage'));
const Customers = lazy(() => import('@/pages/Customers'));
const AssignmentRules = lazy(() => import('@/pages/AssignmentRules'));
const MergeReview = lazy(() => import('@/pages/MergeReview'));
const Orders = lazy(() => import('@/pages/Orders'));
const Notifications = lazy(() => import('@/pages/Notifications'));
const BrandMarketing = lazy(() => import('@/pages/brandMarketing/BrandMarketingShell'));
const CashierApp = lazy(() => import('@/cashier/CashierApp'));
// إدخال منتج من الموبايل: صفحة واحدة بعرض الموبايل بدل نموذج الديسكتوب الطويل.
const ProductIntake = lazy(() => import('@/products/intake/ProductIntake'));

// وضع معاينة الكاشير: يفتح مسار /cashier/* فقط بدون تسجيل دخول، لمعاينة الواجهة (بيانات تجريبية) على Vercel Preview.
// vite.config.js يمنع البناء تماماً لو اتفعّل مع بيئة الإنتاج، فلا يمكن أن يصل لمستخدمين حقيقيين.
const CASHIER_PREVIEW = import.meta.env.VITE_CASHIER_PREVIEW === '1';
const SalesAssistant = lazy(() => import('@/pages/SalesAssistant'));
const Analytics = lazy(() => import('@/pages/Analytics'));
const DecisionReport = lazy(() => import('@/pages/DecisionReport'));
const PlansSettings = lazy(() => import('@/pages/settings/redesign/PlansSettings.jsx'));
const OwnerConsole = lazy(() => import('@/pages/OwnerConsole'));
// «My Website» — a pointer to the standalone Fihrist Sites platform (Fihrist no longer builds sites).
const Websites = lazy(() => import('@/pages/Websites'));
const DraftCarts = lazy(() => import('@/pages/DraftCarts'));
const StoreCredit = lazy(() => import('@/pages/customerValue/StoreCredit'));
const GiftCards = lazy(() => import('@/pages/customerValue/GiftCards'));
const LoyaltyRfm = lazy(() => import('@/pages/customerValue/LoyaltyRfm'));
const ConsentCentre = lazy(() => import('@/pages/customerValue/ConsentCentre'));
const DraftCheckout = lazy(() => import('@/pages/DraftCheckout'));
// Lazy like every other route: the settings shell (sidebar, search,
// access context, settings CSS) was the only eager layout besides the
// dashboard, so every dashboard/analytics first load downloaded and
// parsed it. The root Suspense covers its chunk on a /settings hard
// refresh; in-app navigation suspends at the same fallback.
const SettingsRedesignLayout = lazy(() => import('@/components/settings/redesign/SettingsRedesignLayout'));
import { redesignLazyPages, PlansRedirect } from '@/components/settings/redesign/settingsRedesignRoutes';
const ConfirmEmailChange = lazy(() => import('@/pages/ConfirmEmailChange'));
const ChooseApp = lazy(() => import('@/pages/ChooseApp'));
const NewApp = lazy(() => import('@/pages/NewApp'));
const SetupChecklist = lazy(() => import('@/pages/SetupChecklist'));
const AgentSettings = lazy(() => import('@/pages/settings/AgentSettings'));

/** الموقع العام (الماركتنج) — عام للزوار، بدون مصادقة.
 *  Fihrist بيقرأ المسار بنفسه ويرسم الصفحة المناسبة داخل Layout الموحد. */
const MarketingRoutes = () => (
  <LanguageProvider>
    <CountryProvider>
      <Routes>
        {ALL_LOCALIZED_ROUTES.map(({ path }) => (
          <Route key={path} path={path} element={<Fihrist />} />
        ))}
        {/* Support legacy unprefixed paths gracefully mapping to default market */}
        <Route path="/product" element={<Fihrist />} />
        <Route path="/features" element={<Fihrist />} />
        <Route path="/conversations" element={<Fihrist />} />
        <Route path="/assistant" element={<Fihrist />} />
        <Route path="/automation" element={<Fihrist />} />
        <Route path="/pricing" element={<Fihrist />} />
        <Route path="/security" element={<Fihrist />} />
        <Route path="/privacy" element={<Fihrist />} />
        <Route path="/terms" element={<Fihrist />} />
        <Route path="/data-deletion" element={<Fihrist />} />
        <Route path="/contact-sales" element={<Fihrist />} />
        <Route path="/support" element={<Fihrist />} />
        <Route path="/download" element={<Fihrist />} />
        <Route path="/mobile" element={<Fihrist />} />
        {/* F20: guessed short addresses land on the real page instead of a
            404. /ai and /sales are NOT dashboard prefixes any more — the app
            has no /sales/* route (only /sales-assistant, a different prefix)
            and /ai's only dashboard route was a shortcut to /settings/ai,
            which stays reachable directly. */}
        <Route path="/ai" element={<Navigate to="/assistant" replace />} />
        <Route path="/contact" element={<Navigate to="/contact-sales" replace />} />
        <Route path="/sales" element={<Navigate to="/contact-sales" replace />} />
        <Route path="/solutions/*" element={<Fihrist />} />
        <Route path="/blog/*" element={<Fihrist />} />
        <Route path="*" element={<PageNotFound />} />
      </Routes>
    </CountryProvider>
  </LanguageProvider>
);

const AuthRoutes = () => (
  <LanguageProvider>
    <VisitorTracker />
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route path="/accept-invitation" element={<AcceptInvitation />} />
      <Route path="/confirm-email-change" element={<ConfirmEmailChange />} />
      <Route path="*" element={<PageNotFound />} />
    </Routes>
  </LanguageProvider>
);

const CheckoutRoutes = () => (
  <Routes>
    <Route path="/checkout/:token" element={<DraftCheckout />} />
    <Route path="*" element={<PageNotFound />} />
  </Routes>
);

const DashboardRoutes = () => (
  <Routes>
    {CASHIER_PREVIEW && (
      <Route element={<DashboardLayout />}>
        <Route path="/cashier/*" element={<CashierApp />} />
      </Route>
    )}
    <Route element={<ProtectedRoute />}>
      <Route element={<DashboardLayout />}>
        {/* الكاشير داخل نفس الداشبورد والسايدبار الرئيسي. */}
        {!CASHIER_PREVIEW && <Route path="/cashier/*" element={<CashierApp />} />}
        <Route path="/dashboard" element={<Home />} />
        {/* The post-signup setup checklist (step 5) is a dashboard page. */}
        <Route path="/setup" element={<SetupChecklist />} />
        {/* Design-system gallery: protected, no nav entry (phase 1). */}
        <Route path="/design-system" element={<DesignSystem />} />
        <Route path="/inbox" element={<Inbox />} />
        <Route path="/inbox/assignment-rules" element={<AssignmentRules />} />
        {/* Instagram: one real page per section, so links, back and refresh keep your place. */}
        <Route path="/instagram" element={<InstagramLayout />}>
          {/* Same addresses as instagram.com, under /instagram. */}
          <Route index element={<Navigate to="direct/inbox" replace />} />
          <Route path="direct" element={<Navigate to="/instagram/direct/inbox" replace />} />
          <Route path="direct/inbox" element={<InstagramDirectPage />} />
          <Route path="direct/general" element={<InstagramDirectPage folder="general" />} />
          <Route path="direct/requests" element={<InstagramDirectPage folder="requests" />} />
          <Route path="direct/archived" element={<InstagramDirectPage folder="archived" />} />
          <Route path="direct/t/:threadId" element={<InstagramDirectPage />} />
          <Route path="activity" element={<InstagramActivityPage />} />
          <Route path="settings" element={<InstagramSettingsPage />} />
          <Route path="profile" element={<InstagramProfilePage />} />
          <Route path="profile/reels" element={<InstagramProfilePage tab="reels" />} />
          <Route path="p/:postId" element={<InstagramProfilePage />} />
          <Route path="u/:customerId" element={<InstagramUserPage />} />
          <Route path="*" element={<Navigate to="/instagram/direct/inbox" replace />} />
        </Route>
        {/* Facebook: one real page per section, so links, back and refresh keep your place. */}
        <Route path="/facebook" element={<FacebookLayout />}>
          <Route index element={<Navigate to="posts" replace />} />
          <Route path="posts" element={<FacebookPostsPage />} />
          <Route path="posts/:postId" element={<FacebookPostsPage />} />
          <Route path="messages" element={<FacebookMessagesRedirect />} />
          <Route path="messages/:threadId" element={<FacebookMessagesRedirect />} />
          <Route path="activity" element={<FacebookActivityPage />} />
          <Route path="reels" element={<FacebookReelsPage />} />
          <Route path="insights" element={<FacebookInsightsPage />} />
          <Route path="*" element={<Navigate to="/facebook/posts" replace />} />
        </Route>
        <Route path="/customers" element={<Customers />} />
        <Route path="/customers/merge-review" element={<MergeReview />} />
        {/* Full notifications page: bell + profile card are entry only;
            sounds/delivery switches stay in /settings/notifications. */}
        <Route path="/notifications" element={<Notifications />} />
        {/* المنتجات والمخزون انتقلوا للكاشير: الروابط القديمة تحوّل للصفحات الجديدة. */}
        <Route path="/products" element={<Navigate to="/cashier/inventory" replace />} />
        <Route path="/products/new" element={<Navigate to="/cashier/products/new" replace />} />
        {/* إدخال سريع من الموبايل: صاحب المحل واقف في المخزن وماسك المقاسات في إيده. */}
        <Route path="/products/intake" element={<ProductIntake />} />
        {/* رابط تعديل منتج قديم كان بيقع على 404 لأن الصفحة بقت تحت /cashier. */}
        <Route path="/products/:productId/edit" element={<LegacyProductEditRedirect />} />
        <Route path="/inventory" element={<Navigate to="/cashier/inventory" replace />} />
        <Route path="/pos" element={<Navigate to="/cashier/pos" replace />} />
        {/* The apparel order work queue («يحتاج إجراء»): confirm, prepare,
            manual shipment, COD collection/settlement. The cashier sales
            log stays the record of completed sales; old /orders/<id>
            invoice links still land on that invoice there. */}
        <Route path="/orders" element={<Orders />} />
        <Route path="/orders/:rest" element={<LegacyOrderRedirect />} />
        {/* Brand Marketing workspace: chat home + independent pages in one
            shell; the backend flag (MARKETING_BRAND_WORKSPACE, off by
            default) gates the API, and the shell says so honestly while off. */}
        <Route path="/brand-marketing" element={<BrandMarketing />} />
        <Route path="/brand-marketing/*" element={<BrandMarketing />} />
        <Route path="/marketing" element={<LegacyMarketingRedirect />} />
        <Route path="/marketing/*" element={<LegacyMarketingRedirect />} />
        {/* F20: /ai is the public assistant page now (MarketingRoutes
            redirects it to /assistant); the settings console stays at
            /settings/ai. The old /ai -> /settings/ai shortcut is gone. */}
        <Route path="/sales-assistant" element={<SalesAssistant />} />
        <Route path="/analytics/decision" element={<DecisionReport />} />
        <Route path="/analytics/:metricId?" element={<Analytics />} />
        <Route path="/plans" element={<Navigate to="/settings/plan?tab=compare" replace />} />
        <Route path="/owner" element={<OwnerConsole />} />
        <Route path="/usage" element={<Navigate to="/settings/usage" replace />} />
        <Route path="/website" element={<Websites />} />
        <Route path="/website/draft-carts" element={<DraftCarts />} />
        {/* Customer value (apparel-only rollout): store credit, gift
            cards, loyalty/RFM, consent centre — one independent page
            per function, reached from the plain function nav. */}
        <Route path="/customer-value/store-credit" element={<StoreCredit />} />
        <Route path="/customer-value/gift-cards" element={<GiftCards />} />
        <Route path="/customer-value/loyalty" element={<LoyaltyRfm />} />
        <Route path="/customer-value/consents" element={<ConsentCentre />} />
      </Route>
      <Route element={<ProtectedRoute />}>
        {/* Sign-in/apps layer, outside the dashboard shell: the one-click
            choice screen (new device, several apps, no last app) and + new
            app (steps 2–3 only) are auth-shell pages, not dashboard pages. */}
        <Route path="/choose-app" element={<ChooseApp />} />
        <Route path="/apps/new" element={<NewApp />} />
      </Route>
      <Route element={<ProtectedRoute />}>
        <Route element={<SettingsRedesignLayout />}>
          {/* Settings redesign (2026-12-07): the new shell — 6 items + search +
              collapsed owner-only Advanced. The old 5-group / 12-link sidebar
              (PR 169) is gone from the settings area; its layout file stays in
              the tree for the coordinator to delete at integration if unreferenced.
              Routes are literal on purpose: the manifest and phase-1 tests read
              App.jsx source for <Route path="...">. The same table lives in
              settingsRedesignRoutes.jsx with matchRoutes tests, and a source test
              there ties the two together — edit both. */}
          {/* New routes. Pages lazy-load from pages/settings/redesign/ via
              REDESIGN_PAGE_MODULES; tests pin every mapped module to its real
              page so the placeholder fallback can never render normally. */}
          <Route path="/settings" element={<Navigate to="/settings/shop" replace />} />
          {/* Shop/account function pages (2026-12-16): one function per
              page, reached from the plain function nav on each page. */}
          <Route path="/settings/shop" element={<redesignLazyPages.shop page="general" />} />
          <Route path="/settings/shop/hours" element={<redesignLazyPages.shop page="hours" />} />
          <Route path="/settings/shop/branches" element={<redesignLazyPages.shop page="branches" />} />
          <Route path="/settings/shop/branches/:branchId" element={<redesignLazyPages.branch />} />
          <Route path="/settings/shop/inventory" element={<redesignLazyPages.shop page="inventory" />} />
          <Route path="/settings/shop/purchasing" element={<redesignLazyPages.shop page="purchasing" />} />
          <Route path="/settings/shop/catalog" element={<redesignLazyPages.shop page="catalog" />} />
          <Route path="/settings/shop/policies" element={<redesignLazyPages.shop page="policies" />} />
          <Route path="/settings/shop/backup" element={<redesignLazyPages.shop page="backup" />} />
          <Route path="/settings/staff" element={<redesignLazyPages.staff />} />
          <Route path="/settings/staff/pin" element={<redesignLazyPages.staff page="pin" />} />
          <Route path="/settings/staff/permissions" element={<redesignLazyPages.staff page="permissions" />} />
          <Route path="/settings/staff/shift-cash" element={<redesignLazyPages.staff page="shift-cash" />} />
          <Route path="/settings/staff/policy" element={<redesignLazyPages.staff page="policy" />} />
          <Route path="/settings/receipt" element={<redesignLazyPages.receipt />} />
          <Route path="/settings/receipt/tax" element={<redesignLazyPages.receipt page="tax" />} />
          <Route path="/settings/receipt/payments" element={<redesignLazyPages.receipt page="payments" />} />
          <Route path="/settings/returns" element={<redesignLazyPages.returns />} />
          <Route path="/settings/returns/discounts" element={<redesignLazyPages.returns page="discounts" />} />
          <Route path="/settings/returns/pricing" element={<redesignLazyPages.returns page="pricing" />} />
          <Route path="/settings/returns/deposit" element={<redesignLazyPages.returns page="deposit" />} />
          <Route path="/settings/channels" element={<redesignLazyPages.channels />} />
          <Route path="/settings/channels/messenger-profile" element={<redesignLazyPages.channels section="messenger" />} />
          <Route path="/settings/channels/whatsapp-templates" element={<redesignLazyPages.channels section="whatsapp-templates" />} />
          <Route path="/settings/channels/manual-connect" element={<redesignLazyPages.channels section="manual" />} />
          <Route path="/settings/notifications" element={<redesignLazyPages.notifications />} />
          <Route path="/settings/notifications/events" element={<redesignLazyPages.notifications section="events" />} />
          <Route path="/settings/notifications/delivery" element={<redesignLazyPages.notifications section="delivery" />} />
          <Route path="/settings/notifications/sounds" element={<redesignLazyPages.notifications section="sounds" />} />
          <Route path="/settings/notifications/quiet-hours" element={<redesignLazyPages.notifications section="quiet-hours" />} />
          <Route path="/settings/notifications/test" element={<redesignLazyPages.notifications section="test" />} />
          <Route path="/settings/account" element={<redesignLazyPages.account page="profile" />} />
          <Route path="/settings/account/closure" element={<redesignLazyPages.account page="closure" />} />
          <Route path="/settings/security" element={<redesignLazyPages.security />} />
          <Route path="/settings/security/password" element={<redesignLazyPages.security section="password" />} />
          <Route path="/settings/security/two-factor" element={<redesignLazyPages.security section="two-factor" />} />
          <Route path="/settings/security/screen-lock" element={<redesignLazyPages.security section="screen-lock" />} />
          <Route path="/settings/security/devices" element={<redesignLazyPages.security section="devices" />} />
          <Route path="/settings/security/email" element={<redesignLazyPages.security section="email" />} />
          <Route path="/settings/security/policies" element={<redesignLazyPages.security section="policies" />} />
          <Route path="/settings/security/privacy" element={<redesignLazyPages.security section="privacy" />} />
          <Route path="/settings/plan" element={<redesignLazyPages.plan />} />
          <Route path="/settings/einvoice" element={<redesignLazyPages.einvoice />} />
          <Route path="/settings/einvoice/identity" element={<redesignLazyPages.einvoice page="identity" />} />
          <Route path="/settings/einvoice/defaults" element={<redesignLazyPages.einvoice page="defaults" />} />
          <Route path="/settings/barcode" element={<redesignLazyPages.barcode />} />
          <Route path="/settings/barcode/devices" element={<redesignLazyPages.barcode page="devices" />} />
          <Route path="/settings/approvals" element={<redesignLazyPages.shop page="approvals" />} />
          <Route path="/settings/activity" element={<redesignLazyPages.shop page="history" />} />
          <Route path="/settings/registry" element={<redesignLazyPages.shop page="advanced" />} />
          <Route path="/settings/plans" element={<PlansRedirect />} />
          <Route path="/settings/plans/compare" element={<PlansRedirect />} />
          <Route path="/settings/plans/request" element={<PlansRedirect />} />
          <Route path="/settings/billing/plans" element={<PlansRedirect />} />
          <Route path="/settings/advanced/billing" element={<Navigate to="/settings/plan" replace />} />
          <Route path="/settings/advanced/billing/invoices" element={<Navigate to="/settings/plan" replace />} />
          <Route path="/settings/advanced/billing/renewal" element={<Navigate to="/settings/plan" replace />} />
          <Route path="/settings/advanced/einvoice" element={<Navigate to="/settings/einvoice" replace />} />
          <Route path="/settings/advanced/einvoice/identity" element={<Navigate to="/settings/einvoice/identity" replace />} />
          <Route path="/settings/advanced/einvoice/defaults" element={<Navigate to="/settings/einvoice/defaults" replace />} />
          <Route path="/settings/advanced/einvoice/receipts" element={<Navigate to="/settings/einvoice/receipts" replace />} />
          <Route path="/settings/advanced/barcode" element={<Navigate to="/settings/barcode" replace />} />
          <Route path="/settings/advanced/barcode/devices" element={<Navigate to="/settings/barcode/devices" replace />} />
          <Route path="/settings/advanced/activity" element={<Navigate to="/settings/activity" replace />} />
          <Route path="/settings/shop/approvals" element={<Navigate to="/settings/approvals" replace />} />
          <Route path="/settings/shop/history" element={<Navigate to="/settings/activity" replace />} />
          <Route path="/settings/shop/advanced" element={<Navigate to="/settings/registry" replace />} />
          {/* Old → new redirects. */}
          <Route path="/settings/profile" element={<Navigate to="/settings/account" replace />} />
          <Route path="/settings/workspace" element={<Navigate to="/settings/shop" replace />} />
          <Route path="/settings/workspace/:section" element={<Navigate to="/settings/shop" replace />} />
          <Route path="/settings/team" element={<Navigate to="/settings/staff" replace />} />
          <Route path="/settings/team/:section" element={<Navigate to="/settings/staff" replace />} />
          <Route path="/settings/team/members" element={<Navigate to="/settings/staff" replace />} />
          <Route path="/settings/members" element={<Navigate to="/settings/staff" replace />} />
          <Route path="/settings/locations" element={<Navigate to="/settings/shop/branches" replace />} />
          <Route path="/settings/locations/:page" element={<Navigate to="/settings/shop/branches" replace />} />
          <Route path="/settings/locations/all-branches" element={<Navigate to="/settings/shop/branches" replace />} />
          {/* Security is its own area (/settings/security/*, 378); the old
              account security addresses redirect to their pages there. */}
          <Route path="/settings/account/security" element={<Navigate to="/settings/security" replace />} />
          <Route path="/settings/account/devices" element={<Navigate to="/settings/security/devices" replace />} />
          <Route path="/settings/account/email" element={<Navigate to="/settings/security/email" replace />} />
          <Route path="/settings/account/security-policies" element={<Navigate to="/settings/security/policies" replace />} />
          <Route path="/settings/account/privacy" element={<Navigate to="/settings/security/privacy" replace />} />
          <Route path="/settings/email" element={<Navigate to="/settings/security/email" replace />} />
          <Route path="/settings/login" element={<Navigate to="/settings/security/devices" replace />} />
          <Route path="/settings/billing" element={<Navigate to="/settings/plan" replace />} />
          <Route path="/settings/billing/invoices" element={<Navigate to="/settings/plan" replace />} />
          <Route path="/settings/billing/renewal" element={<Navigate to="/settings/plan" replace />} />
          <Route path="/settings/billing/:page" element={<Navigate to="/settings/plan" replace />} />
          {/* The einvoice receipts queue stays alive but unlisted — do not
              redirect it. It is registered BEFORE the :page redirect so the
              static route wins. */}
          <Route path="/settings/einvoice/receipts" element={<redesignLazyPages.einvoiceReceipts />} />
          <Route path="/settings/einvoice/:page" element={<Navigate to="/settings/einvoice" replace />} />
          <Route path="/settings/usage" element={<Navigate to="/settings/agents" replace />} />
          <Route path="/settings/policies" element={<Navigate to="/settings/returns" replace />} />
          {/* POS redirects: pos-settings → staff; registers/devices → barcode;
              collection-methods → receipt; shifts/cash-movement → staff;
              invoices-and-receipts/print → receipt; shop → shop; policy →
              returns; einvoice → advanced/einvoice; anything else → staff. */}
          <Route path="/settings/pos" element={<Navigate to="/settings/staff" replace />} />
          <Route path="/settings/pos/pos-settings" element={<Navigate to="/settings/staff" replace />} />
          <Route path="/settings/pos/registers-and-devices" element={<Navigate to="/settings/barcode/devices" replace />} />
          <Route path="/settings/pos/devices" element={<Navigate to="/settings/barcode/devices" replace />} />
          <Route path="/settings/pos/collection-methods" element={<Navigate to="/settings/receipt/payments" replace />} />
          <Route path="/settings/pos/shifts" element={<Navigate to="/settings/staff/shift-cash" replace />} />
          <Route path="/settings/pos/cash-movement" element={<Navigate to="/settings/staff/shift-cash" replace />} />
          <Route path="/settings/pos/invoices-and-receipts" element={<Navigate to="/settings/receipt" replace />} />
          <Route path="/settings/pos/print" element={<Navigate to="/settings/receipt" replace />} />
          <Route path="/settings/pos/shop" element={<Navigate to="/settings/shop" replace />} />
          <Route path="/settings/pos/policy" element={<Navigate to="/settings/returns" replace />} />
          <Route path="/settings/pos/einvoice" element={<Navigate to="/settings/einvoice" replace />} />
          <Route path="/settings/pos/tools/backup" element={<Navigate to="/settings/shop/backup" replace />} />
          <Route path="/settings/pos/:page" element={<Navigate to="/settings/staff" replace />} />
          {/* Section 12's cross-channel pages must be registered BEFORE :channel, or the
              parameter route swallows them and reports "no channel with this name". */}
          <Route path="/settings/channels/data-sync" element={<Navigate to="/settings/channels" replace />} />
          <Route path="/settings/channels/external-integrations" element={<Navigate to="/settings/channels" replace />} />
          <Route path="/settings/channels/connection-health" element={<Navigate to="/settings/channels" replace />} />
          <Route path="/settings/channels/:channel" element={<redesignLazyPages.channels />} />
          {/* The AI console is retired (settings v2): provision/toggle/approvals/
              usage/dialect all live on the agent page now, so the old console
              route lands there instead of a second screen. */}
          <Route path="/settings/ai" element={<Navigate to="/settings/agents" replace />} />
          {/* Agent Settings: the one AI screen (identity → personality →
              voice → memory → behaviour → channels, plus the customer-agent
              registry settings, cost caps and recording). The nine /settings/ai/:page
              governance views are gone — merged here 2026-12-07. Unchanged by the
              redesign: not in the new sidebar, still linked from /sales-assistant. */}
          <Route path="/settings/agents" element={<AgentSettings page="index" />} />
          <Route path="/settings/agents/assistant" element={<AgentSettings page="assistant" />} />
          <Route path="/settings/agents/reply" element={<AgentSettings page="reply" />} />
          <Route path="/settings/agents/language" element={<AgentSettings page="language" />} />
          <Route path="/settings/agents/knowledge" element={<AgentSettings page="knowledge" />} />
          <Route path="/settings/agents/recording" element={<AgentSettings page="recording" />} />
          <Route path="/settings/agents/console" element={<AgentSettings page="console" />} />
          <Route path="/settings/agents/advanced" element={<AgentSettings page="advanced" />} />
          <Route path="/settings/agents/shared" element={<AgentSettings page="shared" />} />
          <Route path="/settings/all" element={<Navigate to="/settings/registry" replace />} />
          {/* The store section pages keep rendering until the siblings migrate
              their content into the redesign pages; the coordinator deletes the
              leftovers at integration if unreferenced. */}
          <Route path="/settings/store" element={<Navigate to="/settings/shop" replace />} />
          <Route path="/settings/store/business-policies" element={<Navigate to="/settings/returns" replace />} />
          <Route path="/settings/store/working-hours" element={<Navigate to="/settings/shop/hours" replace />} />
          <Route path="/settings/store/:page" element={<Navigate to="/settings/shop" replace />} />
          <Route path="/settings/staff/*" element={<Navigate to="/settings/staff" replace />} />
          <Route path="/settings/receipt/*" element={<Navigate to="/settings/receipt" replace />} />
          <Route path="/settings/returns/*" element={<Navigate to="/settings/returns" replace />} />
          <Route path="/settings/plans/*" element={<PlansRedirect />} />
          <Route path="/settings/agents/*" element={<Navigate to="/settings/agents" replace />} />
          <Route path="/settings/einvoice/*" element={<Navigate to="/settings/einvoice" replace />} />
          <Route path="/settings/barcode/*" element={<Navigate to="/settings/barcode" replace />} />
          <Route path="/settings/advanced/*" element={<Navigate to="/settings/plan" replace />} />
          <Route path="/settings/*" element={<Navigate to="/settings/shop" replace />} />
        </Route>
      </Route>
    </Route>
    <Route path="*" element={<PageNotFound />} />
  </Routes>
);

function LegacyMarketingRedirect() {
  const location = useLocation();
  return (
    <Navigate
      to={legacyMarketingTarget(location.pathname, location.search, location.hash)}
      replace
    />
  );
}

function LegacyOrderRedirect() {
  const { rest } = useParams();
  // An old /orders/<invoiceId> link lands on that invoice in the sales
  // log; anything else (old ?s= tabs) lands on the log itself. Sending
  // order links to the POS (the previous target) dropped the owner on a
  // new-sale screen when they asked to see an existing order.
  return <Navigate to={rest ? `/cashier/sales/${rest}` : "/cashier/sales"} replace />;
}

function LegacyProductEditRedirect() {
  const { productId } = useParams();
  return <Navigate to={`/cashier/products/${productId}/edit`} replace />;
}

function App() {
  // الـRouter لازم يكون بره AuthProvider — لأن المصادقة بتستخدم
  // useNavigate جواها، وuseNavigate بتشتغل بس جوه سياق Router.
  return (
    <Router>
      <AppShell />
    </Router>
  )
}

function AppShell() {
  const { pathname } = useLocation();
  // Dashboard providers (auth/theme/i18n/regional/query/voice/toaster) are
  // a lazy chunk mounted only once a non-marketing route is seen, then kept
  // mounted so session and any live voice call survive navigation. A
  // marketing visitor never downloads them.
  const [appChrome, setAppChrome] = useState(() => !isMarketingPath(pathname));
  useEffect(() => {
    if (!isMarketingPath(pathname)) setAppChrome(true);
  }, [pathname]);
  const chrome = (
    <>
      <ScrollToTop />
      <Suspense fallback={<BootFallback />}>
        <PathRouter />
      </Suspense>
    </>
  );
  // Marketing pages call useTheme (unified theme store) but must not pay
  // for the dashboard providers chunk. ThemeProvider alone is tiny and
  // eager; without it every marketing route crashed with "useTheme must
  // be used within ThemeProvider" (production alerts 2026-12-09).
  if (!appChrome) return <ThemeProvider>{chrome}</ThemeProvider>;
  return (
    <Suspense fallback={<BootFallback />}>
      <AppProviders>{chrome}</AppProviders>
    </Suspense>
  );
}

/** Root Suspense fallback, shaped like the screen that is coming: the app
 * shell for dashboard/auth routes (matching index.html's boot shell), the
 * dark hero skeleton for marketing. A dark flash on /dashboard and a white
 * flash on the homepage were both this one-size fallback. */
function BootFallback() {
  const { pathname } = useLocation();
  if (/^\/(dashboard|inbox|instagram|facebook|customers|notifications|products|inventory|pos|cashier|sales-assistant|marketing|brand-marketing|analytics|owner|usage|website|settings|choose-app|apps|setup|orders)(\/|$)/.test(pathname)) {
    return <AppShellSkeleton />;
  }
  if (/^\/(login|register|forgot-password|reset-password|verify-email|accept-invitation|confirm-email-change)(\/|$)/.test(pathname)) {
    return <AppShellSkeleton variant="auth" />;
  }
  return (
    <div role="status" aria-label="جارٍ التحميل" className="grid min-h-screen place-items-center bg-[var(--ds-inverse-canvas)]">
      <div className="flex flex-col items-center gap-3">
        <div className="h-10 w-10 animate-pulse rounded-full bg-[var(--teal)]" />
        <div className="h-3 w-40 animate-pulse rounded-full bg-white/20" />
        <div className="h-3 w-28 animate-pulse rounded-full bg-white/10" />
      </div>
    </div>
  );
}

/** التوجيه حسب المسار: مسارات الداشبورد محمية، الباقي عام.
 *  بنستخدم useLocation عشان نصروف المسار مرة واحدة هنا بدل ما
 *  كل جزء يقرر لوحده. */
function PathRouter() {
  const location = useLocation();
  const path = location.pathname;
  const under = (base) => path === base || path.startsWith(`${base}/`);
  if (DASHBOARD_ROUTE_PREFIXES.some(under)) {
    return <DashboardRoutes />;
  }
  if (AUTH_ROUTE_PREFIXES.some(under)) {
    return <AuthRoutes />;
  }
  if (CHECKOUT_ROUTE_PREFIXES.some(under)) {
    return <CheckoutRoutes />;
  }
  return <MarketingRoutes />;
}

export default App

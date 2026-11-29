/**
 * Installing the application on the store, said so a shop owner can do it alone.
 *
 * The gate used to send the owner to workspace settings, which is where you edit the shop's
 * name — nothing there installs anything. The server has had `POST /applications/install`
 * all along: it records what the live subscription already covers for the workspace making
 * the request. What was missing is the screen that explains the step and presses the button,
 * so this module holds the wording and the small decisions in one pure place.
 *
 * Three states, and each one has one way forward:
 *
 * - `installed`   the server already allows the application: nothing to do but go in.
 * - `needs_install` the plan covers it, the store has no installation row: press install.
 * - `blocked`     the refusal is something installing cannot fix (no plan, no access, sector,
 *                 or a failed install) — say which, and never show a button that cannot work.
 */

/** What `/applications/shell` says about installing, as one of three states. */
export function installState(shell) {
  if (!shell || shell.allowed === undefined) return "unknown";
  if (shell.allowed === true) return "installed";
  const head = String(shell.reason || "").split(":")[0];
  if (head === "not_installed") return "needs_install";
  return "blocked";
}

/**
 * The applications the plan pays for, from `GET /applications`.
 *
 * `not_installed` is included on purpose: the subscription covers it and only the
 * installation row is missing, which is exactly what the button on this screen writes.
 */
export function entitledApplications(payload) {
  const rows = Array.isArray(payload?.applications) ? payload.applications : [];
  return rows.filter((row) => {
    if (row.allowed) return true;
    return String(row.reason || "").split(":")[0] === "not_installed";
  });
}

const COPY = {
  ar: {
    title: "تركيب التطبيق على متجرك",
    lead: "المتجر جاهز، والتطبيق لسه محتاج خطوة تركيب واحدة. اضغط الزر تحت وشاشات متجرك تفتح فورًا.",
    coveredTitle: "اللي هيتسطّب على متجرك",
    coveredEmpty: "خطتك الحالية ما فيهاش تطبيق مدفوع، فمفيش حاجة تتركب. راجع الاشتراك الأول.",
    stepsTitle: "الخطوات",
    steps: [
      "التركيب بيقرا اللي خطتك بتدفعه فعلًا ويسجّله على المتجر. مش بيضيف أي حاجة مدفوعة.",
      "اضغط «ركّب التطبيق على المتجر» واستنى ثانية.",
      "هتفتح على الداشبورد، والمنيو هيبقى فيه شاشات متجرك.",
    ],
    button: "ركّب التطبيق على المتجر",
    installing: "بيتركّب…",
    installedTitle: "التطبيق مركّب على متجرك",
    installedBody: "كل شاشات المتجر مفتوحة. تقدر تبدأ من الداشبورد.",
    openDashboard: "افتح الداشبورد",
    failed: "التركيب ماحصلش. جرّب تاني، ولو فضل كده راجع الاشتراك.",
    nothingInstalled: "التركيب خلص من غير ما يسجّل تطبيق: خطتك ما فيهاش تطبيق مدفوع. راجع الاشتراك.",
    billing: "الاشتراك والخطة",
    workspace: "بيانات المتجر",
    retry: "جرّب تاني",
    unknown: "بنتأكد من حالة التطبيق…",
    featuresTitle: "التطبيق بيعمل إيه",
    features: [
      "بيع من الكاشير وورديات وخزنة ومرتجعات واستبدال",
      "منتجات بمقاسات وألوان وباركود",
      "أرصدة المخزون وتنبيهات النواقص",
      "عملاء وتقارير المتجر",
    ],
  },
  en: {
    title: "Install the application on your store",
    lead: "The store is ready and the application needs one install step. Press the button and your store's screens open.",
    coveredTitle: "What will be installed",
    coveredEmpty: "Your current plan includes no paid application, so there is nothing to install. Check the subscription first.",
    stepsTitle: "The steps",
    steps: [
      "Installing records what your plan already pays for onto this store. It never adds anything paid.",
      "Press “Install the application on the store” and wait a second.",
      "You land on the dashboard with your store's screens in the menu.",
    ],
    button: "Install the application on the store",
    installing: "Installing…",
    installedTitle: "The application is installed on your store",
    installedBody: "Every store screen is open. Start from the dashboard.",
    openDashboard: "Open the dashboard",
    failed: "The install did not go through. Try again, and check the subscription if it keeps failing.",
    nothingInstalled: "The install finished without recording an application: your plan includes no paid application. Check the subscription.",
    billing: "Subscription",
    workspace: "Store details",
    retry: "Try again",
    unknown: "Checking the application's state…",
    featuresTitle: "What the application does",
    features: [
      "Till, shifts, cash drawer, returns and exchanges",
      "Products with sizes, colours and barcodes",
      "Stock balances and low-stock alerts",
      "Customers and store reports",
    ],
  },
};

export function installCopy(lang) {
  return COPY[lang === "en" ? "en" : "ar"];
}

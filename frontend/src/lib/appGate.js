/**
 * Why a shop cannot see its chosen application, said in a sentence the owner can act on.
 *
 * `/applications/shell` answers with a verdict AND the reason behind it, because an operator
 * debugging a paid product needs to know which of eleven rules refused. A customer needs
 * something else: one sentence in their own language, and the one place to go next. This
 * module is that translation, and it is pure so the wording can be pinned by tests.
 *
 * Unknown is not denial. A shell that has not arrived (null) blocks nothing, exactly like an
 * unread grant in `settingsAccess`: a slow read must never replace the shop with a wall.
 */

/** The reasons `/applications/shell` can return, as the prefix a decision may carry. */
const COPY = {
  unknown_application: {
    ar: {
      title: "التطبيق ده مش متاح في النسخة الحالية",
      body: "النسخة الشغالة بتقدّم تطبيق الملابس. شوف التطبيقات المتاحة واختار واحد بيشتغل عندنا.",
      cta: { label: "التطبيقات المتاحة", to: "/apps" },
    },
    en: {
      title: "This application is not available yet",
      body: "This release ships the apparel application. See the applications we offer and pick one that runs here.",
      cta: { label: "Available applications", to: "/apps" },
    },
  },
  tenant_not_operational: {
    ar: {
      title: "الحساب مش مفعّل",
      body: "الحساب متوقف أو لسه محتاج تفعيل، فمفيش تطبيق بيقدر يفتح عليه.",
      cta: { label: "الاشتراك والخطة", to: "/settings/billing" },
    },
    en: {
      title: "This account is not active",
      body: "The account is suspended or still waiting for activation, so no application can open on it.",
      cta: { label: "Subscription", to: "/settings/billing" },
    },
  },
  workspace_inactive: {
    ar: {
      title: "المتجر متوقف",
      body: "المتجر ده متوقف حاليًا، فشاشاته مش هتشتغل لحد ما يرجع.",
      cta: { label: "إعداد المتجر", to: "/settings/workspace" },
    },
    en: {
      title: "This store is paused",
      body: "The store is paused, so its screens stay closed until it is resumed.",
      cta: { label: "Workspace settings", to: "/settings/workspace" },
    },
  },
  no_workspace_access: {
    ar: {
      title: "مش عندك صلاحية على المتجر",
      body: "حسابك مش عضو في المتجر ده. اطلب من صاحب المتجر يضيفك للفريق.",
      cta: { label: "الفريق والصلاحيات", to: "/settings/team/members" },
    },
    en: {
      title: "You do not have access to this store",
      body: "Your account is not a member of this store. Ask the owner to add you to the team.",
      cta: { label: "Team and access", to: "/settings/team/members" },
    },
  },
  industry_not_supported: {
    ar: {
      title: "القطاع مش مدعوم",
      body: "المتجر مسجّل على قطاع التطبيق مش بيخدمه. اختار تطبيق تاني أو عدّل نشاط المتجر.",
      cta: { label: "التطبيقات المتاحة", to: "/apps" },
    },
    en: {
      title: "This sector is not supported",
      body: "The store is registered on a sector this application does not serve. Pick another application or change the store's activity.",
      cta: { label: "Available applications", to: "/apps" },
    },
  },
  not_entitled: {
    ar: {
      title: "التطبيق مش داخل في خطتك",
      body: "خطتك الحالية مابتشملش التطبيق ده، فشاشاته مقفولة. تفاصيل الاشتراك هنا.",
      cta: { label: "الاشتراك والخطة", to: "/settings/billing" },
    },
    en: {
      title: "Your plan does not include this application",
      body: "The application is not part of your current plan, so its screens stay closed. The subscription details are here.",
      cta: { label: "Subscription", to: "/settings/billing" },
    },
  },
  not_installed: {
    ar: {
      title: "التطبيق لسه ما اتركبش على المتجر",
      body: "خطتك بتغطي التطبيق، وناقص إنه يتسجّل على المتجر. دي خطوة واحدة بزر واحد.",
      cta: { label: "ركّب التطبيق على المتجر", to: "/install" },
    },
    en: {
      title: "The application is not installed on this store",
      body: "Your plan covers the application; what is missing is recording it on the store. That is one step, one button.",
      cta: { label: "Install it on the store", to: "/install" },
    },
  },
  dependency: {
    ar: {
      title: "محتاج تطبيق تاني يتفعّل الأول",
      body: "التطبيق ده بيعتمد على تطبيق تاني مش مفعّل عندك، فمقفول لحد ما يتفعّل.",
      cta: { label: "الاشتراك والخطة", to: "/settings/billing" },
    },
    en: {
      title: "Another application has to be active first",
      body: "This application depends on one that is not active on your account, so it stays closed until that one is.",
      cta: { label: "Subscription", to: "/settings/billing" },
    },
  },
  capability_missing: {
    ar: {
      title: "الخاصية مش متاحة",
      body: "التطبيق محتاج خاصية مش مفعّلة على المتجر ده.",
      cta: { label: "التطبيقات المتاحة", to: "/apps" },
    },
    en: {
      title: "This capability is not available",
      body: "The application needs a capability that is not enabled on this store.",
      cta: { label: "Available applications", to: "/apps" },
    },
  },
  installation: {
    ar: {
      title: "التطبيق لسه بيتسطّب",
      body: "تركيب التطبيق لسه شغال على المتجر. استنى شوية وجرب تاني.",
      cta: null,
    },
    en: {
      title: "The application is still installing",
      body: "Its installation on the store is still running. Give it a moment and try again.",
      cta: null,
    },
  },
  unavailable: {
    ar: {
      title: "التطبيق مقفول حاليًا",
      body: "الخدمة رجّعت إن التطبيق مش متاح دلوقتي من غير سبب معروف. جرّب تحديث الصفحة.",
      cta: { label: "التطبيقات المتاحة", to: "/apps" },
    },
    en: {
      title: "The application is closed",
      body: "The server says it is unavailable without naming a reason. Try reloading the page.",
      cta: { label: "Available applications", to: "/apps" },
    },
  },
};

/** Which copy a reason maps to. A prefixed reason (`unknown_application:pharmacy`) uses its head. */
function familyOf(reason) {
  const head = String(reason || "").split(":")[0];
  if (head === "unknown_application") return "unknown_application";
  if (head === "industry_not_supported") return "industry_not_supported";
  if (head === "dependency_inactive" || head === "dependency_not_entitled") return "dependency";
  if (head.startsWith("installation_")) return "installation";
  if (head === "capability_missing") return "capability_missing";
  if (head === "not_entitled") return "not_entitled";
  if (head === "not_installed") return "not_installed";
  if (head === "tenant_not_operational") return "tenant_not_operational";
  if (head === "workspace_inactive") return "workspace_inactive";
  if (head === "no_workspace_access") return "no_workspace_access";
  return "unavailable";
}

/**
 * The wall a shop sees instead of screens it cannot use, or `null` when there is nothing to say.
 *
 * `allowed === true` and an unanswered shell both mean "carry on": only an explicit refusal,
 * with its reason, replaces the page.
 */
export function gateFor(shell, lang = "ar") {
  if (!shell || shell.allowed === true || shell.allowed === undefined) return null;
  const language = lang === "en" ? "en" : "ar";
  const family = familyOf(shell.reason);
  const copy = COPY[family][language];
  const application = shell.title_ar || shell.application || null;
  return {
    reason: shell.reason || "unavailable",
    family,
    application,
    title: copy.title,
    body: copy.body,
    cta: copy.cta,
  };
}

/**
 * The screen's own permission, and the sentence when the caller does not hold it.
 *
 * A module the shop bought can still contain a screen a cashier may not open (the accounts, the
 * purchase orders). The menu hides it, so this is the other half: someone who types the address
 * gets one sentence and one way forward instead of a table that answers 403 row after row.
 *
 * `null` when there is nothing to say — an unknown screen, a screen with no permission, a caller
 * whose codes have not arrived, or a screen the caller holds. Unknown is never denial.
 */
export function screenGate(shell, pathname, codes, lang = "ar") {
  if (!shell || !Array.isArray(shell.modules) || !codes) return null;
  const route = shell.modules
    .flatMap((module) => module.routes || [])
    .find((candidate) => candidate.path === pathname || candidate.legacy_path === pathname);
  if (!route || !route.permission) return null;
  const held = codes instanceof Set ? codes : new Set(codes);
  if (held.has(route.permission)) return null;

  return {
    screen: route.path,
    permission: route.permission,
    title: lang === "en" ? "You do not have access to this screen" : "الشاشة دي مش ضمن صلاحيتك",
    body:
      lang === "en"
        ? "Your role in this store does not include it. Ask the owner to widen your access if you need it."
        : "دورك في المتجر ده مش بيدخلها. لو محتاجها، اطلب من صاحب المتجر يوسّع صلاحيتك.",
    cta: {
      label: lang === "en" ? "Team and access" : "الفريق والصلاحيات",
      to: "/settings/team/members",
    },
  };
}

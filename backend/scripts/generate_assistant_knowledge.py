"""Generate the assistant's system-knowledge base from the code that decides it.

HAMED (2026-12-08): the assistant must know FIHRIST completely, every corner
in detail, strictly within the app. A hand-written manual would rot the week
it shipped, so the base is DERIVED:

* every settings key, with its Arabic label and description, from
  ``app.modules.settings.registry`` (the single source of truth);
* the six roles and their permission grants, parsed from
  ``scripts/provision.py`` (the seed that actually creates them);
* plans, prices and limits, from ``app.modules.billing.plan_copy``;
* the route table, parsed from ``frontend/src/App.jsx`` and
  ``frontend/src/cashier/CashierApp.jsx`` — every route must be owned by a
  curated chunk or get an honest auto chunk, and a curated chunk naming a
  route that no longer exists fails the build;
* pages, workflows, channels, troubleshooting and the not-built list, from
  ``scripts/assistant_knowledge_content.py`` (what code cannot say in Arabic).

Output: ``app/modules/ai/system_knowledge/knowledge.json``, committed.
``tests/test_assistant_system_knowledge.py`` regenerates in memory and
compares, so drift fails CI instead of quietly misleading owners. Run after
changing settings, roles, plans, routes or the curated content:

    cd backend && python scripts/generate_assistant_knowledge.py
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

from assistant_knowledge_content import CURATED  # noqa: E402

OUTPUT = BACKEND / "app" / "modules" / "ai" / "system_knowledge" / "knowledge.json"

# Which settings page a registry domain lives on, in the words the owner
# follows. The settings search reaches every control by name, so the
# breadcrumb plus «ابحث عنه في بحث الإعدادات» is always a true path.
_DOMAIN_HOME: dict[str, tuple[str, str]] = {
    "business": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "organization": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "branch": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "catalog": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "capability": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "inventory": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "purchasing": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "orders": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "imports": ("الإعدادات ← المحل والفروع", "/settings/shop"),
    "pos": ("الإعدادات ← الفاتورة والضريبة", "/settings/receipt"),
    "print": ("الإعدادات ← الفاتورة والضريبة", "/settings/receipt"),
    "pricing": ("الإعدادات ← المرتجعات والخصومات", "/settings/returns"),
    "team": ("الإعدادات ← الموظفون والكاشير", "/settings/staff"),
    "security": ("الإعدادات ← حسابي", "/settings/account"),
    "reports": ("الإعدادات ← الموظفون والكاشير", "/settings/staff"),
    "notifications": ("الإعدادات ← التنبيهات", "/settings/notifications"),
    "customer_agent": ("الإعدادات ← الوكيل", "/settings/agents"),
    "analytics_agent": ("الإعدادات ← الوكيل", "/settings/agents"),
    "voice": ("الإعدادات ← الوكيل", "/settings/agents"),
    "einvoice": (
        "الإعدادات ← إعدادات متقدمة ← الفاتورة الإلكترونية",
        "/settings/advanced/einvoice",
    ),
    "billing": ("الإعدادات ← الخطة والفوترة", "/settings/advanced/billing"),
}

# POS keys whose home is the returns page, not the receipt page.
_RETURNS_KEYS = {
    "pos.return_max_days",
    "pos.exchange_max_days",
    "pos.return_restock_default",
    "pos.refund_cash_only",
    "pos.return_reasons",
    "pos.max_discount_pct",
}

_ROLE_AR = {
    "owner": (
        "المالك",
        "صلاحية كاملة على المتجر كله بما فيه الفوترة والربح وبيانات العملاء الحساسة",
    ),
    "admin": (
        "المدير العام",
        "يدير المحل والإعدادات والفريق، لكن من غير الفوترة ومن غير الربح "
        "وأرصدة الموردين وبيانات العملاء الحساسة",
    ),
    "manager": (
        "المدير",
        "تشغيل يومي كامل وموافقات الكاشير وإعدادات الفرع، من غير كتابة "
        "إعدادات المحل ولا الفوترة ولا الربح",
    ),
    "cashier": (
        "الكاشير",
        "نقطة البيع: بيع ومرتجعات وورديات وقراءة المخزون، وهو الدور الافتراضي للعضو الجديد",
    ),
    "staff": ("الموظف", "المحادثات والعملاء والطلبات والمنتجات في حدود التشغيل اليومي"),
    "billing_manager": (
        "مدير الفوترة",
        "الفوترة بس: يقرأ الخطة ويغيرها ويلغي ويدير وسيلة الدفع، من غير تشغيل ولا إعدادات",
    ),
}

_PERMISSION_AR = {
    "customers": "العملاء",
    "conversations": "المحادثات",
    "products": "المنتجات",
    "inventory": "المخزون",
    "orders": "الطلبات",
    "marketing": "التسويق",
    "ai": "الوكلاء",
    "analytics": "التحليلات",
    "settings": "الإعدادات",
    "billing": "الفوترة",
    "finance": "الماليات والربح",
    "purchasing": "المشتريات وأرصدة الموردين",
    "pii": "بيانات العملاء الحساسة",
    "pos": "تجاوزات الكاشير",
}

_PLAN_AR = {
    "starter": "الأساسية (Starter)",
    "basic": "الأساسية بلس (Basic)",
    "pro": "الاحترافية (Pro)",
    "business": "الأعمال (Business)",
    "enterprise": "المؤسسات (Enterprise)",
}
_CHANNEL_AR = {
    "whatsapp": "واتساب",
    "messenger": "ماسنجر",
    "instagram": "إنستجرام",
    "facebook": "فيسبوك",
    "telegram": "تيليجرام",
    "webchat": "ويب شات",
}


def _chunk(cid, kind, title, body, path, keywords, routes):
    return {
        "id": cid,
        "kind": kind,
        "title": title,
        "body": body,
        "path": path,
        "keywords": keywords,
        "routes": routes,
    }


def _default_words(value) -> str:
    if isinstance(value, bool):
        return "مفعّل" if value else "مقفول"
    if value in (None, "", []):
        return ""
    return str(value)


def settings_chunks() -> list[dict]:
    from app.modules.settings.registry import REGISTRY

    chunks = []
    for key, defn in REGISTRY.items():
        home, route = _DOMAIN_HOME.get(defn.domain, ("الإعدادات ← كل الإعدادات", "/settings/all"))
        if key in _RETURNS_KEYS:
            home, route = "الإعدادات ← المرتجعات والخصومات", "/settings/returns"
        body = defn.description_ar.strip()
        default = _default_words(defn.default)
        if default:
            body += f" القيمة الافتراضية: {default}."
        if defn.allowed_values:
            body += " الاختيارات: " + "، ".join(str(v) for v in defn.allowed_values) + "."
        if defn.min_value is not None or defn.max_value is not None:
            body += f" الحد المسموح من {defn.min_value} إلى {defn.max_value}."
        if defn.permission == "billing:write":
            body += " تغييره بصلاحية الفوترة (المالك ومدير الفوترة)."
        else:
            body += " تغييره بصلاحية كتابة الإعدادات."
        if str(defn.apply_mode) == "approval_required":
            body += " التغيير ده بيحتاج موافقة شخص تاني قبل ما يطبق."
        body += " تقدر توصله بالبحث عنه باسمه في بحث الإعدادات."
        keywords = [defn.label_en, key.split(".")[0]]
        chunks.append(
            _chunk(f"setting-{key}", "setting", defn.label_ar, body, home, keywords, [route])
        )
    return chunks


def _provision_literals() -> dict[str, object]:
    """ROLES / RESOURCES / ACTIONS / EXTRA_PERMISSIONS / ROLE_MATRIX, by AST.

    provision.py is a script with import-time side effects, so it is parsed,
    never imported. ROLE_MATRIX builds lists with comprehensions over
    RESOURCES/ACTIONS; those are evaluated in a namespace holding only the
    literals already read — the seed's own arithmetic, nothing else.
    """
    tree = ast.parse((BACKEND / "scripts" / "provision.py").read_text(encoding="utf-8"))
    wanted = {"ROLES", "RESOURCES", "ACTIONS", "EXTRA_PERMISSIONS", "ROLE_MATRIX"}
    namespace: dict[str, object] = {}
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
        for name in targets:
            if name in wanted:
                namespace[name] = eval(  # noqa: S307 - literals from our own seed script
                    compile(ast.Expression(node.value), "provision.py", "eval"),
                    {"__builtins__": {}},
                    namespace,
                )
    missing = wanted - namespace.keys()
    if missing:
        raise SystemExit(f"provision.py no longer defines {sorted(missing)}")
    return namespace


def role_chunks() -> list[dict]:
    seed = _provision_literals()
    chunks = []
    for code, _name, _description in seed["ROLES"]:
        title_ar, summary = _ROLE_AR.get(code, (code, ""))
        grants = seed["ROLE_MATRIX"].get(code, [])
        resources = sorted({g.split(":")[0] for g in grants})
        words = "، ".join(_PERMISSION_AR.get(r, r) for r in resources)
        body = (
            f"دور {title_ar}: {summary}. صلاحياته تشمل: {words}. "
            "الأدوار ستة ثابتة ومفيش دور مخصص؛ الدور بيتغير للعضو من الإعدادات ← الموظفون والكاشير."
        )
        chunks.append(
            _chunk(
                f"role-{code}",
                "role",
                f"دور {title_ar}",
                body,
                "الإعدادات ← الموظفون والكاشير",
                [code, "دور", "صلاحيات", title_ar],
                ["/settings/staff"],
            )
        )
    return chunks


def plan_chunks() -> list[dict]:
    from app.modules.billing.plan_copy import (
        ANNUAL_DISCOUNT,
        FALLBACK_FEATURES,
        FALLBACK_MONTHLY_PRICES,
        PLAN_DESCRIPTIONS,
    )

    chunks = []
    for code, (description_ar, _en) in PLAN_DESCRIPTIONS.items():
        features = FALLBACK_FEATURES[code]
        if code == "enterprise":
            body = (
                f"{description_ar} التسعير مخصص بالتواصل مع المبيعات، وحدود "
                "المستخدمين والقنوات والوكلاء حسب الاتفاق. البدء بيها بيكون "
                "كتجربة على خطة أصغر وطلب مبيعات، مش دفع مباشر. الأسعار "
                "المعلنة غير شاملة ضريبة القيمة المضافة (مصر 14% والسعودية 15%)."
            )
        else:
            channels = "، ".join(_CHANNEL_AR.get(c, c) for c in features["channels"])
            prices = "، ".join(
                f"{country} {amount:g}"
                for country, amount in ((c, FALLBACK_MONTHLY_PRICES[c][code]) for c in ("EG", "SA"))
            )
            body = (
                f"{description_ar} حتى {features['max_users']} مستخدم، "
                f"والقنوات المسموحة: {channels}، وعدد الوكلاء "
                f"{features['ai_agents']}. السعر الشهري المعلن: {prices} "
                f"(مصر بالجنيه والسعودية بالريال)، والدفع السنوي بخصم "
                f"{round(ANNUAL_DISCOUNT * 100)}%. الأسعار المعلنة غير شاملة "
                "ضريبة القيمة المضافة (مصر 14% والسعودية 15%)، والضريبة "
                "بتتضاف فوق السعر المعلن. الخطة على مستوى التطبيق، "
                "والترقية أو التخفيض من الإعدادات ← الخطة والفوترة."
            )
        chunks.append(
            _chunk(
                f"plan-{code}",
                "plan",
                f"خطة {_PLAN_AR.get(code, code)}",
                body,
                "الإعدادات ← الخطة والفوترة",
                [code, "خطة", "خطط", "سعر", "اسعار", "اشتراك", "حدود", "بكام", "ضريبة"],
                ["/settings/advanced/billing"],
            )
        )
    return chunks


_ROUTE_RE = re.compile(r'<Route\s+(?:index\s+)?path="([^"]+)"')
_NAVIGATE_RE = re.compile(r'<Route\s+path="([^"]+)"\s+element=\{<Navigate\s+to="([^"]+)"')


def route_table() -> dict[str, str | None]:
    """Every real route -> its redirect target, or None for a real page.

    Nested children (instagram/facebook/cashier) are joined onto their
    parent. Marketing/legal pages and auth pages are real routes too; the
    assistant knowing they exist is part of knowing the system, even when
    the answer is «دي صفحة الموقع العام».
    """
    routes: dict[str, str | None] = {}

    def add(path: str, target: str | None) -> None:
        # Catch-alls and nested-app mounts are not pages an owner visits;
        # the public site's section wildcards are, so they stay.
        if path in ("*", "...") or (
            path.endswith("/*") and path not in ("/solutions/*", "/blog/*")
        ):
            return
        routes.setdefault(path, target)

    app_jsx = (REPO / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
    redirects = dict(_NAVIGATE_RE.findall(app_jsx))
    parent = ""
    for line in app_jsx.splitlines():
        match = _ROUTE_RE.search(line)
        if not match:
            continue
        path = match.group(1)
        if path.startswith("/"):
            parent = path if path in ("/instagram", "/facebook") else ""
            add(path, redirects.get(path))
        elif parent:
            add(f"{parent}/{path}", None)
    cashier = (REPO / "frontend" / "src" / "cashier" / "CashierApp.jsx").read_text(encoding="utf-8")
    cashier_redirects = dict(_NAVIGATE_RE.findall(cashier))
    for path in _ROUTE_RE.findall(cashier):
        if path == "*":
            continue
        full = f"/cashier/{path}"
        target = cashier_redirects.get(path)
        add(full, f"/cashier/{target}" if target and not target.startswith("/") else target)
    return routes


# Routes that are not shop pages: the public site and the auth flow. They
# still get a chunk each (coverage), saying plainly what they are.
_PUBLIC_ROUTES = {
    "/product",
    "/features",
    "/conversations",
    "/assistant",
    "/automation",
    "/pricing",
    "/security",
    "/privacy",
    "/terms",
    "/data-deletion",
    "/contact-sales",
    "/support",
    "/download",
    "/mobile",
    "/solutions/*",
    "/blog/*",
    "/ai",
    "/contact",
    "/sales",
    "/owner",
    "/marketing/*",
}
_AUTH_ROUTES = {
    "/login",
    "/register",
    "/forgot-password",
    "/reset-password",
    "/verify-email",
    "/accept-invitation",
    "/confirm-email-change",
}


def build() -> dict:
    chunks = [
        _chunk(cid, kind, title, body, path, list(keywords), list(routes))
        for cid, kind, title, body, path, keywords, routes in CURATED
    ]
    chunks += settings_chunks()
    chunks += role_chunks()
    chunks += plan_chunks()

    routes = route_table()
    owned = {route for chunk in chunks for route in chunk["routes"]}
    unknown = owned - routes.keys()
    if unknown:
        raise SystemExit(
            "curated knowledge names routes that no longer exist: "
            f"{sorted(unknown)} — fix assistant_knowledge_content.py"
        )
    # Every remaining route is represented honestly: a redirect says where
    # it lands, a public/auth page says what it is, anything else is a real
    # page the curated content has not described yet — named as such so the
    # gap is visible in the base instead of invented around.
    for path, target in sorted(routes.items()):
        if path in owned:
            continue
        if target:
            body = f"المسار {path} رابط قديم بيحوّل تلقائيًا إلى {target}."
            kind = "page"
        elif path in _PUBLIC_ROUTES:
            body = f"المسار {path} صفحة من الموقع العام لفهرست، مش من داخل تطبيق متجرك."
            kind = "page"
        elif path in _AUTH_ROUTES:
            body = f"المسار {path} صفحة دخول وتسجيل حساب."
            kind = "page"
        else:
            body = (
                f"المسار {path} صفحة موجودة في التطبيق. وصفها التفصيلي لسه "
                "مش مكتوب في قاعدة معرفة المساعد، فمتخترعش أزرار أو خطوات لها."
            )
            kind = "page"
        slug = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-") or "root"
        chunks.append(_chunk(f"route-{slug}", kind, f"صفحة {path}", body, path, [path], [path]))

    ids = [chunk["id"] for chunk in chunks]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise SystemExit(f"duplicate chunk ids: {dupes}")

    fingerprint = hashlib.sha256(
        json.dumps(chunks, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]
    return {
        "version": f"1.{fingerprint}",
        "generated_by": "backend/scripts/generate_assistant_knowledge.py",
        "sources": [
            "backend/app/modules/settings/registry.py",
            "backend/scripts/provision.py (ROLES, ROLE_MATRIX)",
            "backend/app/modules/billing/plan_copy.py",
            "frontend/src/App.jsx + frontend/src/cashier/CashierApp.jsx (routes)",
            "backend/scripts/assistant_knowledge_content.py (curated)",
        ],
        "counts": {
            "chunks": len(chunks),
            "routes": len(routes),
            "settings": sum(1 for c in chunks if c["kind"] == "setting"),
        },
        "chunks": chunks,
    }


def main() -> None:
    data = build()
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT.relative_to(REPO)} version={data['version']} counts={data['counts']}")


if __name__ == "__main__":
    main()

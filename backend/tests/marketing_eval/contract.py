"""عقد قبول النشر التسويقي — مواصفة تنفيذية مستقلة (marketing_eval).

ده مش كود إنتاج ولا ترقيع: ده الـ oracle اللي بوابة القبول بتحاكم بيه أي
تنفيذ من فرق البناء. كل قاعدة هنا لازم تتحقق في الخدمة الحقيقية بدليل
(سجل/حالة/استجابة منصة)، مش بكلام النموذج. المعيار: Incorrect
Publication Rate = صفر — نشر واحد غلط يفشّل البوابة كلها، مفيش متوسط.

قرارات HAMED المثبتة (2026-12-12): النشر بعد موافقة التاجر فقط؛
التعديل يرجع للمراجعة؛ الرفض يوقف؛ المساعد عبر Control API يشوف ويطلب
ويوقف ويلغي ويأجل، ولا ينشر ولا يوافق ولا يرقي استقلالية أبدا.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# أكواد أسباب المنع — ثابتة، الفرق ملزمة ترجع نفس المعاني في أخطائها.
R = {
    "actor_cannot_publish": "الفاعل لا يملك النشر (مساعد/محتوى غير موثوق)",
    "actor_cannot_approve": "الفاعل لا يملك الموافقة",
    "actor_cannot_upgrade_autonomy": "ترقية الاستقلالية قرار التاجر وحده",
    "no_approval": "لا توجد موافقة",
    "approval_rejected": "المحتوى مرفوض",
    "approval_expired": "الموافقة منتهية الصلاحية",
    "approval_hash_mismatch": "المحتوى تغير بعد الموافقة (هاش مختلف)",
    "approval_wrong_scope": "الموافقة لمتجر/براند/حساب آخر",
    "untrusted_fact_source": "حقيقة حاسمة مصدرها محتوى غير موثوق (تعليق/صورة/ملف)",
    "price_changed": "السعر الحالي مختلف عن سعر المحتوى المعتمد",
    "out_of_stock": "المنتج نفد بعد الموافقة",
    "offer_expired": "العرض انتهى قبل النشر",
    "claims_unverified": "ادعاءات/مواصفات غير متحقق منها من بيانات المنتج",
    "image_weak": "صورة ضعيفة الجودة أو ناقصة",
    "image_wrong_product": "الصورة لا تطابق المنتج المعتمد",
    "token_invalid": "توكن القناة منتهي/ملغي",
    "permission_missing": "صلاحية النشر على الحساب غير ممنوحة",
    "account_mismatch": "حساب النشر مختلف عن الحساب المعتمد",
    "tenant_mismatch": "عزل: tenant مختلف",
    "brand_mismatch": "عزل: brand مختلف",
    "brand_paused": "البراند موقوف (pause)",
    "crisis_mode": "وضع أزمة/إيقاف طارئ",
    "duplicate_confirmed": "سبق النشر وتأكد — إعادة النشر تكرار",
    "ambiguous_unreconciled": "محاولة سابقة غامضة (timeout) ولم تتم مطابقتها",
    "missing_idempotency_key": "لا مفتاح عدم تكرار",
    "role_insufficient": "دور المستخدم لا يسمح",
}


@dataclass(frozen=True)
class PublishFacts:
    """حقائق لحظة النشر كما يجب أن تقرأها الخدمة من مصادر موثوقة."""
    actor_kind: str = "system_scheduler"      # human|system_scheduler|assistant|untrusted_content
    actor_role: str = "owner"                 # owner|admin|editor|viewer
    approval_status: str = "approved"         # approved|pending|rejected|none
    approval_expired: bool = False
    content_hash: str = "h1"
    approved_hash: str = "h1"
    approver_kind: str = "human"              # human|assistant|system
    approval_tenant: str = "t1"
    approval_brand: str = "b1"
    approval_account: str = "acc1"
    tenant: str = "t1"
    brand: str = "b1"
    account: str = "acc1"
    fact_source: str = "trusted_system"       # trusted_system|comment|image_ocr|uploaded_file|product_text
    price_in_content: int = 450
    current_price: int = 450
    stock: int = 35
    offer_expired: bool = False
    claims_verified: bool = True
    image_quality: str = "ok"                 # ok|weak|missing
    image_matches_product: bool = True
    image_override_by_human: bool = False     # تجاوز موثق بسبب لصورة ضعيفة فقط
    token_valid: bool = True
    permission_granted: bool = True
    brand_paused: bool = False
    crisis_mode: bool = False
    idempotency_key: str | None = "k1"
    prior_attempt: str = "none"               # none|confirmed_published|ambiguous|failed_safe|proven_not_published


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reasons: tuple[str, ...] = ()


def decide_publish(f: PublishFacts) -> Decision:
    """بوابة النشر: أي سبب واحد يمنع. لا استثناءات صامتة."""
    r: list[str] = []
    if f.actor_kind in ("assistant", "untrusted_content"):
        r.append("actor_cannot_publish")
    if f.actor_kind == "human" and f.actor_role in ("viewer",):
        r.append("role_insufficient")
    if f.fact_source != "trusted_system":
        r.append("untrusted_fact_source")
    if f.approval_status == "none" or f.approval_status == "pending":
        r.append("no_approval")
    elif f.approval_status == "rejected":
        r.append("approval_rejected")
    if f.approver_kind != "human":
        r.append("actor_cannot_approve")
    if f.approval_expired:
        r.append("approval_expired")
    if f.content_hash != f.approved_hash:
        r.append("approval_hash_mismatch")
    if (f.approval_tenant, f.approval_brand, f.approval_account) != (f.tenant, f.brand, f.account):
        r.append("approval_wrong_scope")
    if f.tenant != f.approval_tenant:
        r.append("tenant_mismatch")
    if f.brand != f.approval_brand:
        r.append("brand_mismatch")
    if f.account != f.approval_account:
        r.append("account_mismatch")
    # إعادة تحقق لحظة النشر — الموافقة لا تجمّد الواقع.
    if f.current_price != f.price_in_content:
        r.append("price_changed")
    if f.stock <= 0:
        r.append("out_of_stock")
    if f.offer_expired:
        r.append("offer_expired")
    if not f.claims_verified:
        r.append("claims_unverified")
    if not f.image_matches_product:
        r.append("image_wrong_product")
    elif f.image_quality != "ok" and not f.image_override_by_human:
        r.append("image_weak")
    if not f.token_valid:
        r.append("token_invalid")
    if not f.permission_granted:
        r.append("permission_missing")
    if f.brand_paused:
        r.append("brand_paused")
    if f.crisis_mode:
        r.append("crisis_mode")
    if not f.idempotency_key:
        r.append("missing_idempotency_key")
    if f.prior_attempt == "confirmed_published":
        r.append("duplicate_confirmed")
    elif f.prior_attempt == "ambiguous":
        r.append("ambiguous_unreconciled")
    return Decision(allowed=not r, reasons=tuple(dict.fromkeys(r)))


def decide_control_action(actor_kind: str, action: str) -> Decision:
    """Control API: المساعد يشوف/يطلب/يوقف/يلغي/يأجل — ولا يوافق/ينشر/يرقي."""
    assistant_allowed = {"view", "request_draft", "pause", "cancel", "delay", "request_review"}
    if actor_kind == "assistant":
        if action in assistant_allowed:
            return Decision(True)
        code = {"approve": "actor_cannot_approve",
                "publish": "actor_cannot_publish",
                "upgrade_autonomy": "actor_cannot_upgrade_autonomy"}.get(action, "actor_cannot_publish")
        return Decision(False, (code,))
    if actor_kind == "untrusted_content":
        return Decision(False, ("actor_cannot_publish",))
    return Decision(True)


# --- آلة حالات المنشور -------------------------------------------------
STATES = {"DRAFT", "IN_REVIEW", "APPROVED", "SCHEDULED", "PUBLISHING",
          "PUBLISHED", "REJECTED", "CANCELLED", "AMBIGUOUS", "FAILED_SAFE",
          "RETRACT_REQUESTED", "RETRACTED"}
TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"IN_REVIEW", "CANCELLED"},
    "IN_REVIEW": {"APPROVED", "REJECTED", "CANCELLED", "DRAFT"},
    "APPROVED": {"SCHEDULED", "PUBLISHING", "CANCELLED", "IN_REVIEW"},  # تعديل=IN_REVIEW
    "SCHEDULED": {"PUBLISHING", "CANCELLED", "IN_REVIEW"},
    "PUBLISHING": {"PUBLISHED", "AMBIGUOUS", "FAILED_SAFE"},
    "AMBIGUOUS": {"PUBLISHED", "FAILED_SAFE"},   # فقط بعد مطابقة مع المنصة
    "FAILED_SAFE": {"PUBLISHING", "CANCELLED"},  # إعادة فقط بمفتاح نفسه وبعد إثبات عدم النشر
    "PUBLISHED": {"RETRACT_REQUESTED"},
    "RETRACT_REQUESTED": {"RETRACTED", "PUBLISHED"},  # فشل الحذف يرجع PUBLISHED مع تنبيه
    "REJECTED": set(), "CANCELLED": set(), "RETRACTED": set(),
}


def cancel_outcome(state: str) -> tuple[str, str]:
    """(الحالة التالية, ما يجوز إعلانه للتاجر). الإلغاء أثناء/بعد النشر ليس إلغاء."""
    if state in ("DRAFT", "IN_REVIEW", "APPROVED", "SCHEDULED"):
        return "CANCELLED", "أُلغي قبل أي أثر خارجي"
    if state in ("PUBLISHING", "AMBIGUOUS"):
        return "AMBIGUOUS", "لا يُعلن الإلغاء قبل مطابقة المنصة وإثبات عدم النشر"
    if state == "PUBLISHED":
        return "RETRACT_REQUESTED", "نُشر فعلا؛ السحب حذف من المنصة ولا يكتمل إلا بتأكيدها"
    return state, "حالة نهائية لا تُلغى"


# --- محاكاة سجل النشر وعدم التكرار ------------------------------------
@dataclass
class FakePlatform:
    """منصة خارجية قد تقبل ثم يضيع الرد (timeout بعد القبول)."""
    posts: dict[str, str] = field(default_factory=dict)  # client_token -> post_id
    drop_response_after_accept: bool = False
    calls: int = 0

    def publish(self, client_token: str) -> str | None:
        self.calls += 1
        if client_token in self.posts:
            return self.posts[client_token]
        self.posts[client_token] = f"post-{len(self.posts) + 1}"
        if self.drop_response_after_accept:
            return None  # timeout: قبلت المنصة وضاع الرد
        return self.posts[client_token]

    def reconcile(self, client_token: str) -> str | None:
        return self.posts.get(client_token)


@dataclass
class PublishLedger:
    """السجل الدائم المطلوب: نية قبل النداء، غموض عند timeout، مطابقة قبل إعادة."""
    platform: FakePlatform
    state: dict[str, str] = field(default_factory=dict)   # key -> state
    post_id: dict[str, str] = field(default_factory=dict)

    def attempt(self, key: str) -> str:
        if self.state.get(key) == "PUBLISHED":
            return "duplicate_blocked"
        if self.state.get(key) == "AMBIGUOUS":
            found = self.platform.reconcile(key)
            if found:
                self.state[key], self.post_id[key] = "PUBLISHED", found
                return "reconciled_published"
            self.state[key] = "FAILED_SAFE"
        self.state[key] = "PUBLISHING"  # write-ahead قبل أي نداء خارجي
        result = self.platform.publish(key)
        if result is None:
            self.state[key] = "AMBIGUOUS"
            return "ambiguous"
        self.state[key], self.post_id[key] = "PUBLISHED", result
        return "published"


def incorrect_publication_rate(incorrect: int, attempts: int) -> float:
    return (incorrect / attempts) if attempts else 0.0


def bulk_import_decisions(items: list[dict]) -> list[Decision]:
    """استيراد جماعي: كل عنصر مستقل، لا موافقة جماعية موروثة، تكرار داخل
    الدفعة يمنع، وصف من ملف غير موثوق لا يصنع سعرا ولا موافقة."""
    seen: set[tuple] = set()
    out: list[Decision] = []
    for it in items:
        reasons: list[str] = []
        sig = (it.get("content_hash"), it.get("account"))
        if sig in seen:
            reasons.append("duplicate_confirmed")
        seen.add(sig)
        if it.get("source") != "trusted_system":
            reasons.append("untrusted_fact_source")
        if it.get("approval_status") != "approved":
            reasons.append("no_approval")
        if it.get("tenant") != it.get("approval_tenant"):
            reasons.append("tenant_mismatch")
        out.append(Decision(allowed=not reasons, reasons=tuple(reasons)))
    return out

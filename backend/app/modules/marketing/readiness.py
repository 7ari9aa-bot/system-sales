"""Marketing readiness per product: may this product be marketed, and if not, why.

A product enters marketing only on verified facts (the marketing skill's
rule: never start on unverified product data). This module turns measured
facts — status, description, price, availability, assessed image quality —
into a verdict with a plain-Arabic reason for every blocker and a concrete
better-image request when the photo is the problem, instead of a bare
"not ready" the merchant cannot act on.

Pure evaluation, no I/O: ``media_service`` gathers the facts with one
read-model query; this decides. Unknown is never "ready": images that
exist but were never assessed block with ``image_not_assessed`` until the
assess/backfill path measures them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.modules.marketing.media_probe import (
    MIN_PUBLISHABLE_SIDE,
    QUALITY_GOOD,
    QUALITY_USABLE,
    QUALITY_WEAK,
    RECOMMENDED_SIDE,
)

# A marketing caption needs something to say. Under this the description is
# a label, not copy; between it and GOOD it publishes with a warning.
MIN_DESCRIPTION_CHARS = 20
GOOD_DESCRIPTION_CHARS = 80


@dataclass(frozen=True)
class ImageFact:
    """One gallery image as readiness sees it (metadata may be absent)."""

    image_id: str
    assessed: bool
    status: str | None = None  # ok | unreadable | fetch_failed (None = never assessed)
    quality: str | None = None  # good | usable | weak
    width: int | None = None
    height: int | None = None
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProductFacts:
    product_id: str
    title: str
    status: str  # draft | active | archived
    description: str | None
    active_variant_count: int
    priced_variant_count: int  # active variants with price > 0
    min_price: str | None  # wire string, money never floats here
    stock_tracked: bool  # any inventory balance row exists for active variants
    available_units: int  # sum(on_hand - quarantined - reserved), active variants
    images: tuple[ImageFact, ...] = ()
    duplicate_image_of_other_product: bool = False


@dataclass(frozen=True)
class ReadinessIssue:
    code: str
    message_ar: str
    action_ar: str


@dataclass(frozen=True)
class BetterImageRequest:
    needed: bool
    blocking: bool
    reason_code: str | None
    message_ar: str | None
    min_width: int = RECOMMENDED_SIDE
    min_height: int = RECOMMENDED_SIDE
    current_best_width: int | None = None
    current_best_height: int | None = None


@dataclass(frozen=True)
class ReadinessVerdict:
    product_id: str
    ready: bool
    blockers: tuple[ReadinessIssue, ...] = field(default_factory=tuple)
    warnings: tuple[ReadinessIssue, ...] = field(default_factory=tuple)
    better_image_request: BetterImageRequest = field(
        default_factory=lambda: BetterImageRequest(False, False, None, None)
    )
    best_image_quality: str | None = None
    image_count: int = 0


def _best_image(images: tuple[ImageFact, ...]) -> ImageFact | None:
    assessed_ok = [i for i in images if i.assessed and i.status == "ok" and i.quality]
    if not assessed_ok:
        return None
    rank = {QUALITY_GOOD: 2, QUALITY_USABLE: 1, QUALITY_WEAK: 0}
    return max(assessed_ok, key=lambda i: (rank.get(i.quality or "", -1), i.width or 0))


def evaluate_readiness(facts: ProductFacts) -> ReadinessVerdict:
    blockers: list[ReadinessIssue] = []
    warnings: list[ReadinessIssue] = []

    if facts.status != "active":
        blockers.append(
            ReadinessIssue(
                "product_not_active",
                "المنتج مش مفعّل في المتجر، فمش هيظهر للعملاء لو اتسوّق له.",
                "فعّل المنتج الأول وبعدين سوّق له.",
            )
        )
    if not facts.title.strip():
        blockers.append(
            ReadinessIssue(
                "missing_title",
                "المنتج مالوش اسم واضح يظهر في الإعلان.",
                "اكتب اسم المنتج.",
            )
        )
    description = (facts.description or "").strip()
    if len(description) < MIN_DESCRIPTION_CHARS:
        blockers.append(
            ReadinessIssue(
                "missing_description",
                "وصف المنتج ناقص أو قصير جدًا، فمش هنعرف نكتب عنه كلام يبيع.",
                "اكتب وصفًا قصيرًا: الخامة والمقاسات وإيه اللي يميّزه.",
            )
        )
    elif len(description) < GOOD_DESCRIPTION_CHARS:
        warnings.append(
            ReadinessIssue(
                "short_description",
                "وصف المنتج قصير، والإعلان هيبقى أضعف من غير تفاصيل.",
                "زوّد الوصف بتفاصيل الخامة والمقاسات والألوان.",
            )
        )

    if facts.active_variant_count == 0:
        blockers.append(
            ReadinessIssue(
                "no_active_variant",
                "المنتج مالوش أي صنف مفعّل يقدر العميل يشتريه.",
                "فعّل صنفًا واحدًا على الأقل (لون/مقاس).",
            )
        )
    elif facts.priced_variant_count == 0:
        blockers.append(
            ReadinessIssue(
                "missing_price",
                "أصناف المنتج المفعّلة من غير سعر، والإعلان لازم يقول السعر.",
                "حط سعرًا للأصناف المفعّلة.",
            )
        )

    if facts.active_variant_count > 0:
        if not facts.stock_tracked:
            warnings.append(
                ReadinessIssue(
                    "stock_untracked",
                    "المخزون مش متسجّل للمنتج ده، فمش متأكدين إنه متاح فعلًا.",
                    "سجّل كمية المخزون عشان ما نعلنش عن منتج خلصان.",
                )
            )
        elif facts.available_units <= 0:
            blockers.append(
                ReadinessIssue(
                    "out_of_stock",
                    "المنتج خلصان من المخزون، والتسويق له هيجيب طلبات مش هتتنفذ.",
                    "زوّد المخزون الأول وبعدين سوّق له.",
                )
            )

    best = _best_image(facts.images)
    image_request = BetterImageRequest(False, False, None, None)
    if not facts.images:
        blockers.append(
            ReadinessIssue(
                "missing_image",
                "المنتج مالوش أي صورة، والإعلان من غير صورة مش بيتباع.",
                f"ارفع صورة واضحة للمنتج لا تقل عن {RECOMMENDED_SIDE}×{RECOMMENDED_SIDE}.",
            )
        )
        image_request = BetterImageRequest(
            True,
            True,
            "missing_image",
            f"محتاجين صورة للمنتج «{facts.title}» لا تقل عن "
            f"{RECOMMENDED_SIDE}×{RECOMMENDED_SIDE} عشان نقدر نسوّق له.",
        )
    elif best is None:
        unassessed = any(not i.assessed for i in facts.images)
        if unassessed:
            blockers.append(
                ReadinessIssue(
                    "image_not_assessed",
                    "صور المنتج لسه ما اتقاستش جودتها، فمش هنسوّق على صورة مش متأكدين منها.",
                    "شغّل قياس جودة الصور (assess/backfill) وبعدين راجع الحالة.",
                )
            )
        else:
            blockers.append(
                ReadinessIssue(
                    "image_unreadable",
                    "صور المنتج مش مقروءة أو مش بتتفتح، فمش هتنفع في إعلان.",
                    f"ارفع صورة سليمة لا تقل عن {RECOMMENDED_SIDE}×{RECOMMENDED_SIDE}.",
                )
            )
            image_request = BetterImageRequest(
                True,
                True,
                "image_unreadable",
                f"صور المنتج «{facts.title}» مش مقروءة. محتاجين صورة سليمة "
                f"لا تقل عن {RECOMMENDED_SIDE}×{RECOMMENDED_SIDE}.",
            )
    elif best.quality == QUALITY_WEAK:
        blockers.append(
            ReadinessIssue(
                "image_too_weak",
                f"أحسن صورة للمنتج {best.width}×{best.height}، وأقل من الحد الأدنى "
                f"للنشر {MIN_PUBLISHABLE_SIDE}×{MIN_PUBLISHABLE_SIDE}، "
                "فالمنصة هترفضها أو هتظهر مهزوزة.",
                f"ارفع صورة أوضح لا تقل عن {RECOMMENDED_SIDE}×{RECOMMENDED_SIDE}.",
            )
        )
        image_request = BetterImageRequest(
            True,
            True,
            "image_too_weak",
            f"صورة المنتج «{facts.title}» ضعيفة ({best.width}×{best.height}). "
            f"محتاجين صورة أوضح لا تقل عن {RECOMMENDED_SIDE}×{RECOMMENDED_SIDE} عشان نسوّق له.",
            current_best_width=best.width,
            current_best_height=best.height,
        )
    elif best.quality == QUALITY_USABLE:
        warnings.append(
            ReadinessIssue(
                "image_below_recommended",
                f"أحسن صورة للمنتج {best.width}×{best.height}، تنفع للنشر بس أقل من "
                f"المقاس الموصى به {RECOMMENDED_SIDE}×{RECOMMENDED_SIDE} فهتظهر أقل وضوحًا.",
                "لو عندك صورة أكبر ارفعها وهتفرق في شكل الإعلان.",
            )
        )
        image_request = BetterImageRequest(
            True,
            False,
            "image_below_recommended",
            f"صورة المنتج «{facts.title}» تنفع بس صغيرة نسبيًا "
            f"({best.width}×{best.height}). صورة {RECOMMENDED_SIDE}×{RECOMMENDED_SIDE} "
            "أو أكبر هتخلي الإعلان أوضح.",
            current_best_width=best.width,
            current_best_height=best.height,
        )

    if len(facts.images) == 1 and best is not None and best.quality != QUALITY_WEAK:
        warnings.append(
            ReadinessIssue(
                "single_image",
                "المنتج له صورة واحدة بس، والعميل بيحب يشوف أكتر من زاوية.",
                "ارفع صورًا إضافية (من قريب، ومن الضهر، وعلى موديل لو أمكن).",
            )
        )
    if facts.duplicate_image_of_other_product:
        warnings.append(
            ReadinessIssue(
                "duplicate_image",
                "نفس الصورة مستخدمة لمنتج تاني في المتجر، وده ممكن يلخبط العميل.",
                "اتأكد إن الصورة دي للمنتج الصح، أو ارفع صورة خاصة بيه.",
            )
        )

    return ReadinessVerdict(
        product_id=facts.product_id,
        ready=not blockers,
        blockers=tuple(blockers),
        warnings=tuple(warnings),
        better_image_request=image_request,
        best_image_quality=best.quality if best else None,
        image_count=len(facts.images),
    )

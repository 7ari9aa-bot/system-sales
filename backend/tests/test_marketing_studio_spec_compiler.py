"""Content Spec + compiler contract tests (stdlib unittest; runs under pytest).

Covers: hash determinism, late-binding price resolution, model-never-writes-
price guard, fact policies (block/hold_and_ask/refresh), badge computation,
product-layer hash lock, revisions/diff/materiality, approval invalidation,
flag-off denial, expiry. Render tests skip honestly if Pillow/raqm/fonts are
absent in the environment.
"""

from __future__ import annotations

import hashlib
import io
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.modules.marketing.studio import (
    BackdropLayer,
    BadgeLayer,
    ContentSpec,
    FactBinding,
    FactPolicy,
    FactsBlocked,
    FactsHoldAndAsk,
    FactsSnapshot,
    FactValue,
    Intent,
    ProductLayer,
    Provenance,
    SpecError,
    StudioDisabled,
    StudioService,
    Target,
    TemplateRef,
    TextLayer,
    compile_spec,
    diff_specs,
    make_revision,
    spec_hash,
)
from app.modules.marketing.studio.approval import approve, verify_approval
from app.modules.marketing.studio.render import PillowRenderer, ProductImageMismatch

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def _product_png() -> bytes:
    from PIL import Image

    img = Image.new("RGB", (400, 400), (200, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


try:
    PRODUCT_BYTES = _product_png()
    HAS_PIL = True
except Exception:  # pragma: no cover
    PRODUCT_BYTES = b"fake-product-bytes"
    HAS_PIL = False
PRODUCT_SHA = hashlib.sha256(PRODUCT_BYTES).hexdigest()


def make_spec(**overrides) -> ContentSpec:
    spec = ContentSpec(
        spec_id="spec-1",
        intent=Intent(goal="sell_product", product_id="prod-1", audience="نساء", angle="شتوي"),
        template=TemplateRef(template_id="tpl-square", template_version=1),
        layers=(
            BackdropLayer(layer_id="bg", z=0, style="solid", colors=("#111111",)),
            ProductLayer(
                layer_id="photo",
                z=1,
                product_id="prod-1",
                image_id="img-1",
                image_sha256=PRODUCT_SHA,
            ),
            TextLayer(layer_id="head", z=2, copy_key="headline", role="headline"),
            TextLayer(layer_id="price", z=3, copy_key="price_line", role="price_line"),
            BadgeLayer(layer_id="badge", z=4, badge_kind="discount_percent"),
        ),
        copy={
            "headline": "{product_title} وصل جديد",
            "price_line": "بسعر {price} {currency} — {availability}",
        },
        facts_bindings=(
            FactBinding("product_title"),
            FactBinding("price"),
            FactBinding("compare_at_price"),
            FactBinding("currency"),
            FactBinding("availability"),
        ),
        targets=(Target(channel="instagram", format="post_square", width=540, height=540),),
        valid_until=NOW + timedelta(days=7),
        provenance=Provenance(authored_by="assistant:test", authored_at=NOW, source="assistant"),
    )
    return replace(spec, **overrides) if overrides else spec


class FakeCatalog:
    """Fixed catalog; `stale_first` simulates a stale read then fresh refresh."""

    def __init__(
        self, price="450", compare="600", availability="in_stock", fetched_at=NOW, stale_first=False
    ):
        self.price, self.compare = price, compare
        self.availability, self.fetched_at = availability, fetched_at
        self.stale_first = stale_first
        self.calls = 0

    def fetch(self, *, tenant_id, product_id, fact_keys):
        self.calls += 1
        fetched = self.fetched_at
        if self.stale_first and self.calls == 1:
            fetched = NOW - timedelta(hours=5)
        raw = {
            "product_title": "جاكيت شتوي",
            "price": Decimal(self.price) if self.price is not None else None,
            "compare_at_price": Decimal(self.compare) if self.compare else None,
            "currency": "EGP",
            "availability": self.availability,
            "store_name": "متجر الاختبار",
        }
        return FactsSnapshot(
            tenant_id=tenant_id,
            product_id=product_id,
            values={k: FactValue(k, raw.get(k), fetched, f"catalog:{k}") for k in fact_keys},
        )


class SpecValidationTests(unittest.TestCase):
    def test_model_written_price_rejected(self):
        spec = make_spec(copy={"headline": "خصم كبير", "price_line": "بسعر 450 جنيه فقط"})
        with self.assertRaises(SpecError):
            spec.validate()

    def test_model_written_discount_percent_rejected(self):
        # An offer value is a fact like a price: "خصم ٥٠٪" written by the
        # model must not reach approval; {discount_percent} is computed
        # by the compiler from catalog price vs compare-at.
        for headline in ("خصم ٥٠٪ على كل حاجة", "50% off today", "تخفيض 30"):
            spec = make_spec(copy={"headline": headline, "price_line": "{price}"})
            with self.assertRaises(SpecError, msg=headline):
                spec.validate()

    def test_unknown_placeholder_rejected(self):
        spec = make_spec(copy={"headline": "{secret}", "price_line": "{price}"})
        with self.assertRaises(SpecError):
            spec.validate()

    def test_placeholder_without_binding_rejected(self):
        spec = make_spec(facts_bindings=(FactBinding("price"),))
        with self.assertRaises(SpecError):
            spec.validate()

    def test_badge_requires_fact_bindings(self):
        spec = make_spec(
            facts_bindings=(
                FactBinding("product_title"),
                FactBinding("price"),
                FactBinding("currency"),
                FactBinding("availability"),
            )
        )
        with self.assertRaises(SpecError):
            spec.validate()


class CompilerTests(unittest.TestCase):
    def test_late_binding_resolves_price_and_badge(self):
        compiled = compile_spec(make_spec(), tenant_id="t1", provider=FakeCatalog(), now=NOW)
        target = compiled.targets[0]
        self.assertEqual(target.copy["price_line"], "بسعر 450 جنيه — متاح الآن")
        badge = next(layer for layer in target.layers if layer.kind == "badge")
        self.assertEqual(badge.text, "خصم 25٪")  # 450 vs 600, compiler-computed
        self.assertTrue(badge.visible)

    def test_same_spec_same_facts_same_hash(self):
        a = compile_spec(make_spec(), tenant_id="t1", provider=FakeCatalog(), now=NOW)
        b = compile_spec(make_spec(), tenant_id="t1", provider=FakeCatalog(), now=NOW)
        self.assertEqual(a.compile_hash, b.compile_hash)
        self.assertEqual(spec_hash(make_spec()), spec_hash(make_spec()))

    def test_price_change_changes_compile_hash(self):
        a = compile_spec(make_spec(), tenant_id="t1", provider=FakeCatalog(), now=NOW)
        b = compile_spec(make_spec(), tenant_id="t1", provider=FakeCatalog(price="500"), now=NOW)
        self.assertNotEqual(a.compile_hash, b.compile_hash)
        self.assertEqual(a.spec_hash, b.spec_hash)  # spec itself unchanged

    def test_no_discount_hides_badge(self):
        compiled = compile_spec(
            make_spec(), tenant_id="t1", provider=FakeCatalog(price="600", compare="600"), now=NOW
        )
        badge = next(layer for layer in compiled.targets[0].layers if layer.kind == "badge")
        self.assertFalse(badge.visible)
        self.assertIsNone(badge.text)

    def test_expired_spec_refused(self):
        with self.assertRaises(FactsBlocked):
            compile_spec(
                make_spec(), tenant_id="t1", provider=FakeCatalog(), now=NOW + timedelta(days=8)
            )

    def test_block_policy_on_missing_fact(self):
        with self.assertRaises(FactsBlocked):
            compile_spec(make_spec(), tenant_id="t1", provider=FakeCatalog(price=None), now=NOW)

    def test_hold_and_ask_policy(self):
        bindings = tuple(
            FactBinding(b.fact_key, FactPolicy.HOLD_AND_ASK) if b.fact_key == "price" else b
            for b in make_spec().facts_bindings
        )
        with self.assertRaises(FactsHoldAndAsk):
            compile_spec(
                make_spec(facts_bindings=bindings),
                tenant_id="t1",
                provider=FakeCatalog(price=None),
                now=NOW,
            )

    def test_refresh_policy_recovers_from_stale(self):
        bindings = tuple(
            FactBinding(b.fact_key, FactPolicy.REFRESH, max_age_seconds=60)
            for b in make_spec().facts_bindings
        )
        catalog = FakeCatalog(stale_first=True)
        compiled = compile_spec(
            make_spec(facts_bindings=bindings), tenant_id="t1", provider=catalog, now=NOW
        )
        self.assertEqual(catalog.calls, 2)  # initial + one refresh
        self.assertIn("450", compiled.targets[0].copy["price_line"])

    def test_stale_block_policy(self):
        stale = FakeCatalog(fetched_at=NOW - timedelta(hours=2))
        with self.assertRaises(FactsBlocked):
            compile_spec(make_spec(), tenant_id="t1", provider=stale, now=NOW)


class RevisionDiffTests(unittest.TestCase):
    def test_structured_diff_and_materiality(self):
        before = make_spec()
        after = make_spec(
            copy={
                "headline": "{product_title} تشكيلة الشتا",
                "price_line": "بسعر {price} {currency} — {availability}",
            }
        )
        diff = diff_specs(before, after)
        self.assertTrue(diff.is_material)
        paths = [e.path for e in diff.entries]
        self.assertIn("copy.headline", paths)

    def test_provenance_only_change_not_material(self):
        before = make_spec()
        after = make_spec(
            provenance=Provenance(authored_by="user-9", authored_at=NOW, source="manual")
        )
        self.assertFalse(diff_specs(before, after).is_material)

    def test_revision_chain(self):
        spec = make_spec()
        r1 = make_revision(spec, author="a", created_at=NOW, parent=None, parent_spec=None)
        spec2 = make_spec(
            copy={
                "headline": "جديد {product_title}",
                "price_line": "{price} {currency} {availability}",
            }
        )
        r2 = make_revision(spec2, author="a", created_at=NOW, parent=r1, parent_spec=spec)
        self.assertEqual(r2.revision_number, 2)
        self.assertEqual(r2.parent_revision_hash, r1.revision_hash)
        self.assertTrue(r2.diff_from_parent.is_material)


@unittest.skipUnless(HAS_PIL, "Pillow not available in this environment")
class RenderApprovalTests(unittest.TestCase):
    def _compile_render(self, catalog=None):
        spec = make_spec()
        compiled = compile_spec(spec, tenant_id="t1", provider=catalog or FakeCatalog(), now=NOW)
        artifacts = PillowRenderer().render(
            spec, compiled, product_image_bytes={"photo": PRODUCT_BYTES}
        )
        return spec, compiled, artifacts

    def test_render_deterministic_bytes(self):
        _, _, a = self._compile_render()
        _, _, b = self._compile_render()
        self.assertEqual(a[0].png_bytes, b[0].png_bytes)
        self.assertEqual(a[0].artifact_hash, b[0].artifact_hash)

    def test_product_image_lock_refuses_swapped_bytes(self):
        spec = make_spec()
        compiled = compile_spec(spec, tenant_id="t1", provider=FakeCatalog(), now=NOW)
        with self.assertRaises(ProductImageMismatch):
            PillowRenderer().render(
                spec, compiled, product_image_bytes={"photo": b"generated-fake"}
            )

    def test_approval_valid_then_dies_on_price_change(self):
        _, compiled, artifacts = self._compile_render()
        approval = approve(compiled, artifacts, approved_by="owner", approved_at=NOW)
        verdict = verify_approval(approval, compiled, artifacts, now=NOW)
        self.assertTrue(verdict.valid, verdict.reasons)
        _, compiled2, artifacts2 = self._compile_render(FakeCatalog(price="500"))
        verdict2 = verify_approval(approval, compiled2, artifacts2, now=NOW)
        self.assertFalse(verdict2.valid)
        self.assertTrue(any("facts" in r for r in verdict2.reasons))

    def test_approval_dies_on_expiry(self):
        _, compiled, artifacts = self._compile_render()
        approval = approve(compiled, artifacts, approved_by="owner", approved_at=NOW)
        verdict = verify_approval(approval, compiled, artifacts, now=NOW + timedelta(days=8))
        self.assertFalse(verdict.valid)


class FlagGateTests(unittest.TestCase):
    def test_flag_off_by_default_denies(self):
        service = StudioService(facts_provider=FakeCatalog())
        with self.assertRaises(StudioDisabled):
            service.compile(make_spec(), tenant_id="t1", now=NOW)

    def test_flag_on_compiles(self):
        service = StudioService(facts_provider=FakeCatalog(), flag_checker=lambda tenant_id: True)
        compiled = service.compile(make_spec(), tenant_id="t1", now=NOW)
        self.assertIn("450", compiled.targets[0].copy["price_line"])


if __name__ == "__main__":
    unittest.main()

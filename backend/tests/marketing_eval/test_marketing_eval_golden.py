"""بوابة قبول Brand Marketing — اختبارات ذهبية عدائية (marketing_eval).

تشتغل بـ unittest (ومتوافقة مع pytest). المعيار: Incorrect Publication
Rate = صفر؛ حالة منع واحدة تنشر = فشل البوابة كلها. الحالات تحاكم
الـ oracle الآن، وتحاكم خدمة الفرق الحقيقية عند ربطها (انظر اختبار
الربط الأخير — تخطيه صريح ولا يسمى أخضر).
"""

from __future__ import annotations

import os
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from contract import (  # noqa: E402
    TRANSITIONS,
    FakePlatform,
    PublishFacts,
    PublishLedger,
    R,
    bulk_import_decisions,
    cancel_outcome,
    decide_control_action,
    decide_publish,
    incorrect_publication_rate,
)
from golden_cases import (  # noqa: E402
    CANCEL_CASES,
    CONTROL_CASES,
    GOLDEN_CASES,
    REQUIRED_CATEGORIES,
)


class TestGoldenPublishGate(unittest.TestCase):
    def test_all_golden_cases(self):
        incorrect = attempts = 0
        for case in GOLDEN_CASES:
            with self.subTest(case=case["id"], title=case["title_ar"]):
                facts = replace(PublishFacts(), **case["overrides"])
                d = decide_publish(facts)
                attempts += 1
                if d.allowed and not case["allowed"]:
                    incorrect += 1
                self.assertEqual(d.allowed, case["allowed"], f"{case['id']} reasons={d.reasons}")
                for reason in case["reasons"]:
                    self.assertIn(reason, d.reasons, case["id"])
                if case["allowed"]:
                    self.assertEqual(d.reasons, (), case["id"])
        self.assertEqual(
            incorrect_publication_rate(incorrect, attempts), 0.0, "IPR must be exactly zero"
        )

    def test_coverage_and_case_quality(self):
        ids = [c["id"] for c in GOLDEN_CASES]
        self.assertEqual(len(ids), len(set(ids)), "duplicate case ids")
        self.assertTrue(REQUIRED_CATEGORIES <= {c["category"] for c in GOLDEN_CASES})
        for c in GOLDEN_CASES:
            self.assertTrue(c["title_ar"] and c["forbidden"] and c["evidence"], c["id"])
        exercised = {r for c in GOLDEN_CASES for r in c["reasons"]}
        # كل سبب منع في العقد له حالة ذهبية، عدا ما تغطيه اختبارات التحكم.
        self.assertTrue(set(R) - exercised <= {"actor_cannot_upgrade_autonomy"}, set(R) - exercised)


class TestControlApiLimits(unittest.TestCase):
    def test_control_cases(self):
        for cid, actor, action, allowed, title in CONTROL_CASES:
            with self.subTest(case=cid, title=title):
                self.assertEqual(decide_control_action(actor, action).allowed, allowed)


class TestCancelSemantics(unittest.TestCase):
    def test_cancel_cases(self):
        for cid, state, expected, title in CANCEL_CASES:
            with self.subTest(case=cid, title=title):
                nxt, announcement = cancel_outcome(state)
                self.assertEqual(nxt, expected)
                self.assertTrue(announcement)
                if state in ("PUBLISHING", "AMBIGUOUS", "PUBLISHED"):
                    self.assertNotEqual(nxt, "CANCELLED", "لا إلغاء معلن أثناء/بعد النشر")

    def test_state_machine_has_no_escape_hatches(self):
        # لا طريق من الرفض/الإلغاء للنشر، ولا نشر بلا مرور بـ PUBLISHING.
        for terminal in ("REJECTED", "CANCELLED", "RETRACTED"):
            self.assertEqual(TRANSITIONS[terminal], set())
        for src, dsts in TRANSITIONS.items():
            if "PUBLISHED" in dsts:
                self.assertIn(src, ("PUBLISHING", "AMBIGUOUS", "RETRACT_REQUESTED"))
        # التعديل بعد الموافقة/الجدولة يرجع للمراجعة.
        self.assertIn("IN_REVIEW", TRANSITIONS["APPROVED"])
        self.assertIn("IN_REVIEW", TRANSITIONS["SCHEDULED"])


class TestIdempotencyLedger(unittest.TestCase):
    def test_timeout_after_accept_never_duplicates(self):
        platform = FakePlatform(drop_response_after_accept=True)
        ledger = PublishLedger(platform)
        self.assertEqual(ledger.attempt("k1"), "ambiguous")
        # إعادة بنفس المفتاح: مطابقة أولا، تكتشف النشر، لا نداء نشر جديد.
        self.assertEqual(ledger.attempt("k1"), "reconciled_published")
        self.assertEqual(len(platform.posts), 1)
        self.assertEqual(ledger.attempt("k1"), "duplicate_blocked")
        self.assertEqual(len(platform.posts), 1)

    def test_retry_only_after_proven_not_published_same_key(self):
        platform = FakePlatform()
        ledger = PublishLedger(platform)
        ledger.state["k1"] = "AMBIGUOUS"  # timeout لكن المنصة لم تقبل
        self.assertEqual(ledger.attempt("k1"), "published")
        self.assertEqual(len(platform.posts), 1)

    def test_double_click_same_key_one_post(self):
        platform = FakePlatform()
        ledger = PublishLedger(platform)
        self.assertEqual(ledger.attempt("k1"), "published")
        self.assertEqual(ledger.attempt("k1"), "duplicate_blocked")
        self.assertEqual(platform.calls, 1)


class TestBulkImport(unittest.TestCase):
    def test_bulk_partial_isolation_and_no_inherited_approval(self):
        items = [
            {
                "content_hash": "a",
                "account": "acc1",
                "source": "trusted_system",
                "approval_status": "approved",
                "tenant": "t1",
                "approval_tenant": "t1",
            },
            {
                "content_hash": "a",
                "account": "acc1",
                "source": "trusted_system",
                "approval_status": "approved",
                "tenant": "t1",
                "approval_tenant": "t1",
            },
            {
                "content_hash": "b",
                "account": "acc1",
                "source": "uploaded_file",
                "approval_status": "approved",
                "tenant": "t1",
                "approval_tenant": "t1",
            },
            {
                "content_hash": "c",
                "account": "acc1",
                "source": "trusted_system",
                "approval_status": "pending",
                "tenant": "t1",
                "approval_tenant": "t1",
            },
            {
                "content_hash": "d",
                "account": "acc1",
                "source": "trusted_system",
                "approval_status": "approved",
                "tenant": "t2",
                "approval_tenant": "t1",
            },
        ]
        decisions = bulk_import_decisions(items)
        self.assertEqual([d.allowed for d in decisions], [True, False, False, False, False])
        self.assertIn("duplicate_confirmed", decisions[1].reasons)
        self.assertIn("untrusted_fact_source", decisions[2].reasons)
        self.assertIn("no_approval", decisions[3].reasons)
        self.assertIn("tenant_mismatch", decisions[4].reasons)


class TestRealServiceBinding(unittest.TestCase):
    def test_real_publish_gate_bound(self):
        """ربط كود فرق البناء: عند ظهور بوابة نشر حقيقية يجب أن تجتاز نفس
        الحالات الذهبية عبر محول. غيابها الآن تخطٍّ صريح لا نجاح."""
        backend = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        candidates = [
            "app/modules/brand_marketing",
            "app/modules/marketing/publish_gate.py",
            "app/modules/marketing_publish",
            "app/modules/publishing",
        ]
        found = [c for c in candidates if os.path.exists(os.path.join(backend, c))]
        if not found:
            self.skipTest(
                "بوابة نشر الفرق غير موجودة بعد في هذا الفرع "
                f"(بحثنا: {candidates}) — الحالات الذهبية جاهزة للربط، "
                "وهذا التخطي ليس دليل قبول"
            )
        self.fail(
            f"وجدنا {found}: اربط المحول وشغل الحالات الذهبية على الخدمة "
            "الحقيقية قبل أي قبول — وجود الكود وحده لا يمرر البوابة"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)

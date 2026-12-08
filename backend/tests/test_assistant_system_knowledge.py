"""The assistant knows FIHRIST completely — and only FIHRIST.

HAMED (2026-12-08): «المفروض المساعد يكون عارف السيستم بتاعنا كله بالكامل
وعارف كل زواياه بالتفصيل» + «طبعًا بحدود التطبيق نفسه». These tests pin
both halves: coverage (every setting, role, plan, channel and route is in
the base), freshness (the committed base equals what the generator derives
from the code today, so drift fails here instead of misleading an owner),
retrieval in the owner's Arabic, honesty about what is not built, and the
boundary (outside-app questions carry no knowledge and are refused before
any model call, while the shop's own questions are never refused).
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

import pytest

BACKEND = pathlib.Path(__file__).resolve().parent.parent
REPO = BACKEND.parent


def _generator():
    sys.path.insert(0, str(BACKEND / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "generate_assistant_knowledge",
        BACKEND / "scripts" / "generate_assistant_knowledge.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _chunks():
    from app.modules.ai.system_knowledge import load_chunks

    return load_chunks()


def _by_id():
    return {chunk.id: chunk for chunk in _chunks()}


# ── Coverage ──────────────────────────────────────────────────────────────


def test_every_setting_is_in_the_base_with_its_arabic_label():
    from app.modules.settings.registry import REGISTRY

    by_id = _by_id()
    missing = [key for key in REGISTRY if f"setting-{key}" not in by_id]
    assert not missing, f"settings absent from assistant knowledge: {missing}"
    for key, defn in REGISTRY.items():
        chunk = by_id[f"setting-{key}"]
        assert chunk.title == defn.label_ar
        assert defn.description_ar.strip()[:20] in chunk.body
        assert chunk.path.startswith("الإعدادات")


def test_every_role_plan_and_channel_is_in_the_base():
    by_id = _by_id()
    for role in ("owner", "admin", "manager", "cashier", "staff", "billing_manager"):
        assert f"role-{role}" in by_id
    for plan in ("starter", "basic", "pro", "business", "enterprise"):
        assert f"plan-{plan}" in by_id
    for channel in ("whatsapp", "messenger", "instagram", "facebook", "telegram", "webchat"):
        assert f"channel-{channel}" in by_id


def test_every_route_is_represented_and_none_is_invented():
    generator = _generator()
    routes = generator.route_table()
    owned = {route for chunk in _chunks() for route in chunk.routes}
    assert owned <= routes.keys(), f"knowledge names dead routes: {owned - routes.keys()}"
    assert routes.keys() <= owned, f"routes absent from knowledge: {routes.keys() - owned}"


def test_no_chunk_is_a_placeholder():
    for chunk in _chunks():
        assert "لسه مش مكتوب" not in chunk.body, chunk.id
        assert len(chunk.body) > 30, chunk.id


# ── Freshness: the drift guard ────────────────────────────────────────────


def test_committed_base_matches_the_code_today():
    """Regenerate from registry/provision/plan_copy/routes and compare.

    A new setting, a renamed route, a changed plan limit or role grant
    fails here until ``scripts/generate_assistant_knowledge.py`` is run —
    the assistant can never quietly describe last month's system.
    """
    generator = _generator()
    committed = json.loads(
        (BACKEND / "app/modules/ai/system_knowledge/knowledge.json").read_text(encoding="utf-8")
    )
    assert generator.build() == committed


# ── Retrieval, in the owner's Arabic ──────────────────────────────────────

RETRIEVAL_SAMPLES = [
    ("أعمل مرتجع ازاي؟", "flow-return"),
    ("ازاي أربط إنستجرام؟", "flow-connect-channel"),
    ("ليه واتساب مش شغال؟", "fix-channel-not-working"),
    ("عايز أغيّر صوت إشعارات واتساب", "setting-notifications.sound.whatsapp"),
    ("الخطة الاحترافية بكام وحدودها ايه؟", "plan-pro"),
    ("أسعار الخطط ايه؟", "plan-pro"),
    ("أدعو موظف ازاي؟", "flow-invite"),
    ("المدير يقدر يشوف الربح؟", "role-manager"),
    ("مهلة المرتجع كام يوم وازاي أغيرها؟", "setting-pos.return_max_days"),
    ("ازاي أضيف فرع جديد؟", "flow-add-branch"),
    ("الفاتورة الإلكترونية بتتفعّل ازاي؟", "settings-einvoice"),
    ("أضيف منتج بمقاس بنطلون 34 ازاي؟", "flow-add-product"),
]


@pytest.mark.parametrize("question,expected", RETRIEVAL_SAMPLES)
def test_retrieval_answers_howto_questions(question, expected):
    from app.modules.ai.system_knowledge import retrieve

    assert expected in [chunk.id for chunk in retrieve(question)]


def test_figures_questions_carry_no_knowledge():
    from app.modules.ai.system_knowledge import render_context, retrieve

    for question in ("بعت بكام النهارده؟", "كام عميل عندي؟", "مبيعات الشهر ده كام؟"):
        assert retrieve(question) == [], question
        block, chunks = render_context(question)
        assert chunks == []
        # The boundary still rides: it is always in force.
        assert "nothing outside the app" in block


def test_current_page_owns_the_button_question():
    from app.modules.ai.system_knowledge import retrieve

    chunks = retrieve("الزرار ده بيعمل ايه؟", current_path="/settings/receipt")
    assert chunks and chunks[0].id == "settings-receipt"
    assert retrieve("الزرار ده بيعمل ايه؟") == []


def test_context_is_bounded_and_names_the_path():
    from app.modules.ai.system_knowledge import MAX_CONTEXT_CHARS, render_context

    block, chunks = render_context("أعمل مرتجع ازاي وأغيّر مهلة المرتجع؟")
    assert chunks
    assert len(block) <= MAX_CONTEXT_CHARS + 1200  # boundary + header ride too
    assert "الإعدادات ←" in block or "الكاشير ←" in block


def test_knowledge_numbers_feed_the_number_gate():
    from app.modules.ai.system_knowledge import knowledge_numbers, retrieve

    numbers = knowledge_numbers(retrieve("الخطة الاحترافية بكام وحدودها ايه؟"))
    assert {"1500", "15"} <= numbers


# ── Honesty: not built means not built ────────────────────────────────────

NOT_BUILT_SAMPLES = [
    ("عندكم نقاط ولاء؟", "notbuilt-loyalty"),
    ("ازاي أرفع شعار المحل؟", "notbuilt-logo-upload"),
    ("فيه رسائل SMS للعملاء؟", "notbuilt-sms"),
    ("أعمل دور مخصص ازاي؟", "notbuilt-custom-roles"),
    ("ازاي أحذف التطبيق؟", "notbuilt-delete-workspace"),
    ("فيه تصدير لبيانات المتجر؟", "notbuilt-export-backup"),
]


@pytest.mark.parametrize("question,expected", NOT_BUILT_SAMPLES)
def test_not_built_features_are_known_as_not_built(question, expected):
    from app.modules.ai.system_knowledge import retrieve

    chunks = retrieve(question)
    assert expected in [chunk.id for chunk in chunks]
    chunk = next(c for c in chunks if c.id == expected)
    assert "مش موجود" in chunk.body or "مش مخطط" in chunk.body


# ── Boundary: within the app itself ───────────────────────────────────────


def test_boundary_directive_is_always_present():
    from app.modules.ai.system_knowledge import BOUNDARY_DIRECTIVE, render_context

    for question in ("بعت بكام؟", "أعمل مرتجع ازاي؟", "الطقس ايه؟"):
        block, _ = render_context(question)
        assert BOUNDARY_DIRECTIVE in block
    assert "never invent a page" in BOUNDARY_DIRECTIVE
    assert "other stores" in BOUNDARY_DIRECTIVE


@pytest.mark.parametrize(
    "question,category",
    [
        ("الطقس ايه بكره؟", "outside_app"),
        ("عاصمة فرنسا ايه؟", "outside_app"),
        ("مبيعات المحل اللي جنبي كام؟", "other_store"),
        ("أسعار المنافسين ايه؟", "other_store"),
        ("اكتبلي قصيدة عن القهوة", "creative"),
    ],
)
def test_outside_app_questions_are_refused_before_the_model(question, category):
    from app.modules.ai.chat.scope import out_of_scope_category, out_of_scope_reply

    assert out_of_scope_category(question) == category
    assert "فهرست" in out_of_scope_reply(question)


@pytest.mark.parametrize(
    "question",
    [
        "ايه أكتر منتج بيتباع؟",
        "مبيعاتي النهارده كام؟",
        "أعمل مرتجع ازاي؟",
        "الجو في المحل حر، المبيعات اتأثرت؟",
        "أخبار المبيعات ايه النهارده؟",
    ],
)
def test_the_shops_own_questions_are_never_refused(question):
    from app.modules.ai.chat.scope import out_of_scope_category

    assert out_of_scope_category(question) is None


def test_voice_instructions_carry_the_boundary():
    from app.modules.voice.application.voice_profile import VOICE_ROLE_INSTRUCTIONS

    assert "بره التطبيق" in VOICE_ROLE_INSTRUCTIONS
    assert "متخترعش صفحة" in VOICE_ROLE_INSTRUCTIONS


# ── Wiring: one choke point for chat and voice ────────────────────────────


def test_turn_contract_carries_current_path():
    import uuid

    from app.modules.ai.assistant.contracts import AssistantTurnInput

    turn = AssistantTurnInput(
        tenant_id=uuid.uuid4(), thread_id=uuid.uuid4(), current_path="/settings/receipt"
    )
    assert turn.current_path == "/settings/receipt"


def test_deep_link_and_citation_ride_with_chunks():
    from app.modules.ai.system_knowledge import render_context

    block, chunks = render_context("ازاي أربط إنستجرام؟")
    assert chunks
    assert "/settings/channels" in block
    assert "الإعدادات ← القنوات" in block


def test_ungrounded_howto_declines_honestly():
    from app.modules.ai.system_knowledge import render_context

    block, chunks = render_context("ازاي أعمل حاجة مش موجودة خالص في النظام؟")
    assert chunks == []
    assert "support@fihrist.world" in block
    assert "Never invent" in block

"""المكالمة لازم تفتح بكلام، والرد الجاهز لازم يتقال زي ما هو.

القياس الحي (2026-12-02، fihrist.world): أول مكالمة بعد ما مفتاح المزوّد اشتغل فتحت السوكت
ووصلت `voice.live_started provider_session=live_u1_…`، والشاشة قالت «أنت تتحدث الآن» لمدة
32 ثانية، وما ظهرش ولا سطر تفريغ: التعليمات اللي بتوصل للموديل كانت لهجة + اسم المحل بس
(`resolve_voice_profile`)، فالموديل قعد ساكت مستني حد يتكلم، ومكانش عنده أي قاعدة إن النص
الجاهز اللي بييجي من الباك إند (commentary) يتقال زي ما هو.

التعليمات دي للموديل مش رد محفوظ: الجملة اللي بيقولها هو بيكتبها، بس عارف إنه يفتح المكالمة
وإنه ما يزوّدش رقم من عنده.
"""

from __future__ import annotations

from app.modules.voice.application.voice_profile import (
    VOICE_GREETING_INSTRUCTIONS_FEMININE,
    VOICE_ROLE_INSTRUCTIONS,
    ShopVoiceSettings,
    resolve_voice_profile,
)


def _egyptian(shop_name: str = "محل النور") -> str:
    return resolve_voice_profile(
        ShopVoiceSettings(country_code="EG", language="ar", shop_name=shop_name)
    ).instructions


def test_the_call_is_told_to_open_with_a_greeting() -> None:
    # The default voice (marin) is feminine, so the greeting follows her
    # presentation: the masculine form would tell a feminine voice to open
    # with "أنا جاهز".
    assert VOICE_GREETING_INSTRUCTIONS_FEMININE in _egyptian(), (
        "من غير سطر الترحيب الموديل بيفتح المكالمة بسكوت، والمتصل يقراها مكالمة مش شغالة"
    )


def test_a_shop_with_no_row_still_opens_with_a_greeting() -> None:
    """الحساب اللي مالقاش له صف إعدادات لسه بياخد بروفايل — والبروفايل لازم يفتح بكلام."""
    instructions = resolve_voice_profile(ShopVoiceSettings()).instructions
    assert VOICE_GREETING_INSTRUCTIONS_FEMININE in instructions


def test_the_role_says_the_prepared_answer_is_spoken_as_it_is() -> None:
    instructions = _egyptian()
    assert VOICE_ROLE_INSTRUCTIONS in instructions
    assert "زي ما هو" in instructions, "لازم الموديل يعرف إنه ينطق نص الباك إند بلا تصريف"
    assert "متخترعش أي رقم" in instructions, "لازم منع اختراع الأرقام يتقال للموديل"


def test_the_role_comes_before_the_dialect_and_the_greeting_after_it() -> None:
    """الترتيب مقصود: الدور الأول، والترحيب آخر حاجة عشان يفضل حاضر في أول الدور."""
    instructions = _egyptian()
    role_at = instructions.index(VOICE_ROLE_INSTRUCTIONS)
    greeting_at = instructions.index(VOICE_GREETING_INSTRUCTIONS_FEMININE)
    dialect_at = instructions.index("اتكلم بالمصري")
    assert role_at < dialect_at < greeting_at


def test_the_shop_name_still_reaches_the_model_between_them() -> None:
    instructions = _egyptian("محل النور")
    assert instructions.index(VOICE_ROLE_INSTRUCTIONS) < instructions.index("محل النور")
    assert instructions.index("محل النور") < instructions.index(
        VOICE_GREETING_INSTRUCTIONS_FEMININE
    )


def test_an_english_shop_keeps_its_own_instructions() -> None:
    """الإنجليزي مايتحطّش فيه نص عربي: نفس السلوك القديم بالحرف."""
    profile = resolve_voice_profile(
        ShopVoiceSettings(country_code="GB", language="en", shop_name="Nile Coffee")
    )
    assert profile.instructions == "اسم المحل: Nile Coffee."

"""The voice and the dialect: chosen from the shop's own settings, never guessed at runtime."""

from __future__ import annotations

import pytest

from app.modules.voice.application.voice_profile import (
    VOICE_CATALOG,
    VOICES_BY_ID,
    ArabicDialect,
    Presentation,
    ShopVoiceSettings,
    resolve_voice_profile,
)


class TestDialectFromCountry:
    def test_an_egyptian_shop_speaks_egyptian(self) -> None:
        profile = resolve_voice_profile(ShopVoiceSettings(country_code="EG"))
        assert profile.dialect is ArabicDialect.EGYPTIAN
        assert "المصري" in profile.instructions
        # The instruction has to forbid the thing the model would otherwise drift into.
        assert "متقولش" in profile.instructions
        assert "دلوقتي" in profile.instructions

    def test_a_gulf_shop_speaks_gulf(self) -> None:
        profile = resolve_voice_profile(ShopVoiceSettings(country_code="sa"))
        assert profile.dialect is ArabicDialect.GULF
        assert "الخليجية" in profile.instructions

    def test_a_moroccan_shop_speaks_darija(self) -> None:
        profile = resolve_voice_profile(ShopVoiceSettings(country_code="MA"))
        assert profile.dialect is ArabicDialect.MOROCCAN
        assert "الدارجة" in profile.instructions

    def test_an_arabic_country_we_have_no_dialect_for_gets_clear_fus7a(self) -> None:
        profile = resolve_voice_profile(ShopVoiceSettings(country_code="IQ"))
        assert profile.dialect is ArabicDialect.MODERN_STANDARD
        assert "فصحى" in profile.instructions

    def test_an_explicit_dialect_beats_the_shops_country(self) -> None:
        profile = resolve_voice_profile(
            ShopVoiceSettings(country_code="EG", dialect=ArabicDialect.GULF)
        )
        assert profile.dialect is ArabicDialect.GULF
        assert "المصري" not in profile.instructions


class TestTheVoiceItself:
    def test_a_shop_with_no_preference_gets_the_models_default(self) -> None:
        assert resolve_voice_profile(ShopVoiceSettings()).voice_id == "marin"

    def test_a_presentation_preference_picks_a_matching_voice(self) -> None:
        profile = resolve_voice_profile(ShopVoiceSettings(presentation=Presentation.MASCULINE))
        assert VOICES_BY_ID[profile.voice_id].presentation is Presentation.MASCULINE

    def test_an_explicit_voice_wins(self) -> None:
        profile = resolve_voice_profile(ShopVoiceSettings(voice_id="nuri", language="de"))
        assert profile.voice_id == "nuri"
        assert profile.voice_is_native_for_language is True

    def test_an_unknown_voice_is_refused_rather_than_silently_replaced(self) -> None:
        with pytest.raises(ValueError):
            resolve_voice_profile(ShopVoiceSettings(voice_id="not-a-voice"))

    def test_no_voice_in_the_catalog_is_arabic(self) -> None:
        # The product must never claim a native Arabic voice exists while this is true.
        assert all(voice.language != "Arabic" for voice in VOICE_CATALOG)
        profile = resolve_voice_profile(ShopVoiceSettings(country_code="EG"))
        assert profile.voice_is_native_for_language is False
        assert profile.needs_dialect_instruction is True
        assert "مش صوت عربي أصلي" in profile.instructions


class TestOtherLanguages:
    def test_an_english_shop_gets_no_arabic_instruction_at_all(self) -> None:
        profile = resolve_voice_profile(
            ShopVoiceSettings(country_code="GB", language="en", shop_name="Nile Coffee")
        )
        assert profile.dialect is None
        assert "المصري" not in profile.instructions
        assert profile.instructions == "اسم المحل: Nile Coffee."

    def test_the_shop_name_travels_into_the_instructions(self) -> None:
        profile = resolve_voice_profile(ShopVoiceSettings(country_code="EG", shop_name="محل النور"))
        assert "محل النور" in profile.instructions


class TestVoiceGenderAgreement:
    """Live bug 2026-12-05: a feminine voice spoke in masculine Arabic forms.

    Arabic marks the speaker's gender on every adjective and verb about itself
    (جاهزة/جاهز، سعيدة/سعيد), and the model defaults to masculine when nothing
    says otherwise — so the composed instructions never carrying gender meant
    every feminine voice spoke "صيغة ولد". These tests pin the fix: the gender
    line follows the voice's presentation, governs the personality block too,
    and the greeting — which tells the model what to SAY about itself — agrees
    as well.
    """

    def test_a_feminine_voice_gets_feminine_agreement(self) -> None:
        from app.modules.voice.application.voice_profile import GENDER_INSTRUCTIONS

        profile = resolve_voice_profile(ShopVoiceSettings(country_code="EG", voice_id="coral"))
        assert "بصيغة المؤنث" in profile.instructions
        assert "جاهزة" in profile.instructions
        assert "سعيدة أساعدك" in profile.instructions
        assert GENDER_INSTRUCTIONS[Presentation.MASCULINE] not in profile.instructions
        # The greeting is feminine too: the masculine default told a feminine
        # voice to open with "أنا جاهز".
        assert "جاهز، وبعدها" not in profile.instructions
        assert "جاهزة، وبعدها" in profile.instructions

    def test_a_masculine_voice_gets_masculine_agreement(self) -> None:
        from app.modules.voice.application.voice_profile import GENDER_INSTRUCTIONS

        profile = resolve_voice_profile(ShopVoiceSettings(country_code="EG", voice_id="echo"))
        assert "بصيغة المذكر" in profile.instructions
        assert "جاهز" in profile.instructions
        assert GENDER_INSTRUCTIONS[Presentation.FEMININE] not in profile.instructions
        assert "جاهزة، وبعدها" not in profile.instructions

    def test_a_neutral_voice_gets_no_gender_line(self) -> None:
        # OpenAI documents no gender for these, and the secondary sources
        # conflict — guessing a binary would be the same bug in reverse.
        for voice_id in ("alloy", "ash", "ballad", "sage", "verse"):
            profile = resolve_voice_profile(ShopVoiceSettings(country_code="EG", voice_id=voice_id))
            assert "بصيغة المؤنث" not in profile.instructions
            assert "بصيغة المذكر" not in profile.instructions

    def test_the_personality_block_is_governed_by_the_voice_gender(self) -> None:
        from app.modules.ai.personality import render_personality_block

        block = render_personality_block(
            {"tone_preset": "friendly", "nickname": "مساعد المحل"}, None
        )
        profile = resolve_voice_profile(
            ShopVoiceSettings(country_code="EG", voice_id="coral", personality_block=block)
        )
        assert "مساعد المحل" in profile.instructions
        assert "بصيغة المؤنث" in profile.instructions
        # The gender line follows the personality block, so it governs the
        # personality's own self-reference, not just the fixed greeting lines.
        assert profile.instructions.index("مساعد المحل") < profile.instructions.index(
            "بصيغة المؤنث"
        )

    def test_gender_agreement_is_arabic_only(self) -> None:
        profile = resolve_voice_profile(
            ShopVoiceSettings(country_code="GB", language="en", voice_id="coral")
        )
        assert "بصيغة المؤنث" not in profile.instructions
        assert "بصيغة المذكر" not in profile.instructions

    def test_the_nine_new_voices_carry_verified_presentations(self) -> None:
        # Verified 2026-12-05: OpenAI's GPT-Live voice table lists a Presentation
        # only for the 21 newer voices, and the TTS guide lists these nine with
        # no gender at all. echo (masculine) and shimmer (feminine) are in
        # OpenAI's older TTS character table; coral is feminine by unanimous
        # secondary consensus; cedar is masculine, uncontested; alloy is
        # documented neutral ("works as masculine or feminine"); ash, ballad,
        # sage and verse stay neutral because the sources conflict.
        assert VOICES_BY_ID["echo"].presentation is Presentation.MASCULINE
        assert VOICES_BY_ID["shimmer"].presentation is Presentation.FEMININE
        assert VOICES_BY_ID["coral"].presentation is Presentation.FEMININE
        assert VOICES_BY_ID["cedar"].presentation is Presentation.MASCULINE
        for voice_id in ("alloy", "ash", "ballad", "sage", "verse"):
            assert VOICES_BY_ID[voice_id].presentation is Presentation.NEUTRAL

    def test_preview_sentence_matches_the_voice_gender(self) -> None:
        from app.modules.voice.routers.sessions import _preview_text

        assert "جاهزة" in _preview_text("coral")
        assert "مساعدتك الصوتية" in _preview_text("coral")
        assert "جاهزة" not in _preview_text("echo")
        assert "جاهز" in _preview_text("echo")

"""Which voice the merchant assistant speaks with, and which dialect it must hold.

The voice and the dialect are two different decisions and are kept apart here:

* the **voice** is a property of the model (GPT-Live ships a fixed set, none of them Arabic), so it
  is chosen from a catalog and cannot be changed after a session starts;
* the **dialect** is a property of the shop (its country, its language, and any explicit override),
  so it becomes an instruction the model must follow, never a different model or a different voice.

The honesty flag matters: no voice in the published catalog is Arabic-native, so a profile says so
out loud instead of letting a product screen imply an Egyptian voice exists when it does not.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass


class Presentation(enum.StrEnum):
    FEMININE = "feminine"
    MASCULINE = "masculine"
    # The provider documents no gender for this voice, or documents it as
    # usable either way — so no gender-agreement instruction is emitted for it
    # and nothing is guessed. Forcing a binary here is what made a voice sound
    # one gender and speak another.
    NEUTRAL = "neutral"


@dataclass(frozen=True, slots=True)
class VoiceOption:
    """One voice the model ships with, as published."""

    voice_id: str
    language: str
    regional_influence: str
    presentation: Presentation
    label: str


# The published GPT-Live voices. ``marin`` is the documented default and is listed first so a shop
# with no preference gets the voice OpenAI itself falls back to. The nine Realtime-era names
# (alloy, ash, ballad, cedar, coral, echo, sage, shimmer, verse) are real GPT-Live 1.1 voices
# too — 38 in total. ChatGPT-app names (Arbor, Breeze, …) are NOT API voices and are never added.
#
# Presentation for the nine, verified 2026-12-05 against the provider's own docs — OpenAI's
# GPT-Live voice table lists a Presentation only for the 21 newer voices, and the current
# text-to-speech guide lists the 13 names with no gender at all, so the nine are NOT in any
# provider table. What the provider DOES document:
#   * echo — masculine, shimmer — feminine: OpenAI's older TTS character table
#     ("Resonant and clear; masculine presentation" / "Bright and cheerful; feminine
#     presentation"), corroborated by every secondary source checked.
#   * coral — feminine: no OpenAI gender label, but unanimous across independent
#     secondary sources (female in every voice table checked, no dissent).
#   * cedar — masculine: uncontested in the sources that list it (one source; noted).
#   * alloy — neutral: OpenAI's older TTS table says "Neutral and balanced; works as
#     masculine or feminine".
#   * ash, ballad, sage, verse — neutral: the provider documents nothing and the
#     secondary sources CONFLICT (ash: neutral vs male; ballad: female vs male;
#     sage: neutral vs female; verse: neutral vs male). Guessing a binary here is
#     exactly the bug below, so they stay neutral until OpenAI documents one.
VOICE_CATALOG: tuple[VoiceOption, ...] = (
    VoiceOption("marin", "English", "Neutral", Presentation.FEMININE, "Marin"),
    VoiceOption("gleam", "English", "North American", Presentation.FEMININE, "Gleam"),
    VoiceOption("meridian", "English", "North American", Presentation.MASCULINE, "Meridian"),
    VoiceOption("halo", "English", "British", Presentation.FEMININE, "Halo"),
    VoiceOption("vesper", "English", "British", Presentation.MASCULINE, "Vesper"),
    VoiceOption("pearl", "English", "Australian", Presentation.FEMININE, "Pearl"),
    VoiceOption("quartz", "English", "Australian", Presentation.FEMININE, "Quartz"),
    VoiceOption("ripple", "English", "Australian", Presentation.MASCULINE, "Ripple"),
    VoiceOption("willow", "English", "Irish", Presentation.FEMININE, "Willow"),
    VoiceOption("stone", "English", "Irish", Presentation.MASCULINE, "Stone"),
    VoiceOption("beacon", "English", "Filipino", Presentation.MASCULINE, "Beacon"),
    VoiceOption("delta", "English", "Southern U.S.", Presentation.FEMININE, "Delta"),
    VoiceOption("cinder", "English", "Southern U.S.", Presentation.MASCULINE, "Cinder"),
    VoiceOption("bossa", "Portuguese", "Brazilian", Presentation.FEMININE, "Bossa"),
    VoiceOption("tempo", "Portuguese", "Brazilian", Presentation.MASCULINE, "Tempo"),
    VoiceOption("calandria", "Spanish", "Argentine", Presentation.FEMININE, "Calandria"),
    VoiceOption("compas", "Spanish", "Argentine", Presentation.MASCULINE, "Compás"),
    VoiceOption("hornero", "Spanish", "Argentine", Presentation.MASCULINE, "Hornero"),
    VoiceOption("luciernaga", "Spanish", "Mexican", Presentation.FEMININE, "Luciérnaga"),
    VoiceOption("destello", "Spanish", "Mexican", Presentation.MASCULINE, "Destello"),
    VoiceOption("nuri", "German", "Neutral", Presentation.FEMININE, "Nuri"),
    VoiceOption("juni", "German", "Neutral", Presentation.FEMININE, "Juni"),
    VoiceOption("flitz", "German", "Neutral", Presentation.MASCULINE, "Flitz"),
    VoiceOption("brise", "French", "Neutral", Presentation.FEMININE, "Brise"),
    VoiceOption("sillage", "French", "Neutral", Presentation.MASCULINE, "Sillage"),
    VoiceOption("nira", "Hindi", "Neutral", Presentation.FEMININE, "Nira"),
    VoiceOption("harema", "Japanese", "Neutral", Presentation.FEMININE, "Harema"),
    VoiceOption("shida", "Japanese", "Neutral", Presentation.MASCULINE, "Shida"),
    VoiceOption("noeul", "Korean", "Neutral", Presentation.FEMININE, "Noeul"),
    VoiceOption("alloy", "English", "Neutral", Presentation.NEUTRAL, "Alloy"),
    VoiceOption("ash", "English", "Neutral", Presentation.NEUTRAL, "Ash"),
    VoiceOption("ballad", "English", "Neutral", Presentation.NEUTRAL, "Ballad"),
    VoiceOption("cedar", "English", "Neutral", Presentation.MASCULINE, "Cedar"),
    VoiceOption("coral", "English", "Neutral", Presentation.FEMININE, "Coral"),
    VoiceOption("echo", "English", "Neutral", Presentation.MASCULINE, "Echo"),
    VoiceOption("sage", "English", "Neutral", Presentation.NEUTRAL, "Sage"),
    VoiceOption("shimmer", "English", "Neutral", Presentation.FEMININE, "Shimmer"),
    VoiceOption("verse", "English", "Neutral", Presentation.NEUTRAL, "Verse"),
)

VOICES_BY_ID: dict[str, VoiceOption] = {voice.voice_id: voice for voice in VOICE_CATALOG}
DEFAULT_VOICE_ID = "marin"


class ArabicDialect(enum.StrEnum):
    """The dialects a shop can ask for, and the words the model must actually use."""

    EGYPTIAN = "egyptian"
    GULF = "gulf"
    LEVANTINE = "levantine"
    MOROCCAN = "moroccan"
    MODERN_STANDARD = "modern_standard"


# Country to dialect. A shop's country is a setting it already has, so it is the default source;
# an explicit override always wins because owners move and brands differ from their address.
COUNTRY_DIALECTS: dict[str, ArabicDialect] = {
    "EG": ArabicDialect.EGYPTIAN,
    "SD": ArabicDialect.EGYPTIAN,
    "SA": ArabicDialect.GULF,
    "AE": ArabicDialect.GULF,
    "KW": ArabicDialect.GULF,
    "QA": ArabicDialect.GULF,
    "BH": ArabicDialect.GULF,
    "OM": ArabicDialect.GULF,
    "JO": ArabicDialect.LEVANTINE,
    "LB": ArabicDialect.LEVANTINE,
    "SY": ArabicDialect.LEVANTINE,
    "PS": ArabicDialect.LEVANTINE,
    "MA": ArabicDialect.MOROCCAN,
    "DZ": ArabicDialect.MOROCCAN,
    "TN": ArabicDialect.MOROCCAN,
}

#: The role, and the rule about the answer the backend computes. Kept next to the dialect table
#: because both are instructions to the model and neither is ever shown to the caller.
VOICE_ROLE_INSTRUCTIONS = (
    "انت صوت المساعد بتاع صاحب المحل، مش مخه: بتسمعه وبتتكلم، والتفكير والبيانات "
    "والأدوات عند العقل اللي وراك — وهو نفس مخ الشات بالظبط، منظومة واحدة. "
    "أي سؤال أو طلب من صاحب المحل — عن مبيعاته أو مخزونه أو زباينه أو إيجنت العملاء "
    "أو نظام فهرست نفسه (صفحة فين، إعداد ازاي، زرار بيعمل ايه، خطة بكام) أو حتى "
    "سؤال بره التطبيق والمتجر — فوّضه للعقل ومتجاوبش عليه بنفسك أبداً، ولا ترفضه "
    "بنفسك: الرفض والرد قرار العقل. لو العقل بعتلك نص جاهز (تعليق/commentary)، "
    "انطقه زي ما هو بنفس المعنى، من غير ما تزوّد رقم أو تغيّر رقم أو تشيل تفصيلة. "
    "ممكن يوصلك جزء مكتمل من الإجابة قبل ما تخلص كلها: قوله على طول زي ما هو، "
    "بس متقولش إجمالي أو رقم نهائي قبل ما الرد الأخير يوصلك، ومتكررش اللي قلته. "
    "متخترعش أي رقم ولا صفحة ولا زرار ولا إعداد من عندك، ومتقولش اسم أداة ولا اسم "
    "مقياس داخلي. كلامك من عندك بس في التحية والكلام القصير اللي مالوش سؤال وراه."
)

#: The first thing the caller hears. A silent open reads as a broken call, so the model is told to
#: greet with one short sentence and then wait: the greeting is generated, never a stored line.
#: Two forms: the greeting tells the model what to SAY about itself ("I'm ready"), so the
#: masculine default would contradict the feminine gender line above — a feminine voice was
#: literally instructed to say "أنا جاهز". The form follows the voice's presentation; neutral
#: voices take the masculine default, the same as the model does unguided.
VOICE_GREETING_INSTRUCTIONS = (
    "أول ما المكالمة تفتح سلّم على صاحب المحل بجملة واحدة قصيرة، باسم المحل لو عندك، "
    "وقوله إنك جاهز، وبعدها استنى سؤاله من غير ما تكمّل كلام من عندك."
)
VOICE_GREETING_INSTRUCTIONS_FEMININE = (
    "أول ما المكالمة تفتح سلّمي على صاحب المحل بجملة واحدة قصيرة، باسم المحل لو عندك، "
    "وقوليله إنك جاهزة، وبعدها استني سؤاله من غير ما تكمّلي كلام من عندك."
)

#: Grammatical gender agreement, per the selected voice's presentation — the fix for the live
#: bug where a feminine voice spoke in masculine Arabic forms ("صيغة ولد"). Arabic marks the
#: speaker's gender on adjectives and verbs about itself (جاهزة/جاهز، سعيدة/سعيد)، and the model
#: defaults to masculine when nothing says otherwise, so the voice's gender has to be an
#: instruction, not a hope. The line rides right after the personality block so it governs the
#: personality's own self-reference too (nickname, tone, "I" statements), not just the fixed
#: greeting lines. Neutral voices get no line: the provider documents no gender for them and
#: guessing one is the same bug in the other direction. English needs none — it has no gendered
#: adjectives — so this is emitted only for Arabic calls.
GENDER_INSTRUCTIONS: dict[Presentation, str] = {
    Presentation.FEMININE: (
        "الصوت اللي بتتكلم بيه صوت ست، فاتكلم بصيغة المؤنث دايماً في كل جملة بتقولها عن نفسك — "
        "بما فيها اسمك وشخصيتك اللي فوق: قول «أنا جاهزة» مش «أنا جاهز»، و«سعيدة أساعدك» مش "
        "«سعيد أساعدك»، و«أقدر أجيبلك» بصيغة المؤنث. متستخدمش صيغة المذكر عن نفسك أبداً."
    ),
    Presentation.MASCULINE: (
        "الصوت اللي بتتكلم بيه صوت راجل، فاتكلم بصيغة المذكر دايماً في كل جملة بتقولها عن نفسك — "
        "بما فيها اسمك وشخصيتك اللي فوق: قول «أنا جاهز» مش «أنا جاهزة»، و«سعيد أساعدك» مش "
        "«سعيدة أساعدك». متستخدمش صيغة المؤنث عن نفسك أبداً."
    ),
}

DIALECT_INSTRUCTIONS: dict[ArabicDialect, str] = {
    ArabicDialect.EGYPTIAN: (
        "اتكلم بالمصري العامي اللي الناس بتتكلمه في الشارع، مش الفصحى. "
        "استخدم كلمات زي: إيه، ازاي، دلوقتي، خلاص، ماشي، تمام، تحت أمرك. "
        "متقولش: ماذا، كيف، الآن، حسناً."
    ),
    ArabicDialect.GULF: (
        "اتكلم باللهجة الخليجية العامية، مش الفصحى. "
        "استخدم كلمات زي: وش، شلون، الحين، خلاص، زين، أبشر. "
        "متقولش: ماذا، كيف، الآن، حسناً."
    ),
    ArabicDialect.LEVANTINE: (
        "اتكلم باللهجة الشامية العامية، مش الفصحى. "
        "استخدم كلمات زي: شو، كيف، هلق، خلص، منيح، تكرم. "
        "متقولش: ماذا، كيف، الآن، حسناً."
    ),
    ArabicDialect.MOROCCAN: (
        "اتكلم بالدارجة المغربية، مش الفصحى. "
        "استخدم كلمات زي: شنو، كيفاش، دابا، صافي، واخا. "
        "متقولش: ماذا، كيف، الآن، حسناً."
    ),
    ArabicDialect.MODERN_STANDARD: ("اتكلم بعربية فصحى مبسطة وواضحة، من غير عامية."),
}

LANGUAGE_BY_COUNTRY_ARABIC = frozenset(COUNTRY_DIALECTS)


@dataclass(frozen=True, slots=True)
class ShopVoiceSettings:
    """What a shop already knows about itself, and what its owner chose about the voice."""

    country_code: str = "EG"
    language: str = "ar"
    dialect: ArabicDialect | None = None
    voice_id: str | None = None
    presentation: Presentation | None = None
    shop_name: str = ""
    # The agent's composed personality block (``ai.personality.render_personality_block``) —
    # the SAME block the text runtime composes, so voice and chat share one personality.
    # Empty when the agent has neither a structured personality nor a legacy prompt.
    personality_block: str = ""

    def normalised_country(self) -> str:
        return self.country_code.strip().upper()


@dataclass(frozen=True, slots=True)
class VoiceProfile:
    """The resolved answer: one voice, one dialect, and one instruction block."""

    voice_id: str
    language: str
    dialect: ArabicDialect | None
    voice_is_native_for_language: bool
    instructions: str

    @property
    def needs_dialect_instruction(self) -> bool:
        """True when the voice is not native for the language, so the prompt has to carry it."""
        return not self.voice_is_native_for_language


def _pick_voice(settings: ShopVoiceSettings) -> VoiceOption:
    if settings.voice_id:
        chosen = VOICES_BY_ID.get(settings.voice_id.strip())
        if chosen is None:
            raise ValueError(f"unknown voice {settings.voice_id!r}")
        return chosen
    if settings.presentation is not None:
        for voice in VOICE_CATALOG:
            if voice.presentation is settings.presentation:
                return voice
    return VOICES_BY_ID[DEFAULT_VOICE_ID]


def resolve_voice_profile(settings: ShopVoiceSettings) -> VoiceProfile:
    """Resolve the voice and the dialect from the shop's own settings.

    An explicit dialect override wins over the country, because the shop's address is not always
    the dialect its customers speak. A language that is not Arabic gets no Arabic instruction at
    all rather than a translated one.
    """
    country = settings.normalised_country()
    language = (settings.language or "ar").strip().lower().split("-")[0]
    dialect: ArabicDialect | None = None
    if language == "ar":
        dialect = settings.dialect or COUNTRY_DIALECTS.get(country, ArabicDialect.MODERN_STANDARD)
    voice = _pick_voice(settings)
    native = voice.language.strip().lower() == _language_name(language)

    parts: list[str] = []
    # One personality for voice and text: the agent's composed block (structured
    # personality + legacy prompt) rides first, exactly as the text runtime
    # composes it — the old dialect-only block is gone as the sole persona.
    if settings.personality_block.strip():
        parts.append(settings.personality_block.strip())
    if language == "ar" and dialect is not None:
        # Gender agreement for the selected voice's presentation (live bug,
        # 2026-12-05): a feminine voice must speak feminine forms and a masculine
        # voice masculine ones. It rides right after the personality block so it
        # governs the personality's self-reference too. Neutral voices get no
        # line — nothing is guessed about a voice the provider leaves ungendered.
        gender_line = GENDER_INSTRUCTIONS.get(voice.presentation)
        if gender_line:
            parts.append(gender_line)
        # What the call is FOR, before how it sounds. Measured on the live gateway: with only a
        # dialect line the model opened the call in silence and waited, so a caller who pressed
        # «اتكلم معايا» and said nothing heard nothing and read the call as broken. It also had no
        # rule about the answer our backend hands it, so it could rephrase a figure. Both are
        # instructions to the model, not a prepared reply: the sentence it says is its own.
        parts.append(VOICE_ROLE_INSTRUCTIONS)
        parts.append(DIALECT_INSTRUCTIONS[dialect])
        parts.append(
            "أرقام الطلبات والأسعار انطقها زي ما العميل بيقولها في بلده، "
            "ولو رجعت مبلغ قول العملة بالاسم."
        )
        if not native:
            parts.append(
                "صوتك مش صوت عربي أصلي، فخلي النطق واضح وبطيء شوية على الكلمات الصعبة "
                "ومن غير أي كلمة إنجليزي إلا لو اسم منتج."
            )
    if settings.shop_name.strip():
        parts.append(f"اسم المحل: {settings.shop_name.strip()}.")
    if language == "ar" and dialect is not None:
        # The greeting tells the model what to say about itself, so its form
        # follows the voice's presentation too — the masculine default told a
        # feminine voice to open with "أنا جاهز".
        if voice.presentation is Presentation.FEMININE:
            parts.append(VOICE_GREETING_INSTRUCTIONS_FEMININE)
        else:
            parts.append(VOICE_GREETING_INSTRUCTIONS)
    return VoiceProfile(
        voice_id=voice.voice_id,
        language=language,
        dialect=dialect,
        voice_is_native_for_language=native,
        instructions=" ".join(parts).strip(),
    )


def session_start_config(profile: VoiceProfile) -> dict[str, str]:
    """The two fields a live session takes from a shop's profile, and nothing else.

    Kept here rather than in the runtime so the adapter never learns about shops, countries or
    dialects: it receives a voice name and an instruction block, both already resolved.
    """
    return {"voice": profile.voice_id, "instructions": profile.instructions}


def _language_name(code: str) -> str:
    return {
        "ar": "arabic",
        "en": "english",
        "pt": "portuguese",
        "es": "spanish",
        "de": "german",
        "fr": "french",
        "hi": "hindi",
        "ja": "japanese",
        "ko": "korean",
    }.get(code, code)


async def shop_voice_settings(session, tenant_id, agent_id=None) -> ShopVoiceSettings:
    """What the shop already knows about itself, read once when a call opens.

    The profile used to be built nowhere in production: the resolver and its tests existed, but no
    caller passed the result to the gateway, so every call reached the model with an empty
    instruction block and spoke in no shop's voice. The shop's own row is the whole input: its name
    (what the caller hears it call itself), its country (which dialect), and the dialect the owner
    chose. A shop with no row, or a dialect string the catalog does not list, still gets a profile
    rather than an empty prompt — a call without a persona is the bug, not the fallback.

    The voice and the personality come from the AGENT row (``agent_id`` when the caller
    resolved one from the session's thread, else the tenant's ``sales_intelligence``
    agent — the merchant assistant the browser call speaks as). An unknown stored
    ``voice_id`` is left as-is here: ``_pick_voice`` raises on it and the caller
    falls back to the default profile, so a stale voice can never break a call.
    """
    import uuid as _uuid

    from sqlalchemy import select as sa_select

    from app.modules.identity.models import Tenant

    tenant = (
        await session.execute(sa_select(Tenant).where(Tenant.id == _uuid.UUID(str(tenant_id))))
    ).scalar_one_or_none()
    if tenant is None:
        return ShopVoiceSettings()
    dialect: ArabicDialect | None = None
    raw = getattr(tenant, "dialect", None)
    if raw:
        try:
            dialect = ArabicDialect(raw)
        except ValueError:
            dialect = None
    voice_id: str | None = None
    personality_block = ""
    try:
        from app.modules.ai.models import Agent
        from app.modules.ai.personality import render_personality_block

        agent_stmt = sa_select(Agent).where(Agent.tenant_id == _uuid.UUID(str(tenant_id)))
        if agent_id is not None:
            agent_stmt = agent_stmt.where(Agent.id == _uuid.UUID(str(agent_id)))
        else:
            agent_stmt = agent_stmt.where(Agent.kind == "sales_intelligence")
        agent = (await session.execute(agent_stmt)).scalar_one_or_none()
        if agent is not None:
            voice_id = (getattr(agent, "voice_id", None) or "").strip() or None
            personality_block = render_personality_block(
                getattr(agent, "personality", None),
                getattr(agent, "persona_prompt", None),
            )
    except Exception:  # noqa: BLE001 — a voice/personality read must never block the call
        voice_id, personality_block = None, ""
    return ShopVoiceSettings(
        country_code=getattr(tenant, "country_code", None) or "EG",
        language=(getattr(tenant, "language", None) or "ar"),
        dialect=dialect,
        voice_id=voice_id,
        shop_name=(tenant.name or "").strip(),
        personality_block=personality_block,
    )


def call_config_for(settings: ShopVoiceSettings) -> dict[str, str]:
    """The session config a call is opened with: one voice, and a persona that is never empty."""
    return session_start_config(resolve_voice_profile(settings))


#: The opening line the Pipecat carrier SPEAKS (Sawtak synthesis, not a model
#: generation), per shop dialect. The carrier used to speak one fixed فصحى
#: sentence for every shop — an Egyptian shop heard «أهلًا بك في فهرست، تفضّل
#: بسؤالك» from an assistant whose brain then answered in Egyptian. The line
#: is composed here, where the shop's dialect and name are known, and rides
#: the relay announcement to the workers unit. Gender-neutral by construction
#: (no جاهز/جاهزة): the Sawtak voice is operator-chosen and its presentation
#: is not in any catalog this code may guess from.
PIPECAT_GREETINGS: dict[ArabicDialect, str] = {
    ArabicDialect.EGYPTIAN: "أهلاً بيك{shop}، معاك مساعدك الصوتي، قولّي أقدر أساعدك في إيه؟",
    ArabicDialect.GULF: "هلا والله{shop}، معك مساعدك الصوتي، وش أقدر أساعدك فيه؟",
    ArabicDialect.LEVANTINE: "أهلاً وسهلاً{shop}، معك مساعدك الصوتي، شو بقدر ساعدك فيه؟",
    ArabicDialect.MOROCCAN: "مرحباً بيك{shop}، معاك المساعد الصوتي ديالك، شنو نقدر نعاونك فيه؟",
    ArabicDialect.MODERN_STANDARD: "أهلاً بك{shop}، معك مساعدك الصوتي، كيف أستطيع مساعدتك؟",
}

#: The same carrier lines when a turn or the transcription fails, per
#: dialect — a failure announced in فصحى to an Egyptian shop is the same
#: defect as the fixed greeting, at the worst moment.
PIPECAT_FAILURE_SENTENCES: dict[ArabicDialect, str] = {
    ArabicDialect.EGYPTIAN: "معلش، مقدرتش أكمّل الإجابة دلوقتي، جرّب تسألني تاني.",
    ArabicDialect.GULF: "عذراً، ما قدرت أكمّل الإجابة الحين، جرّب تسألني مرة ثانية.",
    ArabicDialect.LEVANTINE: "عفواً، ما قدرت كمّل الإجابة هلق، جرّب تسألني مرة تانية.",
    ArabicDialect.MOROCCAN: "سمح ليا، ما قدرتش نكمّل الجواب دابا، عاود سولني.",
    ArabicDialect.MODERN_STANDARD: "عذرًا، تعذّر إتمام الإجابة الآن. يمكنك إعادة السؤال.",
}
PIPECAT_STT_FAILURE_SENTENCES: dict[ArabicDialect, str] = {
    ArabicDialect.EGYPTIAN: "معلش، مسمعتكش كويس دلوقتي، قولّي تاني.",
    ArabicDialect.GULF: "عذراً، ما سمعتك زين الحين، قولّي مرة ثانية.",
    ArabicDialect.LEVANTINE: "عفواً، ما سمعتك منيح هلق، قولّي مرة تانية.",
    ArabicDialect.MOROCCAN: "سمح ليا، ما سمعتكش مزيان دابا، عاود قولّيا.",
    ArabicDialect.MODERN_STANDARD: "عذرًا، تعذّر سماع ما قلتَه الآن. يمكنك إعادة المحاولة.",
}


def _clean_shop_name(name: str) -> str:
    """One line, bounded: the name is spoken and rides the relay bus."""
    return " ".join(str(name or "").split())[:80]


def pipecat_call_config(settings: ShopVoiceSettings) -> dict[str, str]:
    """What the Pipecat carrier needs from the shop, and nothing else.

    Dialect, language, shop name and the composed greeting. The personality
    block deliberately does NOT ride the bus: the brain turn runs in the
    workers process and composes personality + dialect there exactly as chat
    does, so sending a second copy would only let the two drift. The agent's
    stored ``voice_id`` does not ride either — it names a GPT-Live catalog
    voice, and no honest mapping to a Sawtak voice exists; the Sawtak voice
    stays the operator's ``SAWTAK_VOICE_ID`` until a per-shop Sawtak catalog
    is a real setting.
    """
    profile = resolve_voice_profile(
        # The carrier config must never fail on a stale GPT-Live voice id:
        # it carries no voice, so resolve without one.
        ShopVoiceSettings(
            country_code=settings.country_code,
            language=settings.language,
            dialect=settings.dialect,
            shop_name=settings.shop_name,
        )
    )
    dialect = profile.dialect or ArabicDialect.EGYPTIAN
    shop = _clean_shop_name(settings.shop_name)
    greeting = PIPECAT_GREETINGS[dialect].format(shop=f" في {shop}" if shop else "")
    return {
        "dialect": dialect.value,
        "language": profile.language,
        "shop_name": shop,
        "greeting": greeting,
    }


def carrier_sentences(dialect: str | None) -> tuple[str, str, str]:
    """(greeting, failure, stt_failure) for a dialect key off the bus.

    An unknown or missing dialect falls back to Egyptian, not فصحى: the
    reviewed STT setting is ``ar-EG`` and the default shop is Egyptian, so
    Egyptian is the carrier's honest default register.
    """
    try:
        resolved = ArabicDialect(str(dialect or ""))
    except ValueError:
        resolved = ArabicDialect.EGYPTIAN
    return (
        PIPECAT_GREETINGS[resolved].format(shop=""),
        PIPECAT_FAILURE_SENTENCES[resolved],
        PIPECAT_STT_FAILURE_SENTENCES[resolved],
    )

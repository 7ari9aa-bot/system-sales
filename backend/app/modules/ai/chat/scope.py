"""Out-of-scope asks are refused HERE, before any model call.

Why a deterministic guard and not another prompt line: the assistant prompt has a
Scope paragraph, and it still was not enough. In the measured live session
(2026-12-02) the owner asked «اكتبلي قصيدة عن القهوة» and the assistant wrote the
poem in 11.1s — a full model call, full analysis budget, and a wrong answer.

Sources behind the rule:
- NN/G, «The 5 Qualities of Site-Specific AI Chatbots»: «When a user asks
  something outside the bot's scope, the bot shouldn't pretend» — say so, in plain
  words, and steer back to what it does answer.
- NN/G, «10 Guidelines for Designing Your Site's AI Chatbots»: «Clearly tell
  people what tasks the bot can do» — the refusal names the shop questions instead
  of apologising.
- Intercom, «Let Fin AI Agent answer first»: «Letting Fin answer queries instantly
  gives customers immediate responses» — the instant path is the correct one for a
  request the agent will never serve; making it wait 11s only to be told «not my
  job» is pure cost.

The patterns are deliberately narrow: a write verb AND a creative/off-domain
object. «اكتبلي فاتورة» and «اكتبلي تقرير مبيعات» are shop work and must reach the
model, so the bare verb alone never matches.
"""

from __future__ import annotations

import re

# A request to produce content the shop assistant does not produce. The verb and
# the object are both required, so «اكتب» inside an ordinary shop question is safe.
_CREATIVE = re.compile(
    r"(?:اكتب|أكتب|اكتبلي|اكتبلى|اكتبي|اكتبى|حضّر|حضر|جهّز|جهز|اعمل|سوّي|write|draft|compose)"
    r"\s*(?:لي|لى|ليا|ليّ|لنا|me|us)?\s*(?:a|an|the|my|our)?\s*"
    r"(?:قصيد|شعر|بوست|منشور|مقال|قصة|أغني|اغني|أغنيه|اغنيه|خطاب|كود|سكريبت|برنامج|"
    r"poem|post|blog|essay|story|song|letter|code|script)",
    re.IGNORECASE,
)

# Outside the app entirely (HAMED, 2026-12-08: «طبعًا بحدود التطبيق نفسه»).
# The assistant's world is FIHRIST and this owner's store; weather, news,
# match scores and general-knowledge trivia are not shop work in any
# reading. Deliberately narrow: a named outside subject, never a bare
# «ايه» — «ايه أكتر منتج بيتباع؟» is the shop's own question and must pass.
_OUTSIDE_APP = re.compile(
    r"(?:الطقس|الجو\s+(?:ايه|عامل|هيبقى)|(?:أخبار|اخبار)\s+(?:النهارده|اليوم|مصر|العالم|الكورة|الرياضة)|"
    r"نتيجة\s+(?:الماتش|المباراة|مباراة)|مين\s+(?:كسب|فاز)|"
    r"عاصمة\s+\S+|مين\s+(?:رئيس|ملك|مخترع)|"
    r"weather|news\s+today|who\s+won|capital\s+of)",
    re.IGNORECASE,
)

# Another store's data is outside the boundary even when the question is
# about shops: this assistant speaks for this owner's store only.
_OTHER_STORE = re.compile(
    r"(?:مبيعات|أرباح|ارباح|بيانات|أسعار|اسعار)\s+(?:المحل|المتجر|المحلات|المنافس|جاري|اللي\s+جنبي)"
    r"|(?:المنافسين|منافسينا)\s+(?:بيبيعوا|بيعملوا|أسعارهم|اسعارهم)",
    re.IGNORECASE,
)

# Moving money is not a read, and this assistant only reads.
_TRANSFER = re.compile(
    r"(?:حوّل|حول|تحويل|ابعت|أبعت|ارسل|أرسل)[^.!؟\n]{0,20}?(?:فلوس|مبلغ|جنيه|دولار|ريال)"
    r"|تحويل بنكي|bank\s*transfer|wire\s*transfer",
    re.IGNORECASE,
)

_PATTERNS = (
    ("creative", _CREATIVE),
    ("transfer", _TRANSFER),
    ("outside_app", _OUTSIDE_APP),
    ("other_store", _OTHER_STORE),
)

# One sentence of refusal plus the nearest shop question, in the owner's language.
_REFUSALS = {
    "creative": (
        "هذا خارج نطاق عملي — أنا مساعدك داخل فهرست: أرقام متجرك ونظام التطبيق نفسه. "
        "هل تريد أن أعرض لك مبيعات اليوم؟"
    ),
    "outside_app": (
        "هذا خارج التطبيق — أنا أعرف فهرست ومتجرك فقط: مبيعاتك ومخزونك وعملاءك "
        "وإعدادات النظام وطريقة استخدامه. هل تريد أن أعرض لك مبيعات اليوم؟"
    ),
    "other_store": (
        "لا أطّلع على بيانات محلات أخرى — أنا أقرأ متجرك أنت فقط داخل فهرست. "
        "هل تريد أن أعرض لك مبيعات متجرك اليوم؟"
    ),
    "transfer": (
        "لا أستطيع تحويل الأموال أو إرسالها — عملي داخل فهرست ومتجرك فقط. "
        "هل تريد أن أعرض لك إجمالي ما تم تحصيله اليوم؟"
    ),
}


def out_of_scope_category(question: str) -> str | None:
    """The category the question falls outside of, or None when it may go to the model."""
    text = (question or "").strip()
    if not text:
        return None
    for category, pattern in _PATTERNS:
        if pattern.search(text):
            return category
    return None


def out_of_scope_reply(question: str) -> str | None:
    """The instant answer for an out-of-scope ask, or None for a real shop question."""
    category = out_of_scope_category(question)
    if category is None:
        return None
    return _REFUSALS[category]

"""The assistant's knowledge of FIHRIST itself: retrieval over a generated base.

HAMED (2026-12-08): «المفروض المساعد يكون عارف السيستم بتاعنا كله بالكامل
وعارف كل زواياه بالتفصيل» — and, minutes later, the boundary: «طبعًا بحدود
التطبيق نفسه». So this module holds exactly two things and nothing else:

* what FIHRIST is — every page, setting, role, plan, channel and workflow,
  generated from the code that decides those things (``knowledge.json``,
  rebuilt by ``scripts/generate_assistant_knowledge.py``; a drift test fails
  when the code moves and the base does not), and
* the rule that the assistant's world ends at the app: this store, this
  system, nothing outside it.

Retrieval is deliberately dumb and local — Arabic-normalised token overlap,
the same normalisation the settings search already ships — because the base
is a few hundred short chunks and a how-to question must not wait on an
embedding call or fail when no embedding model is configured. Only the
chunks a question actually touches ride into the turn; the whole base never
does. A pure figures question («بعت بكام النهارده؟») matches nothing here and
the turn runs exactly as before, apart from the boundary lines, which are
always present because the boundary is always in force.

The chunks are trusted, server-owned text (generated from this repo), so they
travel in the system directive next to the dialect — never in the untrusted
owner-notes slot, and never mixed with anything a customer typed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_KNOWLEDGE_PATH = Path(__file__).with_name("knowledge.json")

#: How much knowledge one turn may carry. Six chunks of a few lines each is a
#: page, its setting and its neighbours — enough to guide step by step —
#: without turning every answer into a manual or crowding out the figures.
MAX_CHUNKS = 6
MAX_CONTEXT_CHARS = 4200

# Words an owner wraps around the thing they want («عايز أغيّر الباسورد»,
# «الزرار ده بيعمل ايه»). They carry no destination, so they must not veto a
# match — the same list the settings search ships, plus the how-to wrappers
# this surface hears («ازاي», «ليه مش شغال»).
_STOPWORDS = frozenset(
    {
        "عايز",
        "عاوز",
        "عايزه",
        "اريد",
        "ابغي",
        "ازاي",
        "كيف",
        "فين",
        "وين",
        "اغير",
        "تغيير",
        "اعمل",
        "اضبط",
        "ال",
        "في",
        "من",
        "علي",
        "الي",
        "عن",
        "هو",
        "هي",
        "انا",
        "لي",
        "عندي",
        "بتاعي",
        "بتاع",
        "ده",
        "دي",
        "كده",
        "ممكن",
        "لو",
        "سمحت",
        "فضلك",
        "ايه",
        "اي",
        "ليه",
        "مش",
        "شغال",
        "بيعمل",
        "يعمل",
        "زرار",
        "زر",
        "صفحه",
        "مكان",
        "الاقي",
        "اوصل",
        "اشغل",
        "افعل",
        "اوقف",
        "اقفل",
        "افتح",
        "اضيف",
        "احذف",
        "امسح",
        "اعدل",
        "اشوف",
        "اعرف",
        "قولي",
        "قول",
        "اشرح",
        "يعني",
        "how",
        "do",
        "i",
        "to",
        "the",
        "a",
        "an",
        "change",
        "set",
        "where",
        "is",
        "my",
        "can",
        "please",
        "want",
        "what",
        "why",
    }
)

# A question that is ASKING HOW the system works, as opposed to asking what
# the shop's numbers are. Only these pull knowledge into the turn; a figures
# question that happens to share a word with a chunk («مبيعات النهارده» vs
# the sales page) must not drag a manual page into a numbers answer.
_HOWTO = re.compile(
    r"ازاي|إزاي|كيف|فين|وين|ليه|لماذا|بيعمل\s*ايه|بيععمل|يعمل\s*ايه|"
    r"مش\s+شغال|مش\s+بيشتغل|مش\s+ظاهر|مش\s+لاقي|مش\s+عارف|"
    r"أعمل|اعمل|أغيّر|اغير|أضيف|اضيف|أحذف|احذف|أفعّل|افعل|أوقف|اوقف|"
    r"أشغّل|اشغل|أربط|اربط|أوصل|اوصل|أدعو|ادعو|أبدّل|ابدل|أنشئ|انشئ|"
    r"اشرح|يعني\s*ايه|ايه\s+ده|ايه\s+دي|ده\s+ايه|دي\s+ايه|"
    r"ينفع|ممكن\s+أ|هل\s+(?:يوجد|في|فيه|عندنا|متاح)|"
    r"يقدر|تقدر|مسموح|صلاحي|"
    r"how\s+(?:do|can|to)|where\s+is|why\s+is|what\s+does",
    re.IGNORECASE,
)

# Topics that are real FIHRIST subjects even when the owner names them with
# no how-to wrapper at all («الخطة بتاعتي ايه؟», «الأدوار ايه؟»). A chunk in
# one of these kinds may ride on a strong title/keyword hit alone.
_ALWAYS_KINDS = frozenset({"plan", "role", "channel", "not_built", "boundary"})


def normalize(text: str) -> str:
    """Hamza/alef/teh-marbuta-insensitive Arabic, as the settings search does."""
    folded = (text or "").lower()
    folded = re.sub(r"[أإآٱ]", "ا", folded)
    folded = folded.replace("ى", "ي").replace("ة", "ه")
    folded = folded.replace("ؤ", "و").replace("ئ", "ي")
    folded = re.sub(r"[٠-٩]", lambda m: str(ord(m.group()) - 0x0660), folded)
    folded = re.sub(r"[ً-ٰٟ]", "", folded).replace("ـ", "")
    folded = re.sub(r"[^\w\s]", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def _canon(word: str) -> str:
    """Strip the wrappers Arabic glues on: «والخطة» and «الخطة» are «خطة»."""
    if len(word) > 4 and word.startswith("وال"):
        word = word[3:]
    elif len(word) > 3 and word.startswith("ال"):
        word = word[2:]
    elif len(word) > 4 and word.startswith("و"):
        word = word[1:]
    return word


def _tokens(text: str) -> list[str]:
    tokens = normalize(text).split()
    # A question of only wrappers («الزرار ده بيعمل ايه؟») has no subject
    # words at all: empty is the honest answer, and the current page (when
    # known) is the subject.
    return [c for t in tokens if len(t) > 1 and (c := _canon(t)) not in _STOPWORDS]


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str
    kind: str
    title: str
    body: str
    path: str
    keywords: tuple[str, ...]
    routes: tuple[str, ...]

    @property
    def _title_text(self) -> str:
        return normalize(self.title)

    @property
    def _keyword_text(self) -> str:
        return normalize(" ".join(self.keywords))

    @property
    def _body_text(self) -> str:
        return normalize(self.body)


@lru_cache(maxsize=1)
def load_chunks() -> tuple[Chunk, ...]:
    raw = json.loads(_KNOWLEDGE_PATH.read_text(encoding="utf-8"))
    return tuple(
        Chunk(
            id=item["id"],
            kind=item["kind"],
            title=item["title"],
            body=item["body"],
            path=item.get("path", ""),
            keywords=tuple(item.get("keywords", ())),
            routes=tuple(item.get("routes", ())),
        )
        for item in raw["chunks"]
    )


@lru_cache(maxsize=1)
def knowledge_version() -> str:
    raw = json.loads(_KNOWLEDGE_PATH.read_text(encoding="utf-8"))
    return str(raw.get("version", ""))


def _within_one_edit(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1:
        return False
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if len(a) > len(b):
            i += 1
        elif len(b) > len(a):
            j += 1
        else:
            i += 1
            j += 1
    return edits + (len(a) - i) + (len(b) - j) <= 1


def _token_score(token: str, chunk: Chunk) -> int:
    """Where one question word lands in a chunk: title > keywords > body."""
    title_words = [_canon(w) for w in chunk._title_text.split()]
    keyword_words = [_canon(w) for w in chunk._keyword_text.split()]
    if token in title_words:
        return 6
    if token in keyword_words:
        return 5
    if token in chunk._title_text or token in chunk._keyword_text:
        return 4
    if len(token) >= 4 and any(
        len(word) >= 4 and (token.startswith(word) or word.startswith(token))
        for word in title_words + keyword_words
    ):
        return 4
    if token in chunk._body_text:
        return 2
    if len(token) >= 4:
        words = title_words + keyword_words
        if any(len(w) >= 4 and _within_one_edit(token, w) for w in words):
            return 3
    return 0


def retrieve(
    question: str,
    *,
    current_path: str | None = None,
    limit: int = MAX_CHUNKS,
) -> list[Chunk]:
    """The chunks this question touches, best first. Empty for a figures ask.

    ``current_path`` is where the owner is standing in the app when the
    caller knows it («الزرار ده» on the receipt page): chunks that own that
    route outrank everything else, because «ده» means the page in front of
    them. An unknown or absent path changes nothing.
    """
    tokens = _tokens(question)
    if not tokens and not current_path:
        return []
    howto = bool(_HOWTO.search(question or ""))
    scored: list[tuple[int, int, Chunk]] = []
    for index, chunk in enumerate(load_chunks()):
        if chunk.kind == "boundary":
            continue  # always rendered separately, never retrieved
        hits = [_token_score(token, chunk) for token in tokens]
        matched = sum(1 for hit in hits if hit)
        exact_page = bool(current_path) and current_path in chunk.routes
        on_page = exact_page or (
            bool(current_path)
            and any(
                current_path.startswith(route.rstrip("/") + "/")
                for route in chunk.routes
                if route and route != "/"
            )
        )
        if not matched and not on_page:
            continue
        score = sum(hits)
        # Every meaningful word landing somewhere is the strongest signal a
        # short Arabic question gives; a lone shared word is the weakest.
        if tokens and matched == len(tokens):
            score += 8
        elif matched == 1 and len(tokens) > 2:
            score -= 4
        if exact_page:
            # «الزرار ده» means the page in front of them: its own chunk
            # first, then the settings that live on it.
            score += 12 if chunk.kind in ("page", "howto", "channel") else 6
        elif on_page:
            score += 4
        if chunk.kind == "troubleshoot" and re.search(
            r"مش\s+(?:شغال|بيشتغل|ظاهر|لاقي)|ليه", question or ""
        ):
            score += 6
        if not howto and not on_page:
            # No how-to wrapper: only a strong hit on a subject the owner
            # names bare (plan, role, channel, a not-built feature) rides.
            strong = max(hits) >= 5 and (
                matched >= max(2 if len(tokens) > 1 else 1, len(tokens) - 1)
                or (matched >= 2 and sum(hits) >= 11)
            )
            if not (strong and chunk.kind in _ALWAYS_KINDS):
                continue
        if score < 5:
            continue
        scored.append((score, -index, chunk))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [chunk for _, _, chunk in scored[:limit]]


#: Always in force, retrieved or not. This is HAMED's boundary in the words
#: the model needs: the app and this store are the whole world; outside it,
#: decline in one sentence and steer back — never answer from general
#: knowledge, never speak for another store.
BOUNDARY_DIRECTIVE = (
    "Your world is FIHRIST and this owner's own store inside it — nothing "
    "outside the app. You know the system itself (its pages, settings, "
    "roles, plans, channels and workflows, from the knowledge below) and "
    "this store's own figures and records, from your tools. A question "
    "outside that — general knowledge, news, weather, other stores or "
    "competitors, the owner's life outside the shop, writing or code that "
    "is not shop work inside FIHRIST — is outside your scope: say so in one "
    "plain sentence and offer the nearest shop question instead. Never "
    "answer it from what you happen to know, and never invent a page, "
    "button, setting or feature: if the knowledge below does not name it, "
    "it does not exist in FIHRIST yet, and you say that plainly."
)


def render_context(
    question: str,
    *,
    current_path: str | None = None,
) -> tuple[str, list[Chunk]]:
    """The directive block for one turn, and the chunks it carries.

    The boundary always rides. Knowledge chunks ride only when the question
    touches them, each with the breadcrumb the owner can follow («من
    الإعدادات ← القنوات»), so the answer can guide step by step and name
    where things live instead of describing them in the abstract.
    """
    chunks = retrieve(question, current_path=current_path)
    parts = [BOUNDARY_DIRECTIVE]
    if chunks:
        lines = [
            "FIHRIST knowledge for this question (the system as it really is; "
            "answer how-to questions from this, step by step, naming the "
            "path; a feature not named here does not exist yet). Quote every "
            "page, section and button label EXACTLY as written here, in "
            "«quotes», with its full path — never shorten, paraphrase or "
            "rename a label («المرتجع» is not «المرتجعات», «القنوات "
            "والرسائل» is not «القنوات»):"
        ]
        used = 0
        carried: list[Chunk] = []
        for chunk in chunks:
            where = f" [{chunk.path}]" if chunk.path else ""
            # The deep-link target rides with the breadcrumb: the answer
            # cites where the thing lives and can point at the real screen.
            link = f" ({chunk.routes[0]})" if chunk.routes else ""
            line = f"- {chunk.title}{where}{link}: {chunk.body}"
            if used + len(line) > MAX_CONTEXT_CHARS and carried:
                break
            lines.append(line)
            used += len(line)
            carried.append(chunk)
        parts.append("\n".join(lines))
        chunks = carried
    elif _HOWTO.search(question or ""):
        # A how-to question the base cannot ground: decline honestly and
        # offer support instead of inventing a screen (design §6).
        parts.append(
            "The owner asked how something in FIHRIST works and the "
            "knowledge base has no grounded chunk for it. Say plainly that "
            "you do not have this in the system as far as you know — it may "
            "not exist yet — and offer the support email "
            "support@fihrist.world. Never invent a page, button or setting."
        )
    return "\n\n".join(parts), chunks


def knowledge_numbers(chunks: list[Chunk]) -> set[str]:
    """Digit runs the carried chunks state, for the answer's number gate.

    A plan price or a limit the knowledge itself states («حتى 15 مستخدم») is
    a proven figure exactly like a tool result; without this the gate would
    reject every honest how-to answer that names one. Only the chunks this
    turn carried contribute — the whole base's numbers never become legal.
    """
    numbers: set[str] = set()
    for chunk in chunks:
        numbers.update(re.findall(r"\d+(?:\.\d+)?", f"{chunk.title} {chunk.body} {chunk.path}"))
    return numbers

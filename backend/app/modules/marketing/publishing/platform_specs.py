"""Platform format specs: what Instagram/Facebook actually accept.

One table, checked at spec-compile time AND at the Publish Gate, so a
carousel with one slide or a story carrying a caption is refused while
the merchant is still looking at it — not by Meta after approval.

Instagram facts encoded here (Content Publishing API):
- feed image: 1 picture, aspect between 4:5 (portrait) and 1.91:1
  (landscape), caption <= 2,200 chars, <= 30 hashtags, <= 20 mentions.
- carousel: 2..10 children in order, one caption on the parent only.
  (Some newer Meta docs mention up to 20 children; the existing
  gateway client caps at 10 and that cap is what is proven in this
  codebase, so the spec stays at 10 until the gateway is re-proven
  live — a HAMED/Meta-verification decision, not a silent raise.)
- story: exactly 1 picture/video, 9:16, NO caption field and NO link
  field exist on the API; text lives on the rendered image itself.
  Stories expire 24h after publishing.
- every picture is fetched by Meta from a public https URL.

Facebook feed posts keep their existing contract (caption required by
the gate as the reconciliation probe key, native scheduling). Facebook
carousel/story are NOT silently mapped onto feed: they are refused
until a real Facebook implementation exists.

Stdlib-only: spec/compiler and gate share this without import cycles.
"""

from __future__ import annotations

from dataclasses import dataclass

MEDIA_FORMATS = ("feed", "carousel", "story")

# Aspect = width / height.
IG_FEED_MIN_ASPECT = 4 / 5  # 0.8 portrait
IG_FEED_MAX_ASPECT = 1.91  # landscape
IG_STORY_ASPECT = 9 / 16  # 0.5625
_ASPECT_TOLERANCE = 0.02  # rendered sizes like 1080x1350 are exact; allow rounding


@dataclass(frozen=True)
class FormatSpec:
    platform: str
    media_format: str
    min_media: int
    max_media: int
    caption_required: bool
    caption_max_chars: int | None  # None = caption field does not exist
    hashtags_max: int | None
    mentions_max: int | None
    link_allowed: bool
    min_aspect: float | None
    max_aspect: float | None
    expires_after_hours: int | None = None  # story: gone 24h after publish


_SPECS: dict[tuple[str, str], FormatSpec] = {
    ("instagram", "feed"): FormatSpec(
        platform="instagram",
        media_format="feed",
        min_media=1,
        max_media=1,
        caption_required=True,
        caption_max_chars=2200,
        hashtags_max=30,
        mentions_max=20,
        link_allowed=False,
        min_aspect=IG_FEED_MIN_ASPECT,
        max_aspect=IG_FEED_MAX_ASPECT,
    ),
    ("instagram", "carousel"): FormatSpec(
        platform="instagram",
        media_format="carousel",
        min_media=2,
        max_media=10,
        caption_required=True,
        caption_max_chars=2200,
        hashtags_max=30,
        mentions_max=20,
        link_allowed=False,
        min_aspect=IG_FEED_MIN_ASPECT,
        max_aspect=IG_FEED_MAX_ASPECT,
    ),
    ("instagram", "story"): FormatSpec(
        platform="instagram",
        media_format="story",
        min_media=1,
        max_media=1,
        caption_required=False,
        caption_max_chars=None,  # no caption field exists on a story
        hashtags_max=None,
        mentions_max=None,
        link_allowed=False,
        min_aspect=IG_STORY_ASPECT,
        max_aspect=IG_STORY_ASPECT,
        expires_after_hours=24,
    ),
    ("facebook", "feed"): FormatSpec(
        platform="facebook",
        media_format="feed",
        min_media=0,
        max_media=10,
        caption_required=True,
        caption_max_chars=63206,
        hashtags_max=None,
        mentions_max=None,
        link_allowed=True,
        min_aspect=None,
        max_aspect=None,
    ),
}


def format_spec(platform: str, media_format: str) -> FormatSpec | None:
    """None = this platform/format pair is not implemented; refuse it
    honestly instead of mapping it onto a different format."""
    return _SPECS.get((platform, media_format))


def count_marked_tokens(text: str, marker: str) -> int:
    """Count ``#hashtag`` / ``@mention`` tokens by plain scanning.

    A marker counts when it starts a token (preceded by start/space)
    and is followed by a letter/digit/underscore — ``a#b`` in prose and
    a bare ``#`` are not hashtags Meta would count either.
    """
    count = 0
    for index, char in enumerate(text):
        if char != marker:
            continue
        if index > 0 and not text[index - 1].isspace():
            continue
        if index + 1 < len(text) and (text[index + 1].isalnum() or text[index + 1] == "_"):
            count += 1
    return count


def validate_format(
    *,
    platform: str,
    media_format: str,
    caption: str,
    media_urls: tuple[str, ...] | list[str],
    link: str | None = None,
    width: int | None = None,
    height: int | None = None,
) -> tuple[str, ...]:
    """All platform-rule violations, named. Empty = publishable shape.

    This checks shape only; commercial facts (price/stock/offer) are
    the gate's late-binding re-check, a different question.
    """
    spec = format_spec(platform, media_format)
    if spec is None:
        return (f"unsupported_format:{platform}/{media_format}",)
    reasons: list[str] = []
    caption = caption.strip()
    if spec.caption_max_chars is None:
        if caption:
            reasons.append("caption_not_supported")
    elif spec.caption_required and not caption:
        reasons.append("caption_required")
    elif len(caption) > spec.caption_max_chars:
        reasons.append("caption_too_long")
    if spec.hashtags_max is not None and count_marked_tokens(caption, "#") > spec.hashtags_max:
        reasons.append("too_many_hashtags")
    if spec.mentions_max is not None and count_marked_tokens(caption, "@") > spec.mentions_max:
        reasons.append("too_many_mentions")
    if len(media_urls) < spec.min_media:
        reasons.append("too_few_media")
    if len(media_urls) > spec.max_media:
        reasons.append("too_many_media")
    if len(set(media_urls)) != len(media_urls):
        # The same picture twice in a carousel is a merchant-visible
        # defect, and in a feed/story it means the order is wrong.
        reasons.append("duplicate_media")
    for url in media_urls:
        if not isinstance(url, str) or not url.startswith("https://"):
            reasons.append("media_not_public_https")
            break
    if link and not spec.link_allowed:
        reasons.append("link_not_supported")
    if width and height and spec.min_aspect is not None and spec.max_aspect is not None:
        aspect = width / height
        if aspect < spec.min_aspect - _ASPECT_TOLERANCE:
            reasons.append("aspect_too_tall")
        elif aspect > spec.max_aspect + _ASPECT_TOLERANCE:
            reasons.append("aspect_too_wide")
    return tuple(dict.fromkeys(reasons))

"""Sawtak Arabi TTS: one synthesis chunk in, streamed PCM out, TTFA measured.

Sawtak's speech API is HTTP only — ``POST /v1/audio/speech`` takes one
complete ``input`` string and streams the audio response (PCM16 mono,
24 kHz by default). There is no text-streaming socket, so the unit of
synthesis is a chunk of whole sentences (see
:func:`group_sentences_for_synthesis`): one request streams the whole
chunk continuously, and interruption cancels the HTTP stream; Sawtak
charges for delivered audio including partial streams, so a cancelled
chunk is billed, never retried blindly.

Chunking replaced one-request-per-sentence after production
2026-12-19: Pipecat synthesises sentences sequentially and Sawtak
generates at ~1x realtime, so the next sentence's request started
only when the previous had fully streamed, leaving its TTFA to land
as a gap in the caller's ear (measured margin: 77 ms). A chunk has
no internal boundaries to gap at.

This module is deliberately split in two:

* the pure core (sentence splitting, the HTTP client, TTFA timing) —
  no Pipecat import, unit-testable anywhere;
* :func:`build_sawtak_tts_service`, which imports Pipecat lazily and
  wraps the core in a ``TTSService`` subclass. Nothing imports Pipecat
  until a call actually opens with ``VOICE_RUNTIME=pipecat``.

The API key comes from settings (secret store in production), travels
only in the Authorization header over https, and is never logged. The
egress policy table decides whether this provider may carry the
assistant's words at all, checked before every request.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.sawtakarabi.ai/v1"
DEFAULT_MODEL = "arabic-tts-1"
#: PCM16 mono rate requested from Sawtak — the browser's playback rate.
SAMPLE_RATE = 24000
#: Sawtak refuses input over 10,000 chars; sentences are far below that,
#: and a pathological unpunctuated answer is cut at a word boundary well
#: under the limit instead of being refused whole.
MAX_SENTENCE_CHARS = 600
#: First audio must arrive inside this bound or the sentence is given up
#: (the caller hears the next sentence / the failure note, not silence
#: without end). Whole-sentence streaming gets a longer bound.
TTFA_TIMEOUT_SECONDS = 15.0
STREAM_TIMEOUT_SECONDS = 60.0
#: Read size for the PCM stream: 40 ms of audio. Without it httpx
#: hands back whatever the network delivered — one long sentence can
#: arrive as a single buffer far over the relay protocol's
#: per-message audio cap, which the receiver then dropped silently.
#: 40 ms bounds every frame from the source while adding at most
#: 40 ms of buffering before first audio (httpx accumulates to the
#: chunk size), which is noise beside provider TTFA.
STREAM_CHUNK_BYTES = 1920
#: Hard ceiling on one sentence's audio (~125 s of PCM16 24 kHz; a
#: 600-char sentence speaks for well under a minute). Past it the
#: provider is streaming something that is not this sentence, and the
#: sentence is refused by name instead of buffering without bound on
#: a 512 MB box.
MAX_SENTENCE_AUDIO_BYTES = 6 * 1024 * 1024
#: Concurrent Sawtak streams: the sentence playing plus one prefetched
#: next sentence. More would bill synthesis for speech a barge-in is
#: about to discard; one is the sequential gap this replaces.
MAX_CONCURRENT_SYNTHESIS = 2
#: Prefetch buffer bound: 64 x 40 ms chunks = 2.56 s of audio (~123 KB)
#: held ahead of playback per prefetched sentence.
PREFETCH_QUEUE_CHUNKS = 64

# Sentence terminators for Arabic + Latin text. A boundary is terminal
# punctuation (optionally closed by quotes/brackets) followed by space
# or end — so decimals (3.5) and abbreviations mid-word do not split.
_SENTENCE_END = re.compile(r"(?<=[.!؟?؛…])([\"'»”’)\]]*)\s+")
# Markdown the brain may emit; Sawtak reads plain text, so list/heading
# markers would be spoken as noise. Strip the markers, keep the words.
_MARKDOWN_NOISE = re.compile(r"(?m)^\s{0,3}(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+)|[*_`]{1,3}")


def split_sentences(text: str, *, max_chars: int = MAX_SENTENCE_CHARS) -> list[str]:
    """Split an answer into speakable sentences, in order, none empty.

    Newlines are boundaries too (the brain's lists and paragraphs), and
    an over-long sentence is cut at the last word boundary inside the
    cap so one request never approaches Sawtak's input limit.
    """
    cleaned = _MARKDOWN_NOISE.sub("", text or "")
    pieces: list[str] = []
    for block in cleaned.split("\n"):
        block = block.strip()
        if not block:
            continue
        start = 0
        for match in _SENTENCE_END.finditer(block):
            end = match.start() + len(match.group(1)) + 1
            piece = block[start:end].strip()
            if piece:
                pieces.append(piece)
            start = match.end()
        tail = block[start:].strip()
        if tail:
            pieces.append(tail)
    sentences: list[str] = []
    for piece in pieces:
        while len(piece) > max_chars:
            cut = piece.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            sentences.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if piece:
            sentences.append(piece)
    return sentences


def extract_complete_sentences(buffer: str) -> tuple[list[str], str]:
    """Complete sentences from a streaming delta buffer, plus the remainder.

    A sentence is complete only when its terminator is followed by
    whitespace or a newline in the buffer — a terminator at the very
    end may still grow (``3.`` becoming ``3.5``, an ellipsis still
    arriving), so it stays in the remainder for the next delta. This
    is what lets the first finished sentence reach TTS while the
    model is still writing the rest, instead of the caller waiting
    for the whole answer (production 2026-12-19: brain 6.4-9.3 s,
    first audio 6.6-9.9 s after the final transcript).
    """
    sentences: list[str] = []
    rest = buffer or ""
    while True:
        match = _SENTENCE_END.search(rest)
        newline = rest.find("\n")
        if newline != -1 and (match is None or newline < match.start()):
            piece = rest[:newline].strip()
            rest = rest[newline + 1 :]
            if piece:
                sentences.extend(split_sentences(piece))
            continue
        if match is None:
            break
        end = match.start() + len(match.group(1)) + 1
        piece = rest[:end].strip()
        rest = rest[match.end() :]
        if piece:
            sentences.extend(split_sentences(piece))
    return sentences, rest


#: First-phrase bounds for streamed answers. Sawtak takes one complete
#: text per request, so the first synthesis chunk decides when the
#: caller hears anything: waiting for a whole first sentence (mean 81
#: chars on representative spoken answers, measured 2026-12-19) holds
#: speech hostage to the model's punctuation. A clause boundary
#: (، ؛ , ;) after a few words is a natural breath point — the first
#: phrase speaks while the rest of the sentence is still being
#: written, and later chunks stay whole sentences so prosody and the
#: prefetch overlap keep working. Shorter than the word floor is a
#: shard («أيوه،») that cuts rhythm; longer than the char ceiling is
#: no longer a head start.
FIRST_PHRASE_MIN_WORDS = 3
FIRST_PHRASE_MAX_CHARS = 64
_CLAUSE_END = re.compile(r"(?<=[،؛,;])\s+")


def extract_first_phrase(buffer: str) -> tuple[str, str]:
    """First clause of a streaming buffer, plus the remainder.

    Returns ``("", buffer)`` when no clause boundary inside the bounds
    has arrived yet — the caller keeps buffering (a complete sentence
    may still land first and is always preferred). The phrase keeps
    its clause punctuation so Sawtak intones it as a clause, not a
    sentence end.
    """
    rest = buffer or ""
    for match in _CLAUSE_END.finditer(rest):
        phrase = rest[: match.start()].strip()
        if len(phrase) > FIRST_PHRASE_MAX_CHARS:
            return "", rest
        if len(phrase.split()) >= FIRST_PHRASE_MIN_WORDS:
            # Same markdown cleaning split_sentences applies: markers
            # are never spoken as noise.
            return _MARKDOWN_NOISE.sub("", phrase).strip(), rest[match.end() :]
    return "", rest


def group_sentences_for_synthesis(
    sentences: list[str], *, max_chars: int = MAX_SENTENCE_CHARS
) -> list[str]:
    """Group whole sentences into synthesis chunks of at most ``max_chars``.

    A sentence is never split here (``split_sentences`` already capped
    each one); a chunk boundary falls between sentences, where the
    pacer's jitter lead covers the next request's TTFA. Most answers
    fit one chunk and synthesise as one continuous stream.
    """
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        piece = sentence.strip()
        if not piece:
            continue
        candidate = f"{current} {piece}" if current else piece
        if current and len(candidate) > max_chars:
            chunks.append(current)
            current = piece
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def speakable_sentence(text: str) -> str:
    """The canonical text actually synthesised for one chunk.

    A clause chunk ends at a comma/semicolon («…،»); spoken alone it
    takes sentence-final punctuation («….»). This ONE canonical form
    is what the speaker pushes, what prefetch keys on, and what
    stream_sentence looks up — when those disagreed (prefetch «…،»,
    spoken «….») the prefetched producer was never consumed and
    held a synthesis-semaphore slot until the next barge-in, so a
    comma-clause answer stalled after two clauses (2026-12-19).
    """
    sentence = (text or "").strip()
    if sentence[-1:] in ("،", "؛", ",", ";"):
        sentence = sentence[:-1] + "."
    return sentence


class SawtakUnavailable(Exception):
    """Sawtak cannot speak this sentence; the reason carries no secret."""


@dataclass
class SawtakConfig:
    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    voice_id: str = ""
    model: str = DEFAULT_MODEL
    sample_rate: int = SAMPLE_RATE

    @classmethod
    def from_settings(cls, settings) -> SawtakConfig:
        return cls(
            api_key=str(getattr(settings, "sawtak_api_key", "") or "").strip(),
            base_url=str(getattr(settings, "sawtak_base_url", "") or DEFAULT_BASE_URL).strip(),
            voice_id=str(getattr(settings, "sawtak_voice_id", "") or "").strip(),
            model=str(getattr(settings, "sawtak_model", "") or DEFAULT_MODEL).strip(),
        )

    def refusal(self) -> str | None:
        """Why this config may not open a call, or None when it may.

        Fail closed: no key, no voice, a non-https endpoint (the key
        would travel in plaintext), or a model off the egress allowlist
        all refuse before any audio flows — the model is checked HERE,
        at call-open, not discovered mid-sentence when the first
        synthesis request hits the egress policy.
        """
        if not self.api_key:
            return "SAWTAK_API_KEY is not set (secret store); Pipecat voice is refused"
        if not self.voice_id:
            return "SAWTAK_VOICE_ID is not set; Pipecat voice is refused"
        from app.modules.voice.security.data_egress import DataClass, decide

        verdict = decide(provider="sawtak", data_class=DataClass.INTERNAL, model=self.model)
        if not verdict.allowed:
            return (
                f"SAWTAK_MODEL={self.model!r} is not on the Sawtak egress "
                "allowlist; Pipecat voice is refused"
            )
        parts = urlsplit(self.base_url)
        if parts.scheme != "https" or not parts.hostname:
            return "SAWTAK_BASE_URL must be an https URL; Pipecat voice is refused"
        if parts.username or parts.password or parts.query or parts.fragment:
            return "SAWTAK_BASE_URL must not carry credentials or a query"
        return None

    @property
    def speech_url(self) -> str:
        return self.base_url.rstrip("/") + "/audio/speech"


@dataclass
class TtsMeasurement:
    """What one sentence cost in time, measured — never estimated."""

    chars: int
    ttfa_ms: int | None = None
    total_ms: int | None = None
    audio_bytes: int = 0
    request_id: str | None = None
    cancelled: bool = False
    error: str | None = None


@dataclass
class SawtakClient:
    """Streaming HTTP client for one-sentence synthesis.

    ``transport`` is injectable for tests (httpx MockTransport); in
    production it is None and httpx builds its own. Redirects are never
    followed — the Authorization header must not be replayed to a host
    the operator did not configure.
    """

    config: SawtakConfig
    transport: object | None = None
    on_measurement: Callable[[TtsMeasurement], None] | None = None
    last_measurement: TtsMeasurement | None = field(default=None, init=False)
    #: One pooled HTTP client for the life of this SawtakClient: a fresh
    #: AsyncClient per sentence paid a new TLS handshake inside every
    #: chunk boundary, exactly where the caller hears a gap.
    _http: object | None = field(default=None, init=False, repr=False)
    #: Sentences synthesising ahead of playback (see prefetch), keyed by
    #: exact text; at most MAX_CONCURRENT_SYNTHESIS streams run at once.
    _prefetch_queues: dict = field(default_factory=dict, init=False, repr=False)
    _prefetch_tasks: dict = field(default_factory=dict, init=False, repr=False)
    _synthesis_sem: asyncio.Semaphore | None = field(default=None, init=False, repr=False)

    def _semaphore(self) -> asyncio.Semaphore:
        if self._synthesis_sem is None:
            self._synthesis_sem = asyncio.Semaphore(MAX_CONCURRENT_SYNTHESIS)
        return self._synthesis_sem

    def prefetch(self, text: str) -> None:
        """Start synthesising ``text`` now; stream_sentence consumes it.

        Sequential per-chunk synthesis over ~1x-realtime generation
        leaves the next chunk's TTFA as a gap at every boundary.
        Prefetching the next sentence while the current one plays
        overlaps that TTFA with speech the caller is already hearing.
        Bounded: the semaphore caps concurrent streams, the queue caps
        buffered audio, and a duplicate text is never synthesised
        twice. A prefetch nobody consumes is cancelled by
        cancel_prefetches (barge-in/close) — billed partial audio is
        the recorded cost of interruption, never a silent retry.
        """
        sentence = speakable_sentence(text)
        if not sentence or sentence in self._prefetch_queues:
            return
        queue: asyncio.Queue = asyncio.Queue(maxsize=PREFETCH_QUEUE_CHUNKS)
        self._prefetch_queues[sentence] = queue

        async def produce() -> None:
            try:
                async with self._semaphore():
                    async for chunk in self._stream_direct(sentence):
                        await queue.put(chunk)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - delivered to consumer
                with contextlib.suppress(asyncio.QueueFull):
                    queue.put_nowait(exc)
            finally:
                # Never block on a full queue nobody is draining: a
                # cancelled consumer must not strand this producer
                # holding a synthesis slot forever.
                with contextlib.suppress(asyncio.QueueFull):
                    queue.put_nowait(None)

        self._prefetch_tasks[sentence] = asyncio.create_task(produce(), name="sawtak-prefetch")

    def cancel_prefetches(self) -> None:
        """Drop every prefetched sentence (barge-in, handoff, close)."""
        for task in self._prefetch_tasks.values():
            task.cancel()
        self._prefetch_tasks.clear()
        self._prefetch_queues.clear()

    async def warm(self) -> None:
        """Open the pooled connection at call start, before any sentence.

        A bare GET on the configured base URL (no auth header, no
        synthesis, nothing billed) pays DNS+TCP+TLS while the caller
        is still hearing the greeting / speaking their first words,
        instead of inside the first answer's TTFA. Any HTTP status
        proves the connection; a transport failure is logged and
        forgotten — the first real sentence retries on its own.
        """
        if self.config.refusal():
            return
        import httpx

        started = time.perf_counter()
        try:
            if self._http is None:
                timeout = httpx.Timeout(
                    connect=10.0, read=TTFA_TIMEOUT_SECONDS, write=10.0, pool=10.0
                )
                self._http = httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=False,
                    transport=self.transport,
                    limits=httpx.Limits(
                        max_connections=4,
                        max_keepalive_connections=4,
                        keepalive_expiry=120.0,
                    ),
                )
            await self._http.get(self.config.base_url.rstrip("/") + "/")
            logger.info("voice.sawtak_warm ms=%s", int((time.perf_counter() - started) * 1000))
        except Exception:  # noqa: BLE001 - warming never costs the call
            logger.debug("voice.sawtak_warm_failed", exc_info=True)

    async def aclose(self) -> None:
        self.cancel_prefetches()
        if self._http is not None:
            http, self._http = self._http, None
            await http.aclose()

    async def stream_sentence(self, text: str) -> AsyncIterator[bytes]:
        """Yield PCM16 chunks, consuming a prefetch when one is running."""
        sentence = speakable_sentence(text)
        queue = self._prefetch_queues.pop(sentence, None)
        if queue is None:
            async with self._semaphore():
                async for chunk in self._stream_direct(sentence):
                    yield chunk
            return
        task = self._prefetch_tasks.pop(sentence, None)
        try:
            while True:
                item = await queue.get()
                if item is None:
                    return
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            # Consumer gone (barge-in cancels the TTS generator): the
            # producer must die with it, not fill a dead queue.
            if task is not None and not task.done():
                task.cancel()

    async def _stream_direct(self, text: str) -> AsyncIterator[bytes]:
        """Yield PCM16 chunks for one sentence as they arrive.

        Cancellation (barge-in) closes the HTTP stream immediately; the
        measurement records ``cancelled`` so the billed partial is
        visible in the log instead of vanishing.
        """
        refusal = self.config.refusal()
        if refusal:
            raise SawtakUnavailable(refusal)
        # Egress is a recorded decision, checked per request: the
        # assistant's words may carry the shop's aggregate numbers
        # (INTERNAL), never a customer's record.
        from app.modules.voice.security.data_egress import DataClass, require_egress

        require_egress(provider="sawtak", data_class=DataClass.INTERNAL, model=self.config.model)

        import httpx

        measurement = TtsMeasurement(chars=len(text))
        self.last_measurement = measurement
        started = time.perf_counter()
        pending = b""
        try:
            # Read timeout is the TTFA bound: first audio (and every
            # later chunk) must land inside it or the sentence is
            # abandoned instead of leaving the caller in dead air.
            if self._http is None:
                timeout = httpx.Timeout(
                    connect=10.0, read=TTFA_TIMEOUT_SECONDS, write=10.0, pool=10.0
                )
                self._http = httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=False,
                    transport=self.transport,
                    # Keep the TLS connection warm across turns: the
                    # httpx default keepalive expiry (5 s) meant
                    # nearly every spoken turn paid a fresh handshake
                    # inside its first-audio wait (2026-12-19).
                    limits=httpx.Limits(
                        max_connections=4,
                        max_keepalive_connections=4,
                        keepalive_expiry=120.0,
                    ),
                )
            client = self._http
            async with client.stream(
                "POST",
                self.config.speech_url,
                headers={
                    "Authorization": f"Bearer {self.config.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.config.model,
                    "voice": self.config.voice_id,
                    "input": text,
                    "response_format": "pcm",
                    "sample_rate": self.config.sample_rate,
                },
            ) as response:
                measurement.request_id = response.headers.get("x-request-id")
                if response.status_code != 200:
                    # Status only in the error: the body is the
                    # provider's, and may echo request details.
                    raise SawtakUnavailable(
                        f"sawtak speech failed with HTTP {response.status_code}"
                    )
                rate = response.headers.get("x-sample-rate")
                if rate is not None and rate.strip() != str(self.config.sample_rate):
                    raise SawtakUnavailable(
                        f"sawtak answered at {rate} Hz, not {self.config.sample_rate} Hz"
                    )
                async for chunk in response.aiter_bytes(chunk_size=STREAM_CHUNK_BYTES):
                    if time.perf_counter() - started > STREAM_TIMEOUT_SECONDS:
                        raise SawtakUnavailable("sawtak sentence stream exceeded its bound")
                    if measurement.audio_bytes + len(chunk) > MAX_SENTENCE_AUDIO_BYTES:
                        raise SawtakUnavailable("sawtak sentence audio exceeded its size bound")
                    if not chunk:
                        continue
                    if measurement.ttfa_ms is None:
                        measurement.ttfa_ms = int((time.perf_counter() - started) * 1000)
                    # Network chunks can split a 16-bit sample: keep a
                    # trailing odd byte for the next chunk.
                    data = pending + chunk
                    if len(data) % 2:
                        pending, data = data[-1:], data[:-1]
                    else:
                        pending = b""
                    if data:
                        measurement.audio_bytes += len(data)
                        yield data
                if pending:
                    # A dangling half-sample at end of stream is not
                    # audio; dropping it beats playing a click.
                    logger.warning(
                        "voice.sawtak_odd_trailing_byte request=%s", measurement.request_id
                    )
            if measurement.audio_bytes == 0:
                raise SawtakUnavailable("sawtak returned no audio for the sentence")
        except asyncio.CancelledError:
            measurement.cancelled = True
            raise
        except SawtakUnavailable as exc:
            measurement.error = str(exc)
            raise
        except Exception as exc:  # httpx transport errors, timeouts
            measurement.error = f"{type(exc).__name__}: {exc}"
            raise SawtakUnavailable(
                f"sawtak speech transport failed: {type(exc).__name__}"
            ) from exc
        finally:
            measurement.total_ms = int((time.perf_counter() - started) * 1000)
            logger.info(
                "voice.sawtak_tts chars=%s ttfa_ms=%s total_ms=%s audio_bytes=%s "
                "cancelled=%s request=%s error=%s",
                measurement.chars,
                measurement.ttfa_ms,
                measurement.total_ms,
                measurement.audio_bytes,
                measurement.cancelled,
                measurement.request_id,
                measurement.error,
            )
            if self.on_measurement is not None:
                self.on_measurement(measurement)


def build_sawtak_tts_service(client: SawtakClient):
    """Wrap the client in a Pipecat ``TTSService`` (lazy Pipecat import).

    ``TextAggregationMode.TOKEN`` passes each pushed text frame through
    unchanged — deliberately: the brain processor already split the
    answer into sentences and grouped them into synthesis chunks, and
    Pipecat's sentence aggregation would re-split a chunk into
    sequential per-sentence requests, re-creating the TTFA gap at
    every boundary. Interruption cancels the ``run_tts`` generator,
    which closes the Sawtak HTTP stream — the framework's
    cancellation IS the provider cancellation.
    """
    from pipecat.frames.frames import ErrorFrame, Frame, TTSAudioRawFrame
    from pipecat.services.settings import TTSSettings
    from pipecat.services.tts_service import TextAggregationMode, TTSService

    class SawtakTTSService(TTSService):
        def __init__(self) -> None:
            super().__init__(
                text_aggregation_mode=TextAggregationMode.TOKEN,
                push_start_frame=True,
                push_stop_frames=True,
                sample_rate=client.config.sample_rate,
                settings=TTSSettings(
                    model=client.config.model,
                    voice=client.config.voice_id,
                    language="ar",
                ),
            )
            self._client = client

        async def run_tts(self, text: str, context_id: str):
            sentence = (text or "").strip()
            if not sentence:
                return
            try:
                await self.start_ttfb_metrics()
                async for chunk in self._client.stream_sentence(sentence):
                    await self.stop_ttfb_metrics()
                    frame: Frame = TTSAudioRawFrame(
                        chunk, self._client.config.sample_rate, 1, context_id=context_id
                    )
                    yield frame
            except asyncio.CancelledError:
                # Barge-in: the stream is already closed by the client;
                # re-raise so Pipecat knows the context was discarded.
                raise
            except Exception as exc:  # noqa: BLE001 - surfaced as a frame
                yield ErrorFrame(error=f"Sawtak TTS failed: {exc}")

    return SawtakTTSService()

# FIHRIST notification sounds

11 tones for the notifications layer, grouped by channel. Each channel's
default (★) is pre-selected in the picker. Every tone is ≤ ~1 s and the
library is loudness-matched (see "Loudness" below) so picking a tone never
also picks a volume.

## Files

Each tone ships in three formats in this directory:

- **`.wav`** — 16-bit mono 44.1 kHz master, synthesised in-house.
- **`.mp3`** — the file referenced by `sounds.json` (what the frontend
  plays; encoded from the WAV master with `libmp3lame -q:a 3`).
- **`.ogg`** — Vorbis alternate, encoded from the WAV master with
  `libvorbis -q:a 4`.

`sounds.json` is the manifest the frontend reads: one entry per tone with
`id`, `channel`, `name_ar`, `name_en`, `default`, `file`, `duration_s`,
`licence`, `source`. Do not change that contract without coordinating with
the frontend worker.

## How every file was made — clean-room synthesis

**No audio was downloaded, extracted, or copied from any source.** No Meta
or Apple audio file was touched: no APK/IPA ripping, no Zedge or ringtone
sites, no hotlinks. All 11 tones were synthesised in-house on 2026-12-07
with Python + numpy (script kept outside the repo), from the recreation
briefs in `notifications-sounds-research.md` §7, and are FIHRIST originals
(licence in the manifest: "FIHRIST original — synthesised in-house").
No CC0 files were needed — nothing was downloaded at all.

Synthesis building blocks: sine voices with harmonic/inharmonic partials,
exponential pitch sweeps, exponential-decay envelopes with short linear
attacks, one-pole low-passed noise bursts, and discrete echoes. Sample
rate 44.1 kHz, mono, 16-bit.

## Per-tone notes

### WhatsApp

- **`whatsapp-bubble`** ★ DEFAULT for WhatsApp — 0.50 s. Short bright
  pop/bloop: sine/triangle voice sweeping 700 → 1150 Hz in ~0.12 s, fast
  3 ms attack, exponential decay (τ ≈ 0.09 s), a faint 20 ms airy noise
  burst at the onset, no reverb tail.
- **`whatsapp-note`** — 0.70 s. Single soft bell/chime note: E5
  (659.25 Hz) sine + 2nd harmonic (0.25) + 3rd (0.08), gentle 15 ms
  attack, medium decay (τ ≈ 0.22 s).
- **`whatsapp-tritone-cousin`** — 0.85 s. Three ASCENDING kalimba notes,
  clean attack, happy feel. **New degree pattern 1–3–5 in G major:
  G4 (392.00 Hz) → B4 (493.88 Hz) → D5 (587.33 Hz)**, onsets 0 / 0.22 /
  0.44 s, kalimba timbre (fundamental + strong ~4× partial 0.30 + 9×
  partial 0.06), decay τ ≈ 0.18 s per note. This is a deliberate
  **close cousin, not a clone** of Apple's Tri-tone: Tri-tone's
  documented pattern is 1–5–8 on a marimba — this tone uses a different
  degree pattern (1–3–5), a different timbre (kalimba, not marimba), and
  a lower octave. It reads as a cheerful iPhone-like chime without
  *being* Tri-tone.
- **`whatsapp-rebound`** — 0.80 s. Two quieter notes with reverb echo,
  raindrop-like, softer and shorter-feeling than the tri-chime: A4
  (440 Hz, amp 0.60) then lower/quieter E4 (329.63 Hz, amp 0.40) at
  0.28 s, each with a soft sine voice, plus discrete echoes at 90 ms
  (gain 0.35) and 180 ms (gain 0.12). Peak level −8 dBFS (see Loudness).
- **`whatsapp-popcorn`** — 0.35 s. Very short percussive pop: sine blip
  sweeping 950 → 520 Hz, low-passed noise burst (τ ≈ 0.045 s), and a
  300 Hz thump, playful.
- **`whatsapp-chord`** — 0.60 s. Short warm chord stab: C major triad
  C4 (261.63 Hz) + E4 (329.63 Hz) + G4 (392.00 Hz), soft 30 ms pad
  attack, quick decay (τ ≈ 0.16 s), each note doubled with a +3-cent
  detuned copy for warmth.

### Messenger

- **`messenger-ding`** ★ DEFAULT for Messenger — 0.65 s. One bright
  clean ding: bell voice on E6 (1318.51 Hz) with inharmonic partials
  (2.76× at 0.45, 5.40× at 0.18, 8.9× at 0.06), fast 2 ms attack, short
  decay (τ ≈ 0.16 s), no reverb tail. This is a deliberate **close
  cousin, not a clone** of Meta's Messenger `new_message` ding: the
  pitch and decay were chosen in-house, and the fundamental sits audibly
  above WhatsApp Bubble's 700–1150 Hz sweep so the two channels are
  distinguishable by ear. It is Messenger-*like* without being the
  Messenger ding.
- **`messenger-soft-ding`** — 0.45 s. Same bell family and pitch as
  `messenger-ding`, one dynamic step quieter (−8 dBFS peak) and ~0.2 s
  shorter, for low-priority Messenger events.

### Instagram

- **`instagram-ping`** ★ DEFAULT for Instagram — 0.55 s. Single clean
  ping: near-pure sine on C6 (1046.50 Hz) + faint 2nd harmonic (0.06),
  3 ms attack, short decay (τ ≈ 0.13 s). Flatter and more neutral than
  the Messenger bell and the WhatsApp pop — "Teams ping / checkout
  beep" character, per the research brief.
- **`instagram-soft-pop`** — 0.40 s. Short soft pop, lower and rounder
  than the ping: sine sweeping 520 → 380 Hz, soft 8 ms attack.

### Shared

- **`shared-quiet-chime`** — 0.80 s. Fallback for quiet-hours-end /
  digest-ready and channelless events. Original soft chime: C5
  (523.25 Hz) then G5 (783.99 Hz) at 0.25 s, slow 40 ms attack, long
  soft decay (τ ≈ 0.30 s), low peak level (−10 dBFS).

## Loudness

All tones are peak-normalised to a common target so picking a tone never
also picks a volume:

- Main group (8 tones): peak **−2.0 dBFS** (under −1 dBTP with margin).
- Deliberately quieter by design, per their briefs: `whatsapp-rebound`
  and `messenger-soft-ding` at **−8.0 dBFS** (one dynamic step quieter),
  `shared-quiet-chime` at **−10.0 dBFS** (low peak level).

The verification log
(`hidden_files/work/notifications-sounds-verify.log` in the testing
workspace) lists the measured peak and RMS of every shipped file.

## Licensing — read this

- Every file in this directory is a **FIHRIST original, synthesised
  in-house**. No third-party audio is shipped; no attribution is owed
  to anyone; nothing here is a copy of a Meta, Apple, or OEM file.
- The two "cousin" tones (`whatsapp-tritone-cousin`,
  `messenger-ding`) are **deliberately not identical clones** of the
  famous originals (different notes/timbre/pitch — see the per-tone
  notes above). This follows the research recommendation in
  `notifications-sounds-research.md` §5: exact cloning of a famous
  sonic identifier in a competing messaging context is the highest-risk
  configuration (trademark / passing-off), even where copyright is
  thin. The cousin approach still needs HAMED's explicit sign-off, and
  §5 is **not legal advice** — a lawyer should confirm it before
  FIHRIST ships these two tones.
- Do not "improve" these tones by dropping in a downloaded WhatsApp /
  Messenger / iPhone sound file. That would break the licensing basis
  of the whole library.

## Still owed — ear-verification on real hardware (NOT done)

These tones were synthesised in this VM, which has **no speakers, no
microphone, and no Android/iPhone hardware**. Nobody has yet listened
to them, and nobody has A/B-compared them against the real WhatsApp,
Messenger, or Instagram sounds. Before final sign-off, on real
hardware (per research §7.4):

1. **Android:** open WhatsApp → Settings → Notifications → Notification
   tone; confirm the default shown (expect "Bubble — whatsapp.mp3"),
   play it, and compare with `whatsapp-bubble`. Same for Messenger →
   Notifications & sounds → "Messenger" (`new_message`) vs
   `messenger-ding`.
2. **iPhone:** open WhatsApp → Notifications → Sound; play Note,
   Rebound, Tri-tone, Popcorn, Chord and compare with `whatsapp-note`,
   `whatsapp-rebound`, `whatsapp-tritone-cousin`, `whatsapp-popcorn`,
   `whatsapp-chord`.
3. **iPhone (Instagram v366+):** trigger an Instagram notification and
   compare its jingle with `instagram-ping`.
4. **A/B with three listeners:** each recreation must be recognisably
   the same family as the original — and for the two cousin tones,
   **not identical** (that is a requirement, not a failure).
5. If any tone fails the comparison, re-brief and re-synthesise it;
   do not patch it by copying the original file.

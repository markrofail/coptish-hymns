"""Scoring for the pulse unit node on longer synthetic hymns: the unit found, over the true unit.

Tune only on seeds 0 to 199. Held-out ranges, each run once: 1000 to 1199 on the first pulse unit, 1200 to 1399
on the pulse/step redesign with Task 4's settings, and 1600 to 1799 on its re-tuned settings (Task 5)."""

import argparse
import random
import sys
import tempfile
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from hymnstring.contracts import (
    HymnString,
    OnsetsInput,
    PreparedText,
    PulseInput,
    PulseUnit,
    SynthSettings,
    Voice,
)
from hymnstring.contracts.synth import SynthSection
from hymnstring.contracts.text import Line, Syllable
from hymnstring.nodes.note_onsets import run as onsets_run
from hymnstring.nodes.pitch_contour import run as pitch_run
from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.nodes.pulse_unit import run
from hymnstring.notation import FlatNote, parse_hymn, walk_chains
from hymnstring.notation import Syllable as NotationSyllable
from hymnstring.synth import (
    build_score,
    realistic,
    random_hymn,
    random_settings,
    sample_count,
    synthesise,
    true_values,
    write_wav,
)

WOBBLES = (0.0, 0.05, 0.10, 0.15)
TOLERANCE = 0.10
TARGET = 0.95
PHRASES_PER_SECTION = 6


def test_hymn(seed: int) -> tuple[HymnString, SynthSettings]:
    """A hymn of 1 to 3 tempo sections, six phrases each, and the settings it is sung with."""
    count = 1 + seed % 3
    phrases = PHRASES_PER_SECTION * count
    rng = random.Random(seed + 2_000_000)
    sections = tuple(
        SynthSection(first_phrase=PHRASES_PER_SECTION * i, half_note_s=rng.uniform(0.15, 0.5),
                     step_cents=rng.uniform(80, 240))
        for i in range(count)
    )
    heard = conditions(seed)
    settings = random_settings(seed, phrases).model_copy(update={
        "sections": sections,
        "sample_rate_hz": heard.sample_rate_hz,
        "noise_snr_db": heard.noise_snr_db,
        "echo_rt60_s": heard.echo_rt60_s,
        "timing_wobble": WOBBLES[(seed // 8) % 4],
    })
    return random_hymn(seed, phrases=phrases).string, settings


def synthetic_text(string: HymnString, settings: SynthSettings, one_verse: bool = False) -> PreparedText:
    """The text the synthesiser sings: one word per syllable, a line for each phrase that starts a
    syllable, and the tempo section as the verse."""
    starts = [section.first_phrase for section in settings.sections]
    syllables: list[Syllable] = []
    lines: list[list] = []  # [verse, first syllable, last syllable]
    # a phrase with no new syllable adds none, so it stays inside the line before
    for chained in walk_chains(parse_hymn(string.text)):
        first = len(syllables)
        for event in chained.flat.events:
            if isinstance(event, FlatNote) and isinstance(event.lyric, NotationSyllable):
                text = unicodedata.normalize("NFC", "".join(part.text for part in event.lyric.parts if part.mark != "added"))
                syllables.append(Syllable(index=len(syllables), text=text, word_index=len(syllables),
                                          is_greek=False, implied_vowel=None))
        if len(syllables) > first:
            verse = 0 if one_verse else bisect_right(starts, chained.index) - 1
            lines.append([verse, first, len(syllables) - 1])
    return PreparedText(
        fingerprint="synthetic",
        tradition="greco_bohairic",
        syllables=tuple(syllables),
        lines=tuple(
            Line(index=i, verse_index=verse, first_syllable=a, last_syllable=b, repeat_of=None,
                 text=" ".join(s.text for s in syllables[a : b + 1]))
            for i, (verse, a, b) in enumerate(lines)
        ),
    )


def _weighted_median(pairs: list[tuple[float, float]]) -> float:
    """The median of (value, weight) pairs."""
    pairs = sorted(pairs)
    half = sum(w for _, w in pairs) / 2
    seen = 0.0
    for value, weight in pairs:
        seen += weight
        if seen >= half:
            return value
    return pairs[-1][0]


def score(truth: PulseUnit, got: PulseUnit) -> list[float]:
    """For each true section, the time-weighted median of the units found over its span, over its unit."""
    ratios = []
    for t in truth.sections:
        pairs = []
        for g in got.sections:
            overlap = min(t.end_s, g.end_s) - max(t.start_s, g.start_s)
            if overlap > 0:
                pairs.append((g.half_note_s, overlap))
        ratios.append(_weighted_median(pairs) / t.half_note_s if pairs else 0.0)
    return ratios


def hear(seed: int, folder: Path, one_verse: bool = False, true_notes: bool = False,
         realism: bool = False) -> list[float]:
    """Sing the seed's test hymn, run the nodes and score the pulse unit by true section."""
    return _hear(seed, folder, one_verse, true_notes, realism)[0]


def _hear(seed: int, folder: Path, one_verse: bool, true_notes: bool,
          realism: bool = False) -> tuple[list[float], PulseUnit, PulseUnit]:
    """The ratios, the true pulse unit and the node's. With true_notes, no audio is made and no model
    runs: the true note starts go straight to the node. With realism, the settings pass through
    `realistic` first, so the hymn is sung with scatter, uneven levels and drift."""
    string, settings = test_hymn(seed)
    if realism:
        settings = realistic(settings, seed)
    text = synthetic_text(string, settings, one_verse)
    if true_notes:
        truth = true_values(string, settings)
        seconds = sample_count(build_score(parse_hymn(string.text), settings), settings) / settings.sample_rate_hz
        voice = Voice(path="unused.wav", sample_rate_hz=settings.sample_rate_hz, duration_s=seconds,
                      backend="bypass", accompaniment_path=None)
        notes = truth.note_starts
    else:
        sung = synthesise(string, settings)
        truth = sung.truth
        path = folder / f"hymn{seed}.wav"
        write_wav(path, sung.samples, sung.sample_rate_hz)
        voice = Voice(path=str(path), sample_rate_hz=sung.sample_rate_hz,
                      duration_s=len(sung.samples) / sung.sample_rate_hz, backend="bypass",
                      accompaniment_path=None)
        try:
            notes = onsets_run(OnsetsInput(voice=voice, pitch_track=pitch_run(voice),
                                           syllable_times=truth.syllable_times))
        finally:
            path.unlink(missing_ok=True)
    got = run(PulseInput(voice=voice, text=text, syllable_times=truth.syllable_times, note_starts=notes))
    return score(truth.pulse_unit, got), truth.pulse_unit, got


@dataclass(frozen=True)
class Summary:
    """Shares of true sections whose found unit is within 10% (w10) or 20% (w20) of the true one, or
    an octave off: within 10% of twice or half of it."""

    w10: float
    w20: float
    octave: float


def summary(ratios: list[float]) -> Summary:
    n = len(ratios)
    if n == 0:
        return Summary(0.0, 0.0, 0.0)
    return Summary(
        w10=sum(abs(r - 1) <= 0.10 for r in ratios) / n,
        w20=sum(abs(r - 1) <= 0.20 for r in ratios) / n,
        octave=sum(abs(r / 2 - 1) <= 0.10 or abs(2 * r - 1) <= 0.10 for r in ratios) / n,
    )


def realism_bars(stats: Summary, found: int, true: int) -> list[tuple[str, bool]]:
    """The realism bars of PLAN.md item 5, each with whether it holds."""
    return [
        (f"within 10% {stats.w10:.3f} >= 0.75", stats.w10 >= 0.75),
        (f"within 20% {stats.w20:.3f} >= 0.88", stats.w20 >= 0.88),
        (f"octave {stats.octave:.3f} <= 0.02", stats.octave <= 0.02),
        (f"sections found {found} <= {true} true", found <= true),
    ]


def _share(ratios: list[float]) -> str:
    good = sum(abs(r - 1) <= TOLERANCE for r in ratios)
    return f"{good}/{len(ratios)} = {good / len(ratios):.3f}"


def _main(args: argparse.Namespace) -> int:
    if args.count < 1:
        print(f"evaluate: --count must be at least 1, not {args.count}", file=sys.stderr)
        return 2
    seeds = range(args.first_seed, args.first_seed + args.count)
    ratios: dict[int, list[float]] = {}
    good_s = total_s = 0.0  # seconds of true sections whose unit is within 10%, and all of them
    found = true = 0
    with tempfile.TemporaryDirectory() as folder:
        for seed in seeds:
            ratios[seed], truth, got = _hear(seed, Path(folder), args.one_verse, args.true_notes, args.realism)
            for ratio, section in zip(ratios[seed], truth.sections):
                total_s += section.end_s - section.start_s
                good_s += (section.end_s - section.start_s) * (abs(ratio - 1) <= TOLERANCE)
            found, true = found + len(got.sections), true + len(truth.sections)
    every = [r for rs in ratios.values() for r in rs]
    print(f"seeds {seeds.start} to {seeds.stop - 1} ({len(ratios)} hymns, {len(every)} sections)")
    print(f"overall: within 10% in {_share(every)}")
    stats = summary(every)
    print(f"summary: w10 {stats.w10:.3f} w20 {stats.w20:.3f} octave {stats.octave:.3f}")
    groups = {
        "noise": lambda s: "none" if test_hymn(s)[1].noise_snr_db is None else f"{test_hymn(s)[1].noise_snr_db:g} dB",
        "echo": lambda s: "on" if test_hymn(s)[1].echo_rt60_s else "off",
        "sections": lambda s: str(1 + s % 3),
    }
    if not args.realism:  # realistic() sets timing_wobble to 0, so the group only means something in plain mode
        groups = {"wobble": lambda s: f"{test_hymn(s)[1].timing_wobble:g}", **groups}
    for title, key in groups.items():
        labels: dict[str, list[float]] = {}
        for seed, rs in ratios.items():
            labels.setdefault(key(seed), []).extend(rs)
        for label, rs in sorted(labels.items()):
            print(f"{title} {label} ({len(rs)}): within 10% in {_share(rs)}")
    misses = [f"{seed}:{r:.3f}" for seed, rs in ratios.items() for r in rs if abs(r - 1) > TOLERANCE]
    print("misses (seed:ratio): " + (", ".join(misses) if misses else "none"))
    print(f"time-weighted: unit within 10% over {good_s / total_s:.3f} of true-section time")
    print(f"sections found: {found} against {true} true")
    if args.realism:
        bars = realism_bars(stats, found, true)
        for label, held in bars:
            print(f"realism bar {label}: {'PASS' if held else 'FAIL'}")
        ok = all(held for _, held in bars)
        print(f"realism bars: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    share = sum(abs(r - 1) <= TOLERANCE for r in every) / len(every)
    ok = share >= TARGET
    print(f"unit within 10% in at least 95% of sections: {share:.3f} {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.pulse_unit.evaluate")
    parser.add_argument("--first-seed", type=int, default=1000)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--one-verse", action="store_true", help="every line in verse 0")
    parser.add_argument("--realism", action="store_true", help="sing with pitch scatter, uneven levels, "
                        "log-normal timing and tempo drift")
    parser.add_argument("--true-notes", action="store_true", help="use the true note starts, no audio")
    return _main(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())

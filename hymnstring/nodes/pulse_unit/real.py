"""The pulse unit on a real recording: the pitch node, note onsets and this node run on the given
syllable times, then checked against the sanity bars below. No ground truth is needed."""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from hymnstring.contracts import (
    HymnText,
    NoteStarts,
    OnsetsInput,
    PitchTrack,
    PreparedText,
    PulseInput,
    PulseUnit,
    Recording,
    SeparationInput,
    SyllableTimes,
)
from hymnstring.harness import ContractError
from hymnstring.nodes import separation
from hymnstring.nodes.note_onsets import run as onsets_run
from hymnstring.nodes.pitch_contour import run as pitch_run
from hymnstring.nodes.pulse_unit import config, run as pulse_run
from hymnstring.nodes.pulse_unit.unit import durations, split_half
from hymnstring.text import TextError, prepare

# The three bars, in one place. A recording passes when, over the verses with enough notes, the
# largest verse unit over the smallest is at most MAX_RATIO, every verse's median note is between
# MEDIAN_HALVES_MIN and MEDIAN_HALVES_MAX half notes, and the whole hymn's two halves agree to at
# least MIN_SPLIT_HALF.
MAX_RATIO = 1.10
MEDIAN_HALVES_MIN = 1.0
MEDIAN_HALVES_MAX = 2.0
MIN_SPLIT_HALF = 0.8
MIN_VERSE_NOTES = config.MIN_FOR_CONFIDENCE  # a verse with fewer notes is "too few" and not judged


@dataclass(frozen=True)
class Chain:
    pitch_track: PitchTrack
    note_starts: NoteStarts
    pulse: PulseUnit


@dataclass(frozen=True)
class RealPulse:
    """Per verse index, a value or None when the verse has too few notes to judge. `ratio_max_min`
    is 1.0 when fewer than two verses are judged."""

    units_by_verse: dict[int, float | None]
    ratio_max_min: float
    median_note_halves_by_verse: dict[int, float | None]
    split_half_whole: float

    @property
    def passes(self) -> bool:
        medians = [m for m in self.median_note_halves_by_verse.values() if m is not None]
        return (self.ratio_max_min <= MAX_RATIO
                and all(MEDIAN_HALVES_MIN <= m <= MEDIAN_HALVES_MAX for m in medians)
                and self.split_half_whole >= MIN_SPLIT_HALF)


def run_chain(text: PreparedText, recording: Path, syllable_times: SyllableTimes) -> Chain:
    """Pitch, then note onsets on the given syllable times, then the pulse unit."""
    voice = separation.run(SeparationInput(recording=Recording(path=str(recording)), backend="bypass"))
    track = pitch_run(voice)
    notes = onsets_run(OnsetsInput(voice=voice, pitch_track=track, syllable_times=syllable_times))
    pulse = pulse_run(PulseInput(voice=voice, text=text, syllable_times=syllable_times, note_starts=notes))
    return Chain(pitch_track=track, note_starts=notes, pulse=pulse)


def _weighted_median(pairs: list[tuple[float, float]]) -> float:
    pairs = sorted(pairs)
    half = sum(w for _, w in pairs) / 2
    seen = 0.0
    for value, weight in pairs:
        seen += weight
        if seen >= half:
            return value
    return pairs[-1][0]


def _verse_spans(text: PreparedText, syllable_times: SyllableTimes) -> dict[int, tuple[float, float]]:
    """Each verse's span: from its first line's first syllable to its last line's last syllable."""
    at = {t.syllable_index: t for t in syllable_times.syllables}
    spans: dict[int, tuple[float, float]] = {}
    for line in text.lines:
        first, last = at.get(line.first_syllable), at.get(line.last_syllable)
        if first is None or last is None:
            continue
        a, b = spans.get(line.verse_index, (first.start_s, last.end_s))
        spans[line.verse_index] = (min(a, first.start_s), max(b, last.end_s))
    return spans


def check(text: PreparedText, chain: Chain, syllable_times: SyllableTimes) -> RealPulse:
    syllables = syllable_times.syllables
    if not syllables:
        raise ContractError("pulse_unit.real: no syllable times")
    starts, d = durations(chain.note_starts, syllables[-1].end_s)
    inside = (starts >= syllables[0].start_s) & (starts < syllables[-1].end_s)
    starts, d = starts[inside], d[inside]
    units: dict[int, float | None] = {}
    medians: dict[int, float | None] = {}
    for verse, (a, b) in sorted(_verse_spans(text, syllable_times).items()):
        here = (starts >= a) & (starts < b)
        pairs = [(s.half_note_s, min(b, s.end_s) - max(a, s.start_s)) for s in chain.pulse.sections
                 if min(b, s.end_s) > max(a, s.start_s)]
        if here.sum() < MIN_VERSE_NOTES or not pairs:
            units[verse] = medians[verse] = None
            continue
        units[verse] = _weighted_median(pairs)
        medians[verse] = float(np.median(d[here]) / units[verse])
    judged = [u for u in units.values() if u is not None]
    ratio = max(judged) / min(judged) if len(judged) >= 2 else 1.0
    whole = split_half(d) if len(d) else 0.0
    return RealPulse(units_by_verse=units, ratio_max_min=ratio, median_note_halves_by_verse=medians,
                     split_half_whole=whole)


def _flag(ok: bool) -> str:
    return "PASS" if ok else "FAIL"


def _report(result: RealPulse) -> None:
    for verse, unit in result.units_by_verse.items():
        median = result.median_note_halves_by_verse[verse]
        if unit is None:
            print(f"verse {verse}: too few notes")
        else:
            print(f"verse {verse}: unit {unit:.3f} s, median note {median:.2f} half notes")
    print(f"max/min unit {result.ratio_max_min:.3f} (at most {MAX_RATIO:g}): "
          f"{_flag(result.ratio_max_min <= MAX_RATIO)}")
    medians = [m for m in result.median_note_halves_by_verse.values() if m is not None]
    in_range = all(MEDIAN_HALVES_MIN <= m <= MEDIAN_HALVES_MAX for m in medians)
    print(f"median note in [{MEDIAN_HALVES_MIN:g}, {MEDIAN_HALVES_MAX:g}] half notes in every verse: "
          f"{_flag(in_range)}")
    print(f"split-half agreement over the whole hymn {result.split_half_whole:.3f} "
          f"(at least {MIN_SPLIT_HALF:g}): {_flag(result.split_half_whole >= MIN_SPLIT_HALF)}")
    print(f"overall: {_flag(result.passes)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.pulse_unit.real")
    parser.add_argument("--text", required=True, type=Path, help="a HymnText JSON file")
    parser.add_argument("--recording", required=True, type=Path)
    parser.add_argument("--syllable-times", required=True, type=Path, help="a SyllableTimes JSON file")
    args = parser.parse_args(argv)
    try:
        text = prepare(HymnText.model_validate_json(args.text.read_text(encoding="utf-8")))
        times = SyllableTimes.model_validate_json(args.syllable_times.read_text(encoding="utf-8"))
        chain = run_chain(text, args.recording, times)
        result = check(text, chain, times)
    except (OSError, ValueError, ContractError, TextError) as error:  # ValueError covers bad JSON and pydantic errors
        print(f"real: {error}".replace("\n", " "), file=sys.stderr)
        return 2
    _report(result)
    return 0 if result.passes else 1


if __name__ == "__main__":
    raise SystemExit(main())

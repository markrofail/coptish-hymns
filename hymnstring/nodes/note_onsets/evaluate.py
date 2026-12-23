"""Scoring for the note onsets node: note starts matched one-to-one within 50 ms, breaths by overlap."""

import argparse
import json
import math
import statistics
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from hymnstring.contracts import GroundTruth, OnsetsInput, Recording, SeparationInput, SyllableTimes, Voice
from hymnstring.contracts.audio import NoteStarts
from hymnstring.contracts.base import TimeSpan
from hymnstring.harness import ContractError
from hymnstring.nodes import separation
from hymnstring.nodes.note_onsets import config, run
from hymnstring.nodes.pitch_contour import run as pitch_run
from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.synth import random_hymn, synthesise, write_wav

TOLERANCE_S = 0.05
_EPS = 1e-9


def match_pairs(
    truth: Sequence[float], got: Sequence[float], tolerance_s: float = TOLERANCE_S
) -> list[tuple[int, int]]:
    """A maximum one-to-one matching of (truth index, got index) pairs within the tolerance.
    Both inputs must be sorted; two pointers are optimal for equal windows on a line."""
    for name, times in (("truth", truth), ("got", got)):
        if any(b < a for a, b in zip(times, times[1:])):
            raise ValueError(f"{name} times must be sorted ascending")
    pairs, i, j = [], 0, 0
    while i < len(truth) and j < len(got):
        if abs(got[j] - truth[i]) <= tolerance_s + _EPS:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif got[j] < truth[i]:
            j += 1
        else:
            i += 1
    return pairs


@dataclass(frozen=True)
class MatchScore:
    truth: int
    found: int
    matched: int

    @property
    def precision(self) -> float:
        """matched / found, or 1.0 when nothing is found."""
        return self.matched / self.found if self.found else 1.0

    @property
    def recall(self) -> float:
        """matched / truth, or 1.0 when there is nothing to find."""
        return self.matched / self.truth if self.truth else 1.0

    @property
    def f1(self) -> float:
        """Harmonic mean of precision and recall, or 0.0 when both are 0."""
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def __add__(self, other: "MatchScore") -> "MatchScore":
        return MatchScore(
            self.truth + other.truth, self.found + other.found, self.matched + other.matched
        )


def inside(notes: NoteStarts) -> list[float]:
    """Start times of the notes that do not begin a syllable."""
    return [n.start_s for n in notes.notes if n.cause != "syllable_start"]


def _times(notes: NoteStarts, inside_only: bool) -> list[float]:
    return inside(notes) if inside_only else [n.start_s for n in notes.notes]


def score_notes(truth: NoteStarts, got: NoteStarts, inside_only: bool = True) -> MatchScore:
    """Note starts matched within TOLERANCE_S; by default only those inside a syllable count."""
    t, g = _times(truth, inside_only), _times(got, inside_only)
    return MatchScore(len(t), len(g), len(match_pairs(t, g)))


def recall_by_cause(truth: NoteStarts, got: NoteStarts) -> dict[str, tuple[int, int]]:
    """For the truth's inside notes, cause -> (found, total), from the inside-only matching."""
    causes = [n.cause for n in truth.notes if n.cause != "syllable_start"]
    hit = {i for i, _ in match_pairs(inside(truth), inside(got))}
    out: dict[str, tuple[int, int]] = {}
    for i, cause in enumerate(causes):
        found, total = out.get(cause, (0, 0))
        out[cause] = (found + (i in hit), total + 1)
    return out


def _iou(a: TimeSpan, b: TimeSpan) -> float:
    overlap = min(a.end_s, b.end_s) - max(a.start_s, b.start_s)
    if overlap <= 0:
        return 0.0
    return overlap / (max(a.end_s, b.end_s) - min(a.start_s, b.start_s))


def score_breaths(
    truth: Sequence[TimeSpan], got: Sequence[TimeSpan], min_iou: float = 0.5
) -> MatchScore:
    """Spans match when intersection / union is at least min_iou; one-to-one, in time order."""
    matched, i, j = 0, 0, 0
    while i < len(truth) and j < len(got):
        if _iou(truth[i], got[j]) >= min_iou - _EPS:
            matched, i, j = matched + 1, i + 1, j + 1
        elif got[j].end_s < truth[i].end_s:
            j += 1
        else:
            i += 1
    return MatchScore(len(truth), len(got), matched)


def breaths_inside_text(spans: Sequence[TimeSpan], start_s: float, end_s: float) -> list[TimeSpan]:
    """The breaths that lie between the text's first start and last end. A rest after the last note isn't
    between notes, and the node reports no breath outside the text by design."""
    return [b for b in spans if b.start_s >= start_s - _EPS and b.end_s <= end_s + _EPS]


@dataclass(frozen=True)
class NoteTaps:
    """The owner's note starts, sorted, and the window of the recording they tapped."""

    window_s: tuple[float, float]
    taps: tuple[float, ...]


def _number(value: object, what: str) -> float:
    """A finite number; json reads NaN and Infinity, which no time can be."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{what} is not a finite number: {value!r}")
    return float(value)


def read_note_taps(path: str | Path) -> NoteTaps:
    """The tap page's notes document; fields other than window_s and taps are ignored."""
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("the taps file is not a JSON object")
    for key in ("window_s", "taps"):
        if key not in document:
            raise ValueError(f"the taps file has no {key!r}")
    window, taps = document["window_s"], document["taps"]
    if not isinstance(window, list) or len(window) != 2:
        raise ValueError("'window_s' must be a list of two times")
    a, b = _number(window[0], "window start"), _number(window[1], "window end")
    if b <= a:
        raise ValueError(f"the window [{a}, {b}] has no length")
    if not isinstance(taps, list):
        raise ValueError("'taps' must be a list")
    values = [_number(tap, f"tap {i}") for i, tap in enumerate(taps)]
    for i, tap in enumerate(values):
        if not a <= tap <= b:
            raise ValueError(f"tap {i} ({tap}) lies outside the window [{a}, {b}]")
    return NoteTaps((a, b), tuple(sorted(values)))


@dataclass(frozen=True)
class TapScore:
    taps: int
    found: int
    matched: int
    offset_s: float | None
    matched_shifted: int

    @property
    def precision(self) -> float:
        """matched / found, or 1.0 when nothing is found."""
        return MatchScore(self.taps, self.found, self.matched).precision

    @property
    def recall(self) -> float:
        """matched / taps, or 1.0 when there are no taps."""
        return MatchScore(self.taps, self.found, self.matched).recall

    @property
    def f1(self) -> float:
        """F1 at 50 ms."""
        return MatchScore(self.taps, self.found, self.matched).f1

    @property
    def f1_shifted(self) -> float:
        """F1 at 50 ms after removing the median offset."""
        return MatchScore(self.taps, self.found, self.matched_shifted).f1


def score_taps(notes: NoteStarts, taps: NoteTaps) -> TapScore:
    """The node's notes of every cause that start in the window, against the taps."""
    a, b = taps.window_s
    found = [n.start_s for n in notes.notes if a <= n.start_s < b]
    matched = match_pairs(taps.taps, found)
    near = match_pairs(taps.taps, found, 0.15)
    offset = statistics.median(found[j] - taps.taps[i] for i, j in near) if near else None
    shifted = len(match_pairs(taps.taps, [t - offset for t in found])) if offset is not None else 0
    return TapScore(len(taps.taps), len(found), len(matched), offset, shifted)


def hear(seed: int, folder: Path) -> tuple[GroundTruth, NoteStarts]:
    """Sing the seed's hymn under the pitch evaluation's conditions and run the pitch and onsets nodes."""
    sung = synthesise(random_hymn(seed).string, conditions(seed))
    path = folder / f"hymn{seed}.wav"
    write_wav(path, sung.samples, sung.sample_rate_hz)
    voice = Voice(path=str(path), sample_rate_hz=sung.sample_rate_hz,
                  duration_s=len(sung.samples) / sung.sample_rate_hz, backend="bypass",
                  accompaniment_path=None)
    try:
        got = run(OnsetsInput(voice=voice, pitch_track=pitch_run(voice),
                              syllable_times=sung.truth.syllable_times))
    finally:
        path.unlink(missing_ok=True)
    return sung.truth, got


@dataclass(frozen=True)
class _Row:
    seed: int
    inside: MatchScore
    notes: MatchScore
    breaths: MatchScore
    causes: dict[str, tuple[int, int]]


def _collect(seeds: range) -> list[_Row]:
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for seed in seeds:
            truth, got = hear(seed, Path(folder))
            expected = truth.note_starts
            syllables = truth.syllable_times.syllables
            text = breaths_inside_text(expected.breaths, syllables[0].start_s, syllables[-1].end_s)
            rows.append(_Row(seed, score_notes(expected, got), score_notes(expected, got, inside_only=False),
                             score_breaths(text, got.breaths), recall_by_cause(expected, got)))
    return rows


def _pooled(rows: list[_Row]) -> tuple[MatchScore, MatchScore, MatchScore]:
    zero = MatchScore(0, 0, 0)
    return (sum((r.inside for r in rows), zero), sum((r.notes for r in rows), zero),
            sum((r.breaths for r in rows), zero))


def evaluate(seeds: range) -> tuple[MatchScore, MatchScore, MatchScore]:
    """Inside notes, all notes and breaths inside the text, pooled over the seeds."""
    return _pooled(_collect(seeds))


def _line(rows: list[_Row]) -> str:
    inside_, notes, breaths = _pooled(rows)
    return (f"F1 inside syllables {inside_.f1:.3f} (precision {inside_.precision:.3f}, recall "
            f"{inside_.recall:.3f}), all notes {notes.f1:.3f}, breaths inside the text {breaths.f1:.3f}")


def _synthetic(args: argparse.Namespace) -> int:
    if args.count < 1:  # with no hymns, nothing is pooled and every score would read 1.000
        return _fail(f"evaluate: --count must be at least 1, not {args.count}")
    if args.hint_radius is not None:
        if not (math.isfinite(args.hint_radius) and args.hint_radius >= 0):
            return _fail(f"evaluate: --hint-radius must be at least 0, not {args.hint_radius}")
        config.HINT_RADIUS_S = args.hint_radius
    seeds = range(args.first_seed, args.first_seed + args.count)
    rows = _collect(seeds)
    inside_, notes, breaths = _pooled(rows)
    print(f"seeds {seeds.start} to {seeds.stop - 1} ({len(rows)} hymns): {inside_.truth} true notes inside "
          f"syllables, {inside_.found} found; {notes.truth} true notes in all; "
          f"{breaths.truth} true breaths inside the text, {breaths.found} found")
    print(f"overall: {_line(rows)}")
    print(f"counts: inside syllables matched {inside_.matched}/{inside_.truth} true ({inside_.found} found), "
          f"F1 {inside_.f1:.4f}; breaths inside the text matched {breaths.matched}/{breaths.truth} true "
          f"({breaths.found} found)")
    groups = {
        "sample rate": lambda c: f"{c.sample_rate_hz} Hz",
        "noise": lambda c: "none" if c.noise_snr_db is None else f"{c.noise_snr_db:g} dB",
        "echo": lambda c: "on" if c.echo_rt60_s else "off",
    }
    for title, key in groups.items():
        labels: dict[str, list[_Row]] = {}
        for row in rows:
            labels.setdefault(key(conditions(row.seed)), []).append(row)
        for label, members in sorted(labels.items()):
            print(f"{title} {label} ({len(members)}): {_line(members)}")
    totals: dict[str, tuple[int, int]] = {}
    for row in rows:
        for cause, (found, total) in row.causes.items():
            f, t = totals.get(cause, (0, 0))
            totals[cause] = (f + found, t + total)
    for cause, (found, total) in sorted(totals.items()):
        print(f"recall for {cause}: {found}/{total} = {found / total:.3f}")
    ok = inside_.f1 >= 0.9
    print(f"note F1 inside syllables at least 0.9: {inside_.f1:.3f} {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _taps(args: argparse.Namespace) -> int:
    try:
        taps = read_note_taps(args.taps)
        times = SyllableTimes.model_validate_json(args.times.read_text(encoding="utf-8"))
        voice = separation.run(SeparationInput(recording=Recording(path=str(args.recording)), backend="bypass"))
        got = run(OnsetsInput(voice=voice, pitch_track=pitch_run(voice), syllable_times=times))
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(got.model_dump_json(indent=2) + "\n", encoding="utf-8")
        score = score_taps(got, taps)
    except (OSError, ValueError, ContractError) as error:  # ValueError covers bad JSON and pydantic errors
        return _fail(f"evaluate: {error}".replace("\n", " "))
    a, b = taps.window_s
    print(f"{score.taps} taps; {score.found} notes in the window [{a:g}, {b:g}); {score.matched} matched within 50 ms")
    print(f"precision {score.precision:.3f}, recall {score.recall:.3f}, F1 {score.f1:.3f} at 50 ms")
    if score.offset_s is None:
        print("no notes within 150 ms of a tap, so no median offset")
    else:
        print(f"median offset (note minus tap) {score.offset_s * 1000:+.0f} ms; "
              f"F1 after removing it {score.f1_shifted:.3f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.note_onsets.evaluate")
    commands = parser.add_subparsers(dest="command", required=True)
    synthetic = commands.add_parser("synthetic", help="score the node on synthetic hymns")
    synthetic.add_argument("--first-seed", type=int, default=1000)
    synthetic.add_argument("--count", type=int, default=200)
    synthetic.add_argument("--hint-radius", type=float, default=None,
                           help="seconds a cue-free syllable start may move (sets HINT_RADIUS_S; 0 turns it off)")
    synthetic.set_defaults(handler=_synthetic)
    taps = commands.add_parser("taps", help="score the node against the owner's note taps")
    taps.add_argument("--recording", required=True, type=Path)
    taps.add_argument("--times", required=True, type=Path, help="a SyllableTimes JSON file")
    taps.add_argument("--taps", required=True, type=Path, help="the tap page's saved notes document")
    taps.add_argument("--out", type=Path, help="write the node's NoteStarts here")
    taps.set_defaults(handler=_taps)
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())

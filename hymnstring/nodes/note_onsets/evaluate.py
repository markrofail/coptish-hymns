"""Scoring for the note onsets node: note starts matched one-to-one within 50 ms, breaths by overlap."""

import argparse
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from hymnstring.contracts import GroundTruth, OnsetsInput, Voice
from hymnstring.contracts.audio import NoteStarts
from hymnstring.contracts.base import TimeSpan
from hymnstring.nodes.note_onsets import run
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
    seeds = range(args.first_seed, args.first_seed + args.count)
    rows = _collect(seeds)
    inside_, notes, breaths = _pooled(rows)
    print(f"seeds {seeds.start} to {seeds.stop - 1} ({len(rows)} hymns): {inside_.truth} true notes inside "
          f"syllables, {inside_.found} found; {notes.truth} true notes in all; "
          f"{breaths.truth} true breaths inside the text, {breaths.found} found")
    print(f"overall: {_line(rows)}")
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.note_onsets.evaluate")
    commands = parser.add_subparsers(dest="command", required=True)
    synthetic = commands.add_parser("synthetic", help="score the node on synthetic hymns")
    synthetic.add_argument("--first-seed", type=int, default=1000)
    synthetic.add_argument("--count", type=int, default=200)
    synthetic.set_defaults(handler=_synthetic)
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())

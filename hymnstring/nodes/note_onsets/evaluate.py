"""Scoring for the note onsets node: note starts matched one-to-one within 50 ms, breaths by overlap."""

from collections.abc import Sequence
from dataclasses import dataclass

from hymnstring.contracts.audio import NoteStarts
from hymnstring.contracts.base import TimeSpan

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

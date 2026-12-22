"""Syllable times to the windows the review page highlights.

Times are seconds of the recording. Nothing here is pitch or tempo.
"""

from dataclasses import asdict, dataclass

from hymnstring.contracts.audio import SyllableTimes
from hymnstring.notation import Hymn, syllable_count


@dataclass(frozen=True)
class Window:
    start_s: float
    end_s: float


@dataclass(frozen=True)
class SyllableWindow:
    index: int
    start_s: float
    end_s: float


@dataclass(frozen=True)
class PhraseWindow:
    phrase_id: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Timeline:
    syllables: tuple[SyllableWindow, ...]
    phrases: tuple[PhraseWindow, ...]
    catch_all: tuple[Window, ...]
    warnings: tuple[str, ...]

    def to_json(self) -> dict:
        return {
            "syllables": [asdict(s) for s in self.syllables],
            "phrases": [asdict(p) for p in self.phrases],
            "catch_all": [asdict(w) for w in self.catch_all],
            "warnings": list(self.warnings),
        }


def build_timeline(hymn: Hymn, times: SyllableTimes | None) -> Timeline:
    """A phrase runs from its first syllable to the next phrase's first syllable.

    The last phrase runs to its last timed syllable's end. A phrase with no
    syllable of its own, or whose first syllable has no time, gets no window.
    """
    if times is None:
        return Timeline((), (), (), ())
    counts = [syllable_count(phrase) for phrase in hymn.phrases]
    total = sum(counts)
    syllables = tuple(
        SyllableWindow(t.syllable_index, t.start_s, t.end_s)
        for t in times.syllables
        if t.syllable_index < total
    )
    by_index = {s.index: s for s in syllables}
    warnings = []
    if len(times.syllables) != total:
        warnings.append(
            f"the times hold {len(times.syllables)} syllables but the string has {total}"
            + (
                "; the extra times are dropped"
                if len(times.syllables) > total
                else "; the rest stay unlit"
            )
        )
    own = []  # (phrase_id, first window, last window) for phrases with a timed first syllable
    first = 0
    for phrase, count in zip(hymn.phrases, counts):
        if count and first in by_index:
            timed = [by_index[i] for i in range(first, first + count) if i in by_index]
            own.append((phrase.phrase_id, by_index[first], timed[-1]))
        first += count
    phrases = tuple(
        PhraseWindow(pid, head.start_s, own[n + 1][1].start_s if n + 1 < len(own) else tail.end_s)
        for n, (pid, head, tail) in enumerate(own)
    )
    catch_all = tuple(Window(s.start_s, s.end_s) for s in times.catch_all)
    return Timeline(syllables, phrases, catch_all, tuple(warnings))

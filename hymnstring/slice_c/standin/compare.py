"""Like-for-like round trips of the stand-in's string and the chain's (stand-in, not a cantor). The joined figure keeps
the chain's joins on phrase-relative readings, so drift builds up along a chain; these helpers drop every join (one
chain per phrase) and, separately, redraw with the step the readers themselves wrote."""

import dataclasses
from statistics import median

from hymnstring.contracts import HymnString, PreparedText, StepSize
from hymnstring.notation import parse_line, write_line
from hymnstring.slice_c.standin.readings import Reading
from hymnstring.slice_c.standin.trace import RunFiles


def without_joins(string: HymnString) -> HymnString:
    """The same phrases, each with no join, so each is its own chain."""
    phrases = []
    for p in string.phrases:
        line = dataclasses.replace(parse_line(f"{p.phrase_id} {p.direction}: {p.notation}"), join=None)
        phrases.append({"phrase_id": p.phrase_id, "direction": p.direction,
                        "notation": write_line(line).removeprefix(f"{p.phrase_id} {p.direction}: ")})
    return HymnString.model_validate({"format_version": string.format_version, "phrases": phrases})


def reader_step_by_verse(a: Reading, b: Reading, text: PreparedText) -> dict[int, float]:
    """The median of the readers' step_cents over their phrases in each verse."""
    found: dict[int, list[float]] = {}
    for reading in (a, b):
        for pid, phrase in reading.phrases.items():
            if phrase.step_cents is None:
                continue
            verse = text.lines[int(pid[1:]) - 1].verse_index
            found.setdefault(verse, []).append(phrase.step_cents)
    return {verse: float(median(values)) for verse, values in found.items()}


def with_verse_steps(run: RunFiles, steps: dict[int, float], text: PreparedText | None = None) -> RunFiles:
    """`run` with one step section per verse, each from the verse's first syllable to the next verse's. The pulse
    sections stay as the node wrote them."""
    text = text or run.text
    start_of = {t.syllable_index: t.start_s for t in run.times.syllables}
    verses = sorted({line.verse_index for line in text.lines} & set(steps))
    firsts = []
    for verse in verses:
        index = min(line.first_syllable for line in text.lines if line.verse_index == verse)
        firsts.append(start_of.get(index, 0.0))
    end = max(max(t.end_s for t in run.times.syllables), len(run.track.f0_hz) * run.track.hop_s) + 1.0
    sections = []
    for i, verse in enumerate(verses):
        start = 0.0 if i == 0 else firsts[i]
        stop = firsts[i + 1] if i + 1 < len(verses) else end
        if stop > start:
            sections.append({"start_s": start, "end_s": stop, "step_cents": steps[verse], "confidence": 1.0})
    return dataclasses.replace(run, step=StepSize(sections=tuple(sections)))

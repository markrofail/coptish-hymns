"""Seeds: repeated text lines and library motifs say where to look for a repeat (D6).

A seed only names candidates. Each is kept when the sung notes agree with it within `SEEDED_EDITS` edits."""

import bisect
from collections.abc import Mapping, Sequence
from fractions import Fraction

from hymnstring.contracts import HymnString, LibraryEntry, PreparedText, PulseUnit, SyllableTimes
from hymnstring.notation import FlatNote, FlatPause, Syllable, parse_hymn, walk_chains
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.notes import Features, MeasuredNote, _section
from hymnstring.nodes.pattern_miner.patterns import Draft, Range, classify
from hymnstring.nodes.pattern_miner.similar import Match, compare_ranges


def line_ranges(text: PreparedText, notes: Sequence[MeasuredNote]) -> list[Range | None]:
    """Per line, the note range [a, b) of the notes whose syllable lies in the line's syllables, or None."""
    out: list[Range | None] = []
    for line in text.lines:
        idx = [i for i, n in enumerate(notes) if line.first_syllable <= n.syllable <= line.last_syllable]
        out.append((idx[0], idx[-1] + 1) if idx else None)
    return out


def _root(text: PreparedText, index: int) -> int:
    while text.lines[index].repeat_of is not None:
        index = text.lines[index].repeat_of
    return index


def text_drafts(text: PreparedText, notes: Sequence[MeasuredNote], f: Features, yard: Mapping[int, float]) -> list[Draft]:
    """Lines that repeat a root line are compared with the earlier lines of the same root; each anchor line that
    other lines match becomes one pattern named text-<anchor line index>. Lines with no notes, or fewer than
    MIN_NOTES, are skipped."""
    ranges = line_ranges(text, notes)
    groups: dict[int, list[int]] = {}
    for line in text.lines:
        groups.setdefault(_root(text, line.index), []).append(line.index)
    out: list[Draft] = []
    for lines in groups.values():
        anchors: list[int] = []
        linked: dict[int, list[tuple[int, Match]]] = {}
        for k in lines:
            r = ranges[k]
            if r is None or r[1] - r[0] < config.MIN_NOTES:
                continue
            for a in anchors:
                m = compare_ranges(
                    f, ranges[a], r, config.PITCH_TOL, config.LENGTH_TOL, config.MIN_NOTES, config.SEEDED_EDITS
                )
                if m is not None:
                    linked[a].append((k, m))
                    break
            else:
                anchors.append(k)
                linked[k] = []
        for a in anchors:
            if linked[a]:
                members = [ranges[a]] + [ranges[k] for k, _ in linked[a]]
                links = [(0, n + 1, m) for n, (_, m) in enumerate(linked[a])]
                out += classify(members, links, notes, yard, "text", f"text-{a}")
    return out


def motif_spans(string: HymnString, text: PreparedText, times: SyllableTimes) -> dict[int, list[tuple[float, float]]]:
    """Motif label to the time spans of its uses, in order. A syllable's written extent runs from its first note
    to the end of its last note and is scaled onto the syllable's window. {} if the string has a different
    number of syllables than the text."""
    events = []  # (flat event, written start, written end, syllable index)
    uses = []  # (label, global first event, global end event)
    syl = -1
    clock = Fraction(0)
    for chained in walk_chains(parse_hymn(string.text)):
        base = len(events)
        for e in chained.flat.events:
            if isinstance(e, FlatNote) and isinstance(e.lyric, Syllable):
                syl += 1
            events.append((e, clock, clock + e.length, syl))
            clock += e.length
        uses += [(u.label, base + u.first_event, base + u.end_event) for u in chained.flat.motifs]
    if syl + 1 != len(text.syllables) or len(times.syllables) != len(text.syllables):
        return {}
    first: dict[int, Fraction] = {}
    last: dict[int, Fraction] = {}
    for e, a, b, s in events:
        if s >= 0 and isinstance(e, FlatNote):
            first.setdefault(s, a)
            last[s] = b

    def at(position: Fraction, s: int) -> float:
        w = times.syllables[s]
        extent = last[s] - first[s]
        share = min(max((position - first[s]) / extent, 0), 1)
        return w.start_s + float(share) * (w.end_s - w.start_s)

    out: dict[int, list[tuple[float, float]]] = {}
    for label, lo, hi in uses:
        notes_in = [x for x in events[lo:hi] if x[3] >= 0 and isinstance(x[0], FlatNote)]
        if not notes_in:
            continue
        _, a, _, s0 = notes_in[0]
        _, _, b, s1 = notes_in[-1]
        out.setdefault(label, []).append((at(a, s0), at(b, s1)))
    return out


def library_drafts(
    library: LibraryEntry | None,
    text: PreparedText,
    times: SyllableTimes,
    notes: Sequence[MeasuredNote],
    f: Features,
    yard: Mapping[int, float],
    pulse: PulseUnit,
) -> list[Draft]:
    """Patterns from the motifs of the library's last string (D6). A use covers the notes starting inside its
    span, which may be off by EDGE_HALF_NOTES half notes either way. The first use is the anchor and the others
    are kept when they match it; a label with two or more kept uses is one pattern named library-<label>."""
    if library is None or not library.strings:
        return []
    starts = [n.start_s for n in notes]
    out: list[Draft] = []
    for label, spans in sorted(motif_spans(library.strings[-1], text, times).items()):
        ranges: list[Range] = []
        for s, e in spans:
            half = pulse.sections[_section(pulse.sections, s)].half_note_s
            w = config.EDGE_HALF_NOTES * half
            a, b = bisect.bisect_left(starts, s - w), bisect.bisect_left(starts, e - w)
            ranges.append((a, b))
        if len(ranges) < 2 or ranges[0][1] - ranges[0][0] < config.MIN_NOTES:
            continue
        members, links = [ranges[0]], []
        for r in ranges[1:]:
            if r[1] - r[0] < config.MIN_NOTES or r[0] < members[-1][1]:
                continue
            m = compare_ranges(f, ranges[0], r, config.PITCH_TOL, config.LENGTH_TOL, config.MIN_NOTES, config.SEEDED_EDITS)
            if m is not None:
                members.append(r)
                links.append((0, len(members) - 1, m))
        if links:
            out += classify(members, links, notes, yard, "library", f"library-{label}")
    return out

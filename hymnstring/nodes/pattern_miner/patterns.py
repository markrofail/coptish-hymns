"""Patterns from matches: occurrences, their level offsets and kind (D5), and score (D8).

Offsets are in yardsticks of the same hymn, never absolute pitch."""

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from hymnstring.contracts import Patterns
from hymnstring.contracts.base import TimeSpan
from hymnstring.contracts.judgement import Pattern
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.notes import MeasuredNote
from hymnstring.nodes.pattern_miner.similar import Match, occurrences

Range = tuple[int, int]


@dataclass(frozen=True)
class Draft:
    """A pattern before it has times: note ranges in time order, and where it came from."""

    seed: Literal["text", "library", "audio"]
    kind: Literal["exact", "near", "rising", "falling"]
    occurrences: tuple[Range, ...]
    score: float
    name: str | None
    # each occurrence's offset in yardsticks from the first, from the links (classify); None when not known
    levels: tuple[float, ...] | None = None


def link_offset(m: Match, notes: Sequence[MeasuredNote], yard: Mapping[int, float]) -> float | None:
    """The median of (c_b - c_a) / yard over the pairs whose two pitches are known; None if there are none."""
    diffs = [
        (notes[b].cents - notes[a].cents) / yard[notes[a].section]
        for a, b in m.pairs
        if notes[a].cents is not None and notes[b].cents is not None
    ]
    return float(np.median(diffs)) if diffs else None


def _score(m: Match) -> float:
    """D8: aligned agreeing pairs over the note count of the longer occurrence."""
    return min(1.0, len(m.pairs) / max(m.a[1] - m.a[0], m.b[1] - m.b[0]))


def _spread(values: Sequence[float]) -> float:
    return max(values) - min(values)


def classify(
    ranges: list[Range],
    links: list[tuple[int, int, Match]],
    notes: Sequence[MeasuredNote],
    yard: Mapping[int, float],
    seed: Literal["text", "library", "audio"],
    name: str | None,
) -> list[Draft]:
    """Drafts for one connected group of ranges. `links` are (i, j, match) with the match's first range in
    ranges[i] and its second in ranges[j]. Offsets come from a breadth-first walk from the earliest range."""
    if len(ranges) < 2:
        return []
    near = {i: [] for i in range(len(ranges))}
    for i, j, m in links:
        delta = link_offset(m, notes, yard)
        if delta is None:
            continue  # no pitched pair, so no evidence of any level: not 0.0, which would read as "same level"
        near[i].append((j, delta))
        near[j].append((i, -delta))
    first = min(range(len(ranges)), key=lambda k: ranges[k])
    offset = {first: 0.0}
    queue = deque([first])
    while queue:
        i = queue.popleft()
        for j, delta in near[i]:
            if j not in offset:
                offset[j] = offset[i] + delta
                queue.append(j)
    order = sorted(offset, key=lambda k: ranges[k])
    offs = [offset[k] for k in order]
    steps = np.diff(offs)
    if len(order) >= 2 and (steps >= config.RISE_MIN).all():
        return _drafts(seed, "rising", [order], ranges, links, name, offset)
    if len(order) >= 2 and (steps <= -config.RISE_MIN).all():
        return _drafts(seed, "falling", [order], ranges, links, name, offset)
    groups = [order] if _spread(offs) < config.RISE_MIN else _same_level_groups(order, offset)
    return _drafts(seed, None, groups, ranges, links, name, offset)


def _drafts(seed, kind, groups, ranges, links, name, offset) -> list[Draft]:
    out = []
    for g in groups:
        g = _distinct(g, ranges)
        if len(g) >= 2:
            out.append(_draft(seed, kind, g, ranges, links, name, offset))
    return out


def _distinct(members: list[int], ranges: list[Range]) -> list[int]:
    """Members in time order with any that shares a note with an earlier kept one left out, so that no note sits
    in two occurrences of a pattern (the later scoring needs distinct occurrences)."""
    kept: list[int] = []
    for k in members:
        if not kept or ranges[k][0] >= ranges[kept[-1]][1]:
            kept.append(k)
    return kept


def _same_level_groups(order: list[int], offset: Mapping[int, float]) -> list[list[int]]:
    """Split a mixed cluster by offset into groups whose offsets lie within RISE_MIN; time order is kept in each."""
    groups: list[list[int]] = []
    for k in sorted(order, key=lambda k: offset[k]):
        if groups and offset[k] - offset[groups[-1][0]] < config.RISE_MIN:
            groups[-1].append(k)
        else:
            groups.append([k])
    return [sorted(g, key=order.index) for g in groups]


def _draft(seed, kind, members, ranges, links, name, offset) -> Draft:
    inside = set(members)
    mine = [m for i, j, m in links if i in inside and j in inside] or [m for _, _, m in links]
    if kind is None:
        sizes = {ranges[k][1] - ranges[k][0] for k in members}
        kind = "near" if len(sizes) > 1 or any(m.edits for m in mine) else "exact"
    score = float(np.mean([_score(m) for m in mine]))
    levels = tuple(offset[k] - offset[members[0]] for k in members)
    return Draft(seed, kind, tuple(ranges[k] for k in members), score, name, levels)


def _iou(a: Range, b: Range) -> float:
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    return inter / ((a[1] - a[0]) + (b[1] - b[0]) - inter)


def _cut(m: Match) -> list[tuple[Range, Range, Match]]:
    """The links of a match: one, or for a periodic match one between each pair of consecutive copies, holding
    the pairs whose first note lies in the earlier copy."""
    copies = occurrences(m)
    if len(copies) == 2:
        return [(copies[0], copies[1], m)]
    out = []
    for lo, hi in zip(copies, copies[1:]):
        pairs = tuple(p for p in m.pairs if lo[0] <= p[0] < lo[1])
        out.append((lo, hi, Match(lo, hi, pairs, m.edits)))
    return out


def audio_drafts(matches: list[Match], notes: Sequence[MeasuredNote], yard: Mapping[int, float]) -> list[Draft]:
    """Drafts from the audio's own matches: occurrences that overlap by at least OCC_IOU are one node, and each
    connected group of nodes becomes one or more patterns."""
    cut = [link for m in matches for link in _cut(m)]
    every = sorted({r for a, b, _ in cut for r in (a, b)}, key=lambda r: (-(r[1] - r[0]), r[0]))
    reps: list[Range] = []
    node_of: dict[Range, int] = {}
    for r in every:
        best = max(range(len(reps)), key=lambda k: _iou(r, reps[k]), default=None)
        if best is not None and _iou(r, reps[best]) >= config.OCC_IOU:
            node_of[r] = best
        else:
            node_of[r] = len(reps)
            reps.append(r)
    edges = [(node_of[a], node_of[b], m) for a, b, m in cut if node_of[a] != node_of[b]]
    parent = list(range(len(reps)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j, _ in edges:
        parent[find(i)] = find(j)
    drafts: list[Draft] = []
    for root in sorted({find(i) for i, _, _ in edges}, key=lambda r: min(reps[k] for k in range(len(reps)) if find(k) == r)):
        ids = sorted((k for k in range(len(reps)) if find(k) == root), key=lambda k: reps[k])
        place = {k: x for x, k in enumerate(ids)}
        group = [(place[i], place[j], m) for i, j, m in edges if find(i) == root]
        drafts += classify([reps[k] for k in ids], group, notes, yard, "audio", None)
    return drafts


def to_patterns(drafts: list[Draft], notes: Sequence[MeasuredNote]) -> Patterns:
    """The contract's patterns, in time order of their first occurrence; audio drafts are named audio-1, audio-2, ...;
    the second and later drafts of one seed name get .2, .3, ..."""
    out = []
    audio = 0
    used: dict[str, int] = {}
    for d in sorted(drafts, key=lambda d: d.occurrences[0]):
        if d.seed == "audio":
            audio += 1
            ident = f"audio-{audio}"
        else:
            ident = d.name
        used[ident] = used.get(ident, 0) + 1
        if used[ident] > 1:  # a split cluster gives several groups one name: text-0, text-0.2, text-0.3
            ident = f"{ident}.{used[ident]}"
        spans = tuple(TimeSpan(start_s=notes[a].start_s, end_s=notes[b - 1].end_s) for a, b in d.occurrences)
        out.append(Pattern(pattern_id=ident, kind=d.kind, seed=d.seed, score=d.score, occurrences=spans))
    return Patterns(patterns=tuple(out))


def _overlap(a: Range, b: Range) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _class(d: Draft) -> str:
    return d.kind if d.kind in ("rising", "falling") else "level"


def merge(drafts: list[Draft]) -> list[Draft]:
    """D7, for drafts in the order library, text, audio. A draft whose class (same-level, rising or falling)
    and one occurrence (IoU of at least OCC_IOU) match a kept draft joins it, and the kept draft's seed, name and
    score stay:
    - a same-level one adds the occurrences that touch none of the kept ones (a partial overlap is dropped, so
      every occurrence stays distinct);
    - a rising or falling audio one joining a seed draft adds its occurrences that touch none of the kept ones,
      but only if the union still climbs (or falls) by RISE_MIN at each step in time order (`_climb`; D7 as
      amended 2026-12-22). Otherwise, and for any other rising or falling duplicate, it adds nothing and is dropped."""
    kept: list[Draft] = []
    for d in drafts:
        home = next(
            (
                k
                for k, e in enumerate(kept)
                if _class(e) == _class(d) and any(_iou(a, b) >= config.OCC_IOU for a in e.occurrences for b in d.occurrences)
            ),
            None,
        )
        if home is None:
            kept.append(d)
        elif _class(d) == "level":
            e = kept[home]
            added = [o for o in d.occurrences if not any(_overlap(o, x) for x in e.occurrences)]
            if added:
                occ = tuple(sorted(e.occurrences + tuple(added)))
                same_size = len({b - a for a, b in occ}) == 1
                kind = "near" if e.kind == "near" or d.kind == "near" or not same_size else "exact"
                kept[home] = Draft(e.seed, kind, occ, e.score, e.name)
        elif d.seed == "audio" and kept[home].seed != "audio":
            kept[home] = _climb(kept[home], d) or kept[home]
    return kept


def _climb(e: Draft, d: Draft) -> Draft | None:
    """The seed draft e with the occurrences of the rising or falling audio draft d that touch none of e's, or None
    if none are added or the union, in time order, doesn't move by at least RISE_MIN in e's direction at every
    step. Levels are the audio links' offsets (d.levels): an occurrence of e that one of d's matches (IoU of at
    least OCC_IOU) takes that one's level, and one d lacks takes its own offset in e, shifted by the median
    difference over the occurrences they share. Without levels on both, None."""
    if e.levels is None or d.levels is None:
        return None
    added = [(o, lv) for o, lv in zip(d.occurrences, d.levels) if not any(_overlap(o, x) for x in e.occurrences)]
    if not added:
        return None
    twin: dict[int, float] = {}  # index in e -> the level of the occurrence of d that matches it
    for i, x in enumerate(e.occurrences):
        j = max(range(len(d.occurrences)), key=lambda j: _iou(x, d.occurrences[j]))
        if _iou(x, d.occurrences[j]) >= config.OCC_IOU:
            twin[i] = d.levels[j]
    if not twin:
        return None
    shift = float(np.median([twin[i] - e.levels[i] for i in twin]))
    placed = sorted([(x, twin.get(i, e.levels[i] + shift)) for i, x in enumerate(e.occurrences)] + added)
    steps = np.diff([lv for _, lv in placed])
    sign = 1.0 if e.kind == "rising" else -1.0
    if not (sign * steps >= config.RISE_MIN).all():
        return None
    first = placed[0][1]
    return Draft(e.seed, e.kind, tuple(o for o, _ in placed), e.score, e.name, tuple(lv - first for _, lv in placed))

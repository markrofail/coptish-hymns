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
        delta = link_offset(m, notes, yard) or 0.0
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
        return [_draft(seed, "rising", order, ranges, links, name)]
    if len(order) >= 2 and (steps <= -config.RISE_MIN).all():
        return [_draft(seed, "falling", order, ranges, links, name)]
    groups = [order] if _spread(offs) < config.RISE_MIN else _same_level_groups(order, offset)
    return [_draft(seed, None, g, ranges, links, name) for g in groups if len(g) >= 2]


def _same_level_groups(order: list[int], offset: Mapping[int, float]) -> list[list[int]]:
    """Split a mixed cluster by offset into groups whose offsets lie within RISE_MIN; time order is kept in each."""
    groups: list[list[int]] = []
    for k in sorted(order, key=lambda k: offset[k]):
        if groups and offset[k] - offset[groups[-1][0]] < config.RISE_MIN:
            groups[-1].append(k)
        else:
            groups.append([k])
    return [sorted(g, key=order.index) for g in groups]


def _draft(seed, kind, members, ranges, links, name) -> Draft:
    inside = set(members)
    mine = [m for i, j, m in links if i in inside and j in inside] or [m for _, _, m in links]
    if kind is None:
        sizes = {ranges[k][1] - ranges[k][0] for k in members}
        kind = "near" if len(sizes) > 1 or any(m.edits for m in mine) else "exact"
    score = float(np.mean([_score(m) for m in mine]))
    return Draft(seed, kind, tuple(ranges[k] for k in members), score, name)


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
    """The contract's patterns, in time order of their first occurrence; audio drafts are named audio-1, audio-2, ..."""
    out = []
    audio = 0
    for d in sorted(drafts, key=lambda d: d.occurrences[0]):
        if d.seed == "audio":
            audio += 1
            ident = f"audio-{audio}"
        else:
            ident = d.name
        spans = tuple(TimeSpan(start_s=notes[a].start_s, end_s=notes[b - 1].end_s) for a, b in d.occurrences)
        out.append(Pattern(pattern_id=ident, kind=d.kind, seed=d.seed, score=d.score, occurrences=spans))
    return Patterns(patterns=tuple(out))

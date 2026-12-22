"""The planted test set (D11-D13): synthetic hymns with repeats of known kind and seed, and look-alikes that are not.

A hymn is drawn, written, and checked at the test set's own fixed tolerances. It is kept only when the matcher,
run on the written notes, finds nothing but the planted repeats. The constants below belong to the test set and
not to the miner's config: the miner must never look for a match the test set didn't rule out."""

import math
import random
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from hymnstring.contracts import HymnString, LibraryEntry, MinerInput, PreparedText, SynthSettings
from hymnstring.contracts.judgement import PhraseString
from hymnstring.contracts.synth import SynthSection
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.notes import written_features
from hymnstring.nodes.pattern_miner.similar import compare_ranges, find_matches, occurrences
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.notation import parse_hymn
from hymnstring.synth import SynthError, build_score, realistic, true_values

GEN_PITCH_TOL = 0.5  # two intervals agree when they differ by at most this many levels
GEN_LENGTH_TOL = math.log2(1.5)  # two lengths agree when their log2 differ by at most this
GEN_MIN_NOTES = 5
GEN_MIN_NEAR = 8
GEN_AUDIO_EDITS = 1
GEN_SEEDED_EDITS = 2
# Hymns drawn for one seed before giving up. Attempt n's RNG is keyed by seed and n, so raising this changes no
# hymn already drawn. Dev figures (attempts to a clean hymn): lean seeds mean 48.9, max 187 (seed 3215); non-lean
# seeds mean 10.6, max 71. At 200 a lean seed gave up about 1.6% of the time.
MAX_ATTEMPTS = 2000

LOW, HIGH = -5, 5  # every note's hymn level stays between these
FIRST_SEED = 3000
MOVE_CHOICES, MOVE_WEIGHTS = (-2, -1, 0, 1, 2), (1, 3, 2, 3, 1)
LENGTH_CHOICES, LENGTH_WEIGHTS = (1, 2, 3, 4), (3, 4, 1, 2)
CONSONANTS, VOWELS = "ⲃⲅⲇⲕⲗⲙⲛⲡⲣⲥⲧϣϩ", "ⲁⲉⲓⲟ"
WOBBLES, DRIFTS = (0.0, 0.05, 0.10, 0.15), (0.0, 10.0, -10.0)  # D12, by seed
DISTRACTOR_TRIES = 20
LEAN_SHARE = 0.125  # seeds that plant a library marking only part of a rising or falling run


@dataclass(frozen=True)
class PlantedPattern:
    seed: Literal["text", "library", "audio"]
    kind: Literal["exact", "near", "rising", "falling"]
    occurrences: tuple[tuple[int, int], ...]  # written note ranges [start, end), in time order
    # the library marks this many leading occurrences (0 for other seeds); out of repr and ==, so the pinned set holds
    marked: int = field(default=0, repr=False, compare=False)


@dataclass(frozen=True)
class Distractor:
    what: Literal["contour", "rhythm", "prefix", "text", "library"]
    source: tuple[int, int]
    copy: tuple[int, int]


@dataclass(frozen=True)
class MinerCase:
    string: HymnString
    settings: SynthSettings
    text: PreparedText
    library: LibraryEntry | None
    planted: tuple[PlantedPattern, ...]
    distractors: tuple[Distractor, ...]
    levels: tuple[int, ...]  # each written note's hymn level
    lengths: tuple[int, ...]  # and its length in half notes


# ---- the check


def _same_shape(levels, lengths, a, b) -> bool:
    """True when two occurrences differ by no more than a level shift (the interval into the first note is free)."""
    if a[1] - a[0] != b[1] - b[0]:
        return False
    steps = [[x - y for x, y in zip(levels[r[0] + 1 : r[1]], levels[r[0] : r[1] - 1])] for r in (a, b)]
    return steps[0] == steps[1] and lengths[a[0] : a[1]] == lengths[b[0] : b[1]]


def check(case: MinerCase) -> list[str]:
    """Problems with the case, empty when it is clean: a match no planted pattern explains, a planted link the
    matcher can't see, or a text or library look-alike the seeded comparison would accept."""
    f = written_features(case.levels, case.lengths)
    matches = find_matches(f, GEN_PITCH_TOL, GEN_LENGTH_TOL, GEN_MIN_NOTES, GEN_MIN_NEAR, GEN_AUDIO_EDITS)
    covers = [{i for a, b in p.occurrences for i in range(a, b)} for p in case.planted]
    problems = []
    for m in matches:
        ranges = occurrences(m)
        if not any(all(set(range(a + 1, b - 1)) <= cover for a, b in ranges) for cover in covers):
            problems.append(f"unexplained match {ranges} with {m.edits} edits")
    for n, p in enumerate(case.planted):
        for a, b in zip(p.occurrences, p.occurrences[1:]):
            want = 0 if _same_shape(case.levels, case.lengths, a, b) else 1
            need = min(a[1] - a[0], b[1] - b[0]) - 2 - want
            if not any(m.edits == want and _linked(m, a, b) >= need for m in matches):
                problems.append(f"pattern {n}: no link with {want} edits between {a} and {b}")
    for d in case.distractors:
        if d.what in ("text", "library"):
            ranges = (d.source, d.copy)
            if compare_ranges(f, *ranges, GEN_PITCH_TOL, GEN_LENGTH_TOL, GEN_MIN_NOTES, GEN_SEEDED_EDITS + 1):
                problems.append(f"the {d.what} look-alike {ranges} matches its source")
    return problems


def _linked(m, a, b) -> int:
    """How many of the match's aligned pairs run from occurrence a to occurrence b, either way round."""
    inside = lambda i, r: r[0] <= i < r[1]  # noqa: E731
    return sum((inside(i, a) and inside(j, b)) or (inside(i, b) and inside(j, a)) for i, j in m.pairs)


# ---- drawing


@dataclass
class _N:
    """One written note while the hymn is drawn."""

    level: int
    length: int
    vib: bool
    start: bool = False  # starts a syllable
    syl: str | None = None


@dataclass
class _Seg:
    """Notes of one phrase that belong together: background, or one occurrence. `lib` is how the library string
    writes them when that differs from the sung notes, and `lib_src` the sung note each of its notes takes its
    syllable from."""

    notes: list[_N]
    tag: str | None = None
    lib: list[_N] | None = None
    lib_src: list[int | None] | None = None
    first: int = 0  # index of the first note in the hymn
    pat: int | None = None
    occ: int | None = None
    dist: "_Dist | None" = None


Shape = list[tuple[int, int, bool]]  # (level above the first note, length, vibrato)


@dataclass
class _Occ:
    notes: Shape
    slot: list[int]  # the source note each sung note stands for
    nosyl: set[int]  # sung notes that start no syllable, as the second half of a split


@dataclass(eq=False)  # two patterns drawn alike are still two
class _Pat:
    seed: str
    kind: str
    body: Shape
    occs: list[_Occ]
    shifts: list[int]  # each occurrence's start level above the first's
    adjacent: bool = False
    cover: int = 0  # the library marks this many leading occurrences
    flags: list[bool] | None = None  # text: which source notes start a syllable
    texts: list[str] | None = None  # text: the syllables, in order
    start: int = 0
    hosts: list[int] | None = None
    ranges: list[tuple[int, int]] | None = None


@dataclass
class _Dist:
    what: str
    source: int | None = None  # index of the pattern whose first occurrence is copied
    host: int = 0
    shape: Shape | None = None
    source_phrase: int = 0


def _step(rng, level: int) -> int:
    for _ in range(20):
        new = level + rng.choices(MOVE_CHOICES, MOVE_WEIGHTS)[0]
        if LOW <= new <= HIGH:
            return new
    return level


def _walk(rng, count: int, lo: int, hi: int, first: int = 0) -> list[int]:
    """Levels of a background walk that stay within lo..hi."""
    out = [first]
    for _ in range(count - 1):
        for _ in range(20):
            new = out[-1] + rng.choices(MOVE_CHOICES, MOVE_WEIGHTS)[0]
            if lo <= new <= hi:
                break
        else:
            new = out[-1]
        out.append(new)
    return out


def _draw_length(rng) -> int:
    return rng.choices(LENGTH_CHOICES, LENGTH_WEIGHTS)[0]


def _syllable(rng) -> str:
    return rng.choice(CONSONANTS) + rng.choice(VOWELS)


def _clean_body(shape: Shape) -> bool:
    """A body with at least two moves that doesn't repeat itself, so the matcher finds only its copies."""
    levels = [r for r, _, _ in shape]
    if sum(a != b for a, b in zip(levels, levels[1:])) < 2:
        return False
    f = written_features(levels, [n for _, n, _ in shape])
    return not find_matches(f, GEN_PITCH_TOL, GEN_LENGTH_TOL, GEN_MIN_NOTES, GEN_MIN_NEAR, GEN_AUDIO_EDITS)


def _body(rng, size: int, reach: int) -> Shape:
    for _ in range(30):
        levels = _walk(rng, size, -reach, reach)
        shape = [(r, _draw_length(rng), rng.random() < 0.15) for r in levels]
        if _clean_body(shape):
            return shape
    return shape


def _edited(rng, body: Shape, flags: list[bool] | None = None) -> _Occ:
    """The body with one stretch (x2 or x1/2), split or merge on an inner note, at least 2 from either end. A split's
    second note starts no syllable, and with `flags` a merge only takes in a note that starts none."""
    m = len(body)
    options: dict[str, list[tuple[int, float]]] = {"stretch": [], "split": [], "merge": []}
    for i in range(2, m - 2):
        _, length, vib = body[i]
        options["stretch"].append((i, 2))
        if length % 2 == 0:
            options["stretch"].append((i, 0.5))
        if length >= 2 and not vib:
            options["split"].append((i, 0))
    for i in range(2, m - 3):
        (la, _, va), (lb, _, vb) = body[i], body[i + 1]
        if la == lb and not va and not vb and (flags is None or not flags[i + 1]):
            options["merge"].append((i, 0))
    kind = rng.choice([k for k, v in options.items() if v])
    at, factor = rng.choice(options[kind])
    notes, slot, nosyl = [], [], set()
    i = 0
    while i < m:
        level, length, vib = body[i]
        src = i
        if i == at and kind == "stretch":
            notes.append((level, int(length * factor), vib))
        elif i == at and kind == "split":
            first = rng.randint(1, length - 1)
            notes += [(level, first, False), (level, length - first, False)]
            slot.append(src)
            nosyl.add(len(notes) - 1)
        elif i == at and kind == "merge":
            notes.append((level, length + body[i + 1][1], False))
            i += 1
        else:
            notes.append(body[i])
        slot.append(src)
        i += 1
    return _Occ(notes, slot, nosyl)


def _exact(body: Shape) -> _Occ:
    return _Occ(list(body), list(range(len(body))), set())


def _shifts(rng, k: int, sign: int, big: bool) -> list[int]:
    out = [0]
    for _ in range(k - 1):
        out.append(out[-1] + sign * (2 if big and rng.random() >= 0.8 else 1))
    return out


def _audio_pattern(rng) -> _Pat:
    near = rng.random() < 0.5
    body = _body(rng, rng.randint(9, 10) if near else rng.randint(6, 9), 3)
    k = 2 if rng.random() < 0.7 else 3
    occs = [_exact(body) for _ in range(k)]
    if near:
        occs[rng.randrange(1, k)] = _edited(rng, body)
    return _Pat("audio", "near" if near else "exact", body, occs, [0] * k)


def _shifted_pattern(rng, seed: str, k: int, big: bool, adjacent: bool, cover: int = 0) -> _Pat:
    sign = rng.choice((-1, 1))
    body = _body(rng, rng.randint(6, 9), 2)
    return _Pat(seed, "rising" if sign > 0 else "falling", body, [_exact(body) for _ in range(k)],
                _shifts(rng, k, sign, big), adjacent, cover)


def _library_pattern(rng, partial: bool = False) -> _Pat:
    roll = 0.9 if partial else rng.random()
    if roll < 0.5:
        body = _body(rng, rng.randint(6, 9), 3)
        pat = _Pat("library", "exact", body, [_exact(body), _exact(body)], [0, 0])
    elif roll < 0.7:
        body = _body(rng, rng.randint(9, 10), 3)
        pat = _Pat("library", "near", body, [_exact(body), _edited(rng, body)], [0, 0])
    elif partial:  # a rising or falling motif the library marks only in part (D7 as first written dropped the rest)
        k = rng.choice((4, 4, 5))
        pat = _shifted_pattern(rng, "library", k, False, False, cover=rng.randint(2, k - 1))
    else:
        pat = _shifted_pattern(rng, "library", 2, False, False)
    pat.cover = pat.cover or len(pat.occs)
    return pat


def _text_pattern(rng, used: set) -> _Pat | None:
    near = rng.random() >= 0.6
    size = rng.randint(9, 11) if near else rng.randint(6, 11)
    body = _body(rng, size, 3)
    flags = [True] + [rng.random() < 0.5 for _ in range(size - 1)]
    if sum(flags) < 3:
        return None
    k = rng.randint(2, 3)
    occs = [_exact(body) for _ in range(k)]
    if near:
        occs[rng.randrange(1, k)] = _edited(rng, body, flags)
    texts = [_syllable(rng) for _ in range(sum(flags))]
    used.add(tuple(texts))
    return _Pat("text", "near" if near else "exact", body, occs, [0] * k, flags=flags, texts=texts)


def _hosts_needed(pat: _Pat) -> int:
    return 1 if pat.adjacent else len(pat.occs)


def _feasible(pat: _Pat) -> list[int]:
    """Start levels at which every occurrence stays within the hymn's range."""
    lows = [r + sh for o, sh in zip(pat.occs, pat.shifts) for r, _, _ in o.notes]
    return list(range(LOW - min(lows), HIGH - max(lows) + 1))


# ---- the lookalikes


def _rhythm(rng, length: int) -> int:
    return rng.choice([n for n in (1, 2, 3, 4, 6, 8) if max(n, length) >= 2 * min(n, length)])


def _lookalike(rng, what: str, body: Shape, lo: int, hi: int) -> Shape:
    """A copy of the body with its contour redrawn, its rhythm changed, or only its first 4 notes kept."""
    rels = [r for r, _, _ in body]
    if what == "rhythm":
        return [(r, _rhythm(rng, n), v) for r, n, v in body]
    keep = 4 if what == "prefix" else 1
    new = rels[:keep] + _walk(rng, len(body) - keep + 1, lo, hi, rels[keep - 1])[1:]
    if what == "contour":
        return [(r, n, v) for r, (_, n, v) in zip(new, body)]
    return body[:keep] + [(r, _draw_length(rng), rng.random() < 0.15) for r in new[keep:]]


def _distinct_from(source_levels, source_lengths, copy: Shape, seeded: bool) -> bool:
    """The pair, written one after the other, has no match: no audio match, and for a seeded look-alike no
    seeded one either."""
    levels = list(source_levels) + [r for r, _, _ in copy]
    lengths = list(source_lengths) + [n for _, n, _ in copy]
    f = written_features(levels, lengths)
    m = len(source_levels)
    if find_matches(f, GEN_PITCH_TOL, GEN_LENGTH_TOL, GEN_MIN_NOTES, GEN_MIN_NEAR, GEN_AUDIO_EDITS):
        return False
    if seeded:
        a, b = (0, m), (m, len(levels))
        return compare_ranges(f, a, b, GEN_PITCH_TOL, GEN_LENGTH_TOL, GEN_MIN_NOTES, GEN_SEEDED_EDITS + 1) is None
    return True


# ---- one hymn


def _arrow(change: int) -> str:
    return "" if change == 0 else ("^" if change > 0 else "v") + (str(abs(change)) if abs(change) > 1 else "")


def _token(n: _N) -> str:
    return (n.syl + ":" if n.syl else "") + ("~" if n.vib else "") + str(n.length)


def _write(phrases: list[list[_Seg]], pauses: list[bool], library: bool) -> HymnString:
    """Canonical notation: a smooth move before each note that changes level, `=` for a zero join, tags around the
    library's motifs. In the library string, an occurrence the library knows only by shape is written as that shape."""
    out, cur = [], None
    for p, (segs, pause) in enumerate(zip(phrases, pauses)):
        tokens, first = [], True
        for seg in segs:
            notes = seg.lib if library and seg.lib else seg.notes
            for t, n in enumerate(notes):
                move = "" if cur is None else _arrow(n.level - cur)
                if first and p > 0:
                    move = move or "="
                if move:
                    tokens.append(move)
                token = _token(n)
                if library and seg.tag and t == 0:
                    token = f"{seg.tag}[{token}"
                if library and seg.tag and t == len(notes) - 1:
                    token += "]"
                tokens.append(token)
                cur, first = n.level, False
        if pause:
            tokens.append(".2")
        out.append(PhraseString(phrase_id=f"p{p + 1}", direction="ltr", notation=" ".join(tokens)))
    return HymnString(format_version=1, phrases=tuple(out))


def _settings(rng, seed: int, phrases: int, split: int | None) -> SynthSettings:
    """The synthesiser's settings. A second section starts on `split`, the phrase `_assign` kept every pattern on
    one side of (D13)."""
    if split is not None:
        # the boundary this once drew on its own, which broke D13: still drawn and dropped, so every later draw,
        # and so every hymn, stays as it was and only the section boundary moves
        rng.randint(4, phrases - 4)
    firsts = [0] if split is None else [0, split]
    return SynthSettings(
        seed=seed,
        sections=tuple(
            SynthSection(first_phrase=first, half_note_s=rng.uniform(0.15, 0.5), step_cents=rng.uniform(80, 240))
            for first in firsts
        ),
        base_hz=rng.uniform(100, 180),
        vibrato_rate_hz=rng.uniform(4.5, 6.5),
        vibrato_width_cents=rng.uniform(60, 140),
        hop_s=rng.choice((0.005, 0.01, 0.02)),
        slope_s=rng.choice((0.04, 0.08, 0.12)),
        timing_wobble=WOBBLES[seed % 4],
        drift_cents_per_min=DRIFTS[(seed // 4) % 3],
    )


def _plan(rng, lean: bool):
    """The patterns and distractors to plant, with the phrase that holds each. None when they don't fit."""
    used: set = set()
    library = _library_pattern(rng, lean) if lean or rng.random() < 0.5 else None
    # a library marking only part of a long rising or falling run is the costly case: it gets a lean hymn,
    # or the hymn would hold too many chance repeats to be drawn
    pats = [_audio_pattern(rng) for _ in range(1 if lean else rng.choice((1, 2)))]
    if not lean and rng.random() < 0.6:
        pats.append(_shifted_pattern(rng, "audio", rng.choice((2, 3)), True, rng.random() < 0.5))
    if not lean and rng.random() < 0.5:
        text = _text_pattern(rng, used)
        if text is None:
            return None
        pats.append(text)
    if library is not None:
        pats.append(library)
    if len(pats) < 2:
        pats.append(_shifted_pattern(rng, "audio", rng.choice((2, 3)), True, rng.random() < 0.5))
    for pat in pats:
        starts = _feasible(pat)
        if not starts:
            return None
        pat.start = rng.choice(starts)
    sources = [i for i, p in enumerate(pats) if p.seed != "text"]
    dists = [_Dist(rng.choice(("contour", "rhythm", "prefix")), rng.choice(sources)) for _ in range(rng.randint(1, 2 if lean else 3))]
    if not lean and rng.random() < 0.3:
        dists.append(_Dist("text"))
    plain = [i for i, p in enumerate(pats) if p.seed == "audio" and p.kind in ("exact", "near")]
    if any(p.seed == "library" for p in pats) and plain and rng.random() < 0.3:
        dists.append(_Dist("library", rng.choice(plain)))
    count = max(rng.randint(8, 14), sum(map(_hosts_needed, pats)) + len(dists) + 2)
    return pats, dists, count, used


def _assign(rng, pats, dists, count: int, split: int | None) -> bool:
    """Gives every pattern its phrases, all in one section (D13), and every distractor one."""
    free = set(range(count))
    sections = [range(0, count)] if split is None else [range(0, split), range(split, count)]
    for pat in pats:
        need, floor = _hosts_needed(pat), 1 if pat.seed == "text" else 0
        for span in rng.sample(sections, len(sections)):
            pool = [p for p in span if p in free and p >= floor]
            if len(pool) >= need:
                pat.hosts = sorted(rng.sample(pool, need))
                free -= set(pat.hosts)
                break
        else:
            return False
    for d in dists:
        pool = sorted(free)
        if d.what == "text":
            pool = [p for p in pool if p >= 1]
        else:
            pool = [p for p in pool if p > pats[d.source].hosts[0]]
        if not pool:
            return False
        d.host = rng.choice(pool)
        free.discard(d.host)
    return True


def _lean(seed: int) -> bool:
    """One seed in eight (decided by the seed, not the attempt, so redraws can't thin it out) plants the library
    pattern that marks only some of a rising or falling run's copies (D7 as first written dropped the rest)."""
    return random.Random(f"pattern-miner:{seed}:lean").random() < LEAN_SHARE


def _draw(seed: int, rng: random.Random) -> MinerCase | None:
    plan = _plan(rng, _lean(seed))
    if plan is None:
        return None
    pats, dists, count, used = plan
    sections = rng.choice((1, 2))
    split = rng.randint(4, count - 4) if sections == 2 else None
    if not _assign(rng, pats, dists, count, split):
        return None
    settings = _settings(rng, seed, count, split)
    hosts = {p.hosts[i] if not p.adjacent else p.hosts[0]: (n, i) for n, p in enumerate(pats) for i in range(len(p.hosts))}
    dist_at = {d.host: d for d in dists}
    stale = next((d for d in dists if d.what == "library"), None)
    for p in pats:
        p.ranges = []
    phrases: list[list[_Seg]] = []
    pauses: list[bool] = []
    phrase_notes: list[tuple[list[int], list[int]]] = []
    phrase_texts: list[list[str]] = []
    phrase_span: list[tuple[int, int]] = []
    cur: int | None = None
    total = 0

    def background(n: int) -> _Seg:
        nonlocal cur, total
        notes = []
        for _ in range(n):
            cur = 0 if cur is None else _step(rng, cur)
            notes.append(_N(cur, _draw_length(rng), rng.random() < 0.15, rng.random() < 0.5))
        return _Seg(notes)

    def occurrence(n: int, i: int) -> _Seg:
        nonlocal cur
        pat = pats[n]
        occ, start = pat.occs[i], pat.start + pat.shifts[i]
        notes = []
        for t, (rel, length, vib) in enumerate(occ.notes):
            if pat.flags is not None:
                begins = pat.flags[occ.slot[t]] and t not in occ.nosyl and (t == 0 or occ.slot[t] != occ.slot[t - 1])
            else:
                begins = rng.random() < 0.5 and t not in occ.nosyl
            notes.append(_N(start + rel, length, vib, begins))
        cur = notes[-1].level
        seg = _Seg(notes, pat=n, occ=i)
        if pat.seed == "library" and i < pat.cover:
            seg.tag = "#1" + (f"{pat.shifts[i]:+d}" if pat.shifts[i] else "")
            if occ.notes != pat.body:  # an edited use is known to the library by its source's shape
                seg.lib = [_N(start + rel, length, vib) for rel, length, vib in pat.body]
                seg.lib_src = [None] * len(pat.body)
                for t, s in enumerate(occ.slot):
                    if seg.lib_src[s] is None:
                        seg.lib_src[s] = t
        if stale is not None and pats[stale.source] is pat and i == 0:
            seg.tag = "#2"
        return seg

    for p in range(count):
        segs: list[_Seg] = []
        pre = rng.randint(0, 3)
        job, dist = hosts.get(p), dist_at.get(p)
        if p == 0:
            pre = max(pre, 1)
        if job is not None:
            n, i = job
            pat = pats[n]
            if pat.seed == "text":
                segs.append(occurrence(n, i))
            elif pat.adjacent:
                segs.append(background(min(pre, 2)))
                segs += [occurrence(n, c) for c in range(len(pat.occs))]
                segs.append(background(rng.randint(0, 2)))
            else:
                segs.append(background(pre))
                segs.append(occurrence(n, i))
                segs.append(background(rng.randint(0, 3)))
        elif dist is not None and dist.what == "text":
            earlier = [q for q in range(p) if q not in hosts and q not in dist_at]
            if not earlier:
                return None
            source = rng.choice(earlier)
            dist.source_phrase = source
            texts = phrase_texts[source]
            size = max(rng.randint(6, 10), len(texts))
            starts = {0, *rng.sample(range(1, size), len(texts) - 1)}
            levels = _walk(rng, size, LOW, HIGH, rng.randint(LOW, HIGH))
            notes = [_N(levels[t], _draw_length(rng), rng.random() < 0.15, t in starts) for t in range(size)]
            for _ in range(DISTRACTOR_TRIES):
                shape = [(n.level, n.length, n.vib) for n in notes]
                if _distinct_from(*phrase_notes[source], shape, True):
                    break
                levels = _walk(rng, size, LOW, HIGH, rng.randint(LOW, HIGH))
                for n, lv in zip(notes, levels):
                    n.level = lv
            else:
                return None
            cur = notes[-1].level
            segs.append(_Seg(notes, dist=dist))
        elif dist is not None:
            pat = pats[dist.source]
            first = pat.start + pat.shifts[0]
            low, high = LOW - min(r for r, _, _ in pat.body), HIGH - max(r for r, _, _ in pat.body)
            for _ in range(DISTRACTOR_TRIES):
                if dist.what == "library":
                    begin = first
                    shape = _lookalike(rng, "contour", pat.body, max(-3, LOW - begin), min(3, HIGH - begin))
                else:
                    begin = rng.randint(low, high)
                    shape = _lookalike(rng, dist.what, pat.body, max(-3, LOW - begin), min(3, HIGH - begin))
                source = [r for r, _, _ in pat.body], [n for _, n, _ in pat.body]
                if _distinct_from(*source, shape, dist.what == "library"):
                    break
            else:
                return None
            segs.append(background(pre))
            notes = [_N(begin + r, n, v, rng.random() < 0.5) for r, n, v in shape]
            cur = notes[-1].level
            seg = _Seg(notes, dist=dist)
            if dist.what == "library":
                seg.tag = "#2"
                seg.lib = [_N(begin + r, n, v) for r, n, v in pat.body]
                seg.lib_src = list(range(len(notes)))
            segs.append(seg)
            segs.append(background(rng.randint(0, 3)))
            dist.shape = shape
        else:
            segs.append(background(rng.randint(5, 10)))
        segs = [s for s in segs if s.notes]
        flat = [n for s in segs for n in s.notes]
        flat[0].start = True
        fixed = None
        if job is not None and pats[job[0]].seed == "text":
            fixed = pats[job[0]].texts
        elif dist is not None and dist.what == "text":
            fixed = phrase_texts[dist.source_phrase]
        texts = _line_texts(rng, flat, fixed, used)
        if texts is None:
            return None
        for s in segs:
            s.first = total
            total += len(s.notes)
            if s.lib:
                for n, src in zip(s.lib, s.lib_src):
                    n.start = src is not None and s.notes[src].start
                    n.syl = s.notes[src].syl if n.start else None
        phrase_span.append((segs[0].first, total))
        phrase_notes.append(([n.level for n in flat], [n.length for n in flat]))
        phrase_texts.append(texts)
        phrases.append(segs)
        pauses.append(rng.random() < 0.4)
    ranges = {}
    for segs in phrases:
        for s in segs:
            if s.pat is not None:
                pats[s.pat].ranges.append((s.first, s.first + len(s.notes)))
            if s.dist is not None and s.dist.what != "text":
                ranges[id(s.dist)] = (s.first, s.first + len(s.notes))
    planted = tuple(PlantedPattern(p.seed, p.kind, tuple(p.ranges), p.cover if p.seed == "library" else 0) for p in pats)
    out_dists = []
    for d in dists:
        if d.what == "text":
            out_dists.append(Distractor("text", phrase_span[d.source_phrase], phrase_span[d.host]))
        else:
            out_dists.append(Distractor(d.what, pats[d.source].ranges[0], ranges[id(d)]))
    string = _write(phrases, pauses, False)
    notes = [n for segs in phrases for s in segs for n in s.notes]
    text = synthetic_text(string, settings)
    first_of: dict[str, int] = {}
    lines = []
    for line in text.lines:
        lines.append(line.model_copy(update={"repeat_of": first_of.get(line.text)}))
        first_of.setdefault(line.text, line.index)
    text = text.model_copy(update={"lines": tuple(lines)})
    library = None
    if any(p.seed == "library" for p in pats):
        library = LibraryEntry(fingerprint=text.fingerprint, strings=(_write(phrases, pauses, True),), corrections=())
    return MinerCase(string, settings, text, library, planted, tuple(out_dists),
                     tuple(n.level for n in notes), tuple(n.length for n in notes))


def _line_texts(rng, flat, fixed, used):
    """Gives the notes that start a syllable their text: the fixed line, or a new line no other has."""
    starts = [n for n in flat if n.start]
    for _ in range(20):
        texts = list(fixed) if fixed else [_syllable(rng) for _ in starts]
        if fixed or tuple(texts) not in used:
            break
    else:
        return None
    used.add(tuple(texts))
    for n, t in zip(starts, texts):
        n.syl = t
    return texts


def _singable(case: MinerCase) -> bool:
    try:
        build_score(parse_hymn(case.string.text), case.settings)
    except SynthError:
        return False
    return True


def _search(seed: int) -> tuple[MinerCase, int]:
    """The case for the seed and the number of hymns drawn to find it."""
    if seed < FIRST_SEED:
        raise ValueError("seeds below 3000 belong to other milestones")
    for n in range(MAX_ATTEMPTS):
        case = _draw(seed, random.Random(f"pattern-miner:{seed}:{n}"))
        if case is not None and not check(case) and _singable(case):
            return case, n + 1
    raise RuntimeError(f"no clean hymn for seed {seed} in {MAX_ATTEMPTS} attempts")


def planted_case(seed: int) -> MinerCase:
    """The seed's hymn, with its planted repeats and look-alikes. Attempt n draws from
    random.Random(f"pattern-miner:{seed}:{n}")."""
    return _search(seed)[0]


def miner_input(case: MinerCase, realism: bool = False) -> tuple[MinerInput, tuple[tuple[float, float], ...]]:
    """The node's input from the true values, and each written note's exact (start, end) as sung."""
    settings = realistic(case.settings, case.settings.seed) if realism else case.settings
    truth = true_values(case.string, settings)
    sung = build_score(parse_hymn(case.string.text), settings)
    given = MinerInput(
        text=case.text,
        pitch_track=truth.pitch_track,
        pulse_unit=truth.pulse_unit,
        note_starts=truth.note_starts,
        syllable_times=truth.syllable_times,
        library=case.library,
    )
    return given, tuple((float(n.start), float(n.end)) for n in sung.notes)


# ---- what the filtering hides


@dataclass(frozen=True)
class ChanceRate:
    """Chance matches in background-only hymns (no plants), found with 1 edit at 5 and 8 notes."""

    notes: int
    matches: int
    hymns: int
    hymns_with_one: int

    @property
    def per_100_notes(self) -> float:
        return 100 * self.matches / self.notes

    @property
    def share_with_one(self) -> float:
        return self.hymns_with_one / self.hymns


BACKGROUND_NOTES = 110  # about the length of a planted hymn


def background_chance(seeds: Iterable[int], notes: int = BACKGROUND_NOTES) -> dict[str, ChanceRate]:
    """How many matches the matcher finds in plain background walks, one per seed, at the test set's tolerances
    ("gen") and at the miner's ("config"). The planted set keeps only hymns with none of these, so this is the
    rate it filters out."""
    tolerances = {"gen": (GEN_PITCH_TOL, GEN_LENGTH_TOL), "config": (config.PITCH_TOL, config.LENGTH_TOL)}
    found = {name: [0, 0, 0, 0] for name in tolerances}  # notes, matches, hymns, hymns with one
    for seed in seeds:
        rng = random.Random(f"pattern-miner:{seed}:background")
        levels = _walk(rng, notes, LOW, HIGH)
        lengths = [_draw_length(rng) for _ in levels]
        f = written_features(levels, lengths)
        for name, tol in tolerances.items():
            n = len(find_matches(f, *tol, GEN_MIN_NOTES, GEN_MIN_NEAR, GEN_AUDIO_EDITS))
            row = found[name]
            row[0] += notes
            row[1] += n
            row[2] += 1
            row[3] += n > 0
    return {name: ChanceRate(*row) for name, row in found.items()}


@dataclass(frozen=True)
class Closeness:
    """How far a distractor is from matching its source: the smallest factor by which the tolerances (pitch and
    length together) must widen before the seeded comparison accepts the pair. Over 1 means the look-alike is
    outside the tolerance; near 1 means it only just is; `inf` means no factor up to MAX_WIDEN works.

    Caveat for `prefix` distractors: they sit inside the 3-edit comparison (4 kept notes and 3 edits fit a short
    pattern), so their closeness of about 0.05 does not mean "nearly a match". The audio matcher's 5-note and
    8-note minimums are what keep them out."""

    what: str
    gen: float  # widening of the test set's own tolerances
    config: float  # widening of the miner's


MAX_WIDEN = 4.0
WIDEN_STEP = 0.05


def _widening(f, d: Distractor, pitch: float, length: float) -> float:
    k = WIDEN_STEP
    while k <= MAX_WIDEN + 1e-9:
        if compare_ranges(f, d.source, d.copy, pitch * k, length * k, GEN_MIN_NOTES, GEN_SEEDED_EDITS + 1):
            return round(k, 2)
        k += WIDEN_STEP
    return float("inf")


def distractor_closeness(case: MinerCase) -> list[Closeness]:
    """For each distractor, the widening of the GEN and of the config tolerances at which its best alignment with
    its source (up to GEN_SEEDED_EDITS + 1 edits) is first accepted. 1.0 would be a match at the tolerance itself."""
    f = written_features(case.levels, case.lengths)
    return [
        Closeness(
            d.what,
            _widening(f, d, GEN_PITCH_TOL, GEN_LENGTH_TOL),
            _widening(f, d, config.PITCH_TOL, config.LENGTH_TOL),
        )
        for d in case.distractors
    ]

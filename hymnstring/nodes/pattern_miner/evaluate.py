"""Score the pattern miner on the planted test set (D13, D14).

    python -m hymnstring.nodes.pattern_miner.evaluate --first-seed S --count N [--realism] [--held-out]

A planted pattern is found when a report of the same class matches at least max(2, ceil(2k/3)) of its k
occurrences; a report is real when every occurrence matches one planted pattern of its class. Spans match at an
intersection over union of 0.5, one to one, highest first. Seeds below 3000 are refused, and 3300-3499 are held
out: they need --held-out, once, on the final code."""

import argparse
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from hymnstring.contracts import Patterns
from hymnstring.nodes.pattern_miner import run
from hymnstring.nodes.pattern_miner.planted import (
    FIRST_SEED,
    MinerCase,
    background_chance,
    distractor_closeness,
    miner_input,
    planted_case,
)

CLASS = {"exact": "same", "near": "same", "rising": "rising", "falling": "falling"}
IOU = 0.5
HELD_OUT = range(3300, 3500)
PASS_BAR = 0.95
Span = tuple[float, float]


def _iou(a: Span, b: Span) -> float:
    inter = min(a[1], b[1]) - max(a[0], b[0])
    if inter <= 0:
        return 0.0
    return inter / (max(a[1], b[1]) - min(a[0], b[0]))


def spans_match(a: Span, b: Span) -> bool:
    return _iou(a, b) >= IOU - 1e-12


def _matched(planted: Sequence[Span], reported: Sequence[Span]) -> int:
    """How many spans pair up one to one, greedily, highest overlap first."""
    pairs = sorted(
        ((_iou(p, r), i, j) for i, p in enumerate(planted) for j, r in enumerate(reported)), reverse=True
    )
    used_p, used_r, count = set(), set(), 0
    for value, i, j in pairs:
        if value < IOU - 1e-12:
            break
        if i not in used_p and j not in used_r:
            used_p.add(i)
            used_r.add(j)
            count += 1
    return count


def needed(k: int) -> int:
    """Occurrences a report must match for a k-copy pattern to count as found: max(2, ceil(2k/3))."""
    return max(2, -(-2 * k // 3))


def verdict(found: float, real: float) -> bool:
    """The bar: both rates at 0.95 or more."""
    return found >= PASS_BAR - 1e-12 and real >= PASS_BAR - 1e-12


@dataclass(frozen=True)
class Judged:
    found: tuple[bool, ...]  # per planted pattern
    real: tuple[bool, ...]  # per reported pattern
    kind_right: tuple[bool, ...] = ()  # per planted pattern: found, by a report of its own kind


def judge(planted: Sequence[tuple[str, tuple[Span, ...]]], reported: Patterns) -> Judged:
    reps = [(r.kind, tuple((o.start_s, o.end_s) for o in r.occurrences)) for r in reported.patterns]
    found, right = [], []
    for kind, spans in planted:
        need = needed(len(spans))
        hits = [rk for rk, rs in reps if CLASS[rk] == CLASS[kind] and _matched(spans, rs) >= need]
        found.append(bool(hits))
        right.append(kind in hits)
    real = tuple(
        len(rs) >= 2
        and any(CLASS[rk] == CLASS[kind] and _matched(spans, rs) == len(rs) for kind, spans in planted)
        for rk, rs in reps
    )
    return Judged(tuple(found), real, tuple(right))


@dataclass(frozen=True)
class Heard:
    case: MinerCase
    reported: Patterns
    planted_spans: tuple[tuple[Span, ...], ...]
    distractor_spans: tuple[Span, ...]


def hear(seed: int, realism: bool = False) -> Heard:
    case = planted_case(seed)
    given, notes = miner_input(case, realism)

    def span(r: tuple[int, int]) -> Span:
        return (notes[r[0]][0], notes[r[1] - 1][1])

    return Heard(
        case=case,
        reported=run(given),
        planted_spans=tuple(tuple(span(o) for o in p.occurrences) for p in case.planted),
        distractor_spans=tuple(span(d.copy) for d in case.distractors),
    )


def fewer_marked(case: MinerCase) -> list[int]:
    """Indices of planted rising or falling library patterns of 4+ copies whose library string marks fewer."""
    return [
        i
        for i, p in enumerate(case.planted)
        if p.seed == "library" and p.kind in ("rising", "falling") and len(p.occurrences) >= 4
        and p.marked < len(p.occurrences)
    ]


def _rate(a: int, b: int) -> str:
    return f"{a}/{b} = {(a / b if b else 1.0):.3f}"


def _guard(first: int, count: int, held_out: bool) -> str | None:
    if count < 1:
        return "--count must be at least 1"
    seeds = range(first, first + count)
    if first < FIRST_SEED:
        return "seeds below 3000 belong to other milestones; the pattern miner's are 3000–3499"
    if seeds[-1] > HELD_OUT[-1]:
        return "seeds above 3499 are not allocated; the pattern miner's are 3000–3499"
    if held_out and not (seeds[0] >= HELD_OUT[0]):
        return "--held-out is only for seeds inside 3300–3499"
    if not held_out and any(s in HELD_OUT for s in seeds):
        return "seeds 3300–3499 are held out: pass --held-out, once, on the final code"
    return None


def background_line(name, rate) -> str:
    """The D11 line: the chance-match rate on plain walks. `rate.notes` counts every walk, so it is divided out."""
    return (
        f"background chance ({name} tolerances, {rate.hymns} plain walks of {rate.notes // rate.hymns} notes) "
        f"(the planted set redraws any hymn holding one, D11): "
        f"{rate.per_100_notes:.3f} matches per 100 notes, {rate.share_with_one:.1%} of hymns hold one"
    )


def closeness_label(what: str) -> str:
    """Prefix and contour closeness both have a gen minimum of 0.05, inside the 3-edit comparison."""
    if what == "prefix":
        return " (inside the 3-edit comparison; kept out by the 5/8-note minimums)"
    if what == "contour":
        return " (inside the 3-edit comparison: a redrawn contour can by chance differ in few enough places; kept out by the 5/8-note minimums)"
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evaluate", description=__doc__.splitlines()[0])
    ap.add_argument("--first-seed", type=int, required=True)
    ap.add_argument("--count", type=int, required=True)
    ap.add_argument("--realism", action="store_true")
    ap.add_argument("--held-out", action="store_true")
    args = ap.parse_args(argv)
    problem = _guard(args.first_seed, args.count, args.held_out)
    if problem:
        print(f"evaluate: {problem}", file=sys.stderr)
        return 2
    seeds = list(range(args.first_seed, args.first_seed + args.count))

    n_planted = n_found = n_rep = n_real = n_right = n_dist = 0
    by_src: dict[str, list[int]] = {}  # found by planted seed
    by_kind: dict[str, list[int]] = {}
    by_rep: dict[str, list[int]] = {}
    few = [0, 0, 0]  # n, found, k-marked
    misses, false, closeness = [], [], {}
    for seed in seeds:
        h = hear(seed, args.realism)
        j = judge([(p.kind, s) for p, s in zip(h.case.planted, h.planted_spans)], h.reported)
        for i, p in enumerate(h.case.planted):
            for table, key in ((by_src, p.seed), (by_kind, p.kind)):
                row = table.setdefault(key, [0, 0])
                row[0] += 1
                row[1] += j.found[i]
            if not j.found[i]:
                misses.append(f"{seed}:{p.kind}:{p.seed}")
        for i in fewer_marked(h.case):
            few[0] += 1
            few[1] += j.found[i]
        for r, ok in zip(h.reported.patterns, j.real):
            row = by_rep.setdefault(r.seed, [0, 0])
            row[0] += 1
            row[1] += ok
            if not ok:
                false.append(f"{seed}:{r.pattern_id}")
            if any(spans_match((o.start_s, o.end_s), d) for o in r.occurrences for d in h.distractor_spans):
                n_dist += 1
        n_planted += len(j.found)
        n_found += sum(j.found)
        n_right += sum(j.kind_right)
        n_rep += len(j.real)
        n_real += sum(j.real)
        for c in distractor_closeness(h.case):
            closeness.setdefault(c.what, []).append(c)

    f_rate = n_found / n_planted if n_planted else 1.0
    r_rate = n_real / n_rep if n_rep else 1.0
    print(f"seeds {seeds[0]} to {seeds[-1]} ({len(seeds)} hymns, {n_planted} planted, {n_rep} reported)")
    print(f"found: {_rate(n_found, n_planted)}")
    for name, table in (("seed", by_src), ("kind", by_kind)):
        for key, (n, f) in sorted(table.items()):
            print(f"  {name} {key}: {_rate(f, n)}")
    print(f"real: {_rate(n_real, n_rep)}")
    for key, (n, ok) in sorted(by_rep.items()):
        print(f"  seed {key}: {_rate(ok, n)}")
    print(f"kind right among found: {n_right}/{n_found}")
    print(f"distractors reported: {n_dist}")
    print(
        f"library marks fewer copies (k>=4 rising/falling), n={few[0]}: found {few[1]}/{few[0]}"
        + (f" = {few[1] / few[0]:.3f}" if few[0] else "")
    )
    print(f"misses (hymn seed:kind:pattern seed): {' '.join(misses) or 'none'}")
    print(f"false (hymn seed:pattern_id): {' '.join(false) or 'none'}")
    # what the filtered design (D11) hides
    for name, rate in background_chance(seeds).items():
        print(background_line(name, rate))
    for what, items in sorted(closeness.items(), key=lambda kv: (kv[0] == "prefix", kv[0])):
        gens = [c.gen for c in items]
        cfgs = [c.config for c in items]
        label = closeness_label(what)
        print(
            f"distractor closeness {what}{label}: n={len(items)}, widening to match "
            f"gen min {min(gens):.2f} median {statistics.median(gens):.2f}, "
            f"config min {min(cfgs):.2f} median {statistics.median(cfgs):.2f}"
        )
    if args.realism:
        print(f"realism (no bar): found {f_rate:.3f}, real {r_rate:.3f}")
        return 0
    ok = verdict(f_rate, r_rate)
    print(
        f"planted found >= 0.95 and reported real >= 0.95: {f_rate:.3f} {r_rate:.3f} {'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

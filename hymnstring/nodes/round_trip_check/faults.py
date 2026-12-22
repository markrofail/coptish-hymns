"""Planted faults: copies of a correct string with one fault each, for scoring the round-trip check.

Only valid faults are kept (the string validator passes), and a fault that leaves the written string unchanged is never
planted. Pitch faults: `step1`, `step2` (one move written 1 or 2 levels off), `drop` (a re-sung note left out),
`merge` (the same, its length added to the note before), `swap` (two syllables' notes exchanged), `motif1`, `motif2`
(one motif sung 1 or 2 levels off in a later chain). Text faults: `lyric_drop`, `lyric_change`, `lyric_dup`,
`lyric_swap`. Levels are hymn levels and lengths half notes: nothing here is a semitone or an absolute pitch.
"""

import random
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

import numpy as np

from hymnstring.contracts import HymnString, PitchTrack, PulseUnit, StepSize, SyllableTimes
from hymnstring.contracts.judgement import PhraseString
from hymnstring.nodes.round_trip_check.compare import longest_run
from hymnstring.nodes.round_trip_check.redraw import draw
from hymnstring.nodes.round_trip_check.text import written_syllables
from hymnstring.notation import (
    Fast, Hymn, Letters, Motif, Move, Note, Repeat, SameLevel, Syllable, walk_chains, write_hymn, write_line,
)

PITCH_KINDS = ("step1", "step2", "drop", "merge", "swap", "motif1", "motif2")
TEXT_KINDS = ("lyric_drop", "lyric_change", "lyric_dup", "lyric_swap")
KINDS = PITCH_KINDS + TEXT_KINDS
MOVED_STEPS = 0.5  # a frame counts as moved by a fault when its line is this far off, in steps, once shifted


@dataclass(frozen=True)
class Planted:
    """A faulted hymn, its kind, and where the fault sits: `site` is the phrase index of the first phrase it touches,
    `info` what was done (for a motif: its label and chain)."""

    hymn: Hymn
    kind: str
    site: int
    info: dict = field(default_factory=dict, compare=False)


def to_string(hymn: Hymn) -> HymnString | None:
    """The canonical, valid string of the hymn, or None when the writer or the validator rejects it."""
    try:
        phrases = []
        for phrase in hymn.phrases:
            head, notation = write_line(phrase).split(": ", 1)
            phrases.append(PhraseString(phrase_id=phrase.phrase_id, direction=phrase.direction, notation=notation))
        return HymnString(format_version=1, phrases=tuple(phrases))
    except ValueError:  # NotationError and pydantic's ValidationError are both ValueErrors
        return None


def _item_lists(hymn: Hymn):
    """(path, items, container kind) for every item list: a phrase, or a repeat, motif or fast body inside it."""
    def walk(path, items, kind):
        yield path, items, kind
        for i, item in enumerate(items):
            if isinstance(item, (Repeat, Motif, Fast)):
                name = type(item).__name__.lower()
                yield from walk(path + (i,), item.items, name if kind == "top" else f"{kind}>{name}")
    for p, phrase in enumerate(hymn.phrases):
        yield from walk((p,), phrase.items, "top")


def _items_at(hymn: Hymn, path) -> tuple:
    return next(items for found, items, _ in _item_lists(hymn) if found == path)


def _set_list(hymn: Hymn, path, new_items) -> Hymn:
    def rebuild(items, rest):
        if not rest:
            return tuple(new_items)
        i = rest[0]
        return items[:i] + (replace(items[i], items=rebuild(items[i].items, rest[1:])),) + items[i + 1:]
    p = path[0]
    phrase = replace(hymn.phrases[p], items=rebuild(hymn.phrases[p].items, path[1:]))
    return replace(hymn, phrases=hymn.phrases[:p] + (phrase,) + hymn.phrases[p + 1:])


def _set_join(hymn: Hymn, p: int, join) -> Hymn:
    phrase = replace(hymn.phrases[p], join=join)
    return replace(hymn, phrases=hymn.phrases[:p] + (phrase,) + hymn.phrases[p + 1:])


def _moved(move: Move, delta: int) -> Move | None:
    """The move with `delta` levels added; None means no move at all."""
    new = move.change + delta
    if new == 0:
        return Move(True, 0) if move.abrupt else None
    return Move(move.abrupt, new)


def _wrong_step(hymn: Hymn, rng: random.Random, size: int) -> Iterator[tuple[Hymn, int, dict]]:
    """One move (or join) written `size` levels off, in a random direction."""
    cands = []
    for path, items, kind in _item_lists(hymn):
        cands += [("item", path, i, kind) for i, item in enumerate(items) if isinstance(item, Move)]
    cands += [("join", (p,), None, "join") for p, phrase in enumerate(hymn.phrases)
              if p > 0 and phrase.join is not None]
    rng.shuffle(cands)
    for where, path, i, kind in cands:
        delta = rng.choice((-size, size))
        if where == "join":
            join = hymn.phrases[path[0]].join
            new = _moved(Move(False, 0) if isinstance(join, SameLevel) else join, delta)
            yield (_set_join(hymn, path[0], new if new is not None else SameLevel()), path[0],
                   {"where": "join", "delta": delta})
        else:
            items = list(_items_at(hymn, path))
            new = _moved(items[i], delta)
            items = items[:i] + ([new] if new is not None else []) + items[i + 1:]
            yield _set_list(hymn, path, items), path[0], {"where": kind, "delta": delta}


def _missing_note(hymn: Hymn, rng: random.Random, merge: bool) -> Iterator[tuple[Hymn, int, dict]]:
    """One note with no syllable of its own removed; the moves around it merge so later levels hold. With `merge`,
    its length goes to the note before it (two notes heard as one)."""
    cands = []
    for path, items, kind in _item_lists(hymn):
        if not kind.endswith("fast"):
            cands += [(path, i, kind) for i, item in enumerate(items)
                      if isinstance(item, Note) and not isinstance(item.lyric, Syllable)]
    rng.shuffle(cands)
    for path, i, kind in cands:
        items = list(_items_at(hymn, path))
        note = items[i]
        before = items[i - 1] if i > 0 and isinstance(items[i - 1], Move) else None
        after = items[i + 1] if i + 1 < len(items) and isinstance(items[i + 1], Move) else None
        lo, hi = (i - 1 if before else i), (i + 2 if after else i + 1)
        if before and after:
            merged = Move(before.abrupt or after.abrupt, before.change + after.change)
            middle = [] if merged.change == 0 and not merged.abrupt else [merged]
        else:
            middle = [m for m in (before, after) if m]
        new = items[:lo] + middle + items[hi:]
        if merge:
            k = lo - 1
            if k < 0 or not isinstance(new[k], Note):
                continue
            new[k] = replace(new[k], length=new[k].length + note.length)
        yield _set_list(hymn, path, new), path[0], {"where": kind, "length": note.length}


def _levels(seq):
    """(level, note) for the notes of a list of notes and moves, the first note at level 0."""
    out, level = [], 0
    for item in seq:
        if isinstance(item, Move):
            level += item.change
        else:
            out.append((level, item))
    return out


def _moves_for(notes, enter_change, enter_abrupt):
    """Notes [(level, Note)] with the moves between them rebuilt from their levels."""
    def move(change, abrupt):
        return [Move(True, 0)] if change == 0 and abrupt else ([] if change == 0 else [Move(abrupt, change)])
    seq, prev = [], None
    for level, note in notes:
        seq += move(enter_change, enter_abrupt) if prev is None else move(level - prev, False)
        seq.append(note)
        prev = level
    return seq


def _swap_syllables(hymn: Hymn, rng: random.Random) -> Iterator[tuple[Hymn, int, dict]]:
    """Two adjacent syllables' notes exchanged (top level of a phrase, plain notes and moves only): the lyrics stay in
    order, the levels after the pair are kept."""
    cands = []
    for p, phrase in enumerate(hymn.phrases):
        starts = [i for i, item in enumerate(phrase.items) if isinstance(item, Note) and isinstance(item.lyric, Syllable)]
        cands += [(p, a, b) for a, b in zip(starts, starts[1:])]
    rng.shuffle(cands)
    for p, a, b in cands:
        items = list(hymn.phrases[p].items)
        end = b + 1  # syllable b runs to the next syllable's note or the first item that is not a note or move
        while end < len(items) and isinstance(items[end], (Note, Move)) and not (
                isinstance(items[end], Note) and isinstance(items[end].lyric, Syllable)):
            end += 1
        if any(not isinstance(item, (Note, Move)) for item in items[a:end]):
            continue
        while isinstance(items[end - 1], Move):
            end -= 1
        mid_end = b
        while isinstance(items[mid_end - 1], Move):
            mid_end -= 1
        lv = _levels(items[a:end])
        na = len([x for x in items[a:mid_end] if isinstance(x, Note)])
        first, second = lv[:na], lv[na:]
        shape = lambda part: [(level - part[0][0], n.length, n.vibrato) for level, n in part]  # noqa: E731
        if shape(first) == shape(second) and first[0][0] == second[0][0]:
            continue
        if a > 0 and isinstance(items[a - 1], Move):
            enter_pos, enter = a - 1, items[a - 1]
        elif a > 0 and isinstance(items[a - 1], Note):
            enter_pos, enter = a, Move(False, 0)
        else:
            continue  # phrase start or after a pause or bracket
        if end >= len(items) or not isinstance(items[end], (Note, Move)):
            continue
        lyric_a, lyric_b = first[0][1].lyric, second[0][1].lyric
        new_second = [(l, replace(n, lyric=lyric_a if k == 0 else n.lyric)) for k, (l, n) in enumerate(second)]
        new_first = [(l, replace(n, lyric=lyric_b if k == 0 else n.lyric)) for k, (l, n) in enumerate(first)]
        seq = _moves_for(new_second + new_first, enter.change + second[0][0] - first[0][0], enter.abrupt)
        if isinstance(items[end], Move):
            out = items[end]
            new_out = second[-1][0] + out.change - first[-1][0]
            tail = ([Move(True, 0)] if out.abrupt else []) if new_out == 0 else [Move(out.abrupt, new_out)]
            rest = items[end + 1:]
        else:
            new_out = second[-1][0] - first[-1][0]
            tail = [] if new_out == 0 else [Move(False, new_out)]
            rest = items[end:]
        yield _set_list(hymn, (p,), items[:enter_pos] + seq + tail + rest), p, {"where": "top"}


def _motif_level(hymn: Hymn, rng: random.Random, size: int) -> Iterator[tuple[Hymn, int, dict]]:
    """Every occurrence of one motif label in one later chain shifted by `size` levels (sign random): the motif sung at
    the wrong level across chains, the levels within each chain unchanged."""
    walked = list(walk_chains(hymn))
    first_chain, chains_of = {}, {}
    for w in walked:
        for use in w.flat.motifs:
            first_chain.setdefault(use.label, w.chain)
            chains_of.setdefault(use.label, set()).add(w.chain)
    cands = [(label, c) for label, chains in chains_of.items() for c in sorted(chains) if c != first_chain[label]]
    rng.shuffle(cands)
    chain_of = {w.index: w.chain for w in walked}
    for label, chain in cands:
        delta = rng.choice((-size, size))

        def shift(items):
            out = []
            for item in items:
                if isinstance(item, Motif):
                    out.append(replace(item, shift=item.shift + delta if item.label == label else item.shift,
                                       items=shift(item.items)))
                elif isinstance(item, Repeat):
                    out.append(replace(item, items=shift(item.items)))
                else:
                    out.append(item)
            return tuple(out)
        phrases = tuple(replace(phrase, items=shift(phrase.items)) if chain_of[i] == chain else phrase
                        for i, phrase in enumerate(hymn.phrases))
        yield (replace(hymn, phrases=phrases), min(i for i in chain_of if chain_of[i] == chain),
               {"where": "chain", "label": label, "chain": chain, "delta": delta})


def _lyric_notes(hymn: Hymn, rng: random.Random):
    """(path, index) of every note with a syllable of its own outside fast groups, in random order."""
    cands = []
    for path, items, kind in _item_lists(hymn):
        if not kind.endswith("fast"):
            cands += [(path, i) for i, item in enumerate(items) if isinstance(item, Note) and isinstance(item.lyric, Syllable)]
    rng.shuffle(cands)
    return cands


def _lyric_fault(hymn: Hymn, rng: random.Random, kind: str) -> Iterator[tuple[Hymn, int, dict]]:
    """The string's text altered: a syllable's lyric dropped (its note stays), changed by one letter, sung twice, or
    swapped with the next syllable's."""
    for path, i in _lyric_notes(hymn, rng):
        items = list(_items_at(hymn, path))
        note = items[i]
        if kind == "lyric_drop":
            items[i] = replace(note, lyric=None)
        elif kind == "lyric_change":
            parts = list(note.lyric.parts)
            k = next((k for k, part in enumerate(parts) if part.mark != "added"), None)
            if k is None:
                continue
            parts[k] = Letters(parts[k].text + "ⲝ", parts[k].mark)
            items[i] = replace(note, lyric=Syllable(tuple(parts)))
        elif kind == "lyric_dup":
            items.insert(i + 1, Note(1, False, note.lyric))
        else:
            j = next((j for j in range(i + 1, len(items)) if isinstance(items[j], Note) and items[j].lyric is not None), None)
            if j is None or not isinstance(items[j].lyric, Syllable) or items[j].lyric == note.lyric:
                continue
            items[i], items[j] = replace(note, lyric=items[j].lyric), replace(items[j], lyric=note.lyric)
        yield _set_list(hymn, path, items), path[0], {"where": "lyric"}


def _candidates(hymn: Hymn, kind: str, rng: random.Random) -> Iterator[tuple[Hymn, int, dict]]:
    if kind in ("step1", "step2"):
        return _wrong_step(hymn, rng, int(kind[-1]))
    if kind in ("drop", "merge"):
        return _missing_note(hymn, rng, merge=kind == "merge")
    if kind == "swap":
        return _swap_syllables(hymn, rng)
    if kind in ("motif1", "motif2"):
        return _motif_level(hymn, rng, int(kind[-1]))
    if kind in TEXT_KINDS:
        return _lyric_fault(hymn, rng, kind)
    raise ValueError(f"unknown fault kind {kind!r}")


def plant(hymn: Hymn, kind: str, seed: int, count: int) -> list[Planted]:
    """Up to `count` valid faulted copies of the hymn with one fault of the kind each, in an order set by the seed. A
    fault that leaves the written string, or for a text fault the text, unchanged is skipped."""
    rng = random.Random(f"{seed}-{kind}")
    original, syllables = write_hymn(hymn), written_syllables(hymn)
    out = []
    if count <= 0:
        return out
    for faulted, site, info in _candidates(hymn, kind, rng):
        if to_string(faulted) is None or write_hymn(faulted) == original:
            continue
        if kind in TEXT_KINDS and written_syllables(faulted) == syllables:
            continue
        out.append(Planted(faulted, kind, site, info))
        if len(out) >= count:
            break
    return out


def size_half_notes(true: Hymn, faulted: Hymn, syllable_times: SyllableTimes, pulse: PulseUnit, step: StepSize) -> float:
    """The longest stretch, in half notes, over which the faulted string's redraw differs from the true string's by at
    least half a step, once the common shift of each offset unit (what the fit absorbs) is taken out. 0 for a fault that
    leaves the line the same, and for a motif fault, which moves a whole chain by one constant. Both strings are laid out
    on the same syllable times, so they need the same number of syllables."""
    hop = 0.01
    end = max((s.end_s for s in syllable_times.syllables), default=0.0)
    frames = int(np.ceil((end + 1.0) / hop))
    empty = PitchTrack(hop_s=hop, f0_hz=(None,) * frames, confidence=(0.0,) * frames, vibrato=())
    base, other = (draw(h, empty, syllable_times, pulse, step) for h in (true, faulted))
    both = ~np.isnan(base.predicted) & ~np.isnan(other.predicted)
    step_at = np.array([np.nan if p < 0 or base.step_of_phrase[p] is None else base.step_of_phrase[p] for p in base.phrase])
    half = np.array([np.nan if p < 0 else base.unit_of_phrase[p] for p in base.phrase])
    both &= np.isfinite(step_at)
    d = np.where(both, (other.predicted - base.predicted) / np.where(both, step_at, 1.0), np.nan)
    moved = np.zeros(len(d), bool)
    for u in np.unique(base.unit[both]):
        m = both & (base.unit == u)
        moved |= m & (np.abs(d - np.median(d[m])) >= MOVED_STEPS)
    return max(((b - a) * hop / float(np.nanmedian(half[a:b])) for a, b in longest_run(moved, both)), default=0.0)

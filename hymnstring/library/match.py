"""Matching a hymn's text despite small spelling differences (RULES.md)."""

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import accumulate

from hymnstring.contracts.text import PreparedText
from hymnstring.text.prepare import compared_words
from hymnstring.text.words import read_text

MIN_SCORE = 0.8  # awaits the owner's real texts (RULES.md, open questions)

_RUN = re.compile(r"(.)\1+")

# Rule 3's pairs, as (words of a, words of b): a word with a word, then across a re-split. Ties prefer them in this order.
_PAIRINGS = ((1, 1), (2, 1), (1, 2))


def fold(word: str) -> str:
    """Rule 2: the word with the spellings that vary between books made the same."""
    word = word.replace("ⲉⲓ", "ⲓ").replace("ⲏ", "ⲓ").replace("ϯ", "ⲧⲓ").replace("ⲱ", "ⲟ")
    return _RUN.sub(r"\1", word)


def skeleton(text: PreparedText) -> tuple[str, ...]:
    """Rule 1: the folded, compared words of the text, in order, with no line or stanza breaks."""
    words = []
    for line in read_text("\n".join(line.text for line in text.lines)):
        words.extend(fold(word) for word in compared_words(line.words))
    return tuple(word for word in words if word)


def levenshtein(a: str, b: str, limit: int | None = None) -> int:
    """The letters substituted, added or dropped to turn a into b.

    With a limit, a distance above it is returned as limit + 1 once it is certain: at once when the lengths differ by
    more than the limit, and otherwise as soon as the letters still to read can't bring it back within the limit.

    The method is Myers' bit-parallel one, in Hyyrö's form: the table's columns are kept as bits, one column per letter
    of b, and `distance` follows the table's last row."""
    if limit is not None and abs(len(a) - len(b)) > limit:
        return limit + 1
    if len(a) < len(b):
        a, b = b, a  # fewer columns
    distance = len(a)
    if b:
        where: dict[str, int] = {}
        for at, letter in enumerate(a):
            where[letter] = where.get(letter, 0) | 1 << at
        full, last = (1 << len(a)) - 1, 1 << (len(a) - 1)
        vp, vn = full, 0  # each row's step down the column: +1 where vp has a bit, -1 where vn has one
        for done, letter in enumerate(b, start=1):
            eq = where.get(letter, 0)
            xv = eq | vn
            xh = (((eq & vp) + vp) ^ vp) | eq
            hp = vn | (~(xh | vp) & full)
            hn = vp & xh
            if hp & last:
                distance += 1
            elif hn & last:
                distance -= 1
            if limit is not None and distance - (len(b) - done) > limit:
                return limit + 1  # each letter still to come moves the distance by 1 at most
            hp = hp << 1 | 1  # the table's first row counts up one per letter of b
            hn <<= 1
            vp = (hn | ~(xv | hp)) & full
            vn = hp & xv
    return distance if limit is None or distance <= limit else limit + 1


def allowed_edits(length: int) -> int:
    return 1 + length // 8  # awaits the owner's real texts (RULES.md, open questions)


@dataclass(frozen=True)
class Comparison:
    score: float
    word_changes: tuple[tuple[str, str], ...]
    # The largest edits - allowance among the pairs and spelling differences: never above 0. None if there are none.
    spelling_margin: int | None = None
    # The smallest edits - allowance among the word changes: always above 0. None if there are none.
    change_margin: int | None = None


def _close(xs: list[str], ys: list[str]) -> list[tuple[int, int, int]]:
    """(i, j, edits) for every xs[i] and ys[j] within allowed_edits of the longer of the two.

    The longer string is cut into allowance + 1 pieces. Edits within the allowance leave one piece whole, so it appears in
    the shorter string: only strings that hold a piece of the other are measured, and no close pair is missed."""
    found = []
    for longs, shorts, flipped in ((xs, ys, False), (ys, xs, True)):
        holders: dict[tuple[int, str], list[int]] = defaultdict(list)  # (length, piece): the longs it is cut from
        sizes: dict[int, set[int]] = defaultdict(set)  # length: the sizes of its pieces
        for at, word in enumerate(longs):
            count = allowed_edits(len(word)) + 1
            size, extra = divmod(len(word), count)
            start = 0
            for k in range(count):
                end = start + size + (k < extra)
                holders[len(word), word[start:end]].append(at)
                sizes[len(word)].add(end - start)
                start = end
        for at, word in enumerate(shorts):
            for length, piece_sizes in sizes.items():
                allowance = allowed_edits(length)
                # a pair of equal lengths is found in the first pass only
                if not 0 <= length - len(word) <= allowance or (flipped and length == len(word)):
                    continue
                hits: set[int] = set()
                for size in piece_sizes:
                    for start in range(len(word) - size + 1):
                        hits.update(holders.get((length, word[start : start + size]), ()))
                for hit in hits:
                    edits = levenshtein(longs[hit], word, allowance)
                    if edits <= allowance:
                        found.append((at, hit, edits) if flipped else (hit, at, edits))
    return found


def _units(x: tuple[str, ...], y: tuple[str, ...]) -> Iterator[tuple[str, str, int | None]]:
    """Rule 3's alignment of one changed region, in order: each pair as (x part, y part, edits), and each run of skipped
    words between pairs, or between a pair and an end of the region, as (x part, y part, None). Parts are joined words.

    The least skipped letters are worked out from every position to the end. Positions where no pair starts or ends
    are passed over in one go: from them the cost is the same as stepping through one word at a time."""
    pairs: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    for di, dj in _PAIRINGS:
        xs = ["".join(x[i : i + di]) for i in range(len(x) - di + 1)]
        ys = ["".join(y[j : j + dj]) for j in range(len(y) - dj + 1)]
        for i, j, edits in _close(xs, ys):
            pairs[i, j].append((di, dj, edits))  # in _PAIRINGS order
    rows = sorted({0, len(x)} | {i + di for (i, _), kinds in pairs.items() for di in (0, *(k[0] for k in kinds))})
    cols = sorted({0, len(y)} | {j + dj for (_, j), kinds in pairs.items() for dj in (0, *(k[1] for k in kinds))})
    row_of, col_of = {i: r for r, i in enumerate(rows)}, {j: c for c, j in enumerate(cols)}
    x_letters, y_letters = list(accumulate(map(len, x), initial=0)), list(accumulate(map(len, y), initial=0))

    def skips(r: int, c: int) -> list[tuple[int, int, int]]:
        """(letters, r, c) after skipping the words of x, then of y, up to the next row or column."""
        out = []
        if r + 1 < len(rows):
            out.append((x_letters[rows[r + 1]] - x_letters[rows[r]], r + 1, c))
        if c + 1 < len(cols):
            out.append((y_letters[cols[c + 1]] - y_letters[cols[c]], r, c + 1))
        return out

    cost = [[0] * len(cols) for _ in rows]  # the least skipped letters from (rows[r], cols[c]) to the end
    for r in reversed(range(len(rows))):
        for c in reversed(range(len(cols))):
            options = [cost[row_of[rows[r] + di]][col_of[cols[c] + dj]] for di, dj, _ in pairs.get((rows[r], cols[c]), ())]
            options += [letters + cost[nr][nc] for letters, nr, nc in skips(r, c)]
            cost[r][c] = min(options, default=0)

    r = c = 0
    skipped_x: list[str] = []
    skipped_y: list[str] = []
    while (r, c) != (len(rows) - 1, len(cols) - 1):
        i, j = rows[r], cols[c]
        for di, dj, edits in pairs.get((i, j), ()):
            if cost[row_of[i + di]][col_of[j + dj]] == cost[r][c]:
                if skipped_x or skipped_y:
                    yield "".join(skipped_x), "".join(skipped_y), None
                    skipped_x, skipped_y = [], []
                yield "".join(x[i : i + di]), "".join(y[j : j + dj]), edits
                r, c = row_of[i + di], col_of[j + dj]
                break
        else:
            letters, nr, nc = next(step for step in skips(r, c) if step[0] + cost[step[1]][step[2]] == cost[r][c])
            skipped_x += x[i : rows[nr]]
            skipped_y += y[j : cols[nc]]
            r, c = nr, nc
    if skipped_x or skipped_y:
        yield "".join(skipped_x), "".join(skipped_y), None


def compare(a: tuple[str, ...], b: tuple[str, ...]) -> Comparison:
    """Rule 3."""
    changes = []
    unmatched = 0  # letters in dropped or added runs
    spelling_margins, change_margins = [], []
    for tag, a_start, a_end, b_start, b_end in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for x, y, edits in _units(a[a_start:a_end], b[b_start:b_end]):
            if edits is None and not (x and y):  # a run on one side only
                unmatched += len(x) + len(y)
                continue
            allowance = allowed_edits(max(len(x), len(y)))
            if edits is None:  # a run on both sides; a pair already has its edits, within its allowance
                edits = levenshtein(x, y, allowance)
            if edits <= allowance:
                spelling_margins.append(edits - allowance)
            else:
                changes.append((x, y))
                change_margins.append(levenshtein(x, y) - allowance)  # counted in full
    total = sum(map(len, a)) + sum(map(len, b))
    score = 1 - unmatched / total if total else 1.0
    return Comparison(score, tuple(changes), max(spelling_margins, default=None), min(change_margins, default=None))


def same_hymn(c: Comparison) -> bool:
    """Rule 4."""
    return not c.word_changes and c.score >= MIN_SCORE

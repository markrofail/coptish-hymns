"""The text check: the string's written syllables against the text's, exactly."""

import difflib
import unicodedata

from hymnstring.contracts import PreparedText
from hymnstring.notation import FlatNote, Hymn, Syllable, walk_chains


def written_syllables(hymn: Hymn) -> list[tuple[str, int]]:
    """Each lyric syllable in sung order: its NFC text with `added` letters left out (silent ones stay), and the
    index of the phrase it sits in."""
    out = []
    for chained in walk_chains(hymn):
        for event in chained.flat.events:
            if isinstance(event, FlatNote) and isinstance(event.lyric, Syllable):
                letters = "".join(part.text for part in event.lyric.parts if part.mark != "added")
                out.append((unicodedata.normalize("NFC", letters), chained.index))
    return out


def text_errors(hymn: Hymn, text: PreparedText) -> dict[int, list[str]]:
    """Phrase index to its `text: ` errors. Invariant: when the two syllable lists differ, at least one phrase has an
    error (a string with no syllables at all puts it on every phrase). A gap in the string (the text has syllables it lacks) is put on every
    phrase from that of the syllable before it to that of the one after (the first or last phrase at the hymn's ends),
    so a phrase whose only syllable was dropped has it too, and a run of like syllables there counts as one place."""
    written = written_syllables(hymn)
    got = [syllable for syllable, _ in written]
    want = [unicodedata.normalize("NFC", s.text) for s in text.syllables]
    errors: dict[int, list[str]] = {}
    if got == want:
        return errors
    matcher = difflib.SequenceMatcher(a=want, b=got, autojunk=False)
    for op, a0, a1, b0, b1 in matcher.get_opcodes():
        if op == "equal":
            continue
        message = f"text: {op}: text syllables {a0}-{a1} {want[a0:a1]} vs string syllables {b0}-{b1} {got[b0:b1]}"
        lo, hi = (b0, b1) if b1 > b0 else (b0, b0)  # the string's syllables at fault, or the gap
        values = set(got[b0:b1] or want[a0:a1])
        # a like syllable next to the fault is as likely the one at fault: the diff puts it at one end of the run
        while lo > 0 and got[lo - 1] in values:
            lo -= 1
        while hi < len(got) and got[hi] in values:
            hi += 1
        if not written:
            phrases = set(range(len(hymn.phrases)))  # a string with no syllables
        elif b1 == b0:  # every phrase from that of the syllable before the gap to that of the one after
            first = written[lo - 1][1] if lo > 0 else 0
            last = written[hi][1] if hi < len(written) else len(hymn.phrases) - 1
            phrases = set(range(min(first, last), max(first, last) + 1))
        else:
            phrases = {written[i][1] for i in range(lo, hi)}
        for phrase in sorted(phrases):
            errors.setdefault(phrase, []).append(message)
    return errors

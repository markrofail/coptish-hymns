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
    """Phrase index to its `text: ` errors. A gap in the string (the text has syllables it lacks) is put on the
    phrases either side of it."""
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
        if b1 > b0:
            phrases = {written[b0][1]}
        else:
            phrases = {written[i][1] for i in (b0 - 1, b0) if 0 <= i < len(written)}
        for phrase in sorted(phrases):
            errors.setdefault(phrase, []).append(message)
    return errors

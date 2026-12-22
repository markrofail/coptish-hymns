"""Lyrics for the interpreter: the flags a written syllable carries, and the lyric to write for a syllable.

Conventions are those of `slice_a.check._flags_on_page`: silent letters are (index in the written text, letter),
added letters are (insertion point in the text with the added letters left out, letter).
"""

import unicodedata

from hymnstring.contracts.text import SyllableSound
from hymnstring.notation import Syllable

Flags = tuple[tuple[int, str], ...]


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def lyric_flags(lyric: Syllable) -> tuple[str, Flags, Flags]:
    """The NFC written text with added letters left out, its silent letters and its added letters."""
    text, silent, added = "", [], []
    for part in lyric.parts:
        letters = _nfc(part.text)
        if part.mark == "added":
            added.extend((len(text), ch) for ch in letters)
        else:
            if part.mark == "silent":
                silent.extend((len(text) + k, ch) for k, ch in enumerate(letters))
            text += letters
    return text, tuple(sorted(silent)), tuple(sorted(added))


def lyric_form(text: str, sound: SyllableSound) -> str:
    """The lyric to write for a syllable, such as `ⲧ<+ⲉ>ⲛ`, with no trailing colon. Adjacent letters with the same
    mark share one bracket."""
    text = _nfc(text)
    silent = {flag.position for flag in sound.silent}
    added: dict[int, list[str]] = {}
    for flag in sound.added:
        added.setdefault(flag.position, []).append(_nfc(flag.letter))
    pieces: list[tuple[str, str]] = []  # (mark, letters)

    def put(mark: str, letters: str) -> None:
        if pieces and pieces[-1][0] == mark:
            pieces[-1] = (mark, pieces[-1][1] + letters)
        else:
            pieces.append((mark, letters))

    for i, ch in enumerate(text):
        for letters in added.get(i, ()):
            put("+", letters)
        put("-" if i in silent else "", ch)
    for letters in added.get(len(text), ()):
        put("+", letters)
    return "".join(letters if not mark else f"<{mark}{letters}>" for mark, letters in pieces)

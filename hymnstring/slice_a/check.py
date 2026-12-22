"""The syllable check: read the renderer's page and prove every prepared syllable sits once, in order, under its lyric."""

import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser

from hymnstring.contracts import PreparedText, Sounds
from hymnstring.notation.renderer import ADDED, SILENT

_MARKS = {ADDED.lower(): "added", SILENT.lower(): "silent"}


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


class _Lyrics(HTMLParser):
    """One list per <figure>; each holds its lyric texts as (x, [(text, mark)]) in document order."""

    def __init__(self) -> None:
        super().__init__()
        self.figures: list[list[tuple[float, list[tuple[str, str]]]]] = []
        self.rtl: list[bool] = []
        self._lyric: list[tuple[str, str]] | None = None
        self._mark = "plain"

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "figure":
            self.figures.append([])
            self.rtl.append(a.get("dir") == "rtl")
        elif tag == "text" and a.get("class") == "lyric" and self.figures:
            self._lyric = []
            self.figures[-1].append((float(a["x"]), self._lyric))
        elif tag == "tspan" and self._lyric is not None:
            self._mark = _MARKS.get((a.get("fill") or "").lower(), "plain")

    def handle_endtag(self, tag):
        if tag == "text":
            self._lyric = None
        elif tag == "tspan":
            self._mark = "plain"

    def handle_data(self, data):
        if self._lyric is not None and data:
            self._lyric.append((data, self._mark))


def _flags_on_page(parts: list[tuple[str, str]]) -> dict[str, list[tuple[int, str]]]:
    """Gray letters as (index in the written syllable, letter); red letters as (insertion point, letter)."""
    found: dict[str, list[tuple[int, str]]] = {"silent": [], "added": []}
    written = 0  # characters of the written syllable passed so far, combining marks included
    for text, mark in parts:
        text = _nfc(text)
        if mark == "added":
            found["added"].extend((written, ch) for ch in text)
        elif mark == "silent":
            found["silent"].extend((written + k, ch) for k, ch in enumerate(text))
            written += len(text)
        else:
            written += len(text)
    return {mark: sorted(items) for mark, items in found.items()}


@dataclass(frozen=True)
class SyllableCheck:
    ok: bool
    problems: tuple[str, ...]
    syllables_checked: int

    def to_json(self) -> dict:
        return {"ok": self.ok, "problems": list(self.problems), "syllables_checked": self.syllables_checked}


def check_syllables(html: str, prepared: PreparedText, sounds: Sounds) -> SyllableCheck:
    parser = _Lyrics()
    parser.feed(html)
    parser.close()
    problems: list[str] = []

    for k, figure in enumerate(parser.figures):  # 1 and 4
        if k >= len(prepared.lines):
            problems.append(f"phrase {k} has no matching text line ({len(prepared.lines)} lines)")
            continue
        line = prepared.lines[k]
        want = line.last_syllable - line.first_syllable + 1
        if len(figure) != want:
            problems.append(f"phrase {k} has {len(figure)} lyrics, but text line {k} has {want} syllables")
        xs = [x for x, _ in figure]
        step = -1 if parser.rtl[k] else 1
        for i in range(1, len(xs)):
            if (xs[i] - xs[i - 1]) * step <= 0:
                problems.append(
                    f"phrase {k}: lyric {i} at x={xs[i]} does not follow lyric {i - 1} at x={xs[i - 1]} "
                    f"in {'rtl' if parser.rtl[k] else 'ltr'} order"
                )
    for k in range(len(parser.figures), len(prepared.lines)):
        problems.append(f"phrase {k} is missing: text line {k} has no figure")

    lyrics = [lyric for figure in parser.figures for _, lyric in figure]  # 2 and 3
    for i, syllable in enumerate(prepared.syllables):
        if i >= len(lyrics):
            problems.append(f"syllable {i} ({syllable.text}) has no lyric on the page")
            continue
        parts = lyrics[i]
        written = _nfc("".join(t for t, m in parts if m != "added"))
        if written != _nfc(syllable.text):
            problems.append(f"syllable {i}: page has {written!r}, prepared text has {_nfc(syllable.text)!r}")
        sound = next((s for s in sounds.syllables if s.syllable_index == i), None)
        if sound is None:
            problems.append(f"syllable {i}: sounds has no entry for syllable {i}")
            continue
        on_page = _flags_on_page(parts)
        for mark, flags in (("silent", sound.silent), ("added", sound.added)):
            expected = sorted((f.position, _nfc(f.letter)) for f in flags)
            if on_page[mark] != expected:
                problems.append(
                    f"syllable {i}: {mark} letters on the page are {on_page[mark]!r}, sounds say {expected!r} "
                    "(position, letter)"
                )
    for i in range(len(prepared.syllables), len(lyrics)):
        problems.append(f"syllable {i}: the page has an extra lyric {_nfc(''.join(t for t, _ in lyrics[i]))!r}")

    return SyllableCheck(ok=not problems, problems=tuple(problems), syllables_checked=len(prepared.syllables))

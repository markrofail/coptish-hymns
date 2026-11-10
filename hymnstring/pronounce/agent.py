"""Claude's exceptions to the rule table (rule 20): one request per distinct word, run on a few
threads, and a checked answer for each."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from hymnstring.contracts.text import PreparedText
from hymnstring.llm import LLMError, Recorder
from hymnstring.pronounce.letters import INVENTORY, word_sounds
from hymnstring.text.words import is_coptic_letter

PROMPT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")

WORKERS = 4

_LETTER_LIST = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"syllable": {"type": "integer"}, "position": {"type": "integer"}, "letter": {"type": "string"}},
        "required": ["syllable", "position", "letter"],
        "additionalProperties": False,
    },
}

SCHEMA = {
    "type": "object",
    "properties": {
        "corrections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sounds": {
                        "type": "array",
                        "items": {"type": "array", "items": {"type": "string", "enum": sorted(INVENTORY)}},
                    },
                    "silent": _LETTER_LIST,
                    "added": _LETTER_LIST,
                    "reason": {"type": "string"},
                },
                "required": ["sounds", "silent", "added", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["corrections"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Word:
    """One word as text prep wrote it, with the sounds the rule table gives."""

    index: int
    syllables: tuple[str, ...]
    greek: tuple[bool, ...]
    sounds: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Correction:
    """Claude's sounds for a whole word. Each silent (gray) or added (red) entry is
    (syllable within the word, position within that syllable's text, letter)."""

    index: int
    sounds: tuple[tuple[str, ...], ...]
    silent: tuple[tuple[int, int, str], ...]
    added: tuple[tuple[int, int, str], ...]
    reason: str


def words_of(text: PreparedText) -> tuple[Word, ...]:
    """Each distinct word once, in order of first appearance. The one way a request's words are built."""
    seen: dict[tuple[tuple[str, ...], tuple[bool, ...]], Word] = {}
    for _, group in groupby(text.syllables, key=lambda s: s.word_index):
        pieces = list(group)
        key = (tuple(s.text for s in pieces), tuple(s.is_greek for s in pieces))
        if key not in seen:
            seen[key] = Word(len(seen), key[0], key[1], word_sounds(*key))
    return tuple(seen.values())


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _request(word: Word) -> str:
    """One word's request. No index and no capitals, so a word gets the same request in every text,
    whatever its case there."""
    return _canonical(
        {"syllables": [syllable.lower() for syllable in word.syllables], "greek": list(word.greek), "sounds": [list(s) for s in word.sounds]}
    )


def _entries(word: Word, raw: list[dict], kind: str) -> tuple[tuple[int, int, str], ...]:
    out = []
    for item in raw:
        syllable, position, letter = item["syllable"], item["position"], item["letter"]
        where = f"word {''.join(word.syllables)!r} ({kind} {item!r})"
        if not 0 <= syllable < len(word.syllables):
            raise LLMError(f"{where}: the syllable {syllable} doesn't exist")
        text = word.syllables[syllable]
        if kind == "silent":
            if not 0 <= position < len(text):
                raise LLMError(f"{where}: the position {position} is past the syllable {text!r}")
            if len(letter) != 1 or not is_coptic_letter(letter):
                raise LLMError(f"{where}: the letter {letter!r} is not a single Coptic letter")
            if text[position].lower() != letter.lower():
                raise LLMError(f"{where}: the letter at position {position} of {text!r} is {text[position]!r}")
            letter = text[position]  # as written in this word
        else:
            if not 0 <= position <= len(text):
                raise LLMError(f"{where}: the position {position} is past the syllable {text!r}")
            if len(letter) != 1 or not is_coptic_letter(letter):
                raise LLMError(f"{where}: the letter {letter!r} is not a single Coptic letter")
        out.append((syllable, position, letter))
    return tuple(out)


def _check(word: Word, raw: dict) -> Correction | None:
    name = f"word {''.join(word.syllables)!r}"
    if len(raw["corrections"]) > 1:
        raise LLMError(f"{name}: {len(raw['corrections'])} corrections came back for one word")
    if not raw["corrections"]:
        return None
    item = raw["corrections"][0]
    sounds = tuple(tuple(s) for s in item["sounds"])
    if len(sounds) != len(word.syllables):
        raise LLMError(f"{name}: {len(sounds)} syllables of sounds for {len(word.syllables)} syllables")
    for sound in (sound for syllable in sounds for sound in syllable):
        if sound not in INVENTORY:
            raise LLMError(f"{name}: the sound {sound!r} is not one of the sounds")
    for number, syllable in enumerate(sounds):
        if not syllable:
            raise LLMError(f"{name}: syllable {number} has no sounds")
    silent = _entries(word, item["silent"], "silent")
    added = _entries(word, item["added"], "added")
    if not item["reason"].strip():
        raise LLMError(f"{name}: the reason is empty")
    if sounds == word.sounds and not silent and not added:
        return None
    return Correction(word.index, sounds, silent, added, item["reason"])


def _ask(group: list[Word], recorder: Recorder) -> dict:
    """One request for a group of words with the same request. Its errors name the first word."""
    first = group[0]
    name = f"word {''.join(first.syllables)!r}"
    try:
        return recorder.ask_json(
            "pronunciation", PROMPT, _request(first), SCHEMA, check=lambda raw: _check(first, raw)
        )
    except LLMError as error:
        if name in str(error):
            raise
        raise type(error)(f"{name}: {error}") from error


def exceptions(words: tuple[Word, ...], recorder: Recorder) -> tuple[Correction, ...]:
    """Ask Claude about each distinct request once, in its own request; refuse an answer that doesn't hold up.
    The words that differ only in case share a request and its answer. Corrections come back in word
    order. Every request finishes first, then the first error in word order is raised."""
    groups: dict[str, list[Word]] = {}
    for word in words:
        groups.setdefault(_request(word), []).append(word)
    ordered = list(groups.values())
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(_ask, group, recorder) for group in ordered]
    corrections: dict[int, Correction] = {}
    for group, future in zip(ordered, futures):
        raw = future.result()  # raises the first error in word order, all requests being done
        for word in group:
            correction = _check(word, raw)
            if correction is not None:
                corrections[word.index] = correction
    return tuple(corrections[i] for i in sorted(corrections))

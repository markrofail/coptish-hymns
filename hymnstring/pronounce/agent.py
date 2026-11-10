"""Claude's exceptions to the rule table (rule 20): one request per distinct word, run on a few
threads, and a checked answer for each."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from hymnstring.contracts.text import PreparedText
from hymnstring.llm import LLMError, Recorder
from hymnstring.pronounce.letters import INVENTORY, word_sounds

PROMPT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")

WORKERS = 4

COPTIC_LETTER = re.compile("[Ⲁ-⳿Ϣ-ϯ]")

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
    """One word's request. No index, so a word gets the same request in every text."""
    return _canonical(
        {"syllables": list(word.syllables), "greek": list(word.greek), "sounds": [list(s) for s in word.sounds]}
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
            if text[position] != letter:
                raise LLMError(f"{where}: the letter at position {position} of {text!r} is {text[position]!r}")
        else:
            if not 0 <= position <= len(text):
                raise LLMError(f"{where}: the position {position} is past the syllable {text!r}")
            if not COPTIC_LETTER.fullmatch(letter):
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
    silent = _entries(word, item["silent"], "silent")
    added = _entries(word, item["added"], "added")
    if not item["reason"].strip():
        raise LLMError(f"{name}: the reason is empty")
    if sounds == word.sounds and not silent and not added:
        return None
    return Correction(word.index, sounds, silent, added, item["reason"])


def exceptions(words: tuple[Word, ...], recorder: Recorder) -> tuple[Correction, ...]:
    """Ask Claude about each word in its own request; refuse an answer that doesn't hold up.
    Corrections come back in word order. The first error raised propagates."""
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        answers = list(pool.map(lambda w: recorder.ask_json("pronunciation", PROMPT, _request(w), SCHEMA), words))
    checked = (_check(word, raw) for word, raw in zip(words, answers))
    return tuple(c for c in checked if c is not None)

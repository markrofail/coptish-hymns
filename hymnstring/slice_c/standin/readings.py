"""A stand-in reader's file (D9): a timed list of beads per phrase, its checks, and the converters between a
reading and the canonical notation. Levels and lengths stay relative: nothing here is quantised to a pitch or a tempo."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Literal

from hymnstring.contracts import PreparedText, Sounds
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_form
from hymnstring.nodes.hazzat_interpreter.score import Token, phrase_tokens
from hymnstring.notation import FlatPause, flatten, parse_line, validate_phrase, write_line

STAND_IN = "stand-in (Claude readers A, B and C), not a cantor"

Kind = Literal["note", "vibrato", "fast", "pause"]
_KINDS = ("note", "vibrato", "fast", "pause")


@dataclass(frozen=True)
class Event:
    start_s: float | None
    kind: Kind
    syllable: int | None
    level: int | None
    length: int | None
    abrupt: bool
    group: int | None


@dataclass(frozen=True)
class PhraseReading:
    """The unit and step are None only for a chain reading."""

    phrase_id: str
    events: tuple[Event, ...]
    groups: dict[int, int]
    half_note_s: float | None
    step_cents: float | None
    sure: bool
    note: str


@dataclass(frozen=True)
class Reading:
    reader: str
    phrases: dict[str, PhraseReading]


class ReadingError(ValueError):
    """The message names the file, the phrase and the event index."""


def _fail(where: str, phrase_id: object, index: int | None, message: str) -> ReadingError:
    place = f"{where}: phrase {phrase_id}" + ("" if index is None else f", event {index}")
    return ReadingError(f"{place}: {message}")


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _whole(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _line_index(phrase_id: object, text: PreparedText, where: str) -> int:
    match = re.fullmatch(r"p([1-9][0-9]*)", phrase_id) if isinstance(phrase_id, str) else None
    if match is None or int(match.group(1)) > len(text.lines):
        raise _fail(where, phrase_id, None, f"not a line of the text (p1 to p{len(text.lines)})")
    return int(match.group(1)) - 1


def parse_phrase_reading(
    data: dict, text: PreparedText, *, half_note_s: float, step_cents: float, where: str
) -> PhraseReading:
    pid = data.get("phrase_id")
    line = text.lines[_line_index(pid, text, where)]
    if not (_number(half_note_s) and half_note_s > 0 and _number(step_cents) and step_cents > 0):
        raise _fail(where, pid, None, "half_note_s and step_cents must be greater than 0")
    raw_groups = data.get("groups") or {}
    if not isinstance(raw_groups, dict):
        raise _fail(where, pid, None, "groups must be an object of group number to length")
    groups: dict[int, int] = {}
    for key, length in raw_groups.items():
        try:
            gid = int(key)
        except (TypeError, ValueError):
            raise _fail(where, pid, None, f"group key {key!r} is not a whole number") from None
        if (whole := _whole(length)) is None or whole < 1:
            raise _fail(where, pid, None, f"group {key} needs a whole length of at least 1")
        groups[gid] = whole
    raw = data.get("events")
    if not isinstance(raw, list) or not raw:
        raise _fail(where, pid, None, "a phrase needs at least one event")
    events: list[Event] = []
    previous: float | None = None
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise _fail(where, pid, i, "an event must be an object")
        start = item.get("start_s")
        if not _number(start):
            raise _fail(where, pid, i, "start_s must be a number")
        if previous is not None and start <= previous:
            raise _fail(where, pid, i, f"start_s {start} does not come after {previous}")
        previous = start
        events.append(_event(item, i, float(start), groups, where, pid))
    _check_sequence(events, groups, line.first_syllable, line.last_syllable, where, pid)
    sure = data.get("sure", True)
    if not isinstance(sure, bool):
        raise _fail(where, pid, None, "sure must be true or false")
    return PhraseReading(pid, tuple(events), groups, float(half_note_s), float(step_cents), sure,
                         str(data.get("note") or ""))


def _event(item: dict, i: int, start: float, groups: dict[int, int], where: str, pid: str) -> Event:
    kind = item.get("kind")
    if kind not in _KINDS:
        raise _fail(where, pid, i, f"kind {kind!r} is not one of {', '.join(_KINDS)}")
    abrupt = item.get("abrupt", False)
    if not isinstance(abrupt, bool):
        raise _fail(where, pid, i, "abrupt must be true or false")
    syllable, level, length, group = (item.get(k) for k in ("syllable", "level", "length", "group"))
    if syllable is not None and (_whole(syllable) is None or syllable < 0):
        raise _fail(where, pid, i, "syllable must be a syllable index or null")
    if kind == "pause":
        if level is not None or syllable is not None or group is not None:
            raise _fail(where, pid, i, "a pause has no level, syllable or group")
        if (length := _whole(length)) is None or length < 1:
            raise _fail(where, pid, i, "a pause needs a whole length of at least 1")
        return Event(start, "pause", None, None, length, False, None)
    if (level := _whole(level)) is None:
        raise _fail(where, pid, i, f"a {kind} needs a whole level")
    syllable = None if syllable is None else int(syllable)
    if kind == "fast":
        if length is not None:
            raise _fail(where, pid, i, "a fast event has no length: its group has one")
        if (group := _whole(group)) is None or group not in groups:
            raise _fail(where, pid, i, "a fast event needs a group listed in groups")
        return Event(start, "fast", syllable, level, None, abrupt, group)
    if group is not None:
        raise _fail(where, pid, i, f"a {kind} has no group")
    if (length := _whole(length)) is None or length < 1:
        raise _fail(where, pid, i, f"a {kind} needs a whole length of at least 1")
    return Event(start, kind, syllable, level, length, abrupt, None)


def _check_sequence(events: list[Event], groups: dict[int, int], first: int, last: int, where: str, pid: str) -> None:
    if events[0].kind == "pause":
        raise _fail(where, pid, 0, "a phrase cannot start with a pause")
    wanted = iter(range(first, last + 1))
    for i, event in enumerate(events):
        if event.syllable is None:
            continue
        expected = next(wanted, None)
        if event.syllable != expected:
            raise _fail(where, pid, i, f"syllable {event.syllable} where syllable {expected} comes next "
                                       f"(the line has syllables {first} to {last}, each once, in order)")
    if events[0].syllable is None:
        raise _fail(where, pid, 0, f"the first event must carry syllable {first}")
    missing = next(wanted, None)
    if missing is not None:
        raise _fail(where, pid, None, f"syllable {missing} is never carried (the line has {first} to {last})")
    closed: set[int] = set()
    open_group: int | None = None
    for i, event in enumerate(events):
        if event.group != open_group:
            if open_group is not None:
                closed.add(open_group)
            if event.group in closed:
                raise _fail(where, pid, i, f"group {event.group} is not contiguous")
            open_group = event.group
    used = {e.group for e in events if e.group is not None}
    if unused := sorted(set(groups) - used):
        raise _fail(where, pid, None, f"group {unused[0]} has no events")


def read_reading(paths: Sequence[Path], text: PreparedText) -> Reading:
    """One reader's part files merged. A phrase id in two parts is an error."""
    reader: str | None = None
    phrases: dict[str, PhraseReading] = {}
    for path in map(Path, paths):
        where = path.name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ReadingError(f"{where}: cannot read the file: {error}") from None
        name = data.get("reader") if isinstance(data, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ReadingError(f"{where}: reader must be a non-empty name")
        if reader is not None and name != reader:
            raise ReadingError(f"{where}: reader {name!r} differs from {reader!r} in an earlier part")
        reader = name
        verses, parts = data.get("verses") or [], data.get("phrases") or []
        if not isinstance(verses, list) or not all(isinstance(v, dict) for v in verses):
            raise ReadingError(f"{where}: verses must be a list of objects")
        if not isinstance(parts, list):
            raise ReadingError(f"{where}: phrases must be a list")
        units = {v.get("verse"): v for v in verses}
        for index, part in enumerate(parts):
            if not isinstance(part, dict):
                raise ReadingError(f"{where}: phrase entry {index} (phrase {index + 1} in the file) must be an object")
            pid = part.get("phrase_id")
            verse = text.lines[_line_index(pid, text, where)].verse_index
            if verse not in units:
                raise _fail(where, pid, None, f"verse {verse} has no half_note_s and step_cents in verses")
            if pid in phrases:
                raise _fail(where, pid, None, "this phrase is already in an earlier part")
            phrases[pid] = parse_phrase_reading(part, text, half_note_s=units[verse].get("half_note_s"),
                                                step_cents=units[verse].get("step_cents"), where=where)
    if reader is None:
        raise ReadingError("no reading files given")
    return Reading(reader, phrases)


# -- reading -> notation


def _move_text(delta: int, abrupt: bool) -> str | None:
    if delta == 0:
        return "!" if abrupt else None
    return ("!" if abrupt else "") + ("^" if delta > 0 else "v") + (str(abs(delta)) if abs(delta) != 1 else "")


def events_to_notation(reading: PhraseReading, text: PreparedText, sounds: Sounds) -> str:
    """Canonical notation with no join. A move is the level difference from the previous note."""
    where = reading.phrase_id
    line = text.lines[_line_index(where, text, where)]

    def lyric(event: Event) -> str:
        s = event.syllable
        if s is None:
            return ""
        if not line.first_syllable <= s <= line.last_syllable or s >= len(sounds.syllables):
            raise _fail(where, where, None, f"syllable {s} is not in the text")
        return lyric_form(text.syllables[s].text, sounds.syllables[s]) + ":"

    tokens: list[str] = []
    level: int | None = None
    events, i = reading.events, 0
    while i < len(events):
        event = events[i]
        if event.kind == "pause":
            tokens.append(f".{event.length}")
            i += 1
            continue
        if level is not None and (move := _move_text(event.level - level, event.abrupt)):
            tokens.append(move)
        if event.kind != "fast":
            tokens.append(f"{lyric(event)}{'~' if event.kind == 'vibrato' else ''}{event.length}")
            level = event.level
            i += 1
            continue
        inner = [f"{lyric(event)}*"]
        level, j = event.level, i + 1
        while j < len(events) and events[j].kind == "fast" and events[j].group == event.group:
            if move := _move_text(events[j].level - level, events[j].abrupt):
                inner.append(move)
            inner.append(f"{lyric(events[j])}*")
            level, j = events[j].level, j + 1
        tokens.append(f">{reading.groups[event.group]}{{" + " ".join(inner) + "}")
        i = j
    return _canonical(" ".join(tokens), where)


def _canonical(raw: str, where: str) -> str:
    try:
        phrase = parse_line(f"p1 ltr: {raw}")
    except Exception as error:
        raise ReadingError(f"{where}: the reading does not write as notation: {error}") from None
    if problems := validate_phrase(phrase):
        raise ReadingError(f"{where}: the reading writes an invalid phrase: {problems[0].message}")
    return write_line(phrase).removeprefix("p1 ltr: ")


# -- notation -> reading, tokens


def chain_reading(notation: str, phrase_id: str, text: PreparedText) -> PhraseReading:
    """The chain's notation as a reading with no times. Fast notes are grouped greedily into runs whose
    lengths sum to a whole number."""
    line = text.lines[_line_index(phrase_id, text, phrase_id)]
    flat = flatten(parse_line(f"{phrase_id} ltr: {notation}").items)
    events: list[Event] = []
    groups: dict[int, int] = {}
    syllable: int | None = None
    run = Fraction(0)
    group = 0
    for item in flat.events:
        if isinstance(item, FlatPause):
            events.append(Event(None, "pause", None, None, int(item.length), False, None))
            continue
        if item.lyric is not None:
            syllable = line.first_syllable if syllable is None else syllable + 1
            carried: int | None = syllable
        else:
            carried = None
        abrupt = item.move is not None and item.move.abrupt
        if item.kind != "fast":
            events.append(Event(None, item.kind, carried, item.level, int(item.length), abrupt, None))
            run = Fraction(0)
            continue
        if run == 0:
            group += 1
            groups[group] = 0
        run += item.length
        groups[group] = int(run) if run.denominator == 1 else 0
        events.append(Event(None, "fast", carried, item.level, None, abrupt, group))
        if run.denominator == 1:
            run = Fraction(0)
    if run != 0:
        raise ReadingError(f"{phrase_id}: the fast notes do not add up to a whole length")
    return PhraseReading(phrase_id, tuple(events), groups, None, None, True, "")


def tokens_of(notation: str) -> tuple[Token, ...]:
    return phrase_tokens(parse_line(f"p1 ltr: {notation}"))


def syllable_tokens(notation: str, first_syllable: int) -> tuple[tuple[int, tuple[Token, ...]], ...]:
    """`tokens_of` split by syllable. A move belongs to the note after it, a pause to the current syllable, and
    tokens before the first lyric to `first_syllable`."""
    phrase = parse_line(f"p1 ltr: {notation}")
    tagged: list[tuple[int, Token]] = []
    current: int | None = None
    after_pause = False
    for event in flatten(phrase.items).events:
        if isinstance(event, FlatPause):
            here = first_syllable if current is None else current
            if tagged and tagged[-1][1][0] == "pause":
                tagged[-1] = (tagged[-1][0], ("pause", tagged[-1][1][1] + event.length))
            else:
                tagged.append((here, ("pause", Fraction(event.length))))
            after_pause = True
            continue
        if event.lyric is not None:
            current = first_syllable if current is None else current + 1
        here = first_syllable if current is None else current
        move = event.move
        if move is not None and not (move.abrupt and move.change == 0):
            tagged.append((here, ("move", False if after_pause else move.abrupt, move.change)))
        kind = "note" if event.kind == "fast" and event.length.denominator == 1 else event.kind
        tagged.append((here, (kind, Fraction(event.length))))
        after_pause = False
    if tuple(token for _, token in tagged) != phrase_tokens(phrase):
        raise RuntimeError("syllable_tokens drifted from phrase_tokens")
    out: list[tuple[int, list[Token]]] = []
    for syllable, token in tagged:
        if out and out[-1][0] == syllable:
            out[-1][1].append(token)
        else:
            out.append((syllable, [token]))
    return tuple((s, tuple(tokens)) for s, tokens in out)

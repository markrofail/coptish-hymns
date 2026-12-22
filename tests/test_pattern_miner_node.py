"""The pattern miner node, from audio alone: planted repeats in cleanly sung hymns, edge cases and the command line."""

import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from hymnstring.contracts import (
    MinerInput,
    NoteStarts,
    Patterns,
    PitchTrack,
    PreparedText,
    PulseUnit,
    SyllableTimes,
)
from hymnstring.contracts.text import Line, Syllable
from hymnstring.harness import ContractError
from hymnstring.nodes.pattern_miner import NODE, config, run
from hymnstring.nodes.pattern_miner.notes import written_features
from hymnstring.nodes.pattern_miner.patterns import Draft, audio_drafts, classify, link_offset, to_patterns
from hymnstring.nodes.pattern_miner.similar import find_matches
from tests.miner_helpers import hymn_string, sung, written

ROOT = Path(__file__).parent.parent

S = "ⲁ:2 ^ 1 ^ 1 v 2 v2 1 ^ 4"
S9 = "ⲁ:2 ^ 1 ^ 1 v 2 v2 2 2 ^ 1 ^2 2 v 1"
F1 = "= ⲃ:1 ^2 1 v 2 v 1 ^ 2 v 4"
F2 = "^ ⲅ:3 v 1 v 1 ^ 2 ^2 1 v 1 v2 2"
F3 = "v ⲇ:1 ^ 4 v 1 ^2 2 v 3 ^ 1 v 2"
F4 = "= ⲋ:2 ^ 2 v 1 v 3 ^2 1 v 2 ^ 1"
F5 = "^ ⲍ:1 v2 2 ^ 1 ^ 3 v 1 ^2 2 v 1"


def links(phrases):
    """The matches the written notes alone give, as note ranges: the planted links and no chance ones."""
    f = written_features(*written(hymn_string(phrases)))
    return [(m.a, m.b, m.edits) for m in find_matches(f, 0.5, math.log2(1.5), 5, 8, 1)]


def times(given, first, last):
    """Start of note `first` and the start of note `last` (the end of the note before it)."""
    notes = given.note_starts.notes
    return notes[first].start_s, notes[last].start_s


def assert_spans(pattern, given, ranges):
    assert len(pattern.occurrences) == len(ranges)
    for span, (a, b) in zip(pattern.occurrences, ranges):
        want = times(given, a, b)
        assert span.start_s == pytest.approx(want[0], abs=0.02)
        assert span.end_s == pytest.approx(want[1], abs=0.02)


def test_exact_repeat_found():
    phrases = [S, F1, "= " + S.replace("ⲁ", "ⲉ"), F2, F3]
    assert links(phrases) == [((0, 6), (12, 18), 0)]
    given = sung(phrases)
    [p] = run(given).patterns
    assert (p.kind, p.seed, p.pattern_id, p.score) == ("exact", "audio", "audio-1", pytest.approx(1.0))
    assert_spans(p, given, [(0, 6), (12, 18)])


def test_near_repeat_found():
    split = "ⲉ:2 ^ 1 ^ 1 v 1 1 v2 2 2 ^ 1 ^2 2 v 1"
    phrases = [S9, "v ⲃ:1 ^2 1 v 2 v 1 ^ 2 v 4", "= " + split, F2, F3]
    assert links(phrases) == [((0, 9), (15, 25), 1)]
    given = sung(phrases)
    [p] = run(given).patterns
    assert (p.kind, p.seed) == ("near", "audio")
    assert_spans(p, given, [(0, 9), (15, 25)])


def test_rising_repeat_found():
    phrases = [F1.replace("= ", ""), "= (" + S.replace("ⲁ", "ⲉ") + ")x3^", F3]
    assert links(phrases) == [((6, 18), (12, 24), 0)]
    given = sung(phrases)
    [p] = run(given).patterns
    assert (p.kind, p.seed) == ("rising", "audio")
    assert_spans(p, given, [(6, 12), (12, 18), (18, 24)])


def test_falling_shifted_copy_found():
    phrases = [S, F1, "v " + S.replace("ⲁ", "ⲉ"), F2, F3]
    assert links(phrases) == [((0, 6), (12, 18), 0)]
    given = sung(phrases)
    [p] = run(given).patterns
    assert p.kind == "falling"
    assert_spans(p, given, [(0, 6), (12, 18)])


def test_lookalikes_give_nothing():
    contour = "= ⲉ:2 v 1 ^ 1 ^2 2 v 1 ^ 4"  # S's lengths, other moves
    rhythm = "v ⲉ:1 ^ 2 ^ 2 v 1 v2 2 ^ 1"  # S's moves, every length changed by a factor of 2
    prefix = "^ ⲉ:2 ^ 1 ^ 1 v 2 ^ 3 v2 1"  # S's first four notes, then other notes
    phrases = [S, F1, contour, F2, rhythm, F3, prefix, F4]
    assert links(phrases) == []
    assert run(sung(phrases)).patterns == ()


def test_two_sections_normalise_tempo_and_step():
    """Two copies of S, one in each section, at (0.25 s, 120 c) and (0.4 s, 200 c): both are found as one pattern.
    The kind isn't asserted: levels have no fixed pitch across a step change (D13), so the second copy may sit
    at any offset from the first."""
    phrases = [S, F1, F2, "= " + S.replace("ⲁ", "ⲉ"), F3, F4]
    assert links(phrases) == [((0, 6), (19, 25), 0)]
    given = sung(phrases, sections=((0, 0.25, 120.0), (3, 0.4, 200.0)))
    [p] = run(given).patterns
    assert len(p.occurrences) == 2
    assert_spans(p, given, [(0, 6), (19, 25)])


def test_unvoiced_note_inside_a_repeat():
    phrases = [S9, "v ⲃ:1 ^2 1 v 2 v 1 ^ 2 v 4", "= " + S9.replace("ⲁ", "ⲉ"), F2, F3]
    assert links(phrases) == [((0, 9), (15, 24), 0)]
    given = sung(phrases)
    notes = given.note_starts.notes
    lo, hi = notes[15 + 4].start_s, notes[15 + 5].start_s  # one inner note of the second copy
    hop = given.pitch_track.hop_s
    f0 = list(given.pitch_track.f0_hz)
    for k in range(math.ceil(lo / hop), math.ceil(hi / hop)):
        f0[k] = None
    given = given.model_copy(update={"pitch_track": given.pitch_track.model_copy(update={"f0_hz": tuple(f0)})})
    [p] = run(given).patterns
    assert p.kind == "exact"
    assert_spans(p, given, [(0, 9), (15, 24)])


def test_nothing_to_find():
    base = sung([S, F1])
    empty = base.model_copy(update={"note_starts": NoteStarts(notes=(), breaths=())})
    assert run(empty).patterns == ()
    assert run(sung(["ⲁ:2 ^ 1 ^ 1 v 2"])).patterns == ()
    assert run(sung(["ⲁ:2 2 2 2 2 2 2 2 2 2 2 2"])).patterns == ()
    fillers = [F1.replace("= ", ""), F2, F3, F4, F5]
    assert links(fillers) == []
    assert run(sung(fillers)).patterns == ()


def broken(kind):
    given = sung([S, F1, "= " + S.replace("ⲁ", "ⲉ"), F2])
    if kind == "syllables":
        times_ = given.syllable_times
        return given.model_copy(update={"syllable_times": times_.model_copy(update={"syllables": times_.syllables[:-1]})})
    if kind == "note":
        notes = list(given.note_starts.notes)
        notes[-1] = notes[-1].model_copy(update={"syllable_index": 99})
        return given.model_copy(update={"note_starts": given.note_starts.model_copy(update={"notes": tuple(notes)})})
    track = given.pitch_track
    keep = 100
    short = track.model_copy(update={"f0_hz": track.f0_hz[:keep], "confidence": track.confidence[:keep], "vibrato": ()})
    return given.model_copy(update={"pitch_track": short})


ERRORS = {
    "syllables": r"pattern_miner: 3 syllable times for 4 syllables in the text",
    "note": r"pattern_miner: a note at \d+\.\d\d s names syllable 99, but the text has 4",
    "track": r"pattern_miner: the pitch track covers 1\.00 s but a note starts at \d+\.\d\d s",
}


@pytest.mark.parametrize("kind", sorted(ERRORS))
def test_contract_errors(kind, tmp_path):
    import re

    given = broken(kind)
    with pytest.raises(ContractError, match=ERRORS[kind]):
        run(given)
    source = tmp_path / "in.json"
    source.write_text(given.model_dump_json(), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.pattern_miner", "--in", str(source)],
        capture_output=True, text=True, encoding="utf-8", cwd=ROOT,
    )
    assert done.returncode == 2, done.stderr
    assert re.search(ERRORS[kind], done.stderr)
    assert done.stdout == ""


def test_a_note_just_past_the_track_end_is_allowed():
    given = sung([S, F1, "= " + S.replace("ⲁ", "ⲉ"), F2])
    track = given.pitch_track
    last = given.note_starts.notes[-1].start_s
    keep = int(last / track.hop_s) + 1  # the track ends within SLACK_S of the last note's start
    short = track.model_copy(update={"f0_hz": track.f0_hz[:keep], "confidence": track.confidence[:keep], "vibrato": ()})
    assert run(given.model_copy(update={"pitch_track": short})).patterns[0].kind == "exact"


def test_cli_runs_the_fixture(tmp_path):
    """The fixture's pitch track is five frames long, shorter than its notes (which the node refuses), so the
    track is padded with unvoiced frames to cover them."""
    fixture = json.loads((ROOT / "fixtures/contracts/miner_input.json").read_text(encoding="utf-8"))
    track = fixture["pitch_track"]
    pad = 1000 - len(track["f0_hz"])
    track["f0_hz"] += [None] * pad
    track["confidence"] += [0.0] * pad
    source = tmp_path / "miner_input.json"
    source.write_text(json.dumps(fixture), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.pattern_miner", "--in", str(source)],
        capture_output=True, text=True, encoding="utf-8", cwd=ROOT,
    )
    assert done.returncode == 0, done.stderr
    Patterns.model_validate(json.loads(done.stdout))


def test_node_is_wired():
    assert NODE.name == "pattern_miner" and NODE.run is run
    assert (config.RISE_MIN, config.OCC_IOU) == (0.6, 0.5)


def test_long_hymn_speed():
    rng = np.random.default_rng(3000)
    n, hop, dur = 1500, 0.01, 0.3
    levels = rng.choice([-2, -1, 0, 0, 1, 1, 2], size=n).cumsum() % 9
    lengths = rng.choice([1, 2, 2, 3, 4], size=n)
    f0, starts, t = [], [], 0.0
    for c, ln in zip(levels, lengths):
        starts.append(round(t, 6))
        f0 += [float(10 * 2 ** ((6000 + 150 * c) / 1200))] * int(round(ln * dur / hop))
        t += ln * dur
    track = PitchTrack(hop_s=hop, f0_hz=tuple(f0), confidence=(1.0,) * len(f0), vibrato=())
    given = MinerInput(
        text=PreparedText(
            fingerprint="speed", tradition="greco_bohairic",
            syllables=tuple(Syllable(index=i, text="ⲁ", word_index=i, is_greek=False, implied_vowel=None) for i in range(n)),
            lines=(Line(index=0, verse_index=0, first_syllable=0, last_syllable=n - 1, repeat_of=None, text="ⲁ"),),
        ),
        pitch_track=track,
        pulse_unit=PulseUnit(source="note_durations", sections=({"start_s": 0.0, "end_s": t, "half_note_s": dur, "confidence": 1.0},)),
        note_starts=NoteStarts(
            notes=tuple({"start_s": s, "syllable_index": i, "cause": "pitch_change", "confidence": 1.0} for i, s in enumerate(starts)),
            breaths=(),
        ),
        syllable_times=SyllableTimes(
            syllables=tuple({"start_s": s, "end_s": s + 0.01, "syllable_index": i, "confidence": 1.0} for i, s in enumerate(starts)),
            catch_all=(),
        ),
        library=None,
    )
    began = time.perf_counter()
    result = run(given)
    assert time.perf_counter() - began < 10
    assert isinstance(result, Patterns)


# --- the pieces -------------------------------------------------------------------------------------------


def test_sung_helper_sets_repeats_and_library():
    given = sung([S, F1], repeats={1: 0}, library=[S])
    assert [line.repeat_of for line in given.text.lines] == [None, 0]
    assert len(given.library.strings) == 1 and given.library.strings[0].phrases[0].notation == S


def test_to_patterns_names_and_orders():
    from hymnstring.nodes.pattern_miner.notes import MeasuredNote

    notes = [MeasuredNote(float(i), float(i) + 0.9, 0.0, 1.0, i, 0) for i in range(30)]
    drafts = [
        Draft("audio", "near", ((10, 15), (20, 25)), 0.8, None),
        Draft("text", "exact", ((12, 17), (26, 30)), 1.0, "text-2"),
        Draft("audio", "rising", ((0, 5), (5, 10), (10, 15)), 0.9, None),
    ]
    got = to_patterns(drafts, notes).patterns
    assert [(p.pattern_id, p.kind, p.seed) for p in got] == [
        ("audio-1", "rising", "audio"),
        ("audio-2", "near", "audio"),
        ("text-2", "exact", "text"),
    ]
    assert got[0].occurrences[1].start_s == 5.0 and got[0].occurrences[1].end_s == pytest.approx(10 - 0.1)


def _blocks(*shifts):
    """Five-note blocks of one shape, each `shift` yardsticks (100 c) above the first; None is an unpitched note."""
    from hymnstring.nodes.pattern_miner.notes import MeasuredNote

    shape = [0, 100, 200, 100, 0]
    cents = [c + 100 * s if c is not None else None for s in shifts for c in shape]
    return [MeasuredNote(float(i), i + 0.9, c, 1.0, i, 0) for i, c in enumerate(cents)]


def _link(a, b):
    from hymnstring.nodes.pattern_miner.similar import Match

    return Match(a, b, tuple(zip(range(*a), range(*b))), 0)


def test_link_offset_is_the_median_difference_in_yardsticks():
    notes = _blocks(0, 1)
    assert link_offset(_link((0, 5), (5, 10)), notes, {0: 100.0}) == pytest.approx(1.0)
    assert link_offset(_link((0, 5), (5, 10)), notes, {0: 50.0}) == pytest.approx(2.0)
    unknown = [n.__class__(n.start_s, n.end_s, None, n.length, n.syllable, n.section) for n in notes]
    assert link_offset(_link((0, 5), (5, 10)), unknown, {0: 100.0}) is None


def test_classify_splits_a_mixed_cluster_into_same_level_groups():
    notes = _blocks(0, 1, 1)
    ranges = [(0, 5), (5, 10), (10, 15)]
    links = [(0, 1, _link(ranges[0], ranges[1])), (1, 2, _link(ranges[1], ranges[2]))]
    got = classify(ranges, links, notes, {0: 100.0}, "audio", None)
    assert [(d.kind, d.occurrences) for d in got] == [("exact", ((5, 10), (10, 15)))]


def test_classify_kinds_by_offset():
    ranges = [(0, 5), (5, 10), (10, 15)]
    links = lambda: [(0, 1, _link(ranges[0], ranges[1])), (1, 2, _link(ranges[1], ranges[2]))]
    assert classify(ranges, links(), _blocks(0, 1, 2), {0: 100.0}, "audio", None)[0].kind == "rising"
    assert classify(ranges, links(), _blocks(2, 1, 0), {0: 100.0}, "audio", None)[0].kind == "falling"
    assert classify(ranges, links(), _blocks(0, 0.5, 0.2), {0: 100.0}, "audio", None)[0].kind == "exact"


def test_audio_drafts_join_overlapping_occurrences_into_one_node():
    from hymnstring.nodes.pattern_miner.similar import Match

    notes = _blocks(0, 0, 0)
    ms = [
        Match((0, 5), (10, 15), tuple(zip(range(0, 5), range(10, 15))), 0),
        Match((1, 5), (10, 14), tuple(zip(range(1, 5), range(10, 14))), 0),  # the same two places, a note shorter
    ]
    [d] = audio_drafts(ms, notes, {0: 100.0})
    assert d.occurrences == ((0, 5), (10, 15)) and d.kind == "exact"


def test_a_split_cluster_gives_unique_ids():
    """Lines 0, 2, 4, 6 share a refrain, with 4 and 6 sung a level up: two groups, two ids (the first keeps its name)."""
    s = "ⲁ:2 ^ 1 ^ 1 v 2 v2 1 ^ 4"
    f1 = "ⲃ:1 ^2 1 v 2 v 1 ^ 2 v 4"
    f2 = "ⲅ:3 v 1 v 1 ^ 2 ^2 1 v 1 v2 2"
    f3 = "ⲇ:1 ^ 4 v 1 ^2 2 v 3 ^ 1 v 2"
    phrases = [s, "= " + f1, "= " + s.replace("ⲁ", "ⲉ"), "= " + f3, "= " + s.replace("ⲁ", "ⲏ"), "= " + f2, "^2 " + s.replace("ⲁ", "ⲟ")]
    out = run(sung(phrases, repeats={2: 0, 4: 0, 6: 0}))
    ids = [p.pattern_id for p in out.patterns]
    assert len(ids) == len(set(ids))
    assert "text-0" in ids and "text-0.2" in ids

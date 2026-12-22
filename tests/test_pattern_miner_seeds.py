"""Text and library seeds, merging, and the level-evidence and overlap rules of `classify`."""

import pytest

from hymnstring.contracts import LibraryEntry, SyllableTimes
from hymnstring.contracts.audio import SyllableTime
from hymnstring.nodes.pattern_miner import config, run
from hymnstring.nodes.pattern_miner.notes import MeasuredNote, measure, measured_features, yardsticks
from hymnstring.nodes.pattern_miner.patterns import Draft, classify, merge
from hymnstring.nodes.pattern_miner.planted import miner_input, planted_case
from hymnstring.nodes.pattern_miner.seeds import library_drafts, line_ranges, motif_spans, text_drafts
from hymnstring.nodes.pattern_miner.similar import Match
from tests.miner_helpers import hymn_string, sung

S = "ⲁ:2 ^ 1 ^ 1 v 2 v2 1 ^ 4"
F1 = "ⲃ:1 ^2 1 v 2 v 1 ^ 2 v 4"
F2 = "ⲅ:3 v 1 v 1 ^ 2 ^2 1 v 1 v2 2"
F3 = "ⲇ:1 ^ 4 v 1 ^2 2 v 3 ^ 1 v 2"
L10 = "ⲁ:2 ^ 1 ^ 1 v 2 v2 2 2 ^ 1 ^2 2 v 1 ^ 2"
L10_SPLIT2 = "ⲉ:2 ^ 1 ^ 1 v 1 1 v2 2 2 ^ 1 ^2 1 1 v 1 ^ 2"  # two notes sung as two each: two edits


def again(phrase: str, letter: str) -> str:
    return phrase.replace("ⲁ", letter)


def prep(given):
    notes = measure(given.pitch_track, given.note_starts, given.pulse_unit)
    yard = yardsticks(notes)
    return notes, yard, measured_features(notes, yard)


def line_notes(given, k):
    """The note range [a, b) of line k."""
    line = given.text.lines[k]
    idx = [i for i, n in enumerate(given.note_starts.notes) if line.first_syllable <= n.syllable_index <= line.last_syllable]
    return idx[0], idx[-1] + 1


def whole_line_spans(given, k):
    a, b = line_notes(given, k)
    notes = given.note_starts.notes
    end = notes[b].start_s if b < len(notes) else None
    return notes[a].start_s, end


def covers(pattern, given, lines):
    got = [(o.start_s, o.end_s) for o in pattern.occurrences]
    for k in lines:
        start, end = whole_line_spans(given, k)
        if not any(abs(s - start) < 0.02 and (end is None or abs(e - end) < 0.05) for s, e in got):
            return False
    return True


# ---- text seeds


def test_repeated_line_is_a_text_pattern():
    phrases = [S, F1, "= " + again(S, "ⲉ"), "^ " + F2]
    given = sung(phrases, repeats={2: 0})
    [p] = run(given).patterns
    assert (p.pattern_id, p.seed, p.kind) == ("text-0", "text", "exact")
    assert covers(p, given, [0, 2])
    assert len(p.occurrences) == 2


def test_text_allows_two_edits():
    phrases = [L10, F1, L10_SPLIT2, F2]
    plain = run(sung(phrases)).patterns
    given = sung(phrases, repeats={2: 0})
    assert not any(covers(p, given, [0, 2]) for p in plain)
    [p] = [p for p in run(given).patterns if p.seed == "text"]
    assert p.kind == "near"
    assert covers(p, given, [0, 2])


def test_same_text_other_tune_is_not_a_pattern():
    contour = "= ⲉ:2 v 1 ^ 1 ^2 2 v 1 ^ 4"  # S's lengths, other moves
    given = sung([S, "= " + F1, contour, "^ " + F2], repeats={2: 0})
    assert [p for p in run(given).patterns if p.seed == "text" or covers(p, given, [0, 2])] == []


def test_short_or_empty_lines_are_skipped():
    three = "ⲃ:1 ^2 1"
    given = sung([three, "= " + F1, "= " + three.replace("ⲃ", "ⲉ"), "^ " + F2], repeats={2: 0})
    notes, yard, f = prep(given)
    assert text_drafts(given.text, notes, f, yard) == []
    # a line with no notes at all: drop line 2's notes
    given = sung([S, "= " + F1, "= " + again(S, "ⲉ"), "^ " + F2], repeats={2: 0})
    kept = [n for n in measure(given.pitch_track, given.note_starts, given.pulse_unit) if n.syllable != 2]
    yard = yardsticks(kept)
    f = measured_features(kept, yard)
    assert line_ranges(given.text, kept)[2] is None
    assert text_drafts(given.text, kept, f, yard) == []


def test_line_ranges():
    given = sung([S, F1], repeats=None)
    notes, _, _ = prep(given)
    assert line_ranges(given.text, notes) == [(0, 6), (6, 12)]


# ---- library seeds


def written_times(first, last):
    return SyllableTime(start_s=first, end_s=last, syllable_index=0, confidence=1.0)


def test_motif_spans_follow_syllable_windows():
    given = sung(["ⲁ:1 1 ^ #1[1 ^ 1]", "= ⲃ:2 1"])
    string = hymn_string(["ⲁ:1 1 ^ #1[1 ^ 1]", "= ⲃ:2 1"])
    windows = SyllableTimes(
        syllables=(
            SyllableTime(start_s=1.0, end_s=2.6, syllable_index=0, confidence=1.0),  # 4 written units, stretched
            SyllableTime(start_s=3.0, end_s=3.6, syllable_index=1, confidence=1.0),
        ),
        catch_all=(),
    )
    spans = motif_spans(string, given.text, windows)
    assert list(spans) == [1]
    [(start, end)] = spans[1]
    assert start == pytest.approx(1.8)
    assert end == pytest.approx(2.6)
    other = hymn_string(["ⲁ:1 1 ^ #1[1 ^ 1]", "= ⲃ:2 1", "= ⲅ:1 1"])
    assert motif_spans(other, given.text, windows) == {}


def marked(first, third, label=1, shift=""):
    """Phrases of S, F1, S sung again, with the two S uses marked as motif `label` in the library string."""
    audio = [S, F1, again(S, "ⲉ"), F2]
    lib = [f"#{label}[{S}]", F1, f"#{label}{shift}[{again(S, 'ⲉ')}]", F2]
    return audio, lib


def test_library_motif_found():
    audio, lib = marked(0, 2)
    given = sung(audio, library=lib)
    [p] = run(given).patterns
    assert (p.pattern_id, p.seed, p.kind) == ("library-1", "library", "exact")
    assert len(p.occurrences) == 2


def test_library_shifted_motif_is_rising():
    short = "= ⲃ:1 ^2 1"  # ends two levels above S's start, so "v" starts the copy one level up
    audio = [S, short, "v " + again(S, "ⲉ"), "^ " + F2]
    lib = [f"#1[{S}]", short, f"v #1+1[{again(S, 'ⲉ')}]", "^ " + F2]
    given = sung(audio, library=lib)
    [p] = run(given).patterns
    assert (p.pattern_id, p.seed, p.kind) == ("library-1", "library", "rising")


def test_stale_library_motif_is_dropped():
    contour = "ⲉ:2 v 1 ^ 1 ^2 2 v 1 ^ 4"
    lib = [f"#2[{S}]", F1, f"#2[{again(S, 'ⲉ')}]", F2]
    given = sung([S, F1, contour, F2], library=lib)
    assert [p for p in run(given).patterns if p.pattern_id == "library-2"] == []


def test_library_that_does_not_fit():
    audio, lib = marked(0, 2)
    # one more syllable than the text has
    longer = sung(audio, library=lib + ["ⲍ:1 1"])
    assert [p for p in run(longer).patterns if p.seed == "library"] == []
    # a motif used once
    single = sung(audio, library=[f"#1[{S}]", F1, again(S, "ⲉ"), F2])
    assert [p for p in run(single).patterns if p.seed == "library"] == []
    # no library, and an entry with no strings
    none = sung(audio)
    assert none.library is None
    assert all(p.seed != "library" for p in run(none).patterns)
    empty = none.model_copy(update={"library": LibraryEntry(fingerprint=none.text.fingerprint, strings=(), corrections=())})
    assert all(p.seed != "library" for p in run(empty).patterns)
    notes, yard, f = prep(none)
    assert library_drafts(None, none.text, none.syllable_times, notes, f, yard, none.pulse_unit) == []
    assert library_drafts(empty.library, none.text, none.syllable_times, notes, f, yard, none.pulse_unit) == []


def test_library_uses_the_last_string_only():
    audio, lib = marked(0, 2)
    given = sung(audio, library=lib)
    old = hymn_string([S, F1, again(S, "ⲉ"), F2])  # no motifs
    entry = given.library.model_copy(update={"strings": (given.library.strings[0], old)})
    notes, yard, f = prep(given)
    assert library_drafts(entry, given.text, given.syllable_times, notes, f, yard, given.pulse_unit) == []


def test_merge_adds_audio_occurrences_to_the_library_pattern():
    audio = [S, F1, again(S, "ⲉ"), F2, again(S, "ⲍ")]
    lib = [f"#1[{S}]", F1, f"#1[{again(S, 'ⲉ')}]", F2, again(S, "ⲍ")]
    given = sung(audio, library=lib)
    [p] = run(given).patterns
    assert (p.pattern_id, p.seed, p.kind) == ("library-1", "library", "exact")
    assert len(p.occurrences) == 3


def test_merge_rules():
    lib = Draft("library", "exact", ((0, 6), (10, 16)), 1.0, "library-1")
    audio = Draft("audio", "exact", ((0, 6), (10, 16), (20, 26)), 0.9, None)
    [m] = merge([lib, audio])
    assert (m.seed, m.name, m.kind, m.score) == ("library", "library-1", "exact", 1.0)
    assert m.occurrences == ((0, 6), (10, 16), (20, 26))
    # a rising duplicate is dropped; a draft sharing nothing is kept
    rise = Draft("library", "rising", ((0, 6), (10, 16)), 1.0, "library-2")
    dup = Draft("audio", "rising", ((0, 6), (10, 16), (20, 26)), 1.0, None)
    other = Draft("audio", "exact", ((30, 36), (40, 46)), 1.0, None)
    assert merge([rise, dup, other]) == [rise, other]
    # same occurrences, different class: not a duplicate
    fall = Draft("audio", "falling", ((0, 6), (10, 16)), 1.0, None)
    assert merge([lib, fall]) == [lib, fall]
    # an added occurrence that overlaps a kept one only in part is not added
    part = Draft("audio", "exact", ((0, 6), (14, 20), (12, 18)), 1.0, None)
    [m2] = merge([lib, part])
    assert m2.occurrences == ((0, 6), (10, 16))


# ---- D7 as amended 2026-12-22: a rising or falling audio duplicate lends the seed draft its other copies


def _seed_and_audio(offsets, seeded, heard):
    """A library draft over blocks `seeded` and an audio draft over blocks `heard`, both made by classify from
    blocks at the given offsets (yardsticks), each linked block to block in time order."""
    notes, ranges = blocks(offsets)

    def draft(members, seed, name):
        rs = [ranges[k] for k in members]
        links = [(x, x + 1, link(rs[x][0], rs[x + 1][0])) for x in range(len(rs) - 1)]
        [d] = classify(rs, links, notes, {0: 100.0}, seed, name)
        return d

    return ranges, draft(seeded, "library", "library-1"), draft(heard, "audio", None)


def test_merge_adds_the_copies_a_rising_audio_duplicate_has_beyond_the_library():
    ranges, lib, audio = _seed_and_audio([0, 1, 2, 3], [0, 1], [0, 1, 2, 3])
    assert (lib.kind, audio.kind) == ("rising", "rising")
    [m] = merge([lib, audio])
    assert (m.seed, m.name, m.kind, m.score) == ("library", "library-1", "rising", lib.score)
    assert m.occurrences == tuple(ranges)
    ranges, lib, audio = _seed_and_audio([3, 2, 1, 0], [0, 1], [0, 1, 2, 3])
    [m] = merge([lib, audio])
    assert (m.kind, m.occurrences) == ("falling", tuple(ranges))


def test_merge_places_a_seed_copy_the_audio_lacks_by_the_shared_copy():
    # the library has blocks 0 and 1, the audio 1, 2 and 3: block 0's level comes from the library's own link
    ranges, lib, audio = _seed_and_audio([0, 1, 2, 3], [0, 1], [1, 2, 3])
    [m] = merge([lib, audio])
    assert m.occurrences == tuple(ranges)


def test_merge_keeps_d7_when_the_union_would_not_climb_by_rise_min_each_step():
    # library blocks 0 and 2 (0 -> 1.2), audio blocks 0, 1 and 3 (0 -> 1.0 -> 2.2): both rise, but together block 1
    # sits only 0.2 below block 2
    _, lib, audio = _seed_and_audio([0, 1.0, 1.2, 2.2], [0, 2], [0, 1, 3])
    assert (lib.kind, audio.kind) == ("rising", "rising")
    assert merge([lib, audio]) == [lib]


def test_merge_keeps_d7_without_levels_to_check():
    lib = Draft("library", "rising", ((0, 6), (10, 16)), 1.0, "library-2")
    dup = Draft("audio", "rising", ((0, 6), (10, 16), (20, 26)), 1.0, None)  # no levels: nothing to check against
    assert merge([lib, dup]) == [lib]


def test_merge_recovers_the_copies_a_lean_library_leaves_out():
    """Seed 3017 (dev set): the library marks the first 2 of 4 rising copies; the audio hears all 4."""
    case = planted_case(3017)
    [planted] = [p for p in case.planted if p.seed == "library"]
    assert (planted.kind, len(planted.occurrences), planted.marked) == ("rising", 4, 2)
    [p] = [p for p in run(miner_input(case)[0]).patterns if p.seed == "library"]
    assert (p.kind, len(p.occurrences)) == ("rising", 4)


# ---- level evidence, overlap and kind boundaries in classify


def line_notes_cents(cents_by_range, n=5):
    """Notes in blocks of n: block k has pitch cents_by_range[k] + 100 * position (None = unpitched)."""
    notes = []
    for k, base in enumerate(cents_by_range):
        for i in range(n):
            c = None if base is None else base + 100.0 * i
            notes.append(MeasuredNote(k * 10 + i, k * 10 + i + 1, c, 1.0, 0, 0))
    return notes


def link(a, b, n=5):
    return Match((a, a + n), (b, b + n), tuple((a + i, b + i) for i in range(n)), 0)


def blocks(offsets, n=5):
    """Notes for blocks 0.. whose pitch offsets (in yardsticks of 100 cents) are given, and their ranges."""
    notes = line_notes_cents([100.0 * o for o in offsets], n)
    return notes, [(k * n, k * n + n) for k in range(len(offsets))]


def test_a_link_with_no_pitched_pair_is_left_out_of_the_kind_decision():
    notes, ranges = blocks([0.0, 0.0, 0.0])
    notes = list(notes)
    for i in range(5, 10):  # block 1 has no pitches: its link to block 0 has no level evidence
        notes[i] = MeasuredNote(notes[i].start_s, notes[i].end_s, None, 1.0, 0, 0)
    links = [(0, 1, link(0, 5)), (0, 2, link(0, 10))]
    [d] = classify(ranges, links, notes, {0: 100.0}, "audio", None)
    assert d.occurrences == (ranges[0], ranges[2])  # block 1 isn't counted as same-level on no evidence
    assert d.kind == "exact"
    # a pattern held together only by that link has no kind to give
    assert classify(ranges[:2], links[:1], notes, {0: 100.0}, "audio", None) == []


def test_no_note_is_in_two_occurrences():
    notes = line_notes_cents([0.0] * 6, n=5)
    a, b, c = (0, 10), (8, 18), (16, 26)  # b overlaps a and c by 2 notes: IoU 1/9, below OCC_IOU
    ms = lambda x, y: Match(x, y, tuple((x[0] + i, y[0] + i) for i in range(10)), 0)
    [d] = classify([a, b, c], [(0, 1, ms(a, b)), (1, 2, ms(b, c))], notes, {0: 100.0}, "audio", None)
    ends = [o[1] for o in d.occurrences]
    starts = [o[0] for o in d.occurrences]
    assert all(s >= e for e, s in zip(ends, starts[1:]))
    assert d.occurrences == (a, c)


def test_rise_boundary():
    at = config.RISE_MIN
    notes, ranges = blocks([0.0, at])
    [d] = classify(ranges, [(0, 1, link(0, 5))], notes, {0: 100.0}, "audio", None)
    assert d.kind == "rising"
    notes, ranges = blocks([0.0, at - 0.01])
    [d] = classify(ranges, [(0, 1, link(0, 5))], notes, {0: 100.0}, "audio", None)
    assert d.kind == "exact"
    notes, ranges = blocks([at, 0.0])
    [d] = classify(ranges, [(0, 1, link(0, 5))], notes, {0: 100.0}, "audio", None)
    assert d.kind == "falling"


def test_mixed_falling_cluster_keeps_the_same_level_pair():
    notes, ranges = blocks([0.0, -0.7, -0.75])
    links = [(0, 1, link(0, 5)), (1, 2, link(5, 10))]
    [d] = classify(ranges, links, notes, {0: 100.0}, "audio", None)
    assert d.kind == "exact"
    assert d.occurrences == (ranges[1], ranges[2])

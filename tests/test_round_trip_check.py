import json
import subprocess
import sys
from dataclasses import replace

import numpy as np
import pytest

from hymnstring.contracts import HymnString, RoundTripInput, RoundTripReport, SynthSettings
from hymnstring.contracts.audio import PulseUnit, StepSize
from hymnstring.contracts.judgement import PhraseString
from hymnstring.contracts.synth import SynthSection
from hymnstring.harness import ContractError
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text, test_hymn as make_hymn
from hymnstring.nodes.round_trip_check import RESOLUTION, config, run
from hymnstring.nodes.round_trip_check.compare import motif_pairs, phrase_stats, pulse_mismatch
from hymnstring.nodes.round_trip_check.redraw import draw
from hymnstring.notation import FlatNote, Motif, Move, SameLevel, parse_hymn, walk_chains, write_line
from hymnstring.notation.flatten import chain_offsets
from hymnstring.synth import random_hymn, random_settings, synthesise


def given_for(string, settings, /, **replace_parts):
    """The check's input from the synthesiser's own true values, any part of which can be replaced."""
    truth = synthesise(string, settings).truth
    parts = dict(string=string, text=synthetic_text(string, settings), pitch_track=truth.pitch_track,
                 pulse_unit=truth.pulse_unit, step_size=truth.step_size, syllable_times=truth.syllable_times)
    return RoundTripInput(**(parts | replace_parts))


def the_input(seed, **replace_parts):
    string, settings = make_hymn(seed)
    return given_for(string, settings, **replace_parts)


def to_string(hymn) -> HymnString | None:
    """The canonical, valid string of the hymn, or None when it is not valid."""
    try:
        phrases = []
        for phrase in hymn.phrases:
            head, notation = write_line(phrase).split(": ", 1)
            phrases.append(PhraseString(phrase_id=phrase.phrase_id, direction=phrase.direction, notation=notation))
        return HymnString(format_version=1, phrases=tuple(phrases))
    except ValueError:
        return None


def note_levels(hymn):
    """(chain, length, level in the hymn frame) of each note in sung order."""
    walked = list(walk_chains(hymn))
    offsets = chain_offsets(walked)
    return [(w.chain, e.length, e.level + offsets[w.chain]) for w in walked for e in w.flat.events
            if isinstance(e, FlatNote)]


def shifted_half_notes(true, bad):
    """Half notes of line that sit at a different level in `bad` than in `true`, once each chain's own offset (the
    most common difference, by length) is taken out; None when the two have different notes."""
    a, b = note_levels(true), note_levels(bad)
    if [(c, n) for c, n, _ in a] != [(c, n) for c, n, _ in b]:
        return None
    total = 0.0
    for chain in {c for c, _, _ in a}:
        diffs = {}
        for (c, n, x), (_, _, y) in zip(a, b):
            if c == chain:
                diffs[y - x] = diffs.get(y - x, 0.0) + n
        total += sum(diffs.values()) - max(diffs.values())
    return total


def with_move_changed(hymn, p, i, delta):
    phrase = hymn.phrases[p]
    move = phrase.items[i]
    new = move.change + delta
    items = phrase.items[:i] + (Move(move.abrupt, new),) + phrase.items[i + 1:]
    if new == 0:
        return None
    return replace(hymn, phrases=hymn.phrases[:p] + (replace(phrase, items=items),) + hymn.phrases[p + 1:])


def first_step_fault(min_half_notes=12):
    """(seed, faulty string, phrase of the fault): one top-level move off by a level, shifting a good length of line."""
    for seed in range(0, 60, 3):
        string, settings = make_hymn(seed)
        hymn = parse_hymn(string.text)
        for p, phrase in enumerate(hymn.phrases):
            for i, item in enumerate(phrase.items):
                if isinstance(item, Move):
                    bad = with_move_changed(hymn, p, i, 1)
                    shifted = bad and shifted_half_notes(hymn, bad)
                    if shifted and shifted >= min_half_notes and (faulty := to_string(bad)):
                        return seed, faulty, p
    raise AssertionError("no such fault")


def failing(report):
    return {c.phrase_id for c in report.phrases if not c.passed}


def test_correct_string_passes():
    for seed in (0, 1, 2, 3):
        string, settings = make_hymn(seed)
        given = given_for(string, settings)

        report = run(given)

        assert failing(report) == set(), (seed, [c.errors for c in report.phrases if c.errors])
        assert [c.phrase_id for c in report.phrases] == [p.phrase_id for p in string.phrases]
        assert len(report.steps) == len(given.step_size.sections)
        assert RESOLUTION in report.notes
        assert not any(n.startswith("pulse unit suspect") for n in report.notes)
        assert all(s.estimated_cents is not None and s.drift_cents is not None for s in report.steps)
        assert any(c.pitch_error_cents is not None for c in report.phrases)
        assert all(c.pitch_error_cents is None or c.pitch_error_cents < 0.4 * 250 for c in report.phrases)


def test_wrong_step_fault_fails():
    seed, faulty, p = first_step_fault()
    string, settings = make_hymn(seed)

    report = run(given_for(string, settings, string=faulty))

    walked = list(walk_chains(parse_hymn(faulty.text)))
    chain = {faulty.phrases[w.index].phrase_id for w in walked if w.chain == walked[p].chain and w.index >= p}
    failed = [c for c in report.phrases if not c.passed and c.phrase_id in chain]
    assert failed
    assert any(e.startswith("pitch: ") for c in failed for e in c.errors)
    assert all(e.startswith(("pitch: ", "join: ", "motif: ")) for c in report.phrases for e in c.errors)


def test_join_fault_fails():
    for seed in range(0, 60, 3):
        string, settings = make_hymn(seed)
        hymn = parse_hymn(string.text)
        walked = list(walk_chains(hymn))
        for p in range(1, len(hymn.phrases)):
            join = hymn.phrases[p].join
            if walked[p].chain != walked[p - 1].chain or not isinstance(join, SameLevel):
                continue
            bad = replace(hymn, phrases=hymn.phrases[:p] + (replace(hymn.phrases[p], join=Move(False, 2)),)
                          + hymn.phrases[p + 1:])
            if (faulty := to_string(bad)) and (shifted := shifted_half_notes(hymn, bad)) is not None:
                report = run(given_for(string, settings, string=faulty))
                assert any(e.startswith("join: ") for c in report.phrases for e in c.errors)
                return
    raise AssertionError("no join fault could be made")


def test_motif_fault_fails():
    for seed in range(0, 60, 3):
        string, settings = make_hymn(seed)
        hymn = parse_hymn(string.text)
        truth = synthesise(string, settings).truth
        pairs = [m for m in motif_pairs(draw(hymn, truth.pitch_track, truth.syllable_times, truth.pulse_unit,
                                            truth.step_size)) if m.same_section]
        for pair in pairs:
            later = pair.phrases[1]
            phrase = hymn.phrases[later]
            for i, item in enumerate(phrase.items):
                if isinstance(item, Motif) and item.label == pair.label:
                    items = phrase.items[:i] + (replace(item, shift=item.shift + 1),) + phrase.items[i + 1:]
                    bad = replace(hymn, phrases=hymn.phrases[:later] + (replace(phrase, items=items),)
                                  + hymn.phrases[later + 1:])
                    if faulty := to_string(bad):
                        report = run(given_for(string, settings, string=faulty))
                        for index in pair.phrases:
                            assert any(e.startswith("motif: ") and str(pair.label) in e
                                       for e in report.phrases[index].errors), report.phrases[index]
                        return
    raise AssertionError("no motif fault could be made")


def near_steps_input(seed=184, ratio=1.045):
    """The seed's test hymn (two step sections) with its second section's step `ratio` times its first's. Under 5%
    apart (MERGE_LOG), the two sections are one offset unit per chain."""
    string, settings = make_hymn(seed)
    sections = list(settings.sections)
    sections[1] = sections[1].model_copy(update={"step_cents": sections[0].step_cents * ratio})
    return given_for(string, settings.model_copy(update={"sections": tuple(sections)}))


def phrase_side(rd, boundary_s):
    """Phrase index -> 0 when the middle of its notes is before the boundary, else 1."""
    mids = {}
    for n in rd.note_spans:
        mids.setdefault(n.phrase, []).append((n.start_s + n.end_s) / 2)
    return {p: int(np.mean(m) >= boundary_s) for p, m in mids.items()}


def test_motif_uses_in_two_input_sections_that_merged_are_compared():
    given = near_steps_input()
    steps = given.step_size.sections
    assert len(steps) == 2 and abs(np.log(steps[1].step_cents / steps[0].step_cents)) < config.MERGE_LOG
    rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    assert {n.section for n in rd.note_spans} == {0}  # merged: one offset unit per chain across both sections
    side = phrase_side(rd, steps[1].start_s)
    across = [m for m in motif_pairs(rd) if side[m.phrases[0]] != side[m.phrases[1]]]
    assert across, "the test needs a motif used on both sides of the step change"

    report = run(given)

    assert all(m.same_section for m in across)
    assert all(abs(m.d_steps) < config.MOTIF_STEPS for m in across), [m.d_steps for m in across]
    assert not any(e.startswith("motif: ") for c in report.phrases for e in c.errors), \
        [e for c in report.phrases for e in c.errors]
    assert failing(report) == set()
    assert not any("motif" in n for n in report.notes)  # no pair is left uncompared
    assert {n.input_section for n in rd.note_spans} == {0, 1}


def test_motif_pairs_across_step_sections_make_one_note():
    for seed in (2, 5, 8):
        given = the_input(seed)
        rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit,
                  given.step_size)
        across = sum(not m.same_section for m in motif_pairs(rd))
        if across > 1:
            break
    else:
        raise AssertionError("no hymn with motif pairs across step sections")

    report = run(given)

    motif_notes = [n for n in report.notes if "motif" in n]
    assert motif_notes == [f"{across} motif pairs span different step sections and were not compared"]
    assert report.notes[-1] == RESOLUTION
    assert not any("motif" in n for n in run(the_input(0)).notes)  # one step section: every pair is compared


FAST_MOTIF = ">1{* !v2 * * v *} .4"  # four beads in one half note, down two, then down one, then a pause


def late_motif_input(shift: int, two_sections: bool, written: int | None = None, late_half_notes: float = 0.3):
    """Motif 1, four fast beads, in p1 and a copy (shift `shift`) in p3, a chain of its own; each follows a long note
    in the same syllable. With `two_sections` p3 starts a second section of the same step, 104 cents (two input
    sections, merged into one), at another tempo. The copy is sung `late_half_notes` later than the even layout of its
    syllable draws it, as when the long note before it is held longer (held-out 2078: 0.29 half notes, beads of 0.25).
    The string judged gives the copy the shift `written` (default: as sung)."""

    def string_of(copy_shift: int) -> HymnString:
        copy = f"#1{copy_shift:+d}" if copy_shift else "#1"
        lines = (f"a:2 ^ #1[{FAST_MOTIF}] (a):2 v2 b:3 ^ c:2", "^ d:2 v e:3 ^ f:2",
                 f"g:2 v {copy}[{FAST_MOTIF}] (g):2 ^ h:3 v i:2")
        return HymnString(format_version=1, phrases=tuple(
            PhraseString(phrase_id=f"p{i + 1}", direction="ltr", notation=n) for i, n in enumerate(lines)))

    sections = (SynthSection(first_phrase=0, half_note_s=0.23, step_cents=104.0),)
    if two_sections:
        sections += (SynthSection(first_phrase=2, half_note_s=0.16, step_cents=104.0),)
    sung = string_of(shift)
    given = given_for(sung, SynthSettings(seed=1, sections=sections))
    rd = draw(parse_hymn(sung.text), given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    copy = next(m for m in rd.motif_spans if rd.note_spans[m.first_note].phrase == 2)
    hop = given.pitch_track.hop_s
    j0 = int(np.ceil(rd.note_spans[copy.first_note].start_s / hop))
    j1 = int(np.ceil(rd.note_spans[copy.end_note - 1].end_s / hop))
    k = int(round(late_half_notes * rd.unit_of_phrase[2] / hop))
    f0 = list(given.pitch_track.f0_hz)
    f0[j0:j1 + k] = f0[j0 - k:j1]  # the long note held k frames longer; the copy then eats into the pause after it
    track = given.pitch_track.model_copy(update={"f0_hz": tuple(f0)})
    return given.model_copy(update={"pitch_track": track, "string": string_of(shift if written is None else written)})


@pytest.mark.parametrize("shift, two_sections", [(0, False), (1, True)], ids=["same section", "shifted copy, next section"])
def test_a_fast_motif_sung_late_in_its_syllable_agrees_with_its_other_use(shift, two_sections):
    """Held-out 2078: motif 3's copy #3+1 in p11 was sung 0.29 half notes later than drawn, after a long note held 15%
    longer, and its beads last 0.25 half notes, so frame by frame most of its frames met a neighbouring bead's level:
    0.86-1.00 steps from its other uses, on a correct string. Neither the shift nor the step sections matter: an
    unshifted copy in the same section fails the same way. A copy sung that late is placed within the run rule's time
    tolerance, as a whole."""
    given = late_motif_input(shift, two_sections)
    rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    if two_sections:
        assert {n.input_section for n in rd.note_spans} == {0, 1} and {n.section for n in rd.note_spans} == {0}
    (pair,) = motif_pairs(rd)

    report = run(given)

    assert pair.same_section and abs(pair.d_steps) < config.MOTIF_STEPS / 4, pair
    assert failing(report) == set(), [c.errors for c in report.phrases]


@pytest.mark.parametrize("shift, two_sections", [(0, False), (1, True)], ids=["same section", "shifted copy, next section"])
@pytest.mark.parametrize("wrong", [-1, 1])
def test_a_fast_motif_sung_late_and_written_a_level_off_is_caught(shift, two_sections, wrong):
    """The same late copy written a level off either way is a `motif:` error in both phrases. Frame by frame, the
    lateness hid a copy written a level up (0.00-0.12 steps)."""
    report = run(late_motif_input(shift, two_sections, written=shift + wrong))

    for phrase in (0, 2):
        assert any(e.startswith("motif: motif 1 ") for e in report.phrases[phrase].errors), report.phrases[phrase]


def test_a_motif_use_the_tracker_misses_is_not_placed_through_its_neighbours_frames():
    """A use needs MIN_FRAMES voiced frames at its own place, as before the time tolerance: moved in time, an unvoiced
    use reached the voiced note before it and was placed by that note's frames (dev 404: one voiced frame of 42,
    placed 1.80 steps from its other uses on a correct string)."""
    given = late_motif_input(0, False, late_half_notes=0.0)
    hymn = parse_hymn(given.string.text)
    rd = draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    copy = next(m for m in rd.motif_spans if rd.note_spans[m.first_note].phrase == 2)
    hop = given.pitch_track.hop_s
    j0 = int(np.ceil(rd.note_spans[copy.first_note].start_s / hop))
    j1 = int(np.ceil(rd.note_spans[copy.end_note - 1].end_s / hop))
    f0 = list(given.pitch_track.f0_hz)
    f0[j0 + 1:j1] = [None] * (j1 - j0 - 1)  # the tracker hears only the copy's first frame
    missed = given.model_copy(update={"pitch_track": given.pitch_track.model_copy(update={"f0_hz": tuple(f0)})})

    rd = draw(hymn, missed.pitch_track, missed.syllable_times, missed.pulse_unit, missed.step_size)

    assert motif_pairs(rd) == []
    assert not any(e.startswith("motif: ") for c in run(missed).phrases for e in c.errors)


def test_wrong_pulse_is_a_note_not_a_failure():
    given = the_input(0)
    doubled = PulseUnit(source=given.pulse_unit.source, sections=tuple(
        s.model_copy(update={"half_note_s": s.half_note_s * 2}) for s in given.pulse_unit.sections))

    report = run(given.model_copy(update={"pulse_unit": doubled}))

    assert failing(report) == set()
    assert any(n.startswith("pulse unit suspect") for n in report.notes)
    assert RESOLUTION in report.notes


def test_wrong_step_is_a_caveat():
    given = the_input(0)
    wrong = StepSize(sections=tuple(s.model_copy(update={"step_cents": s.step_cents * 1.25})
                                    for s in given.step_size.sections))

    report = run(given.model_copy(update={"step_size": wrong}))

    assert all(abs(s.drift_cents) > 0.15 * s.estimated_cents for s in report.steps)
    assert all(any(c.startswith("step suspect") for c in check.caveats) for check in report.phrases)


def silenced(given, phrase):
    """The input with the track empty (unvoiced) during the phrase's notes."""
    hymn = parse_hymn(given.string.text)
    rd = draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    spans = [n for n in rd.note_spans if n.phrase == phrase]
    hop = given.pitch_track.hop_s
    f0 = [None if spans[0].start_s - hop <= j * hop <= spans[-1].end_s + hop else v
          for j, v in enumerate(given.pitch_track.f0_hz)]
    return given.model_copy(update={"pitch_track": given.pitch_track.model_copy(update={"f0_hz": tuple(f0)})})


def test_silent_phrase_passes_with_caveat():
    given = silenced(the_input(0), 2)

    report = run(given)

    check = report.phrases[2]
    assert check.passed and check.pitch_error_cents is None
    assert any(c.startswith("pitch not checked: no pitch") for c in check.caveats)
    assert failing(report) == set()


def test_short_track_raises():
    given = the_input(0)
    track = given.pitch_track
    half = len(track.f0_hz) // 2
    short = track.model_copy(update={"f0_hz": track.f0_hz[:half], "confidence": track.confidence[:half],
                                     "vibrato": ()})

    with pytest.raises(ContractError, match="shorter"):
        run(given.model_copy(update={"pitch_track": short}))


def test_one_phrase_hymn():
    string, settings = random_hymn(4, phrases=1).string, random_settings(4, 1)
    given = given_for(string, settings)

    report = run(given)
    stats = phrase_stats(draw(parse_hymn(string.text), given.pitch_track, given.syllable_times, given.pulse_unit,
                              given.step_size))

    assert len(report.phrases) == 1 and report.phrases[0].passed
    assert stats[0].join_steps is None
    assert not any(e.startswith("join: ") for e in report.phrases[0].errors)


def test_syllable_times_disagreeing_with_the_text_is_a_contract_error():
    given = the_input(0)
    times = given.syllable_times
    fewer = times.model_copy(update={"syllables": times.syllables[:-1]})

    with pytest.raises(ContractError, match=r"\d+ syllables"):
        run(given.model_copy(update={"syllable_times": fewer}))


def test_no_step_section_has_a_step_gives_a_caveat():
    given = the_input(0)
    none = StepSize(sections=tuple(s.model_copy(update={"step_cents": None, "confidence": 0.0})
                                   for s in given.step_size.sections))

    report = run(given.model_copy(update={"step_size": none}))

    assert failing(report) == set()
    assert all(any(c.startswith("pitch not checked: no step") for c in check.caveats) for check in report.phrases)
    assert all(s.estimated_cents is None for s in report.steps)


def test_pulse_mismatch_is_about_zero_for_the_true_pulse():
    string, settings = make_hymn(1)
    truth = synthesise(string, settings).truth
    hymn = parse_hymn(string.text)

    assert pulse_mismatch(hymn, truth.syllable_times, truth.pulse_unit) < 0.15
    doubled = PulseUnit(source=truth.pulse_unit.source, sections=tuple(
        s.model_copy(update={"half_note_s": s.half_note_s * 2}) for s in truth.pulse_unit.sections))
    assert pulse_mismatch(hymn, truth.syllable_times, doubled) == pytest.approx(np.log(2), abs=0.15)


def test_cli_json_round_trip(tmp_path):
    source, target = tmp_path / "in.json", tmp_path / "out.json"
    source.write_text(the_input(0).model_dump_json(), encoding="utf-8")

    done = subprocess.run([sys.executable, "-m", "hymnstring.nodes.round_trip_check", "--in", str(source),
                           "--out", str(target)], capture_output=True, text=True)

    assert done.returncode == 0, done.stderr
    report = RoundTripReport.model_validate(json.loads(target.read_text(encoding="utf-8")))
    assert len(report.phrases) == 6 and RESOLUTION in report.notes


UNCONFIRMED = "step not confirmed: the section could not be refitted"


def test_a_section_whose_refit_fails_puts_a_caveat_on_its_phrases(monkeypatch):
    from hymnstring.nodes.round_trip_check import steps as steps_module

    given = the_input(1)
    assert not any(UNCONFIRMED in c.caveats for c in run(given).phrases)

    monkeypatch.setattr(steps_module, "_slope", lambda *a, **k: None)
    report = run(given)

    assert all(s.drift_cents is None for s in report.steps)
    assert any(UNCONFIRMED in c.caveats for c in report.phrases)


def test_a_phrase_in_a_section_with_no_step_carries_a_borrowed_step_caveat():
    borrowed = "step borrowed from the neighbouring section"
    string, settings = make_hymn(1)
    truth = synthesise(string, settings).truth
    first, second = truth.step_size.sections[:2]
    none_second = StepSize(sections=(first, second.model_copy(update={"step_cents": None, "confidence": 0.0})))
    assert not any(borrowed in c.caveats for c in run(given_for(string, settings)).phrases)

    report = run(given_for(string, settings, step_size=none_second))

    assert any(borrowed in c.caveats for c in report.phrases)
    assert not any(borrowed in c.caveats for c in report.phrases[:1])


def test_two_uses_of_a_motif_paired_with_the_same_phrase_give_one_error_the_larger(monkeypatch):
    import hymnstring.nodes.round_trip_check as module
    from hymnstring.nodes.round_trip_check.compare import MotifPair

    pairs = [MotifPair(99, (0, 1), True, 0.5), MotifPair(99, (0, 1), True, -0.9)]
    monkeypatch.setattr(module, "motif_pairs", lambda rd: pairs)

    report = run(the_input(1))

    mine = [e for e in report.phrases[0].errors if e.startswith("motif: motif 99 ")]
    assert len(mine) == 1 and "0.90 steps" in mine[0]
    assert len([e for e in report.phrases[1].errors if e.startswith("motif: motif 99 ")]) == 1


def test_a_wrong_pulse_unit_can_fail_correct_phrases_and_the_note_says_so():
    from hymnstring.contracts.audio import PulseUnit

    given = the_input(1)
    wrong = PulseUnit(source=given.pulse_unit.source, sections=tuple(
        s.model_copy(update={"half_note_s": s.half_note_s * 2}) for s in given.pulse_unit.sections))
    notes = run(given.model_copy(update={"pulse_unit": wrong})).notes
    suspect = [n for n in notes if n.startswith("pulse unit suspect")]

    assert suspect and "does not depend" not in suspect[0] and "can fail correct phrases" in suspect[0]
    import hymnstring.nodes.round_trip_check as module

    assert "leaves the pitch check passing" not in module.__doc__

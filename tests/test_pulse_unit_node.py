import json
import subprocess
import sys

import pytest

from hymnstring.contracts import PulseInput, PulseUnit, Voice
from hymnstring.harness import ContractError
from hymnstring.nodes.pulse_unit import NODE, run

PATTERN = (1, 2, 1, 1, 2, 1, 2, 2, 1, 1)  # lengths in half notes


def built(units, per_section=40, verses=True):
    """Notes of the given lengths in each section, one syllable per note, a line per section."""
    notes, syllables, lines, t, index = [], [], [], 0.0, 0
    for verse, unit in enumerate(units):
        first = index
        for i in range(per_section):
            length = PATTERN[i % len(PATTERN)] * unit
            notes.append({"start_s": t, "syllable_index": index, "cause": "syllable_start", "confidence": 1.0})
            syllables.append({"start_s": t, "end_s": t + length, "syllable_index": index, "confidence": 1.0})
            t += length
            index += 1
        lines.append({"index": verse, "verse_index": verse if verses else 0, "text": "x",
                      "first_syllable": first, "last_syllable": index - 1, "repeat_of": None})
    return {
        "voice": {"path": "unused.wav", "sample_rate_hz": 16000, "duration_s": t + 1.0,
                  "backend": "bypass", "accompaniment_path": None},
        "text": {"fingerprint": "t", "tradition": "greco_bohairic", "lines": lines,
                 "syllables": [{"index": i, "text": "ⲁ", "word_index": i, "is_greek": False,
                                "implied_vowel": None} for i in range(index)]},
        "syllable_times": {"syllables": syllables, "catch_all": []},
        "note_starts": {"notes": notes, "breaths": []},
    }


def test_two_paces_in_two_verses_give_two_sections():
    got = run(PulseInput.model_validate(built((0.2, 0.4))))

    assert len(got.sections) == 2
    for section, unit in zip(got.sections, (0.2, 0.4)):
        assert section.half_note_s == pytest.approx(unit, rel=0.05)


def test_sections_tile_the_voice_and_validate():
    payload = built((0.2, 0.4))
    got = run(PulseInput.model_validate(payload))

    assert got.sections[0].start_s == 0.0
    assert got.sections[-1].end_s == payload["voice"]["duration_s"]
    for a, b in zip(got.sections, got.sections[1:]):
        assert a.end_s == b.start_s
    PulseUnit.model_validate(got.model_dump())


def test_source_is_note_durations():
    assert run(PulseInput.model_validate(built((0.3,)))).source == "note_durations"


def run_cli(payload, tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(payload))
    return subprocess.run([sys.executable, "-m", "hymnstring.nodes.pulse_unit", "--in", str(source)],
                          capture_output=True, text=True, encoding="utf-8")


def test_no_notes_exits_2_with_a_message(tmp_path):
    payload = built((0.3,))
    payload["note_starts"] = {"notes": [], "breaths": []}

    done = run_cli(payload, tmp_path)

    assert done.returncode == 2
    assert "pulse_unit: no notes to measure the pulse from" in done.stderr


def test_no_syllables_is_an_error():
    payload = built((0.3,))
    payload["syllable_times"] = {"syllables": [], "catch_all": []}
    with pytest.raises(ContractError, match="no notes to measure"):
        run(PulseInput.model_validate(payload))


def test_three_notes_give_one_section_with_no_confidence():
    payload = built((0.3,), per_section=3)

    got = run(PulseInput.model_validate(payload))

    assert len(got.sections) == 1
    assert got.sections[0].confidence == 0.0
    assert (got.sections[0].start_s, got.sections[0].end_s) == (0.0, payload["voice"]["duration_s"])


def test_node_is_named():
    assert NODE.name == "pulse_unit"


def from_durations(d, rests=()):
    """One verse of notes with these durations, a syllable per note and one line; the durations at the indices
    in `rests` are breaths instead of notes."""
    starts = [0.0]
    for x in d[:-1]:
        starts.append(starts[-1] + x)
    end = starts[-1] + d[-1]
    breaths = [(starts[i], starts[i] + d[i]) for i in rests]
    starts, d = [s for i, s in enumerate(starts) if i not in rests], [x for i, x in enumerate(d) if i not in rests]
    n = len(d)
    return {
        "voice": {"path": "unused.wav", "sample_rate_hz": 16000, "duration_s": end + 1.0,
                  "backend": "bypass", "accompaniment_path": None},
        "text": {"fingerprint": "t", "tradition": "greco_bohairic",
                 "lines": [{"index": 0, "verse_index": 0, "text": "x", "first_syllable": 0, "last_syllable": n - 1,
                            "repeat_of": None}],
                 "syllables": [{"index": i, "text": "ⲁ", "word_index": i, "is_greek": False,
                                "implied_vowel": None} for i in range(n)]},
        "syllable_times": {"syllables": [{"start_s": s, "end_s": s + x, "syllable_index": i, "confidence": 1.0}
                                         for i, (s, x) in enumerate(zip(starts, d))], "catch_all": []},
        "note_starts": {"notes": [{"start_s": s, "syllable_index": i, "cause": "syllable_start", "confidence": 1.0}
                                  for i, s in enumerate(starts)],
                        "breaths": [{"start_s": a, "end_s": b} for a, b in breaths]},
    }


@pytest.mark.parametrize("name", ["LONG_REST", "MERGED_NOTE", "SHORT_SPLITS", "SHORT_SPLITS_LATE",
                                  "SHORT_SPLITS_EARLY", "TRIPLET_RUN", "HALVES_RUN"])
def test_one_tempo_gives_one_section_at_the_true_unit(name):
    from tests import pulse_unit_cases as cases

    unit = cases.UNITS[name]
    got = run(PulseInput.model_validate(from_durations([x * unit for x in getattr(cases, name)])))

    assert [s.half_note_s / unit for s in got.sections] == [pytest.approx(1.0, abs=0.10)]


def _splits(ratio, n=40, wobble=0.10, unit=0.25, seeds=range(20)):
    """Of seeded verses, n notes at `unit` then n at unit x ratio, with no verse start and no long pause, the seeds
    that do not give two sections with both units within 10%."""
    import numpy as np

    from tests import pulse_unit_cases as cases

    missed = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        d = cases.verse(rng, unit, n, wobble) + cases.verse(rng, unit * ratio, n, wobble)
        got = run(PulseInput.model_validate(from_durations(d)))
        units = [s.half_note_s for s in got.sections]
        if not (len(units) == 2 and abs(units[0] / unit - 1) <= 0.10 and abs(units[1] / (unit * ratio) - 1) <= 0.10):
            missed.append(seed)
    return missed


def test_an_inner_change_of_x2_still_splits():
    """40 notes a side, 10% wobble. Before the pulse fix 1 of these 40 verses missed (x2, seed 10: its cut gains
    only 0.07 per note); the tail floor costs one more (x2, seed 4: 0.24 per note against INNER_GAIN_PER_NOTE)."""
    assert len(_splits(2.0)) + len(_splits(0.5)) <= 2, (_splits(2.0), _splits(0.5))


def test_an_inner_change_of_x1_5_still_splits():
    assert _splits(1.5) == [] and _splits(1 / 1.5) == []


@pytest.mark.parametrize("name", [
    "HELD_OUT_5053",
    "HELD_OUT_5083",
    pytest.param("HELD_OUT_5062", marks=pytest.mark.xfail(strict=True, reason=(
        "known limit: three spurious splits in a row (onset errors) still make an inner cut with 30 notes before it; "
        "the tail floor bounds each split's pull but not a cluster's"))),
])
def test_held_out_shapes_give_one_section(name):
    """The three held-out hymns (5000-5099) that kept an extra section in the first round. 5053 and 5083 have
    fewer than 2 x INNER_MIN_NOTES durations, so no inner cut is possible; that is no new held-out evidence."""
    from tests import pulse_unit_cases as cases

    unit = cases.UNITS[name]
    got = run(PulseInput.model_validate(from_durations([x * unit for x in getattr(cases, name)])))

    assert [s.half_note_s / unit for s in got.sections] == [pytest.approx(1.0, abs=0.10)]


_SECOND_HELD_OUT = "known limit, held-out 5100-5199 at the final code: "


@pytest.mark.parametrize("name, rests", [
    pytest.param("HELD_OUT_5115", "HELD_OUT_5115_REST", marks=pytest.mark.xfail(strict=True, reason=(
        _SECOND_HELD_OUT + "a long rest makes a candidate cut, and the 30 mostly fast notes after it fit at x0.51; "
        "cuts at long pauses and verse starts are not held to INNER_MIN_NOTES"))),
    ("HELD_OUT_5152", None),
])
def test_second_held_out_shapes_give_one_section(name, rests):
    """5152, a run of exactly 30 fast notes cut off at x0.50 by an inner cut (INNER_MIN_NOTES stops only shorter
    runs), was a known limit until the octave merge: the run's own durations favour twice its unit by 0.071 per note
    without the length prior, so the cut goes."""
    from tests import pulse_unit_cases as cases

    unit = cases.UNITS[name]
    got = run(PulseInput.model_validate(from_durations([x * unit for x in getattr(cases, name)],
                                                      rests=(getattr(cases, rests),) if rests else ())))

    assert [s.half_note_s / unit for s in got.sections] == [pytest.approx(1.0, abs=0.10)]


_OCTAVE_SPLIT = ("known limit: without the length prior the faster piece's durations fit its own unit better than "
                 "twice it (by 0.037 per note), so nothing in them speaks for one pace; a gate loose enough to merge "
                 "it would also merge a true x0.5 change whose notes all sit on both units' combs (seed 4 of the "
                 "inner changes: +0.0006 per note toward twice its unit)")


@pytest.mark.parametrize("name", [
    "SPLIT_5242",
    "SPLIT_5276",
    pytest.param("SPLIT_5232", marks=pytest.mark.xfail(strict=True, reason=_OCTAVE_SPLIT)),
])
def test_an_octave_split_of_one_pace_is_merged(name):
    """Interpreter hymns 5200-5299: an inner cut split one pace into pieces at x1 and x0.5. Where the faster piece's
    own durations favour twice its unit, the split rests on the length prior alone, and the pieces are merged."""
    from tests import pulse_unit_cases as cases

    unit = cases.UNITS[name]
    got = run(PulseInput.model_validate(from_durations([x * unit for x in getattr(cases, name)],
                                                      rests=getattr(cases, name + "_RESTS"))))

    assert [s.half_note_s / unit for s in got.sections] == [pytest.approx(1.0, abs=0.10)]


def test_a_true_change_of_x0_5_whose_notes_fit_both_units_still_splits():
    """Seed 4 of the x0.5 inner changes: the faster verse has no 1/4, 1/3 or 3 notes, so its durations fit twice its
    unit as well as its own (0.0006 per note apart, without the length prior), as a run of fast notes in one pace
    would. The octave merge must leave it: OCTAVE_EVIDENCE 0 would merge it."""
    assert _splits(0.5, seeds=[4]) == []  # `_splits` gives the seeds that miss the split: seed 4 does not

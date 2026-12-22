import pytest

from hymnstring.nodes.pulse_unit.evaluate import test_hymn as make_hymn
from hymnstring.nodes.round_trip_check.faults import KINDS, PITCH_KINDS, TEXT_KINDS, Planted, plant, size_half_notes, to_string
from hymnstring.nodes.round_trip_check.text import written_syllables
from hymnstring.notation import parse_hymn, write_hymn
from hymnstring.synth import random_hymn, true_values

HYMNS = [parse_hymn(random_hymn(seed).string.text) for seed in range(5)] + [
    parse_hymn(make_hymn(seed)[0].text) for seed in range(6)]


def test_every_kind_plants_valid_faults_that_change_the_string():
    planted = {kind: [] for kind in KINDS}
    for k, hymn in enumerate(HYMNS):
        for kind in KINDS:
            for fault in plant(hymn, kind, k, 5):
                planted[kind].append(fault)
                assert isinstance(fault, Planted) and fault.kind == kind
                assert to_string(fault.hymn) is not None  # the validator passes
                assert write_hymn(fault.hymn) != write_hymn(hymn)
                assert 0 <= fault.site < len(hymn.phrases)
    for kind in KINDS:
        assert planted[kind], f"no {kind} fault on any of the hymns"


def test_text_faults_change_the_syllables_and_pitch_faults_do_not():
    for hymn in HYMNS:
        for kind in KINDS:
            for fault in plant(hymn, kind, 1, 3):
                same = written_syllables(fault.hymn) == written_syllables(hymn)
                if kind in PITCH_KINDS and kind != "swap":
                    assert same
                if kind in TEXT_KINDS:
                    assert not same


def test_plant_is_repeatable_and_stops_at_count():
    hymn = HYMNS[6]
    first = plant(hymn, "step1", 3, 4)
    assert len(first) == 4 and [f.hymn for f in first] == [f.hymn for f in plant(hymn, "step1", 3, 4)]
    assert [f.hymn for f in plant(hymn, "step1", 4, 4)] != [f.hymn for f in first]
    assert plant(hymn, "step1", 3, 0) == []


def test_unknown_kind_is_an_error():
    with pytest.raises(ValueError, match="unknown fault kind"):
        plant(HYMNS[6], "nope", 0, 1)


def inputs_of(seed):
    string, settings = make_hymn(seed)
    truth = true_values(string, settings)
    return parse_hymn(string.text), truth.syllable_times, truth.pulse_unit, truth.step_size


def test_size_is_zero_for_the_true_string_and_for_a_motif_fault():
    hymn, times, pulse, step = inputs_of(4)
    assert size_half_notes(hymn, hymn, times, pulse, step) == 0.0
    fault = plant(hymn, "motif2", 0, 1)[0]
    assert size_half_notes(hymn, fault.hymn, times, pulse, step) == 0.0


def test_size_is_positive_for_a_step_fault_and_grows_with_what_it_moves():
    hymn, times, pulse, step = inputs_of(2)
    sizes = [size_half_notes(hymn, f.hymn, times, pulse, step) for f in plant(hymn, "step2", 0, 8)]
    assert all(s >= 0 for s in sizes) and max(sizes) > 2
    assert all(s == s for s in sizes)

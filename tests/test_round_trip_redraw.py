from itertools import groupby

import numpy as np
import pytest

from hymnstring.contracts import PitchTrack, StepSize
from hymnstring.contracts.audio import StepSection
from hymnstring.contracts.synth import SynthSection
from hymnstring.nodes.pulse_unit.evaluate import test_hymn as make_hymn
from hymnstring.nodes.round_trip_check.redraw import draw
from hymnstring.nodes.round_trip_check.steps import refit
from hymnstring.notation import parse_hymn, walk_chains
from hymnstring.notation.flatten import chain_offsets
from hymnstring.synth import random_hymn, random_settings, synthesise


def old_chain_offsets(walked):
    """The synthesiser's own function before it moved to `flatten`, kept here to compare with."""
    known, offsets = {}, {}
    for chain, phrases in groupby(walked, key=lambda w: w.chain):
        uses = [use for w in phrases for use in w.flat.motifs]
        offset = next((known[u.label] + u.shift - u.start_level for u in uses if u.label in known), 0)
        for use in uses:
            known.setdefault(use.label, offset + use.start_level - use.shift)
        offsets[chain] = offset
    return offsets


def sung(seed, steps=None, phrases=None):
    """The hymn, its parse and its true values. `steps` gives the step of each of two sections that start at phrase 0
    and at half the phrases."""
    string, settings = make_hymn(seed)
    if steps:
        n = phrases or 12
        string = random_hymn(seed, phrases=n).string
        settings = random_settings(seed, n).model_copy(update={"sections": (
            SynthSection(first_phrase=0, half_note_s=0.3, step_cents=steps[0]),
            SynthSection(first_phrase=n // 2, half_note_s=0.3, step_cents=steps[1]))})
    return parse_hymn(string.text), synthesise(string, settings).truth


def voiced_abs(rd, phrases=None):
    m = ~np.isnan(rd.residual)
    if phrases is not None:
        m &= np.isin(rd.phrase, phrases)
    return np.abs(rd.residual[m])


def draw_truth(hymn, truth, may_snap=(), **replace):
    parts = dict(track=truth.pitch_track, syllable_times=truth.syllable_times, pulse=truth.pulse_unit,
                 step=truth.step_size) | replace
    return draw(hymn, parts["track"], parts["syllable_times"], parts["pulse"], parts["step"], may_snap)


def with_steps(truth, bounds_and_steps):
    """A step size with these (start, end, step) sections."""
    return StepSize(sections=tuple(StepSection(start_s=a, end_s=b, step_cents=s, confidence=1.0)
                                   for a, b, s in bounds_and_steps))


def chain_crossing(boundary, phrases=12):
    """A seed whose hymn has one chain through phrases boundary - 1 and boundary."""
    for seed in range(200):
        walked = list(walk_chains(parse_hymn(random_hymn(seed, phrases=phrases).string.text)))
        if walked[boundary - 1].chain == walked[boundary].chain:
            return seed
    raise AssertionError("no seed has such a chain")


def test_chain_offsets_moved_unchanged():
    for seed in range(10):
        walked = list(walk_chains(parse_hymn(random_hymn(seed).string.text)))
        assert chain_offsets(walked) == old_chain_offsets(walked)


def test_correct_string_redraws_close():
    for seed in (0, 1, 2):
        hymn, truth = sung(seed)
        rd = draw_truth(hymn, truth)
        step = min(s.step_cents for s in truth.step_size.sections)
        assert len(voiced_abs(rd)) > 100
        assert np.median(voiced_abs(rd)) < 0.1 * step
        assert all(s is not None for s in rd.step_of_phrase)


def test_layout_follows_syllable_times():
    hymn, truth = sung(1)
    rd = draw_truth(hymn, truth)
    times = truth.syllable_times.syllables
    for k, span in enumerate(times):
        notes = [n for n in rd.note_spans if n.syllable == k]
        assert notes[0].start_s == pytest.approx(span.start_s)
        ratio = [(n.end_s - n.start_s) / (n.length * rd.unit_of_phrase[n.phrase]) for n in notes]
        assert ratio == pytest.approx([ratio[0]] * len(ratio), rel=1e-6)
    # the first syllable of a phrase after a pulse change uses that phrase's unit
    assert len(set(rd.unit_of_phrase)) > 1


def test_offset_per_chain_within_section():
    hymn, truth = sung(0)
    walked = list(walk_chains(hymn))
    assert len({w.chain for w in walked}) > 1
    rd = draw_truth(hymn, truth)
    chains = {n.chain: n.unit for n in rd.note_spans}
    assert len(set(chains.values())) == len(chains)
    # lift each chain of the measured pitch by a different amount: each still fits
    shifted = list(truth.pitch_track.f0_hz)
    amounts = {c: a for c, a in zip(sorted(chains), (700, -330, 120, 40, -90, 15))}
    for n in rd.note_spans:
        a = amounts[n.chain]
        for j in range(int(n.start_s / truth.pitch_track.hop_s), min(int(n.end_s / truth.pitch_track.hop_s) + 1,
                                                                    len(shifted))):
            if shifted[j] is not None and rd.phrase[j] == n.phrase:
                shifted[j] = truth.pitch_track.f0_hz[j] * 2 ** (a / 1200)
    track = truth.pitch_track.model_copy(update={"f0_hz": tuple(shifted)})
    rd2 = draw_truth(hymn, truth, track=track)
    assert np.median(voiced_abs(rd2)) < 0.1 * truth.step_size.sections[0].step_cents
    for c in chains:
        m = np.isin(rd2.unit, [chains[c]])
        assert np.median(np.abs(rd2.residual[m & ~np.isnan(rd2.residual)])) < 0.1 * 80


def test_step_change_not_carried_across_sections():
    seed = chain_crossing(6)
    hymn, truth = sung(seed, steps=(100.0, 180.0))
    rd = draw_truth(hymn, truth)
    after = voiced_abs(rd, range(6, 12))
    before = voiced_abs(rd, range(0, 6))
    assert np.median(after) < 10 and np.median(before) < 10
    cross = [n for n in rd.note_spans if n.phrase in (5, 6)]
    assert len({n.unit for n in cross if n.chain == cross[0].chain}) == 2 or len({n.chain for n in cross}) > 1


def first_good_phrase(rd, after):
    """The first phrase from `after` that a wrong step can be told from the right one: several levels, none holding
    most of its time."""
    for p in range(after, len(rd.step_of_phrase)):
        notes = [n for n in rd.note_spans if n.phrase == p]
        time = {}
        for n in notes:
            time[n.level] = time.get(n.level, 0.0) + n.end_s - n.start_s
        if len(notes) >= 6 and len(time) >= 3 and max(time.values()) < 0.4 * sum(time.values()):
            return p
    raise AssertionError("no phrase can be told apart")


def test_snap_to_neighbour_section():
    hymn, truth = sung(5, steps=(100.0, 180.0))
    rd = draw_truth(hymn, truth)
    p = first_good_phrase(rd, 6)
    assert not rd.snapped[p]
    ends = [n.end_s for n in rd.note_spans if n.phrase == p]
    late = with_steps(truth, [(0.0, max(ends) + 0.001, 100.0), (max(ends) + 0.001, truth.step_size.sections[-1].end_s,
                                                                180.0)])
    assert not draw_truth(hymn, truth, step=late).snapped[p]  # draw() snaps nothing unless told which phrases may
    rd2 = draw_truth(hymn, truth, may_snap=None, step=late)  # this test is of the snap itself: any phrase may
    assert rd2.snapped[p]
    assert rd2.step_of_phrase[p] == pytest.approx(180.0)
    assert np.median(voiced_abs(rd2, [p])) < 10


def test_sections_within_5_percent_merge():
    hymn, truth = sung(1, steps=(150.0, 155.0))
    rd = draw_truth(hymn, truth)
    assert rd.step_of_phrase == pytest.approx((150.0,) * 6 + (155.0,) * 6)  # each drawn at its own step
    assert len({n.unit for n in rd.note_spans}) == len({n.chain for n in rd.note_spans})  # one offset unit per chain
    far = draw_truth(hymn, truth, step=with_steps(truth, [(s.start_s, s.end_s, v) for s, v in
                                                          zip(truth.step_size.sections, (150.0, 190.0))]))
    assert len({n.unit for n in far.note_spans}) > len({n.chain for n in far.note_spans})


def test_octave_jump_folded():
    hymn, truth = sung(0)
    f0 = list(truth.pitch_track.f0_hz)
    jumped = [j for j in range(len(f0)) if f0[j] is not None][200:210]
    for j in jumped:
        f0[j] *= 2
    rd = draw_truth(hymn, truth, track=truth.pitch_track.model_copy(update={"f0_hz": tuple(f0)}))
    got = [abs(rd.residual[j]) for j in jumped if not np.isnan(rd.residual[j])]
    assert got and max(got) < 0.1 * truth.step_size.sections[0].step_cents


def test_step_none_takes_neighbour():
    hymn, truth = sung(1)
    first, second = truth.step_size.sections[:2]
    none_second = StepSize(sections=(first, second.model_copy(update={"step_cents": None, "confidence": 0.0})))
    rd = draw_truth(hymn, truth, step=none_second)
    assert set(rd.step_of_phrase) == {first.step_cents}
    checks = refit(rd, none_second)
    assert checks[1].estimated_cents is None and checks[1].drift_cents is None
    assert checks[0].estimated_cents == first.step_cents
    # no neighbour: nothing is compared
    alone = StepSize(sections=(first.model_copy(update={"step_cents": None, "confidence": 0.0}),))
    rd = draw_truth(hymn, truth, step=alone)
    assert set(rd.step_of_phrase) == {None}
    assert np.isnan(rd.residual).all()
    assert [(c.estimated_cents, c.drift_cents) for c in refit(rd, alone)] == [(None, None)]


def test_refit_drift():
    for seed in (1, 2):
        hymn, truth = sung(seed)
        rd = draw_truth(hymn, truth)
        checks = refit(rd, truth.step_size)
        assert len(checks) == len(truth.step_size.sections)
        for c in checks:
            assert c.drift_cents is not None and abs(c.drift_cents) < 0.05 * c.estimated_cents
        big = StepSize(sections=tuple(s.model_copy(update={"step_cents": s.step_cents * 1.25})
                                      for s in truth.step_size.sections))
        for c in refit(draw_truth(hymn, truth, step=big), big):
            assert abs(c.drift_cents) / c.estimated_cents > 0.15


def test_a_refit_that_collapses_leaves_the_drift_none_and_is_reported():
    from hymnstring.nodes.round_trip_check import steps as steps_module

    x, w, g = np.array([0.0, 1.0, 2.0, 3.0]), np.ones(4), np.zeros(4, int)
    assert steps_module._slope(x, np.array([0.0, 100.0, 0.0, 100.0]), w, g) is None  # first pass 20 c, then none kept

    hymn, truth = sung(1)
    rd = draw_truth(hymn, truth)
    assert not any(steps_module.unconfirmed(rd, truth.step_size))
    original = steps_module._slope
    steps_module._slope = lambda *a, **k: None
    try:
        checks, failed = steps_module.refit_with_failures(rd, truth.step_size)
    finally:
        steps_module._slope = original
    assert all(c.drift_cents is None for c in checks) and all(failed)

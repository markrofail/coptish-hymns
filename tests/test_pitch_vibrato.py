import numpy as np
import pytest
from numpy.lib.stride_tricks import sliding_window_view

from hymnstring.contracts.audio import PitchTrack, Vibrato
from hymnstring.nodes.pitch_contour import vibrato
from hymnstring.nodes.pitch_contour.vibrato import VibratoScore, find_vibrato, score_vibrato

HOP = 0.01
BASE_HZ = 150.0


def span(start, end, rate=5.0, width=100.0):
    return Vibrato(start_s=start, end_s=end, rate_hz=rate, width_cents=width)


def hz(cents):
    """Cents above BASE_HZ to Hz, keeping NaN as silence."""
    return BASE_HZ * 2 ** (np.asarray(cents, dtype=float) / 1200)


def frames(seconds):
    return round(seconds / HOP)


def steady(seconds, cents=0.0):
    return np.full(frames(seconds), cents)


def sine(seconds, rate, width, cents=0.0):
    t = np.arange(frames(seconds)) * HOP
    return cents + width / 2 * np.sin(2 * np.pi * rate * t)


def silence(seconds):
    return np.full(frames(seconds), np.nan)


def covered(found, start, end):
    """The share of [start, end) that the found spans cover."""
    inside = sum(max(0.0, min(end, v.end_s) - max(start, v.start_s)) for v in found)
    return inside / (end - start)


# -- scoring, on hand-built spans


def test_found_at_exactly_half_covered():
    score = score_vibrato((span(0.0, 1.0),), (span(0.0, 0.5),))
    assert score == VibratoScore(planted=1, measurable=1, found=1, reported=1, false_alarms=0)
    assert score.recall == 1.0 and score.false_alarm_rate == 0.0


def test_not_found_under_half_covered():
    score = score_vibrato((span(0.0, 1.0),), (span(0.0, 0.25), span(0.5, 0.74)))
    assert score.found == 0 and score.recall == 0.0


def test_a_span_too_short_to_measure_is_neither_required_nor_a_false_alarm():
    short = span(0.0, 0.3, rate=5.0)  # two cycles at 5 Hz take 0.4 s
    missed = score_vibrato((short,), ())
    assert missed == VibratoScore(planted=1, measurable=0, found=0, reported=0, false_alarms=0)
    reported = score_vibrato((short,), (span(0.0, 0.3),))
    assert reported == VibratoScore(planted=1, measurable=0, found=0, reported=1, false_alarms=0)


def test_exactly_two_cycles_is_measurable():
    assert score_vibrato((span(0.0, 0.4, rate=5.0),), ()).measurable == 1


def test_two_adjacent_planted_spans_are_found_by_one_reported_span():
    score = score_vibrato((span(0.0, 1.0), span(1.0, 2.0)), (span(0.2, 1.8),))
    assert score == VibratoScore(planted=2, measurable=2, found=2, reported=1, false_alarms=0)


def test_a_reported_span_40_percent_inside_planted_vibrato_is_a_false_alarm():
    score = score_vibrato((span(0.0, 1.0),), (span(0.6, 1.6),))
    assert score == VibratoScore(planted=1, measurable=1, found=0, reported=1, false_alarms=1)
    assert score.false_alarm_rate == 1.0


def test_false_alarms_count_against_all_planted_spans_measurable_or_not():
    planted = (span(0.0, 0.3), span(0.3, 1.0))  # the first is too short to measure
    score = score_vibrato(planted, (span(0.0, 0.5),))
    assert score.false_alarms == 0


def test_rates_with_nothing_to_find_or_nothing_reported():
    score = score_vibrato((), ())
    assert score.recall == 1.0 and score.false_alarm_rate == 0.0


# -- finding, on hand-made tracks


@pytest.mark.parametrize("jitter", [0.0, 3.0])
def test_steady_pitch_has_no_vibrato(jitter):
    cents = steady(2.0) + np.random.default_rng(0).normal(0, jitter, frames(2.0))
    assert find_vibrato(hz(cents), HOP) == ()


def test_a_held_note_with_vibrato():
    found = find_vibrato(hz(sine(2.0, 5.5, 100.0)), HOP)
    assert len(found) == 1
    assert covered(found, 0.0, 2.0) >= 0.9
    assert found[0].rate_hz == pytest.approx(5.5, abs=0.3)
    assert found[0].width_cents == pytest.approx(100.0, rel=0.15)


@pytest.mark.parametrize("rate, width", [(4.5, 60.0), (6.5, 140.0)])
def test_vibrato_at_the_ends_of_the_range(rate, width):
    found = find_vibrato(hz(sine(2.0, rate, width)), HOP)
    assert len(found) == 1
    assert covered(found, 0.0, 2.0) >= 0.9
    assert found[0].rate_hz == pytest.approx(rate, abs=0.3)
    assert found[0].width_cents == pytest.approx(width, rel=0.15)


def test_vibrato_between_steady_notes_stays_mostly_inside_them():
    cents = np.concatenate([steady(0.6, 200.0), sine(1.0, 5.5, 100.0), steady(0.6, 0.0)])
    found = find_vibrato(hz(cents), HOP)
    assert score_vibrato((span(0.6, 1.6, rate=5.5),), found).found == 1
    assert score_vibrato((span(0.6, 1.6, rate=5.5),), found).false_alarms == 0


def quick_notes(seconds, note_s, apart, slide_s):
    """Notes `note_s` long that alternate between 0 and `apart` cents, each sliding into the next over
    its last `slide_s`, as the synthesiser sings them."""
    t = np.arange(frames(seconds)) * HOP
    index = np.floor(t / note_s + 1e-9)
    level = np.where(index % 2 == 0, 0.0, apart)
    toward = np.where(index % 2 == 0, apart, -apart)
    along = np.clip((t - (index + 1) * note_s + slide_s) / slide_s, 0.0, 1.0)
    return level + toward * along


def test_quick_alternating_notes_are_not_vibrato():
    assert find_vibrato(hz(quick_notes(2.0, 0.1, 150.0, 0.04)), HOP) == ()


def test_quick_alternating_notes_with_abrupt_steps_are_not_vibrato():
    assert find_vibrato(hz(quick_notes(2.0, 0.1, 150.0, 0.01)), HOP) == ()


def staircase(seconds, note_s, apart, slide_s):
    """Notes `note_s` long, each `apart` cents above the one before, sliding up over its last `slide_s`."""
    t = np.arange(frames(seconds)) * HOP
    index = np.floor(t / note_s + 1e-9)
    along = np.clip((t - (index + 1) * note_s + slide_s) / slide_s, 0.0, 1.0)
    return apart * (index + along)


@pytest.mark.parametrize("note_s, apart, slide_s", [(0.17, 180.0, 0.08), (0.14, 240.0, 0.07)])
def test_quick_notes_climbing_step_by_step_are_not_vibrato(note_s, apart, slide_s, monkeypatch):
    cents = staircase(1.2, note_s, apart, slide_s)
    assert find_vibrato(hz(cents), HOP) == ()
    assert find_vibrato(hz(cents[::-1]), HOP) == ()  # and falling
    # without its line, a staircase is a sawtooth at the note rate: only the balance test stops it
    monkeypatch.setattr(vibrato, "MIN_BALANCE", 0.0)
    assert find_vibrato(hz(cents), HOP) != ()


def test_vibrato_on_a_slow_drift_is_still_found():
    cents = sine(2.0, 5.5, 100.0) + np.linspace(0.0, 150.0, frames(2.0))
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 1 and covered(found, 0.0, 2.0) >= 0.9


def test_a_glide_is_not_vibrato():
    glide = np.linspace(0.0, 300.0, frames(0.5), endpoint=False)
    cents = np.concatenate([steady(0.75, 0.0), glide, steady(0.75, 300.0)])
    assert find_vibrato(hz(cents), HOP) == ()


def test_a_silence_splits_a_vibrato():
    cents = sine(2.0, 5.5, 100.0)
    cents[frames(0.9) : frames(1.1)] = np.nan
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 2
    assert found[0].end_s <= 0.9 and found[1].start_s >= 1.1
    assert covered(found[:1], 0.0, 0.9) >= 0.9 and covered(found[1:], 1.1, 2.0) >= 0.9


@pytest.mark.parametrize("short_pass, gap_s", [(False, 0.2), (True, 0.15)])
def test_a_half_too_short_after_a_silence_gives_no_span(short_pass, gap_s, monkeypatch):
    # before the silence: 0.2 s is under two cycles, the long pass's least; 0.15 s under one, the short pass's
    monkeypatch.setattr(vibrato, "SHORT_PASS", short_pass)
    cents = sine(1.4, 5.5, 100.0)
    cents[frames(gap_s) : frames(gap_s + 0.2)] = np.nan
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 1
    assert found[0].start_s >= gap_s + 0.2
    assert covered(found, gap_s + 0.2, 1.4) >= 0.9


def test_a_piece_of_one_to_two_cycles_beside_a_silence_is_found():
    cents = sine(1.4, 5.5, 100.0)
    cents[frames(0.2) : frames(0.4)] = np.nan  # 0.2 s before it: 1.1 cycles
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 2
    assert found[0].end_s <= 0.2 and covered(found[:1], 0.0, 0.2) >= 0.5
    assert found[1].start_s >= 0.4 and covered(found[1:], 0.4, 1.4) >= 0.9


def test_a_gap_of_three_frames_is_bridged():
    cents = sine(2.0, 5.5, 100.0)
    cents[100:103] = np.nan
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 1 and covered(found, 0.0, 2.0) >= 0.9


@pytest.mark.parametrize("f0", [np.array([]), np.full(300, np.nan), hz(steady(0.2))])
def test_nothing_or_too_little_to_measure(f0):
    assert find_vibrato(f0, HOP) == ()


@pytest.mark.parametrize("silent", [1, 5])
def test_silence_at_the_very_first_and_last_frames(silent):
    cents = sine(2.0, 5.5, 100.0)
    cents[:silent] = cents[-silent:] = np.nan
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 1 and covered(found, 0.05, 1.95) >= 0.9


@pytest.mark.parametrize("bad", [0.0, -150.0, np.inf, -np.inf])
def test_zero_negative_or_infinite_f0_is_silence(bad):
    f0 = hz(sine(2.0, 5.5, 100.0))
    f0[0] = f0[-1] = bad
    f0[frames(0.9) : frames(1.1)] = bad
    found = find_vibrato(f0, HOP)
    assert len(found) == 2 and found[0].end_s <= 0.9 and found[1].start_s >= 1.1
    assert found == find_vibrato(np.where(f0 == bad, np.nan, f0), HOP)  # just as NaN would be


@pytest.mark.parametrize("hop", [0.001, 0.02, vibrato.MAX_HOP_S])
def test_any_hop_up_to_two_frames_per_cycle_at_9_hz(hop):
    t = np.arange(round(3.0 / hop)) * hop
    found = find_vibrato(hz(50 * np.sin(2 * np.pi * 5.5 * t)), hop)
    assert len(found) == 1 and covered(found, 0.0, 3.0) >= 0.9
    assert found[0].rate_hz == pytest.approx(5.5, abs=0.4)


@pytest.mark.parametrize("hop", [0.06, 0.1, 0.0, -0.01, float("nan"), float("inf")])
def test_a_hop_too_coarse_for_9_hz_or_not_positive_is_refused(hop):
    with pytest.raises(ValueError, match=r"hop_s must be over 0 and at most 0\.0556 s"):
        find_vibrato(np.full(100, BASE_HZ), hop)


def test_a_rate_refined_past_3_hz_is_clipped_to_it():
    # a 2.8 Hz swing: from its peak, the curve that sets the rate climbs to the lag just past 3 Hz
    windows = sliding_window_view(sine(2.0, 2.8, 100.0), round(vibrato.WINDOW_S / HOP))
    rate = vibrato._features(windows, HOP)[0]
    assert (rate == vibrato.LOWEST_HZ).any()
    assert ((rate >= vibrato.LOWEST_HZ) & (rate <= vibrato.HIGHEST_HZ)).all()


@pytest.mark.parametrize("rate", [2.5, 3.1, 4.5, 8.6, 9.5, 12.0])
def test_reported_rates_stay_within_3_to_9_hz(rate):
    for found in find_vibrato(hz(sine(2.0, rate, 100.0)), HOP):
        assert vibrato.LOWEST_HZ <= found.rate_hz <= vibrato.HIGHEST_HZ


def test_spans_are_in_time_order_and_do_not_overlap():
    cents = np.concatenate(
        [sine(1.0, 5.0, 80.0), steady(0.5, 300.0), silence(0.3), sine(1.0, 6.0, 120.0), steady(0.5)]
    )
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 2
    assert all(isinstance(v, Vibrato) for v in found)
    assert found[0].end_s <= found[1].start_s


# -- the short pass: vibratos of one to two cycles


def short_note(seconds, rate, before=200.0, width=100.0):
    """A vibrato note `seconds` long between two held notes, the first `before` cents above it."""
    return np.concatenate([steady(0.5, before), sine(seconds, rate, width), steady(0.5)])


@pytest.mark.parametrize("seconds, rate, before", [(0.3, 5.0, 200.0), (0.22, 5.5, 0.0)])
def test_a_vibrato_of_one_to_two_cycles_between_notes_is_found(seconds, rate, before):
    found = find_vibrato(hz(short_note(seconds, rate, before)), HOP)
    planted = span(0.5, 0.5 + seconds, rate=rate)
    assert covered(found, 0.5, 0.5 + seconds) >= 0.5
    assert score_vibrato((planted,), found).false_alarms == 0
    assert len(found) == 1
    assert found[0].rate_hz == pytest.approx(rate, abs=0.3)
    assert found[0].width_cents == pytest.approx(100.0, rel=0.15)


def test_the_short_pass_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(vibrato, "SHORT_PASS", False)
    assert find_vibrato(hz(short_note(0.3, 5.0)), HOP) == ()


@pytest.mark.parametrize("cents, spans", [
    (lambda: np.concatenate([steady(0.6, 200.0), sine(1.0, 5.5, 100.0), steady(0.6)]),
     [(0.6, 1.71, 5.5379, 94.7254)]),
    (lambda: np.concatenate([short_note(0.3, 5.0), sine(1.0, 6.0, 120.0), steady(0.5, 300.0)]),
     [(1.22, 2.29, 6.0609, 115.9925)]),
    (lambda: np.concatenate([sine(0.8, 6.5, 80.0), silence(0.1), sine(1.2, 4.8, 140.0, cents=300.0)]),
     [(0.0, 0.8, 6.5517, 78.6283), (0.9, 2.1, 4.7655, 134.4709)]),
    (lambda: steady(2.0) + np.random.default_rng(0).normal(0, 25.0, frames(2.0)), []),
])
def test_with_the_short_pass_off_the_spans_are_the_long_pass_alone(cents, spans, monkeypatch):
    """With SHORT_PASS off, find_vibrato gives exactly what it gave before the short pass existed: these spans are
    the detector's at 3d33ce8^ (checked equal there), pinned so an edit to the shared helpers can't move them."""
    monkeypatch.setattr(vibrato, "SHORT_PASS", False)
    found = find_vibrato(hz(cents()), HOP)
    assert len(found) == len(spans)
    assert [x for v in found for x in (v.start_s, v.end_s)] == pytest.approx([x for a, b, _, _ in spans for x in (a, b)],
                                                                             abs=1e-9)
    assert [x for v in found for x in (v.rate_hz, v.width_cents)] == pytest.approx(
        [x for _, _, r, w in spans for x in (r, w)], abs=1e-4)


def test_a_short_candidate_partly_over_a_long_span_is_dropped_whole(monkeypatch):
    """The short pass only adds where the long pass found nothing: a short candidate that overlaps a long span at
    all is dropped, not trimmed, and one clear of it is kept."""
    cents = np.concatenate([steady(0.6, 200.0), sine(1.0, 5.5, 100.0), steady(0.6)])
    monkeypatch.setattr(vibrato, "SHORT_PASS", False)
    (long,) = find_vibrato(hz(cents), HOP)
    partly = Vibrato(start_s=long.end_s - 0.05, end_s=long.end_s + 0.15, rate_hz=6.0, width_cents=90.0)
    clear = Vibrato(start_s=long.end_s + 0.2, end_s=long.end_s + 0.4, rate_hz=6.0, width_cents=90.0)
    monkeypatch.setattr(vibrato, "_short_vibratos_in", lambda run, offset, hop_s: [partly, clear])
    monkeypatch.setattr(vibrato, "SHORT_PASS", True)
    assert find_vibrato(hz(cents), HOP) == (long, clear)


def test_under_one_cycle_is_not_vibrato():
    assert find_vibrato(hz(short_note(0.13, 5.5)), HOP) == ()


def turn(seconds, height):
    """Up to `height` cents and back over `seconds`, smoothly: one cycle of a cosine from its trough."""
    t = np.arange(frames(seconds)) * HOP
    return height * (1 - np.cos(2 * np.pi * t / seconds)) / 2


def test_a_quick_turn_wider_than_a_vibrato_is_not_one(monkeypatch):
    cents = np.concatenate([steady(0.5), turn(0.18, 200.0), steady(0.5)])
    assert find_vibrato(hz(cents), HOP) == ()
    monkeypatch.setattr(vibrato, "SHORT_MAX_WIDTH", 300.0)  # one cycle of it is a sine: only the width stops it
    assert find_vibrato(hz(cents), HOP) != ()


def test_a_short_wobble_that_is_not_a_clean_sine_is_left_alone(monkeypatch):
    t = np.arange(frames(0.3)) * HOP
    wobble = 50 * (np.sin(2 * np.pi * 5.0 * t) + 0.1 * np.sin(2 * np.pi * 15.0 * t))
    cents = np.concatenate([steady(0.5, 200.0), wobble, steady(0.5)])
    assert find_vibrato(hz(cents), HOP) == ()
    monkeypatch.setattr(vibrato, "SHORT_FIT", 0.97)
    assert find_vibrato(hz(cents), HOP) != ()


@pytest.mark.parametrize("sd", [25.0, 40.0])
def test_a_rough_pitch_is_not_vibrato(sd):
    cents = steady(2.0) + np.random.default_rng(0).normal(0, sd, frames(2.0))
    assert find_vibrato(hz(cents), HOP) == ()


@pytest.mark.parametrize(
    "cents",
    [sine(2.0, 5.5, 100.0), np.concatenate([steady(0.6, 200.0), sine(1.0, 5.5, 100.0), steady(0.6, 0.0)])],
)
def test_the_short_pass_adds_nothing_where_the_long_one_found_a_vibrato(cents, monkeypatch):
    both = find_vibrato(hz(cents), HOP)
    monkeypatch.setattr(vibrato, "SHORT_PASS", False)
    assert both == find_vibrato(hz(cents), HOP)


def test_short_and_long_vibratos_together_are_in_time_order_and_valid():
    cents = np.concatenate([short_note(0.3, 5.0), sine(1.0, 6.0, 120.0), steady(0.5, 300.0)])
    found = find_vibrato(hz(cents), HOP)
    assert len(found) == 2
    assert found[0].end_s <= 0.9 and found[1].start_s >= 1.2
    PitchTrack(hop_s=HOP, f0_hz=tuple(hz(cents)), confidence=(1.0,) * len(cents), vibrato=found)


def test_a_hop_too_coarse_for_the_short_window_skips_the_short_pass(monkeypatch):
    hop = 0.03  # 0.18 s is 6 frames, too few to fit a line and a sine
    t = np.arange(round(1.5 / hop)) * hop
    f0 = hz(np.where((t >= 0.5) & (t < 0.8), 50 * np.sin(2 * np.pi * 5.0 * (t - 0.5)), 0.0))
    found = find_vibrato(f0, hop)
    monkeypatch.setattr(vibrato, "SHORT_PASS", False)
    assert found == find_vibrato(f0, hop)

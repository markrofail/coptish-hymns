import json
import time
from pathlib import Path

import numpy as np
import pytest
from onset_helpers import sung

from hymnstring.contracts import NoteStarts, PitchTrack, SyllableTimes
from hymnstring.contracts.audio import NoteStart, SyllableTime, Vibrato
from hymnstring.contracts.base import TimeSpan
from hymnstring.nodes.note_onsets import config
from hymnstring.nodes.note_onsets.config import RATE_HZ
from hymnstring.nodes.note_onsets.detect import _has_cue, note_starts
from hymnstring.nodes.note_onsets.evaluate import score_breaths
from hymnstring.nodes.note_onsets.features import band_energy_db, cents, steady
from hymnstring.slice_b.hymns import aligner_like
from hymnstring.synth import random_hymn, random_settings, synthesise

HOP = 0.01
HARD = Path(__file__).parent / "fixtures" / "note_onsets_hard"  # the node before the soft syllable start


def _track(f0, hop=HOP, vibrato=()):
    f0 = tuple(None if f is None else float(f) for f in f0)
    return PitchTrack(hop_s=hop, f0_hz=f0, confidence=tuple(0.0 if f is None else 1.0 for f in f0),
                      vibrato=tuple(vibrato))


def _syllables(*spans, catch_all=(), confidence=1.0):
    return SyllableTimes(
        syllables=tuple(SyllableTime(start_s=a, end_s=b, syllable_index=i, confidence=confidence)
                        for i, (a, b) in enumerate(spans)),
        catch_all=tuple(TimeSpan(start_s=a, end_s=b) for a, b in catch_all),
    )


def _energy(samples, track):
    return band_energy_db(samples, len(track.f0_hz), track.hop_s)


def _detect(text, **settings):
    samples, truth = sung(text, **settings)
    track = truth.pitch_track
    return note_starts(track, _energy(samples, track), truth.syllable_times)


def _inside(notes):
    return [(n.cause, n.start_s) for n in notes.notes if n.cause != "syllable_start"]


def _sine(hz, amplitude, seconds=1.0):
    return amplitude * np.sin(2 * np.pi * hz * np.arange(round(seconds * RATE_HZ)) / RATE_HZ)


# -- features


def test_cents_from_10_hz():
    out = cents([10.0, 20.0, None])
    assert out[:2] == pytest.approx([0.0, 1200.0])
    assert np.isnan(out[2])


def test_steady_averages_out_a_vibrato():
    t = np.arange(200) * HOP
    raw = 3000 + 50 * np.sin(2 * np.pi * 5.5 * t)  # 100 cents peak to peak
    span = Vibrato(start_s=0.0, end_s=2.0, rate_hz=5.5, width_cents=100.0)
    middle = steady(raw, [span], HOP)[50:150]
    assert np.max(np.abs(middle - 3000)) < 10


def test_steady_removes_a_one_frame_spike():
    raw = np.full(50, 3000.0)
    raw[25] += 80
    assert steady(raw, [], HOP) == pytest.approx(np.full(50, 3000.0))


def test_steady_keeps_a_frame_beside_silence():
    raw = np.array([3000.0, 3100.0, np.nan, 3200.0, 3000.0, 3000.0])
    out = steady(raw, [], HOP)
    assert out[[0, 1, 3]] == pytest.approx([3000.0, 3100.0, 3200.0])  # a neighbour is silent
    assert np.isnan(out[2])
    assert out[4] == pytest.approx(3000.0)


def test_band_energy_of_a_sine_in_the_band():
    level = band_energy_db(_sine(440, 0.5), 100, HOP)
    assert level[5:95] == pytest.approx(np.full(90, 20 * np.log10(0.5 / np.sqrt(2))), abs=0.5)


def test_band_energy_leaves_out_a_high_sine():
    inside = band_energy_db(_sine(440, 0.5), 100, HOP)
    outside = band_energy_db(_sine(5000, 0.5), 100, HOP)
    assert np.all(outside[5:95] <= inside[5:95] - 40)


def test_band_energy_of_silence_is_the_floor():
    assert band_energy_db(np.zeros(RATE_HZ), 100, HOP) == pytest.approx(np.full(100, -120.0))


def test_band_energy_gives_one_value_per_frame():
    level = band_energy_db(_sine(440, 0.5), 130, HOP)  # 30 frames more than the audio fills
    assert len(level) == 130
    assert level[102:] == pytest.approx(np.full(28, -120.0))


# -- the detector on sung strings: a half-note unit is 0.25 s and a level is 150 cents


def test_a_resung_note():
    got = _detect("p1 ltr: a:4 4")
    assert got.notes[0] == NoteStart(start_s=0.0, syllable_index=0, cause="syllable_start", confidence=1.0)
    [(cause, start)] = _inside(got)
    assert cause == "resung" and start == pytest.approx(1.0, abs=0.02)


def test_a_slide_starts_where_it_arrives():
    [(cause, start)] = _inside(_detect("p1 ltr: a:4 ^ 4"))
    assert cause == "pitch_change" and start == pytest.approx(1.0, abs=0.04)


def test_an_abrupt_move():
    [(cause, start)] = _inside(_detect("p1 ltr: a:4 !^ 4"))
    assert cause == "pitch_change" and start == pytest.approx(1.0, abs=0.02)


def test_a_breath():
    got = _detect("p1 ltr: a:4 .4 4")
    assert score_breaths([TimeSpan(start_s=1.0, end_s=2.0)], got.breaths, min_iou=0.8).matched == 1
    assert len(got.breaths) == 1
    [(cause, start)] = _inside(got)
    assert cause == "resung" and start == pytest.approx(2.0, abs=0.02)


def test_a_vibrato_is_one_note():
    got = _detect("p1 ltr: a:~8", vibrato_rate_hz=4.5, vibrato_width_cents=140.0)
    assert _inside(got) == []


def test_a_slide_into_a_vibrato_whose_span_starts_early():
    # the pitch node's span often starts on the slide; its mean over a period must not time the arrival
    t = np.arange(200) * HOP
    rise = np.where(t < 0.88, 0.0, 150 * (t - 0.88) / 0.12)  # a 0.12 s slide that arrives at 1.0
    level = np.where(t < 1.0, rise, 150 + 50 * np.sin(2 * np.pi * 5.5 * (t - 1.0)))
    span = Vibrato(start_s=0.93, end_s=2.0, rate_hz=5.5, width_cents=100.0)
    track = _track(130 * 2 ** (level / 1200), vibrato=[span])
    [(cause, start)] = _inside(note_starts(track, np.full(200, -10.0), _syllables((0.0, 2.0))))
    assert cause == "pitch_change" and start == pytest.approx(1.0, abs=0.04)


def test_quick_alternating_notes():
    got = _inside(_detect("p1 ltr: a:2 ^ 1 v 1 ^ 1 v 2"))
    assert [cause for cause, _ in got] == ["pitch_change"] * 4
    assert [start for _, start in got] == pytest.approx([0.5, 0.75, 1.0, 1.25], abs=0.04)


@pytest.mark.parametrize("slope_s", [0.04, 0.08, 0.12])
def test_a_slide_is_timed_at_its_end_not_part_way(slope_s):
    # the pitch is within 0.3 of the move from the new level 0.3 of a linear slide early; the slide's end is
    # extrapolated from where it is 0.7 and 0.3 of the way
    [(cause, start)] = _inside(_detect("p1 ltr: a:4 ^ 4", slope_s=slope_s))
    assert cause == "pitch_change" and start == pytest.approx(1.0, abs=0.012)


def _steps(*notes, slide_share=0.5, slide_s=np.inf):
    """A track of (cents, seconds) notes at 130 Hz, each sliding linearly into the next over its last
    `slide_share`, or `slide_s` if shorter, so a short note's plateau is shorter than a held stretch."""
    edges = np.cumsum([0.0] + [seconds for _, seconds in notes])
    t = np.arange(round(edges[-1] / HOP)) * HOP
    level = np.zeros(len(t))
    for k, (c, seconds) in enumerate(notes):
        inside = (t >= edges[k] - 1e-9) & (t < edges[k + 1] - 1e-9)
        nxt = notes[k + 1][0] if k + 1 < len(notes) else c
        glide = min(slide_share * seconds, slide_s) if k + 1 < len(notes) else 0.0
        along = np.clip((t[inside] - (edges[k + 1] - glide)) / glide, 0.0, 1.0) if glide else 0.0
        level[inside] = c + (nxt - c) * along
    return _track(130 * 2 ** (level / 1200))


@pytest.fixture
def passing_notes(monkeypatch):
    monkeypatch.setattr(config, "PASSING_NOTES", True)


def _run():
    """60 ms notes that slide over their last half hold for one frame, too short for a held stretch."""
    track = _steps((0, 0.5), (150, 0.06), (300, 0.06), (450, 0.38), slide_s=0.03)
    return _inside(note_starts(track, np.full(len(track.f0_hz), -10.0), _syllables((0.0, 1.0))))


def test_short_passing_notes_inside_a_run_are_found(passing_notes):
    got = _run()
    assert [cause for cause, _ in got] == ["pitch_change"] * 3
    assert [start for _, start in got] == pytest.approx([0.5, 0.56, 0.62], abs=0.015)


def test_passing_notes_are_off_by_default():
    [(cause, start)] = _run()  # only the arrival at the last note's level
    assert cause == "pitch_change" and start == pytest.approx(0.62, abs=0.015)
    assert config.PASSING_NOTES is False


@pytest.mark.parametrize("on", [False, True])
def test_a_slow_slide_is_one_note(on, monkeypatch):
    # a 0.3 s slide over three levels, with a little jitter, has no passing note in it
    monkeypatch.setattr(config, "PASSING_NOTES", on)
    track = _steps((0, 0.5), (450, 0.5), slide_share=0.6)
    jitter = np.random.default_rng(1).normal(0.0, 3.0, len(track.f0_hz))
    track = _track(np.array(track.f0_hz) * 2 ** (jitter / 1200))
    got = _inside(note_starts(track, np.full(len(track.f0_hz), -10.0), _syllables((0.0, 1.0))))
    assert [cause for cause, _ in got] == ["pitch_change"]
    assert got[0][1] == pytest.approx(0.5, abs=0.015)


def _dipped(depth_db, vibrato=False, jitter_db=0.0, shape=(0.3, 0.8, 1.0, 0.8, 0.3)):
    """2 s of one held pitch at -10 dB, with a dip of `depth_db` at 1.0 s shaped as `shape` (by default a 30 ms
    dip, as a re-sung note's), and frame-to-frame jitter of `jitter_db` (sd) around it."""
    energy = np.full(200, -10.0) + np.random.default_rng(2).normal(0.0, jitter_db, 200)
    energy[98:103] = -10.0 - depth_db * np.array(shape)
    spans = [Vibrato(start_s=0.2, end_s=1.8, rate_hz=5.5, width_cents=100.0)] if vibrato else []
    track = _track([150.0] * 200, vibrato=spans)
    return _inside(note_starts(track, energy, _syllables((0.0, 2.0))))


def test_a_shallow_dip_outside_a_vibrato_is_a_resung_note():
    # echo fills a re-sung note's dip to 3 to 5 dB; away from a vibrato, so shallow a dip is rarely anything else
    [(cause, start)] = _dipped(4.2)
    assert cause == "resung" and start == pytest.approx(1.0)


def test_a_vibrato_needs_a_deeper_dip():
    # a vibrato under echo ripples the loudness by 3 to 6 dB, so a dip inside a vibrato span must be deeper
    assert _dipped(4.2, vibrato=True) == []
    [(cause, start)] = _dipped(5.5, vibrato=True)
    assert cause == "resung" and start == pytest.approx(1.0)


@pytest.mark.parametrize("depth_db", [3.2, 3.8])
def test_a_dip_shaped_notch_under_4_db_outside_a_vibrato_is_a_resung_note(depth_db):
    # under echo a re-sung note's dip is filled to 3 to 4 dB; with the loudness steady around it, its shape
    # (three frames down, far deeper than the loudness wanders) still tells it from a false dip
    [(cause, start)] = _dipped(depth_db)
    assert cause == "resung" and start == pytest.approx(1.0)


def test_a_dip_under_4_db_in_a_wandering_loudness_is_no_note():
    # the loudness jitters by about 1 dB a frame around it, so a 3.8 dB dip is not 4 times deeper than that
    assert _dipped(3.8, jitter_db=1.0) == []
    [(cause, start)] = _dipped(5.0, jitter_db=1.0)  # 5 dB is past DIP_DB: a note with no shape test, as before
    assert cause == "resung" and start == pytest.approx(1.0)


def test_the_jitter_rule_rejects_a_dip_that_wanders_by_under_a_db(monkeypatch):
    # 0.7 to 0.8 dB of jitter (sd) around 3.5 to 3.8 dB dips: each has a dip's shape and depth, and only the jitter
    # rule (SHAPE_JITTER times the jitter) keeps it out; a looser rule, 3.5 or 3.0, would make both notes
    cases = ((3.8, 0.8), (3.5, 0.7))
    assert all(_dipped(depth, jitter_db=jitter) == [] for depth, jitter in cases)
    for looser in (3.5, 3.0):
        monkeypatch.setattr(config, "SHAPE_JITTER", looser)
        assert all(len(_dipped(depth, jitter_db=jitter)) == 1 for depth, jitter in cases), looser


def test_a_dip_needs_4_db_to_be_a_note_without_its_shape():
    # the onset plan's bound: a dip with no shape test is at least 4 dB deep; under it only the shape rule, from
    # SHAPE_MIN_DB, admits a dip, and SHAPE_MIN_DB = DIP_DB turns that rule off exactly
    assert config.DIP_DB >= 4.0
    assert config.DIP_DB_VIBRATO >= config.DIP_DB
    assert 3.0 <= config.SHAPE_MIN_DB < config.DIP_DB


def test_a_one_frame_dip_under_4_db_is_no_note():
    # a single low frame (noise, or the echo's ripple) has no dip's width: its three frames are not 1.5 dB down
    assert _dipped(3.8, shape=(0.0, 0.0, 1.0, 0.0, 0.0)) == []


def test_a_dip_under_3_db_is_no_note():
    assert _dipped(2.8) == []


def test_with_shape_min_db_at_dip_db_the_shape_rule_is_off(monkeypatch):
    monkeypatch.setattr(config, "SHAPE_MIN_DB", config.DIP_DB)
    assert _dipped(3.8) == [] and _dipped(3.2) == []
    [(cause, start)] = _dipped(4.2)  # DIP_DB's own rule is unchanged
    assert cause == "resung" and start == pytest.approx(1.0)


def test_a_shaped_dip_under_4_db_inside_a_vibrato_is_no_note():
    assert _dipped(3.8, vibrato=True) == []


def test_under_echo_a_breath_starts_where_the_voice_stops():
    # the echo's tail stays above the quiet threshold for a while after the voice stops; the track is already
    # unvoiced there
    samples, truth = sung("p1 ltr: a:4 .4 4", echo_rt60_s=1.2)
    track = truth.pitch_track
    got = note_starts(track, _energy(samples, track), truth.syllable_times)
    [breath] = got.breaths
    assert breath.start_s == pytest.approx(1.0, abs=0.02)
    assert breath.end_s == pytest.approx(2.0, abs=0.02)


def test_a_loud_unvoiced_stretch_before_a_breath_stays_out_of_it():
    # as loud as the singing in the loudness band, so not an echo's tail
    got = _hand_built(("tone", 1.0), ("loud", 0.15), ("silence", 0.5), ("tone", 1.0))
    [breath] = got.breaths
    assert breath.start_s == pytest.approx(1.15, abs=0.02)


def test_a_new_syllable_is_its_own_note():
    got = _detect("p1 ltr: a:4 e:4")  # the synthesiser dips at the second syllable
    assert [(n.cause, n.start_s, n.syllable_index) for n in got.notes] == [
        ("syllable_start", 0.0, 0),
        ("syllable_start", 1.0, 1),
    ]


# -- a consonant against a breath, with hand-built audio and track


def _tone(seconds):
    t = np.arange(round(seconds * RATE_HZ)) / RATE_HZ
    return 0.3 * sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 11))


def _hand_built(*parts, syllables=None, noise_db=None):
    """Stretches of ("tone" | "noise" | "loud" | "silence", seconds), voiced at 150 Hz only in the tone. One
    syllable over all of it unless `syllables` gives (start, end) spans; `noise_db` adds noise throughout."""
    rng = np.random.default_rng(0)
    rms = np.sqrt(np.mean(_tone(1.0) ** 2))
    pieces, f0 = [], []
    for kind, seconds in parts:
        size = round(seconds * RATE_HZ)
        noise = rng.normal(0.0, rms, size)  # "loud" is as loud as the tone in the loudness band
        pieces.append({"tone": _tone(seconds), "noise": noise, "loud": 2.5 * noise, "silence": np.zeros(size)}[kind])
        f0 += [150.0 if kind == "tone" else None] * round(seconds / HOP)
    samples = np.concatenate(pieces)
    if noise_db is not None:
        samples = samples + rng.normal(0.0, 10 ** (noise_db / 20), len(samples))
    track = _track(f0)
    times = _syllables(*(syllables or [(0.0, len(f0) * HOP)]))
    return note_starts(track, _energy(samples, track), times)


def _levels(*parts):
    """A track and its loudness from (seconds, dB at the start, dB at the end, voiced) stretches, the loudness
    falling linearly in dB, the voiced stretches at 150 Hz; one syllable over all of it."""
    energy, f0 = [], []
    for seconds, first_db, last_db, voiced in parts:
        n = round(seconds / HOP)
        energy += list(np.linspace(first_db, last_db, n))
        f0 += [150.0 if voiced else None] * n
    return note_starts(_track(f0), np.array(energy), _syllables((0.0, len(f0) * HOP)))


def test_with_digital_silence_elsewhere_an_echo_tail_that_never_gets_quiet_is_a_breath():
    # the floor is the long rest's digital silence, so halfway from it to the singing is far below the short rest,
    # whose echo tail only falls 8 to 30 dB under the singing; the floor is taken as at most MAX_SPREAD_DB below
    # the singing, so the tail is quiet once 20 dB down, and the breath starts where the voice stops
    got = _levels((1.0, -10, -10, True), (0.3, -18, -40, False), (1.0, -10, -10, True), (1.0, -120, -120, False),
                  (1.0, -10, -10, True))
    first = got.breaths[0]
    assert (first.start_s, first.end_s) == pytest.approx((1.0, 1.3))


def test_with_digital_silence_elsewhere_a_soft_unvoiced_stretch_is_no_breath():
    # 15 dB under the singing is not quiet, even with the floor at the long rest's digital silence
    got = _levels((1.0, -10, -10, True), (0.3, -25, -25, False), (1.0, -10, -10, True), (1.0, -120, -120, False),
                  (1.0, -10, -10, True))
    assert [(b.start_s, b.end_s) for b in got.breaths] == [pytest.approx((2.3, 3.3))]


def test_a_loud_unvoiced_stretch_is_no_breath():
    got = _hand_built(("tone", 1.0), ("noise", 0.15), ("tone", 1.0), ("silence", 0.5), ("tone", 1.0))
    [breath] = got.breaths  # the silence, not the noise
    assert score_breaths([TimeSpan(start_s=2.15, end_s=2.65)], [breath], min_iou=0.8).matched == 1
    [(cause, start)] = _inside(got)
    assert cause == "resung" and start == pytest.approx(breath.end_s)
    assert start == pytest.approx(2.65, abs=0.02)


def test_a_short_silence_is_a_breath():
    got = _hand_built(("tone", 1.0), ("silence", 0.15), ("tone", 1.0))
    [breath] = got.breaths
    assert score_breaths([TimeSpan(start_s=1.0, end_s=1.15)], [breath], min_iou=0.8).matched == 1
    [(cause, start)] = _inside(got)
    assert cause == "resung" and start == pytest.approx(breath.end_s)


# -- a breath that the aligner's tiled windows end inside, or just after


@pytest.mark.parametrize("second, radius, first", [
    (1.45, None, 1.45),  # 50 ms inside the breath's end: its unvoiced frames are its cue, so it stays
    (1.57, None, 1.5),  # 70 ms after it, in steady singing: it moves to the frame after the breath
    (1.57, 0.0, 1.57),  # with the rule off, as before it
])
def test_a_syllable_start_at_a_breath_is_its_only_note(second, radius, first, monkeypatch):
    if radius is not None:
        monkeypatch.setattr(config, "HINT_RADIUS_S", radius)
    got = _hand_built(("tone", 1.0), ("silence", 0.5), ("tone", 1.0),
                      syllables=[(0.0, second), (second, 2.5)])
    [breath] = got.breaths
    assert breath.end_s == pytest.approx(1.5)
    assert [(n.cause, n.start_s) for n in got.notes] == [("syllable_start", 0.0), ("syllable_start", first)]


def test_the_note_after_a_breath_stays_when_no_syllable_starts_near_it():
    got = _hand_built(("tone", 1.0), ("silence", 0.5), ("tone", 1.0), syllables=[(0.0, 2.0), (2.0, 2.5)])
    [(cause, start)] = _inside(got)
    assert cause == "resung" and start == pytest.approx(1.5)


def test_a_long_pause_in_noise_is_one_breath():
    # in a 10 s pause, the local loud level is the noise itself; the pause belongs to the first syllable
    got = _hand_built(("tone", 4.0), ("silence", 10.0), ("tone", 4.0), syllables=[(0.0, 14.0), (14.0, 18.0)],
                      noise_db=-40.0)
    [breath] = got.breaths
    assert score_breaths([TimeSpan(start_s=4.0, end_s=14.0)], [breath], min_iou=0.9).matched == 1
    assert [n.start_s for n in got.notes if 4.0 < n.start_s < 14.0] == []


# -- a syllable start with no onset cue of its own, as the aligner gives on real singing


def _detect_at(text, starts, catch_all=(), **settings):
    """`text` sung as in `_detect`, with the syllable starts replaced by `starts`: each syllable ends where the next
    starts, and the last keeps the truth's end."""
    samples, truth = sung(text, **settings)
    track = truth.pitch_track
    true = truth.syllable_times.syllables
    assert len(starts) == len(true)
    times = _syllables(*zip(starts, [*starts[1:], true[-1].end_s]), catch_all=catch_all)
    return note_starts(track, _energy(samples, track), times)


def _firsts(got):
    """Each syllable's syllable_start note's time, by syllable index."""
    return {n.syllable_index: n.start_s for n in got.notes if n.cause == "syllable_start"}


def test_a_late_start_in_a_steady_note_moves_to_the_pitch_change(monkeypatch):
    # the pitch arrives at e's level at 1.0; the start given at 1.12 has no cue, so it moves there
    got = _detect_at("p1 ltr: a:4 ^ e:4", (0.0, 1.12))
    assert _firsts(got)[1] == pytest.approx(1.0, abs=0.02)
    assert [n for n in got.notes if 1.0 + config.MIN_GAP_S < n.start_s <= 1.12] == []  # no sliver note left
    monkeypatch.setattr(config, "HINT_RADIUS_S", 0.0)
    off = _detect_at("p1 ltr: a:4 ^ e:4", (0.0, 1.12))
    [change] = [n for n in off.notes if abs(n.start_s - 1.0) <= 0.02]
    assert (change.cause, change.syllable_index) == ("pitch_change", 0)
    assert _firsts(off)[1] == 1.12


def test_an_early_start_in_a_steady_note_moves_to_the_pitch_change():
    got = _detect_at("p1 ltr: a:4 ^ e:4", (0.0, 0.88))
    assert _firsts(got)[1] == pytest.approx(1.0, abs=0.02)
    assert [n for n in got.notes if 0.88 <= n.start_s <= 0.95] == []


def test_a_late_start_moves_to_a_resung_dip():
    # the synthesiser dips at e's start, 1.0, on the same pitch
    got = _detect_at("p1 ltr: a:4 e:4", (0.0, 1.10))
    assert _firsts(got)[1] == pytest.approx(1.0, abs=0.02)


def test_a_start_on_its_own_cue_stays():
    # the change into e is at 0.8 and e's re-sung note dips at 1.0: a start given at 1.0 sits on that dip, its own
    # cue, so it stays, and the change is syllable 0's note
    got = _detect_at("p1 ltr: a:4 ^ e:1 1", (0.0, 1.0), half_note_s=0.2)
    assert _firsts(got)[1] == 1.0
    [change] = [n for n in got.notes if abs(n.start_s - 0.8) <= 0.02]
    assert (change.cause, change.syllable_index) == ("pitch_change", 0)


def _one_cue(move_cents=0.0, dip_db=0.0):
    """A hand-built 2 s track at a 0.01 hop, voiced throughout at a flat loudness: 200 Hz, then 100 cents up from
    1.0 (the node's only onset, a pitch change). Around a syllable start given at 1.12, the only possible cue: a
    steady-pitch move of `move_cents` over frames 110 to 114, or a one-frame loudness dip of `dip_db` at frame
    112, too shallow to be a re-sung note itself. The syllables (0, 1.12) and (1.12, 2.0); returns the node's
    output and whether the start at 1.12 has a cue."""
    up = np.r_[np.zeros(100), np.full(100, 100.0)]
    up[110:115] += np.linspace(move_cents / 5, move_cents, 5)
    up[115:] += move_cents
    track = _track(200.0 * 2 ** (up / 1200))
    energy = np.full(200, -20.0)
    energy[112] -= dip_db
    voiced = np.ones(200, dtype=bool)
    cued = _has_cue(1.12, voiced, energy, steady(cents(track.f0_hz), (), HOP), HOP)
    return note_starts(track, energy, _syllables((0.0, 1.12), (1.12, 2.0))), cued


def test_a_start_whose_only_cue_is_a_pitch_move_stays(monkeypatch):
    # a 35-cent move inside the start's cue window: no new note (under MIN_CHANGE_CENTS), but the start's own cue
    got, cued = _one_cue(move_cents=35.0)
    assert cued and _firsts(got)[1] == 1.12
    assert [n.cause for n in got.notes if abs(n.start_s - 1.0) <= 0.02] == ["pitch_change"]
    flat, cued = _one_cue(move_cents=0.0)  # no move: the start is cue-free and moves to the change
    assert not cued and _firsts(flat)[1] == pytest.approx(1.0, abs=0.02)
    monkeypatch.setattr(config, "CUE_CENTS", 40.0)  # the move is now under the threshold
    under, cued = _one_cue(move_cents=35.0)
    assert not cued and _firsts(under)[1] == pytest.approx(1.0, abs=0.02)


def test_a_start_whose_only_cue_is_a_loudness_dip_stays(monkeypatch):
    # a 2.5 dB dip at the start: under SHAPE_MIN_DB, so no re-sung note of its own, but over CUE_DB, so a cue
    got, cued = _one_cue(dip_db=2.5)
    assert cued and _firsts(got)[1] == 1.12
    assert [n.cause for n in got.notes if n.cause == "resung"] == []
    flat, cued = _one_cue(dip_db=0.0)
    assert not cued and _firsts(flat)[1] == pytest.approx(1.0, abs=0.02)
    monkeypatch.setattr(config, "CUE_DB", 3.0)  # the dip is now under the threshold
    under, cued = _one_cue(dip_db=2.5)
    assert not cued and _firsts(under)[1] == pytest.approx(1.0, abs=0.02)


def test_a_start_beyond_the_radius_stays():
    got = _detect_at("p1 ltr: a:4 ^ e:4", (0.0, 1.30))  # 0.30 s after the change, past HINT_RADIUS_S
    assert _firsts(got)[1] == 1.30


def test_two_starts_never_take_the_same_onset():
    # both starts are cue-free and the change at 1.0 (its slide 0.92 to 1.0) is within reach of each; moving
    # syllable 2 costs 0.10 + 0.25 for syllable 1 staying, against 0.12 + 0.25 the other way round
    got = _detect_at("p1 ltr: a:4 ^ e:4 i:4", (0.0, 0.88, 1.10))
    firsts = _firsts(got)
    assert [k for k in (1, 2) if abs(firsts[k] - 1.0) <= 0.02] == [2]
    starts = [firsts[k] for k in range(3)]
    assert all(b - a >= config.MIN_GAP_S - 1e-9 for a, b in zip(starts, starts[1:]))
    NoteStarts.model_validate_json(got.model_dump_json())


def test_the_first_start_may_move_earlier_and_nothing_comes_before_it():
    # one syllable, its start given at 0.62 with the change at 0.5; the audio before 0.62 is the catch-all
    got = _detect_at("p1 ltr: a:2 ^ 4", (0.62,), catch_all=((0.0, 0.62),))
    first = got.notes[0]
    assert (first.cause, first.syllable_index) == ("syllable_start", 0)
    assert first.start_s == pytest.approx(0.5, abs=0.02)
    assert got.breaths == ()
    NoteStarts.model_validate_json(got.model_dump_json())


# -- outside the text


@pytest.mark.parametrize(
    "text, start",
    [
        ("p1 ltr: a:4 4", 1.5),  # the dip at 1.0 is before the text
        ("p1 ltr: a:2 .2 4 4", 2.5),  # so are the rest at 0.5 to 1.0 and the dip at 2.0
    ],
)
def test_nothing_is_reported_outside_the_text(text, start):
    samples, truth = sung(text)
    track = truth.pitch_track
    end = len(samples) / RATE_HZ
    times = _syllables((start, end), catch_all=[(0.0, start)], confidence=0.7)
    got = note_starts(track, _energy(samples, track), times)
    assert got.notes == (NoteStart(start_s=start, syllable_index=0, cause="syllable_start", confidence=0.7),)
    assert got.breaths == ()


def test_no_syllables_give_nothing():
    samples, truth = sung("p1 ltr: a:4 .4 4")
    track = truth.pitch_track
    got = note_starts(track, _energy(samples, track), _syllables())
    assert got == NoteStarts(notes=(), breaths=())


def test_the_loudness_must_fit_the_track():
    with pytest.raises(ValueError, match="one loudness value per pitch frame"):
        note_starts(_track([150.0] * 10), np.zeros(9), _syllables((0.0, 0.1)))


# -- always valid, and fast


@pytest.mark.parametrize("seed", range(10))
def test_output_is_valid_on_random_hymns(seed):
    hymn = random_hymn(seed).string
    sung_hymn = synthesise(hymn, random_settings(seed, len(hymn.phrases)))  # with whatever hop it draws
    track, times = sung_hymn.truth.pitch_track, sung_hymn.truth.syllable_times
    got = note_starts(track, _energy(sung_hymn.samples, track), times)
    NoteStarts.model_validate_json(got.model_dump_json())
    firsts = [(n.start_s, n.syllable_index) for n in got.notes if n.cause == "syllable_start"]
    assert firsts == [(s.start_s, s.syllable_index) for s in times.syllables]


def _perturbed(seed):
    """The seed's random hymn on the synthesiser's own track, with aligner-like syllable times: the node's output and
    the times."""
    hymn = random_hymn(seed).string
    sung_hymn = synthesise(hymn, random_settings(seed, len(hymn.phrases)))
    track = sung_hymn.truth.pitch_track
    times = aligner_like(sung_hymn.truth.syllable_times, len(sung_hymn.samples) / sung_hymn.sample_rate_hz, seed)
    return note_starts(track, _energy(sung_hymn.samples, track), times), times


@pytest.mark.parametrize("seed", range(10))
def test_perturbed_times_give_one_start_per_syllable(seed):
    got, times = _perturbed(seed)
    NoteStarts.model_validate_json(got.model_dump_json())
    assert [n.syllable_index for n in got.notes if n.cause == "syllable_start"] == \
        [s.syllable_index for s in times.syllables]


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_radius_zero_reproduces_the_old_node(seed, monkeypatch):
    # the fixtures are the node's output before the rule, frozen on these very inputs
    monkeypatch.setattr(config, "HINT_RADIUS_S", 0.0)
    got, _ = _perturbed(seed)
    assert json.loads(got.model_dump_json()) == json.loads((HARD / f"seed{seed}.json").read_text(encoding="utf-8"))


def test_ten_minutes_run_in_seconds():
    rng = np.random.default_rng(0)
    frames = 60_000  # 10 minutes at a 0.01 hop
    levels = 130 * 2 ** (rng.integers(0, 8, frames // 40).repeat(40) * 150 / 1200)  # 0.4 s notes
    voiced = (np.arange(frames) // 70) % 5 != 4  # unvoiced for 0.7 s in every 3.5 s
    track = _track(
        [float(hz) if v else None for hz, v in zip(levels, voiced)],
        vibrato=[Vibrato(start_s=6.0 * k, end_s=6.0 * k + 1.0, rate_hz=5.5, width_cents=100.0)
                 for k in range(100)],
    )
    energy = rng.uniform(-60.0, 0.0, frames)
    times = _syllables(*[(1.5 * k, 1.5 * (k + 1)) for k in range(400)])
    start = time.perf_counter()
    note_starts(track, energy, times)
    assert time.perf_counter() - start < 10


def test_band_energy_of_ten_minutes_runs_in_seconds():
    noise = np.random.default_rng(0).normal(0.0, 0.1, 600 * RATE_HZ)
    start = time.perf_counter()
    band_energy_db(noise, 60_000, HOP)
    assert time.perf_counter() - start < 10


def test_a_syllable_past_the_track_finds_no_breath_and_does_not_crash():
    track = _track([200.0] * 10)
    got = note_starts(track, np.full(10, -30.0), _syllables((0.2, 0.3)))

    assert [(n.cause, n.start_s) for n in got.notes] == [("syllable_start", 0.2)]
    assert got.breaths == ()

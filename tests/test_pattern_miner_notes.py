"""Measured notes, yardsticks and features, on hand-built pitch tracks at a hop of 0.01 s."""

import math

import numpy as np
import pytest

from hymnstring.contracts import NoteStarts, PitchTrack, PulseUnit
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.notes import (
    MeasuredNote,
    measure,
    measured_features,
    written_features,
    yardsticks,
)

HOP = 0.01
BASE = 6000.0


def hz(c):
    return 10 * 2 ** (np.asarray(c) / 1200)


def build(levels, durs, voiced_gaps=(), breaths=(), vibrato=False, tail=0.0):
    """Steady notes at `levels` cents for `durs` seconds; frames in `voiced_gaps` (seconds) are unvoiced."""
    f0, starts, t, vib = [], [], 0.0, []
    for c, d in zip(levels, durs):
        n = int(round(d / HOP))
        x = np.full(n, float(c))
        if vibrato:
            x += 70 * np.sin(2 * np.pi * 5.5 * np.arange(n) * HOP)
            vib.append({"start_s": round(t, 6), "end_s": round(t + d, 6), "rate_hz": 5.5, "width_cents": 140.0})
        starts.append(round(t, 6))
        f0.extend(hz(x).tolist())
        t += d
    f0 = [None if f is None else f for f in f0] + [None] * int(round(tail / HOP))
    for a, b in voiced_gaps:
        for k in range(int(round(a / HOP)), int(round(b / HOP))):
            f0[k] = None
    track = PitchTrack(hop_s=HOP, f0_hz=tuple(f0), confidence=(1.0,) * len(f0), vibrato=tuple(vib))
    notes = NoteStarts(
        notes=tuple({"start_s": s, "syllable_index": i, "cause": "pitch_change", "confidence": 1.0}
                    for i, s in enumerate(starts)),
        breaths=tuple({"start_s": a, "end_s": b} for a, b in breaths),
    )
    return track, notes


def pulse(*sections):
    """`sections` are (start_s, end_s, half_note_s)."""
    return PulseUnit(
        source="note_durations",
        sections=tuple({"start_s": a, "end_s": b, "half_note_s": h, "confidence": 1.0} for a, b, h in sections),
    )


def mn(cents, section=0, i=0, length=1.0):
    return MeasuredNote(start_s=float(i), end_s=float(i) + 1, cents=cents, length=length, syllable=i, section=section)


def test_ends_follow_next_start_breath_and_last_voiced_frame():
    track, notes = build([BASE, BASE + 150, BASE + 300, BASE + 150], [0.6, 0.6, 0.9, 0.6],
                         voiced_gaps=[(1.8, 2.1)], breaths=[(1.8, 2.1)], tail=0.1)
    got = measure(track, notes, pulse((0.0, 3.0, 0.3)))
    assert [n.start_s for n in got] == pytest.approx([0.0, 0.6, 1.2, 2.1])
    assert [n.end_s for n in got] == pytest.approx([0.6, 1.2, 1.8, 2.7])
    assert [n.length for n in got] == pytest.approx([2, 2, 2, 2])
    assert [n.syllable for n in got] == [0, 1, 2, 3]


def test_end_is_at_least_one_hop_after_start():
    track, notes = build([BASE, BASE], [0.3, 0.3], voiced_gaps=[(0.3, 0.6)])
    got = measure(track, notes, pulse((0.0, 1.0, 0.3)))
    assert got[1].end_s == pytest.approx(0.31)
    assert got[1].cents is None


def test_pitch_falls_back_to_the_middle_median():
    track, notes = build([BASE, BASE + 300, BASE + 150], [0.5, 0.06, 0.5])
    got = measure(track, notes, pulse((0.0, 2.0, 0.3)))
    assert got[1].cents == pytest.approx(BASE + 300, abs=1)
    track, notes = build([BASE, BASE + 300, BASE + 150], [0.5, 0.2, 0.5], voiced_gaps=[(0.5, 0.7)])
    got = measure(track, notes, pulse((0.0, 2.0, 0.3)))
    assert got[1].cents is None
    track, notes = build([BASE + 150] * 4, [0.8] * 4, vibrato=True)
    got = measure(track, notes, pulse((0.0, 4.0, 0.3)))
    assert all(abs(n.cents - (BASE + 150)) < 10 for n in got)


def test_length_uses_the_section_of_its_start():
    track, notes = build([BASE, BASE + 150, BASE + 300, BASE], [0.4, 0.2, 0.4, 0.4])
    got = measure(track, notes, pulse((0.0, 0.5, 0.2), (0.5, 2.0, 0.4)))
    assert [n.section for n in got] == [0, 0, 1, 1]
    assert [n.length for n in got] == pytest.approx([2, 1, 1, 1])
    # a note outside every section takes the nearest one
    got = measure(track, notes, pulse((0.1, 0.5, 0.2), (0.7, 2.0, 0.4)))
    assert [n.section for n in got] == [0, 0, 0, 1]


def test_notes_far_past_the_track_end_are_dropped():
    track, notes = build([BASE, BASE + 150], [0.5, 0.5])
    extra = NoteStarts(
        notes=notes.notes + tuple({"start_s": s, "syllable_index": 2 + i, "cause": "resung", "confidence": 1.0}
                                  for i, s in enumerate([1.3, 2.0])),
        breaths=(),
    )
    got = measure(track, extra, pulse((0.0, 3.0, 0.3)))
    assert len(got) == 3
    assert got[2].cents is None


def test_yardstick_per_section_and_fallbacks():
    def alt(step, n, section, base):
        return [mn(BASE + (step if k % 2 else 0), section, base + k) for k in range(n)]

    s0, s1 = alt(100, 20, 0, 0), alt(200, 20, 1, 20)
    y = yardsticks(s0 + s1)
    assert y == {0: pytest.approx(100), 1: pytest.approx(200)}
    # a section with 3 moves takes the hymn-wide median
    y = yardsticks(alt(100, 20, 0, 0) + alt(300, 4, 1, 20))
    assert y[1] == pytest.approx(y[0]) == pytest.approx(100)
    # all re-sung notes
    assert yardsticks([mn(BASE, 0, i) for i in range(12)]) == {0: config.MOVE_MIN_CENTS}
    # moves smaller than MOVE_MIN_CENTS don't count; unknown pitches break adjacency
    assert yardsticks([mn(BASE), mn(BASE + 30, i=1), mn(None, i=2), mn(BASE + 500, i=3)]) == {0: config.MOVE_MIN_CENTS}
    assert yardsticks([]) == {}


def test_features():
    notes = [mn(BASE, 0, 0, 2), mn(BASE + 100, 0, 1, 1), mn(None, 0, 2, 4), mn(BASE + 300, 0, 3, 0.5),
             mn(BASE + 500, 1, 4, 2)]
    yard = {0: 50.0, 1: 100.0}
    f = measured_features(notes, yard)
    assert np.isnan(f.d[[0, 2, 3]]).all()
    assert f.d[1] * 50 == pytest.approx(100)
    assert f.d[4] * 100 == pytest.approx(200)
    assert f.l == pytest.approx([1, 0, 2, -1, 1])
    w = written_features([0, 1, 3], [2, 1, 4])
    assert np.isnan(w.d[0])
    assert w.d[1:] == pytest.approx([1, 2])
    assert w.l == pytest.approx([1, 0, 2])


def test_note_starting_at_a_section_boundary_belongs_to_the_later_section():
    track, notes = build([BASE, BASE + 150, BASE, BASE + 150], [0.6, 0.6, 0.6, 0.6])
    got = measure(track, notes, pulse((0.0, 1.2, 0.3), (1.2, 2.4, 0.6)))
    assert [n.section for n in got] == [0, 0, 1, 1]
    assert [n.length for n in got] == pytest.approx([2, 2, 1, 1])

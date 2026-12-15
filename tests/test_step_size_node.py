"""The step size node on hand-built input, and through the command line."""

import subprocess
import sys

import numpy as np
import pytest

from hymnstring.contracts import PulseUnit, StepInput, StepSize
from hymnstring.harness import ContractError
from hymnstring.nodes.step_size import config, run
from hymnstring.nodes.step_size.held import held_pitches, intervals, section_cents
from hymnstring.nodes.step_size.step import estimate
from tests.test_step_size_step import BASE, HOP, build

WALK = [0, 1, 2, 1, 0, 2, 3, 2, 1, 0, 1, 2, 4, 3, 2, 1, 0, 1, 3, 2]  # whole steps, moves of 1 to 3


def unit(*sections):
    return PulseUnit(source="note_durations", sections=tuple(
        {"start_s": a, "end_s": b, "half_note_s": 0.5, "confidence": 0.9} for a, b in sections))


def two_sections(drift=0.0):
    levels = [BASE + 120 * k for k in WALK] + [BASE + 200 * k for k in WALK]
    track, notes, _ = build(levels)
    if drift:
        t = np.arange(len(track.f0_hz)) * HOP
        f0 = np.array(track.f0_hz) * 2 ** (drift * t / 60 / 1200)
        track = track.model_copy(update={"f0_hz": tuple(f0.tolist())})
    return StepInput(pitch_track=track, note_starts=notes, pulse_unit=unit((0.0, 10.0), (10.0, 20.0)))


def test_two_sections_give_two_steps_within_3_percent():
    out = run(two_sections())

    assert StepSize.model_validate(out.model_dump()) == out
    assert [(s.start_s, s.end_s) for s in out.sections] == [(0.0, 10.0), (10.0, 20.0)]
    assert out.sections[0].step_cents == pytest.approx(120, rel=0.03)
    assert out.sections[1].step_cents == pytest.approx(200, rel=0.03)
    assert all(s.confidence > 0 for s in out.sections)


def test_section_with_no_held_notes_gives_none_and_zero_confidence():
    given = two_sections().model_copy(update={"pulse_unit": unit((0.0, 10.0), (10.0, 20.0), (20.0, 20.3))})
    out = run(given)

    assert out.sections[-1].step_cents is None and out.sections[-1].confidence == 0.0


@pytest.mark.parametrize("drift", [30.0, -30.0])
def test_drift_leaves_the_step_unchanged(drift):
    still, drifting = run(two_sections()), run(two_sections(drift))

    for a, b in zip(still.sections, drifting.sections):
        assert b.step_cents == pytest.approx(a.step_cents, rel=0.01)


def test_short_track_is_a_contract_error():
    given = two_sections().model_copy(update={"pulse_unit": unit((0.0, 25.0))})

    with pytest.raises(ContractError, match=r"the pitch track covers 20\.00 s but the pulse sections run to 25\.00 s"):
        run(given)


def test_short_track_exits_2_through_the_cli(tmp_path):
    given = two_sections().model_copy(update={"pulse_unit": unit((0.0, 25.0))})
    path = tmp_path / "in.json"
    path.write_text(given.model_dump_json())

    done = subprocess.run([sys.executable, "-m", "hymnstring.nodes.step_size", "--in", str(path)],
                          capture_output=True, text=True, encoding="utf-8")

    assert done.returncode == 2
    assert "the pitch track covers 20.00 s but the pulse sections run to 25.00 s" in done.stderr
    assert done.stdout == ""


def test_cli_success_on_two_sections(tmp_path):
    path = tmp_path / "in.json"
    path.write_text(two_sections().model_dump_json())

    done = subprocess.run([sys.executable, "-m", "hymnstring.nodes.step_size", "--in", str(path)],
                          capture_output=True, text=True, encoding="utf-8")

    assert done.returncode == 0, done.stderr
    out = StepSize.model_validate_json(done.stdout)
    assert [s.step_cents for s in out.sections] == pytest.approx([120, 200], rel=0.03)


# The step's own cuts, on held notes 0.5 s long, so note i starts at i * 0.5 s.


def level_walk(rng, steps_and_counts, scatter=8.0, top=7):
    """Held pitches on a walk over levels 0 to `top` by moves of 1 or 2 levels, reflected at the ends; each
    (step, count) pair sings `count` notes on levels `step` apart, then the walk goes on at the next step."""
    pos, out = int(rng.integers(0, top + 1)), []
    for step, count in steps_and_counts:
        for _ in range(count):
            pos += int(rng.choice([-2, -1, 1, 2]))
            pos = -pos if pos < 0 else 2 * top - pos if pos > top else pos
            out.append(BASE + step * pos + rng.normal(0, scatter))
    return out


def walk_input(levels, *pulse_spans):
    track, notes, _ = build(levels)
    return StepInput(pitch_track=track, note_starts=notes, pulse_unit=unit(*pulse_spans))


def test_step_cut_at_a_step_change():
    for seed in range(20):
        levels = level_walk(np.random.default_rng(seed), [(100.0, 60), (180.0, 60)])

        out = run(walk_input(levels, (0.0, 60.0)))

        assert len(out.sections) == 2, (seed, out.sections)
        assert abs(out.sections[1].start_s / 0.5 - 60) <= 5, (seed, out.sections[1].start_s)
        assert out.sections[0].step_cents == pytest.approx(100, rel=0.10), seed
        assert out.sections[1].step_cents == pytest.approx(180, rel=0.10), seed


def test_no_step_cut_on_one_step():
    for seed in range(20):
        levels = level_walk(np.random.default_rng(100 + seed), [(140.0, 150)])

        out = run(walk_input(levels, (0.0, 75.0)))

        assert len(out.sections) == 1, (seed, out.sections)


def test_step_sections_tile_pulse_sections():
    levels = level_walk(np.random.default_rng(7), [(100.0, 60), (180.0, 60), (140.0, 60)])

    out = run(walk_input(levels, (0.0, 60.0), (60.0, 90.0)))

    assert StepSize.model_validate(out.model_dump()) == out
    assert len(out.sections) == 3  # the first pulse section is cut where its step changes
    assert out.sections[0].start_s == 0.0 and out.sections[-1].end_s == 90.0
    assert all(a.end_s == b.start_s for a, b in zip(out.sections[:-1], out.sections[1:]))
    assert not any(s.start_s < 60.0 < s.end_s for s in out.sections)


def test_no_cuts_when_disabled(monkeypatch):
    monkeypatch.setattr(config, "MAX_STEP_CUTS", 0)
    given = walk_input(level_walk(np.random.default_rng(7), [(100.0, 60), (180.0, 60), (140.0, 60)]),
                       (0.0, 60.0), (60.0, 90.0))

    out = run(given)

    starts, cents = held_pitches(given.pitch_track, given.note_starts)
    today = []
    for p in given.pulse_unit.sections:
        got = estimate(intervals(starts, cents, p.start_s, p.end_s), section_cents(starts, cents, p.start_s, p.end_s))
        today.append((p.start_s, p.end_s, None if got is None else got.step_cents, 0.0 if got is None else got.confidence))
    assert [(s.start_s, s.end_s, s.step_cents, s.confidence) for s in out.sections] == today

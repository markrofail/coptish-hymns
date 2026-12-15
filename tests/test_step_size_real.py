import json

import numpy as np
import pytest

from hymnstring.contracts import NoteStarts, PreparedText, PulseUnit, SyllableTimes
from hymnstring.contracts.audio import PulseSection, StepSection
from hymnstring.contracts.text import Line, Syllable
from hymnstring.nodes.pulse_unit.real import Chain
from hymnstring.nodes.step_size import real
from tests.test_step_size_step import BASE, build

NOTE_S = 0.5


MOVES = [1, 2, -1, -2, 1, -2, 2, -1]  # whole steps: absolute moves 1, 2, 1, 2, 1, 2, 2, 1, so the median is 1.5


def _chain(verse_steps):
    """Verses of walks on levels `step` apart, one syllable per note; each entry is (notes, step in cents)."""
    levels, verses = [], []
    for n, step in verse_steps:
        verses.append(n)
        levels += (BASE + step * np.cumsum(np.resize(MOVES, n))).tolist()
    track, notes, starts = build(levels, dur=NOTE_S)
    syllables, lines, times, i = [], [], [], 0
    for verse, n in enumerate(verses):
        first = i
        for _ in range(n):
            syllables.append(Syllable(index=i, text="a", word_index=i, is_greek=False, implied_vowel=None))
            times.append({"start_s": float(starts[i]), "end_s": float(starts[i]) + NOTE_S,
                          "syllable_index": i, "confidence": 1.0})
            i += 1
        lines.append(Line(index=verse, verse_index=verse, first_syllable=first, last_syllable=i - 1,
                          repeat_of=None, text="a"))
    text = PreparedText(fingerprint="x", tradition="greco_bohairic", syllables=tuple(syllables), lines=tuple(lines))
    pulse = PulseUnit(source="note_durations", sections=(
        PulseSection(start_s=0.0, end_s=i * NOTE_S, half_note_s=0.25, confidence=1.0),))
    return text, Chain(track, notes, pulse), SyllableTimes.model_validate({"syllables": times, "catch_all": []})


def test_real_check_agreeing_halves_pass():
    got = real.check(*_chain([(30, 150.0)] * 4))

    assert got.whole_step == pytest.approx(150, rel=0.03)
    assert got.half_steps[0] == pytest.approx(150, rel=0.03) and got.half_steps[1] == pytest.approx(150, rel=0.03)
    assert got.ratio_max_min <= real.MAX_HALVES_RATIO
    assert 1.0 <= got.median_move_steps <= 2.0 and got.passes


def test_real_check_too_few():
    """Verses 2-3 hold too few notes to give a step: reported as None, not counted in the ratio."""
    got = real.check(*_chain([(30, 150.0), (30, 150.0), (3, 150.0), (3, 150.0)]))

    assert got.half_steps[0] == pytest.approx(150, rel=0.03) and got.half_steps[1] is None
    assert got.ratio_max_min == 1.0


def test_real_check_halves_with_different_steps_fail():
    got = real.check(*_chain([(30, 120.0), (30, 120.0), (30, 200.0), (30, 200.0)]))

    assert got.ratio_max_min > real.MAX_HALVES_RATIO and not got.passes


def test_real_check_node_sections_one_step():
    got = real.check(*_chain([(30, 150.0)] * 4))

    assert len(got.node_sections) == 1 and got.node_sections[0].step_cents == pytest.approx(150, rel=0.03)
    assert got.node_ratio_max_min == 1.0


def test_real_check_node_sections_cut_where_the_step_changes():
    got = real.check(*_chain([(30, 120.0), (30, 120.0), (30, 200.0), (30, 200.0)]))

    assert [s.step_cents for s in got.node_sections] == pytest.approx([120, 200], rel=0.03)
    assert got.node_ratio_max_min > real.MAX_NODE_RATIO and not got.passes


def test_bars_on_the_result():
    ok = real.RealStep(150.0, (150.0, 160.0), 160 / 150, 1.5)
    assert ok.passes
    assert not real.RealStep(150.0, (150.0, 180.0), 1.2, 1.5).passes  # halves disagree
    assert not real.RealStep(150.0, (150.0, 150.0), 1.0, 2.5).passes  # moves too many steps
    assert not real.RealStep(150.0, (150.0, 150.0), 1.0, 0.8).passes  # moves under a step
    assert not real.RealStep(None, (None, None), 1.0, None).passes  # no step at all
    assert not real.RealStep(150.0, (150.0, 150.0), 1.0, 1.5, (), 1.2).passes  # the node's sections disagree


def test_report_prints_each_node_section(capsys):
    sections = (StepSection(start_s=0.0, end_s=40.0, step_cents=150.0, confidence=0.5),
                StepSection(start_s=40.0, end_s=41.0, step_cents=None, confidence=0.0))
    real._report(real.RealStep(150.0, (150.0, 150.0), 1.0, 1.5, sections, 1.0))

    out = capsys.readouterr().out
    assert "node section 0.00-40.00 s: 150.0 c, confidence 0.500" in out
    assert "node section 40.00-41.00 s: no step" in out
    assert "node sections max/min 1.000 (at most 1.15): PASS" in out


def test_real_main_bad_input_exits_2(tmp_path, capsys):
    code = real.main(["--text", str(tmp_path / "no.json"), "--recording", "x.wav",
                      "--syllable-times", str(tmp_path / "no2.json")])

    assert code == 2 and "Traceback" not in capsys.readouterr().err


def test_real_main_reads_a_hymn_text_file(tmp_path, capsys):
    hymn = tmp_path / "hymn_text.json"
    hymn.write_text(json.dumps({"text": "ⲡⲉⲛⲓⲱⲧ ⲛⲓⲙ", "tradition": "greco_bohairic"}, ensure_ascii=False),
                    encoding="utf-8")
    times = tmp_path / "times.json"
    times.write_text('{"syllables": [], "catch_all": []}', encoding="utf-8")

    code = real.main(["--text", str(hymn), "--recording", str(tmp_path / "missing.wav"),
                      "--syllable-times", str(times)])

    err = capsys.readouterr().err
    assert code == 2 and "missing.wav" in err and "HymnText" not in err

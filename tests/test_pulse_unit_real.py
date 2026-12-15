import json

import pytest

from hymnstring.contracts import NoteStarts, PitchTrack, PreparedText, PulseUnit, SyllableTimes
from hymnstring.contracts.audio import PulseSection
from hymnstring.contracts.text import Line, Syllable
from hymnstring.nodes.pulse_unit import real


def _build(counts, unit=0.3, note_s=0.3):
    """Verses of `counts` notes each, one syllable per note, every note `note_s` long."""
    syllables, lines, times, notes = [], [], [], []
    t = 0.0
    for verse, n in enumerate(counts):
        first = len(syllables)
        for _ in range(n):
            i = len(syllables)
            syllables.append(Syllable(index=i, text="a", word_index=i, is_greek=False, implied_vowel=None))
            times.append({"start_s": t, "end_s": t + note_s, "syllable_index": i, "confidence": 1.0})
            notes.append({"start_s": t, "syllable_index": i, "cause": "syllable_start", "confidence": 1.0})
            t += note_s
        lines.append(Line(index=verse, verse_index=verse, first_syllable=first, last_syllable=len(syllables) - 1,
                          repeat_of=None, text="a"))
    text = PreparedText(fingerprint="x", tradition="greco_bohairic", syllables=tuple(syllables),
                        lines=tuple(lines))
    syllable_times = SyllableTimes.model_validate({"syllables": times, "catch_all": []})
    note_starts = NoteStarts.model_validate({"notes": notes, "breaths": []})
    pulse = PulseUnit(source="note_durations", sections=(
        PulseSection(start_s=0.0, end_s=t, half_note_s=unit, confidence=1.0),))
    track = PitchTrack.model_construct(f0_hz=(), hop_s=0.01)
    return text, real.Chain(pitch_track=track, note_starts=note_starts, pulse=pulse), syllable_times


def test_real_check_too_few():
    text, chain, times = _build([30, 3, 30])

    got = real.check(text, chain, times)

    assert got.units_by_verse[1] is None and got.median_note_halves_by_verse[1] is None
    assert got.units_by_verse[0] == pytest.approx(0.3) and got.units_by_verse[2] == pytest.approx(0.3)
    assert got.ratio_max_min == pytest.approx(1.0)


def test_real_check_medians_and_bars():
    text, chain, times = _build([30, 30], unit=0.3, note_s=0.45)  # 1.5 half notes

    got = real.check(text, chain, times)

    assert got.median_note_halves_by_verse[0] == pytest.approx(1.5)
    assert got.passes


def test_real_check_fails_when_the_median_note_is_far_from_the_unit():
    text, chain, times = _build([30, 30], unit=0.3, note_s=1.2)  # 4 half notes

    got = real.check(text, chain, times)

    assert not got.passes


def test_real_check_ratio_uses_each_verses_own_unit():
    text, chain, times = _build([30, 30])
    first = chain.pulse.sections[0]
    split = PulseUnit(source="note_durations", sections=(
        first.model_copy(update={"end_s": 9.0}),
        first.model_copy(update={"start_s": 9.0, "half_note_s": 0.45})))

    got = real.check(text, real.Chain(chain.pitch_track, chain.note_starts, split), times)

    assert got.ratio_max_min == pytest.approx(1.5) and not got.passes


def test_real_split_half_whole():
    text, chain, times = _build([30, 30])
    assert real.check(text, chain, times).split_half_whole == pytest.approx(1.0, abs=0.05)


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

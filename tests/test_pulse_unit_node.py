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


def from_durations(d):
    """One verse of notes with these durations, a syllable per note and one line."""
    starts = [0.0]
    for x in d[:-1]:
        starts.append(starts[-1] + x)
    end = starts[-1] + d[-1]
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
                                  for i, s in enumerate(starts)], "breaths": []},
    }


@pytest.mark.parametrize("name", ["LONG_REST", "MERGED_NOTE", "SHORT_SPLITS", "SHORT_SPLITS_LATE",
                                  "SHORT_SPLITS_EARLY", "TRIPLET_RUN", "HALVES_RUN"])
def test_one_tempo_gives_one_section_at_the_true_unit(name):
    from tests import pulse_unit_cases as cases

    unit = cases.UNITS[name]
    got = run(PulseInput.model_validate(from_durations([x * unit for x in getattr(cases, name)])))

    assert [s.half_note_s / unit for s in got.sections] == [pytest.approx(1.0, abs=0.10)]

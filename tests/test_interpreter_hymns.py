import re

import pytest

from hymnstring.contracts import HymnString
from hymnstring.contracts.judgement import PhraseString
from hymnstring.nodes.hazzat_interpreter import hymns
from hymnstring.nodes.hazzat_interpreter.hymns import DEV, HELD_OUT, PHRASES, case, heard, interpreter_hymn
from hymnstring.nodes.hazzat_interpreter.hymns import synthetic_sounds
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_flags, lyric_form
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.notation import FlatNote, Syllable, parse_hymn, parse_line, walk_chains, write_line
from hymnstring.contracts.text import LetterFlag, SyllableSound
from hymnstring.synth import true_values
from hymnstring.synth.score import build_score
from tests.interpreter_helpers import true_heard


def test_every_phrase_is_one_text_line():
    for seed in DEV:
        string, settings = interpreter_hymn(seed)
        assert len(string.phrases) == PHRASES == len(synthetic_text(string, settings).lines)
        assert len(settings.sections) == 1
        build_score(parse_hymn(string.text), settings)
    for seed in HELD_OUT:
        string, settings = interpreter_hymn(seed)
        build_score(parse_hymn(string.text), settings)


def _sound(text, silent=(), added=()):
    assert all(0 <= p <= len(text) for p, _ in (*silent, *added))
    assert all(text[p] == l for p, l in silent)
    return SyllableSound(syllable_index=0, sounds=("a",), romanised="a",
                         silent=tuple(LetterFlag(position=p, letter=l) for p, l in silent),
                         added=tuple(LetterFlag(position=p, letter=l) for p, l in added))


@pytest.mark.parametrize("text, sound, form", [
    ("ⲧⲛ", _sound("ⲧⲛ", added=[(1, "ⲉ")]), "ⲧ<+ⲉ>ⲛ"),
    ("ϩⲁ", _sound("ϩⲁ", silent=[(0, "ϩ")]), "<-ϩ>ⲁ"),
    ("ⲁⲙϩ", _sound("ⲁⲙϩ", silent=[(2, "ϩ")]), "ⲁⲙ<-ϩ>"),
    ("ⲡⲓ", _sound("ⲡⲓ"), "ⲡⲓ"),
])
def test_lyric_form_examples(text, sound, form):
    assert lyric_form(text, sound) == form
    line = f"p1 ltr: {form}:1"
    assert write_line(parse_line(line)) == line


def _written_lyrics(string):
    out = []
    for chained in walk_chains(parse_hymn(string.text)):
        out += [e.lyric for e in chained.flat.events if isinstance(e, FlatNote) and isinstance(e.lyric, Syllable)]
    return out


def test_synthetic_sounds_rebuild_every_lyric():
    for seed in range(4000, 4010):
        string, settings = interpreter_hymn(seed)
        text = synthetic_text(string, settings)
        sounds = synthetic_sounds(string, text)
        lyrics = _written_lyrics(string)
        assert len(sounds.syllables) == len(text.syllables) == len(lyrics)
        for i, lyric in enumerate(lyrics):
            form = lyric_form(text.syllables[i].text, sounds.syllables[i])
            phrase = parse_line(f"p1 ltr: {form}:1")
            rebuilt = phrase.items[0].lyric
            assert lyric_flags(rebuilt) == lyric_flags(lyric)
            assert re.fullmatch(r"[a-z']+", sounds.syllables[i].romanised)


def _stub(monkeypatch):
    calls = []

    def fake(seed):
        calls.append(seed)
        return true_heard(seed)

    monkeypatch.setattr(hymns, "_sing_and_hear", fake)
    return calls


def test_heard_is_cached(monkeypatch, tmp_path):
    calls = _stub(monkeypatch)
    first = heard(4000, tmp_path)
    second = heard(4000, tmp_path)
    assert calls == [4000]
    assert (tmp_path / "plain" / "4000.json").exists()
    assert first == second


def test_case_inputs(monkeypatch, tmp_path):
    _stub(monkeypatch)
    stub = true_heard(4000)
    node = case(4000, "node", tmp_path)
    assert node.data.syllable_times == node.truth.syllable_times
    assert node.data.pulse_unit == stub.pulse and node.data.step_size == stub.step
    assert node.data.patterns == stub.patterns_node
    true = case(4000, "true", tmp_path)
    assert true.data.pulse_unit == true.truth.pulse_unit and true.data.step_size == true.truth.step_size
    assert true.data.patterns == stub.patterns_true
    for c in (node, true):
        assert c.data.library is None and c.data.last_try is None and c.data.last_report is None


@pytest.mark.parametrize("seed", (3999, 4050, 4099, 4150, 5199, 5300, 5599, 5700))
def test_seeds_outside_the_ranges_are_refused(seed, tmp_path):
    with pytest.raises(ValueError):
        case(seed, "node", tmp_path)


def test_the_check_range_is_5600_to_5699():
    assert hymns.CHECK == range(5600, 5700)
    for other in (DEV, hymns.DEV2, HELD_OUT):
        assert not set(hymns.CHECK) & set(other)


class Built(Exception):
    pass


@pytest.mark.parametrize("seed", (5600, 5699))
def test_a_check_seed_passes_the_guard(seed, monkeypatch, tmp_path):
    """The guard lets a check seed through; the hymn is not built here (the range is kept for a Claude check)."""
    def refuse(seed):
        raise Built(seed)

    monkeypatch.setattr(hymns, "interpreter_hymn", refuse)
    with pytest.raises(Built):
        case(seed, "node", tmp_path)


def test_the_second_dev_range_is_5200_to_5299():
    assert hymns.DEV2 == range(5200, 5300)
    assert not set(hymns.DEV2) & set(HELD_OUT) and not set(hymns.DEV2) & set(DEV)


def test_a_second_range_dev_seed_has_a_case(monkeypatch, tmp_path):
    _stub(monkeypatch)
    got = case(5200, "true", tmp_path)
    assert got.seed == 5200 and got.data.syllable_times == got.truth.syllable_times


def test_heard_reads_the_file_the_second_time(monkeypatch, tmp_path):
    _stub(monkeypatch)
    first = heard(4000, tmp_path)
    monkeypatch.setattr(hymns, "_sing_and_hear", lambda seed: pytest.fail("must read the cache file"))
    second = heard(4000, tmp_path)
    assert second is not first
    assert second == first


def test_cache_is_a_miss_when_the_hymn_or_settings_or_version_change(monkeypatch, tmp_path):
    calls = _stub(monkeypatch)
    heard(4000, tmp_path)
    original = hymns.interpreter_hymn
    string, settings = original(4000)

    monkeypatch.setattr(hymns, "interpreter_hymn",
                        lambda seed: (string, settings.model_copy(update={"base_hz": settings.base_hz + 1})))
    heard(4000, tmp_path)
    assert calls == [4000, 4000]  # changed settings: recomputed

    other = string.model_copy(update={"phrases": string.phrases[::-1]})
    monkeypatch.setattr(hymns, "interpreter_hymn", lambda seed: (other, settings))
    heard(4000, tmp_path)
    assert len(calls) == 3  # changed hymn: recomputed

    monkeypatch.setattr(hymns, "interpreter_hymn", original)
    heard(4000, tmp_path)
    assert len(calls) == 4  # the file now holds the other hymn
    heard(4000, tmp_path)
    assert len(calls) == 4  # same hymn and settings: served
    monkeypatch.setattr(hymns, "CACHE_VERSION", hymns.CACHE_VERSION + 1)
    heard(4000, tmp_path)
    assert len(calls) == 5  # a bumped version: recomputed


def test_synthetic_sounds_names_a_syllable_count_mismatch():
    string, settings = interpreter_hymn(4000)
    text = synthetic_text(string, settings)
    short = text.model_copy(update={"syllables": text.syllables + (text.syllables[-1],)})
    with pytest.raises(ValueError, match="syllables"):
        synthetic_sounds(string, short)


def test_a_version_1_entry_is_ignored(monkeypatch, tmp_path):
    calls = _stub(monkeypatch)
    monkeypatch.setattr(hymns, "CACHE_VERSION", 1)
    heard(4000, tmp_path)
    assert calls == [4000]
    monkeypatch.setattr(hymns, "CACHE_VERSION", 2)
    heard(4000, tmp_path)
    assert calls == [4000, 4000]  # the version-1 file is not read


def test_cache_version_is_at_least_5():
    # version 1 entries hold the pulse node's old outputs, version 2 the note-onset node's (before 2026-12-23),
    # version 3 the pitch node's vibrato spans, the pulse node's sections and the onsets before the short-vibrato
    # pass and the octave merge, version 4 the onsets before the soft syllable start
    assert hymns.CACHE_VERSION >= 5

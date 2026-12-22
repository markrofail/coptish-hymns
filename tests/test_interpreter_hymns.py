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


@pytest.mark.parametrize("seed", (3999, 4050, 4099))
def test_seeds_outside_the_ranges_are_refused(seed, tmp_path):
    with pytest.raises(ValueError):
        case(seed, "node", tmp_path)

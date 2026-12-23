import json
import subprocess
import sys

import pytest
from pydantic import BaseModel

from hymnstring.contracts import Contract, Voice
from hymnstring.harness import ContractError, Node
from hymnstring.nodes import (
    lyric_aligner,
    note_onsets,
    pattern_miner,
    pitch_contour,
    pulse_unit,
    separation,
    step_size,
)
from hymnstring.library import Library
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.slice_b import chain, stages
from hymnstring.slice_b.hymns import aligner_like
from hymnstring.synth import NODE as SYNTH
from hymnstring.synth import true_values
from tests.slice_b_helpers import hymn_of, short_hymn, stub_audio_nodes


class Number(Contract):
    value: int


def counting_node(calls: list):
    def run(given):
        calls.append(given.value)
        return Number(value=given.value + 1)

    return Node("count", Number, Number, run)


def test_stage_reuses_output_only_for_identical_input_and_version(tmp_path):
    calls: list = []
    node = counting_node(calls)
    assert stages.stage("count", node, {"value": 1}, tmp_path) == {"value": 2}
    stages.stage("count", node, {"value": 1}, tmp_path)
    assert calls == [1]
    stages.stage("count", node, {"value": 5}, tmp_path)
    assert calls == [1, 5]
    (tmp_path / "version.txt").write_text("0")
    stages.stage("count", node, {"value": 5}, tmp_path)
    assert calls == [1, 5, 5]
    stages.stage("count", node, {"value": 5}, tmp_path)
    assert calls == [1, 5, 5]
    stages.stage("count", node, {"value": 5}, tmp_path, fresh=True)
    assert calls == [1, 5, 5, 5]


def test_failed_stage_never_leaves_a_stale_output(tmp_path):
    calls: list = []

    def run(given):
        calls.append(given.value)
        if given.value < 0:
            return {"value": "not a number"}
        return Number(value=given.value)

    node = Node("count", Number, Number, run)
    stages.stage("count", node, {"value": 1}, tmp_path)
    assert (tmp_path / "count.out.json").exists()
    with pytest.raises(ContractError):
        stages.stage("count", node, {"value": -1}, tmp_path)
    assert not (tmp_path / "count.out.json").exists()
    with pytest.raises(ContractError):
        stages.stage("count", node, {"value": -1}, tmp_path)
    assert calls == [1, -1, -1]


def test_write_json_is_canonical(tmp_path):
    stages.write_json(tmp_path / "a" / "x.json", {"b": "ⲁ", "a": 1})
    assert (tmp_path / "a" / "x.json").read_text(encoding="utf-8") == '{\n  "a": 1,\n  "b": "ⲁ"\n}\n'
    assert not list((tmp_path / "a").glob("*.tmp"))


NODES = {"synth": SYNTH, "separation": separation.NODE, "pitch_contour": pitch_contour.NODE,
         "lyric_aligner": lyric_aligner.NODE, "note_onsets": note_onsets.NODE, "pulse_unit": pulse_unit.NODE,
         "step_size": step_size.NODE, "pattern_miner": pattern_miner.NODE}


def test_hear_writes_every_stage_file(tmp_path, monkeypatch):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    heard = chain.hear(string, settings, tmp_path, times="aligner")
    assert heard.folder == tmp_path / "aligner-node"
    for name in ("hymn.wav", "text.json", "sounds.json", "version.txt"):
        assert (tmp_path / name).is_file()
    for name in ("syllable_times.json", "library.json", "version.txt"):
        assert (heard.folder / name).is_file()
    assert json.loads((heard.folder / "library.json").read_text()) is None
    where = {"synth": tmp_path, "separation": tmp_path, "pitch_contour": tmp_path}
    for name, node in NODES.items():
        folder = where.get(name, heard.folder)
        node.input.model_validate(json.loads((folder / f"{name}.in.json").read_text(encoding="utf-8")))
        node.output.model_validate(json.loads((folder / f"{name}.out.json").read_text(encoding="utf-8")))
    assert isinstance(heard.voice, Voice)


def test_hear_synth_times_are_the_truth(tmp_path, monkeypatch):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    heard = chain.hear(string, settings, tmp_path)
    assert heard.times == heard.truth.syllable_times
    assert not (heard.folder / "lyric_aligner.in.json").exists()


def test_hear_true_inputs_swap_pulse_and_step(tmp_path, monkeypatch):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    heard = chain.hear(string, settings, tmp_path, inputs="true")
    truth = true_values(string, settings)
    assert heard.pulse == truth.pulse_unit and heard.step == truth.step_size
    assert heard.node_pulse == truth.pulse_unit and heard.node_step == truth.step_size  # the stubs' outputs
    # the miner got the true pulse
    sent = json.loads((heard.folder / "pattern_miner.in.json").read_text(encoding="utf-8"))
    assert sent["pulse_unit"] == truth.pulse_unit.model_dump(mode="json")


def test_hear_true_inputs_differ_from_nodes_when_the_nodes_differ(tmp_path, monkeypatch):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    truth = true_values(string, settings)
    first = truth.pulse_unit.sections[0]
    other = truth.pulse_unit.model_copy(update={"sections": (first.model_copy(update={"half_note_s": first.half_note_s * 2}),
                                                              *truth.pulse_unit.sections[1:])})
    old = pulse_unit.NODE
    monkeypatch.setattr(pulse_unit, "NODE", Node(old.name, old.input, old.output, lambda given: other))
    heard = chain.hear(string, settings, tmp_path, inputs="true")
    assert heard.pulse == truth.pulse_unit and heard.node_pulse == other


def test_hear_aligner_times_come_from_the_aligner_node(tmp_path, monkeypatch):
    from hymnstring.nodes.lyric_aligner import align

    string, settings = short_hymn()
    calls = stub_audio_nodes(monkeypatch, string, settings)
    heard = chain.hear(string, settings, tmp_path, times="aligner")
    assert calls["lyric_aligner"] == 1
    assert heard.times == align.split(heard.voice.duration_s, 4)
    assert len(heard.times.syllables) == 4


def test_hear_aligner_like_times_keep_the_count_and_differ(tmp_path, monkeypatch):
    string, settings = short_hymn()
    calls = stub_audio_nodes(monkeypatch, string, settings)
    heard = chain.hear(string, settings, tmp_path, times="aligner-like")
    assert calls["lyric_aligner"] == 0
    assert len(heard.times.syllables) == len(heard.truth.syllable_times.syllables)
    assert heard.times != heard.truth.syllable_times
    assert heard.times == aligner_like(heard.truth.syllable_times, heard.voice.duration_s, settings.seed)


def test_a_phrase_without_a_syllable_is_refused(tmp_path, monkeypatch):
    string = hymn_of("p1 ltr: ⲁ:2 ^ 1", "p2 ltr: 2")
    _, settings = short_hymn()
    with pytest.raises(ValueError, match="p2"):
        chain.hear(string, settings, tmp_path)
    assert not (tmp_path / "hymn.wav").exists()


def test_library_lookup_finds_the_same_text(tmp_path, monkeypatch):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    text = synthetic_text(string, settings)
    library = tmp_path / "library"
    Library(library).add_string(text.model_copy(update={"fingerprint": "sha256:" + "a" * 64}), hymn_of("p1 ltr: ⲁ:2 ^ ⲃ:1", "p2 ltr: v ⲅ:2 .1 ⲉ:2"))
    found = chain.hear(string, settings, tmp_path / "with", library=library)
    assert found.library is not None
    saved = json.loads((found.folder / "library.json").read_text(encoding="utf-8"))
    assert saved == found.library.model_dump(mode="json")
    assert chain.hear(string, settings, tmp_path / "without").library is None


def test_rerun_reuses_every_stage(tmp_path, monkeypatch):
    string, settings = short_hymn()
    calls = stub_audio_nodes(monkeypatch, string, settings)
    first = chain.hear(string, settings, tmp_path, times="aligner")
    before = dict(calls)
    assert all(count == 1 for count in before.values())
    second = chain.hear(string, settings, tmp_path, times="aligner")
    assert calls == before
    assert second == first


def test_a_new_chain_version_reruns_every_stage(tmp_path, monkeypatch):
    string, settings = short_hymn()
    calls = stub_audio_nodes(monkeypatch, string, settings)
    chain.hear(string, settings, tmp_path)
    (tmp_path / "version.txt").write_text("0")
    (tmp_path / "synth-node" / "version.txt").write_text("0")
    chain.hear(string, settings, tmp_path)
    assert all(count == 2 for count in (calls["pitch_contour"], calls["note_onsets"], calls["pulse_unit"],
                                        calls["step_size"]))


def test_node_cli_reproduces_a_stage(tmp_path):
    string, settings = short_hymn()
    truth = true_values(string, settings)
    # real step_size on the true inputs, through stage files
    from hymnstring.slice_b.stages import stage

    payload = {"pitch_track": truth.pitch_track.model_dump(mode="json"),
               "note_starts": truth.note_starts.model_dump(mode="json"),
               "pulse_unit": truth.pulse_unit.model_dump(mode="json")}
    stage("step_size", step_size.NODE, payload, tmp_path)
    done = subprocess.run([sys.executable, "-m", "hymnstring.nodes.step_size", "--in",
                           str(tmp_path / "step_size.in.json")], capture_output=True, text=True,
                          encoding="utf-8", check=True)
    assert json.loads(done.stdout) == json.loads((tmp_path / "step_size.out.json").read_text(encoding="utf-8"))


def test_hear_on_real_audio_nodes(tmp_path, rmvpe_weights, mms_weights):
    string, settings = short_hymn()
    heard = chain.hear(string, settings, tmp_path, times="aligner")
    assert len(heard.times.syllables) == 4
    assert heard.patterns is not None


def test_a_synth_rerun_with_other_audio_of_the_same_length_reruns_separation_and_pitch(tmp_path, monkeypatch):
    string, settings = short_hymn()
    calls = stub_audio_nodes(monkeypatch, string, settings)
    chain.hear(string, settings.model_copy(update={"noise_snr_db": 30.0}), tmp_path)
    before = (tmp_path / "hymn.wav").read_bytes()
    chain.hear(string, settings.model_copy(update={"noise_snr_db": 30.0, "seed": 1}), tmp_path)
    assert (tmp_path / "hymn.wav").read_bytes() != before
    assert calls["pitch_contour"] == 2 and calls["note_onsets"] == 2 and calls["pulse_unit"] == 2


def test_a_stale_version_run_that_fails_midway_leaves_the_folder_stale(tmp_path, monkeypatch):
    string, settings = short_hymn()
    calls = stub_audio_nodes(monkeypatch, string, settings)
    chain.hear(string, settings, tmp_path)
    for folder in (tmp_path, tmp_path / "synth-node"):
        (folder / "version.txt").write_text("0")
    old = pulse_unit.NODE

    def boom(given):
        raise RuntimeError("stopped midway")

    monkeypatch.setattr(pulse_unit, "NODE", Node(old.name, old.input, old.output, boom))
    with pytest.raises(RuntimeError):
        chain.hear(string, settings, tmp_path)
    assert (tmp_path / "synth-node" / "version.txt").read_text().strip() == "0"
    monkeypatch.setattr(pulse_unit, "NODE", old)
    chain.hear(string, settings, tmp_path)
    assert calls["pulse_unit"] == 2 and calls["step_size"] == 2  # later stages reran, not reused
    assert (tmp_path / "synth-node" / "version.txt").read_text().strip() == str(stages.CHAIN_VERSION)


def test_a_missing_wav_or_version_file_reruns(tmp_path, monkeypatch):
    string, settings = short_hymn()
    calls = stub_audio_nodes(monkeypatch, string, settings)
    chain.hear(string, settings, tmp_path)
    (tmp_path / "hymn.wav").unlink()
    chain.hear(string, settings, tmp_path)
    assert (tmp_path / "hymn.wav").is_file() and calls["pitch_contour"] == 2
    (tmp_path / "synth-node" / "version.txt").unlink()
    chain.hear(string, settings, tmp_path)
    assert calls["pitch_contour"] == 2 and calls["step_size"] == 3


def test_chain_version_is_at_least_2():
    # version 1 stage files hold the note-onset node's output before the soft syllable start (2026-12-23)
    assert stages.CHAIN_VERSION >= 2

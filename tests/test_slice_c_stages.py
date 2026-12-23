import pytest

from hymnstring.contracts import Contract
from hymnstring.harness import ContractError, Node
from hymnstring.llm import ReplayMiss
from hymnstring.slice_c import stages


class Number(Contract):
    value: int


def counting_node(calls: list) -> Node:
    def run(given):
        calls.append(given.value)
        return Number(value=given.value + 1)

    return Node("count", Number, Number, run)


def test_run_stage_reuses_only_identical_input_and_code(tmp_path):
    calls: list = []
    node = counting_node(calls)
    assert stages.run_stage("count", node, {"value": 1}, tmp_path) == ({"value": 2}, True)
    assert (tmp_path / "count.code.txt").read_text(encoding="utf-8").strip() == stages.code_fingerprint("count")

    assert stages.run_stage("count", node, {"value": 1}, tmp_path) == ({"value": 2}, False)
    assert calls == [1]

    assert stages.run_stage("count", node, {"value": 5}, tmp_path) == ({"value": 6}, True)
    assert calls == [1, 5]

    (tmp_path / "count.code.txt").write_text("x", encoding="utf-8")
    assert stages.run_stage("count", node, {"value": 5}, tmp_path)[1] is True
    assert calls == [1, 5, 5]
    assert stages.run_stage("count", node, {"value": 5}, tmp_path)[1] is False

    assert stages.run_stage("count", node, {"value": 5}, tmp_path, fresh=True)[1] is True
    assert calls == [1, 5, 5, 5]


def test_a_failed_stage_leaves_no_output(tmp_path):
    calls: list = []

    def run(given):
        calls.append(given.value)
        if given.value < 0:
            raise ContractError("count: negative")
        return Number(value=given.value)

    node = Node("count", Number, Number, run)
    stages.run_stage("count", node, {"value": 1}, tmp_path)
    assert (tmp_path / "count.out.json").is_file() and (tmp_path / "count.code.txt").is_file()
    with pytest.raises(ContractError):
        stages.run_stage("count", node, {"value": -1}, tmp_path)
    assert not (tmp_path / "count.out.json").exists()
    assert not (tmp_path / "count.code.txt").exists()
    assert (tmp_path / "count.in.json").is_file()
    with pytest.raises(ContractError):
        stages.run_stage("count", node, {"value": -1}, tmp_path)
    assert calls == [1, -1, -1]


def test_a_node_exception_names_the_stage(tmp_path):
    def boom(given):
        raise ValueError("boom")

    with pytest.raises(stages.StageFailed) as caught:
        stages.run_stage("note_onsets", Node("note_onsets", Number, Number, boom), {"value": 1}, tmp_path)
    assert caught.value.stage == "note_onsets"
    assert "note_onsets" in str(caught.value)
    assert "ValueError: boom" in str(caught.value)
    assert not (tmp_path / "note_onsets.out.json").exists()

    miss = ReplayMiss("no recording")

    def unrecorded(given):
        raise ContractError("pronunciation: no recording") from miss

    with pytest.raises(ContractError) as wrapped:
        stages.run_stage("pronunciation", Node("pronunciation", Number, Number, unrecorded), {"value": 1}, tmp_path)
    assert wrapped.value.__cause__ is miss


def _tree(root):
    for relative in ("nodes/note_onsets/a.py", "nodes/pitch_contour/b.py", "contracts/x.py", "audio/files.py",
                     "models.py", "harness.py"):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {relative}\n", encoding="utf-8")


def test_code_fingerprint_follows_the_node_sources(monkeypatch, tmp_path):
    _tree(tmp_path)
    monkeypatch.setattr(stages, "ROOT", tmp_path)
    onsets, pitch = stages.code_fingerprint("note_onsets"), stages.code_fingerprint("pitch_contour")
    assert len(onsets) == 64 and onsets != pitch

    (tmp_path / "nodes/note_onsets/a.py").write_text("# changed\n", encoding="utf-8")
    onsets2 = stages.code_fingerprint("note_onsets")
    assert onsets2 != onsets
    assert stages.code_fingerprint("pitch_contour") == pitch

    (tmp_path / "contracts/x.py").write_text("# changed\n", encoding="utf-8")
    onsets3, pitch3 = stages.code_fingerprint("note_onsets"), stages.code_fingerprint("pitch_contour")
    assert onsets3 != onsets2 and pitch3 != pitch

    for folder in ("nodes/note_onsets/__pycache__", "contracts/__pycache__"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "a.py").write_text("# cached\n", encoding="utf-8")
    assert stages.code_fingerprint("note_onsets") == onsets3
    assert stages.code_fingerprint("pitch_contour") == pitch3

    (tmp_path / "nodes/note_onsets/notes.txt").write_text("not code\n", encoding="utf-8")
    assert stages.code_fingerprint("note_onsets") == onsets3
    (tmp_path / "nodes/note_onsets/RULES.md").write_text("a rule\n", encoding="utf-8")
    assert stages.code_fingerprint("note_onsets") != onsets3

    monkeypatch.setattr(stages, "SLICE_C_VERSION", 2)
    assert stages.code_fingerprint("pitch_contour") != pitch3


def test_every_chain_node_has_sources():
    assert set(stages.NODE_SOURCES) == {
        "text_prep", "pronunciation", "separation", "pitch_contour", "lyric_aligner", "note_onsets", "pulse_unit",
        "step_size", "pattern_miner"}
    for name, sources in stages.NODE_SOURCES.items():
        assert sources[0] == f"nodes/{name}"
        for source in sources:
            assert (stages.ROOT / source).exists(), (name, source)
    for source in stages.SHARED_SOURCES:
        assert (stages.ROOT / source).exists(), source
    assert (stages.ROOT / "harness.py").is_file()


def test_audio_digest_is_the_file_sha256(tmp_path):
    import hashlib

    path = tmp_path / "a.bin"
    path.write_bytes(b"abc" * 1000)
    assert stages.audio_digest(path) == hashlib.sha256(b"abc" * 1000).hexdigest()

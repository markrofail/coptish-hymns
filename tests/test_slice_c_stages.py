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


@pytest.fixture
def count_stage(monkeypatch):
    """The test nodes' stage name `count`, with no sources of its own (only the shared ones)."""
    monkeypatch.setitem(stages.NODE_SOURCES, "count", ())


def test_run_stage_reuses_only_identical_input_and_code(tmp_path, count_stage):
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


def test_a_failed_stage_leaves_no_output(tmp_path, count_stage):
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


TREE = {
    "__init__.py": '"""the package"""\n',
    "harness.py": "from hymnstring.contracts import Contract\n",
    "models.py": "import json\n",
    "contracts/__init__.py": "from hymnstring.contracts.x import Contract\n",
    "contracts/x.py": "import numpy\nclass Contract: ...\n",
    "audio/__init__.py": "from .files import load\n",
    "audio/files.py": "import subprocess\ndef load(): ...\n",
    "nodes/__init__.py": "",
    "nodes/cuts.py": "def cut(): ...\n",
    "nodes/note_onsets/__init__.py": "from hymnstring.harness import Node\nfrom . import a\n"
                                     "from hymnstring.synth.fft import rfft\nfrom hymnstring import lib\n",
    "nodes/note_onsets/a.py": "def detect(): ...\n",
    "nodes/pitch_contour/__init__.py": "from hymnstring.audio import load\nfrom .b import track\n",
    "nodes/pitch_contour/b.py": "def track(): ...\n",
    "nodes/pulse_unit/__init__.py": "from hymnstring.nodes.cuts import cut\n",
    "nodes/step_size/__init__.py": "def run():\n    from ..cuts import cut\n",
    "synth/__init__.py": "",
    "synth/fft.py": "def rfft(): ...\n",
    "lib/__init__.py": "from .helper import help\n",
    "lib/helper.py": "def help(): ...\n",
    "lib/prompt.md": "a prompt\n",
    "review/page.py": "from hymnstring.nodes import cuts\n",
}


def _tree(root):
    for relative, body in TREE.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def _edit(root, relative):
    path = root / relative
    path.write_text(path.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")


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


NAMES = ("note_onsets", "pitch_contour", "pulse_unit", "step_size")


def _fingerprints():
    return {name: stages.code_fingerprint(name) for name in NAMES}


def _changed(before, after):
    return {name for name in NAMES if before[name] != after[name]}


def test_code_fingerprint_follows_the_imports(monkeypatch, tmp_path):
    _tree(tmp_path)
    monkeypatch.setattr(stages, "ROOT", tmp_path)
    assert "nodes/cuts.py" in stages.code_files("pulse_unit")  # an absolute import
    assert "nodes/cuts.py" in stages.code_files("step_size")  # a relative import inside a function
    assert "nodes/cuts.py" not in stages.code_files("pitch_contour")
    assert {"synth/__init__.py", "synth/fft.py", "lib/__init__.py", "lib/helper.py", "lib/prompt.md",
            "nodes/__init__.py", "__init__.py"} <= set(stages.code_files("note_onsets"))
    assert "review/page.py" not in {f for name in NAMES for f in stages.code_files(name)}

    for relative, changed in (("nodes/cuts.py", {"pulse_unit", "step_size"}),
                              ("synth/fft.py", {"note_onsets"}),
                              ("synth/__init__.py", {"note_onsets"}),  # a package's __init__ runs on import
                              ("lib/helper.py", {"note_onsets"}),  # `from hymnstring import lib`, then lib's import
                              ("lib/prompt.md", {"note_onsets"}),  # a prompt in a reached package
                              ("nodes/pitch_contour/b.py", {"pitch_contour"}),
                              ("contracts/x.py", set(NAMES)),  # shared
                              ("nodes/__init__.py", set(NAMES)),
                              ("review/page.py", set())):  # imports cuts, but no node imports it
        before = _fingerprints()
        _edit(tmp_path, relative)
        assert _changed(before, _fingerprints()) == changed, relative

    before = _fingerprints()
    (tmp_path / "nodes/pulse_unit/__init__.py").write_text("import hymnstring.lib.helper\n", encoding="utf-8")
    assert _changed(before, _fingerprints()) == {"pulse_unit"}
    assert "nodes/cuts.py" not in stages.code_files("pulse_unit")
    assert {"lib/__init__.py", "lib/helper.py"} <= set(stages.code_files("pulse_unit"))
    (tmp_path / "nodes/pulse_unit/broken.py").write_text("def (:\n", encoding="utf-8")
    assert "nodes/pulse_unit/broken.py" in stages.code_files("pulse_unit")  # hashed, its imports not read


def test_code_fingerprint_refuses_an_unknown_stage():
    with pytest.raises(ValueError, match="note_onset"):
        stages.code_fingerprint("note_onset")
    for name in stages.ALWAYS_FRESH:
        assert f"nodes/{name}/__init__.py" in stages.code_files(name)


def test_the_real_fingerprints_follow_the_real_imports():
    """On the real tree: the dependencies D5's hand-listed folders missed are covered, and no stage before note_onsets
    depends on note_onsets or the interpreter (what `onset-robust` changes), so after it lands only note_onsets and
    the stages after it rerun."""
    files = {name: set(stages.code_files(name)) for name in stages.NODE_SOURCES}
    assert "nodes/cuts.py" in files["pulse_unit"] and "nodes/cuts.py" in files["step_size"]
    assert "synth/fft.py" in files["note_onsets"]
    assert "pronounce/prompt.md" in files["pronunciation"]
    for name in ("text_prep", "pronunciation", "separation", "pitch_contour", "lyric_aligner"):
        assert not any(f.startswith(("nodes/note_onsets/", "nodes/hazzat_interpreter/")) for f in files[name]), name
    assert not any(f.startswith(("slice_b/", "slice_c/")) for name in files for f in files[name])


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

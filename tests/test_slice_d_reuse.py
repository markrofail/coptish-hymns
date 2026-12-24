"""Slice D: run 2's settling packet asks C only about phrases whose proposals changed (stand-in, not a cantor)."""

import json
from pathlib import Path

import pytest

from hymnstring.library import reviewers
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_c.standin import readings as readings_module
from hymnstring.slice_c.standin.readings import STAND_IN, ReadingError
from hymnstring.slice_c.standin.settle import (
    proposals,
    read_decisions,
    settle,
    settling_key,
    write_settling_packet,
)
from hymnstring.slice_d import __main__ as cli
from hymnstring.slice_d.folders import SliceDError
from hymnstring.slice_d.reuse import (
    Run2Packet,
    reused_decisions,
    split_by_key,
    write_retest_packet,
    write_run2_packet,
)
from tests.test_slice_c_readings import SOUNDS, TEXT
from tests.test_slice_c_settle import P1, P2, decision_file, edited, make_chain, readings

A_SPEC2 = edited(P2, 1, length=3)
B_SPEC2 = edited(P2, 4, length=3)
P2_RUN2 = edited(P2, 2, length=3)  # run 2's chain changes p2 only


def disagreeing(**more):
    return readings(a_spec1=edited(P1, 2, length=3), b_spec1=edited(P1, 3, length=3),
                    a_spec2=A_SPEC2, b_spec2=B_SPEC2, **more)


def write_run(folder, chain, interpreter="claude"):
    (folder / interpreter).mkdir(parents=True)
    (folder / "text_prep.out.json").write_text(TEXT.model_dump_json(), encoding="utf-8")
    (folder / "pronunciation.out.json").write_text(SOUNDS.model_dump_json(), encoding="utf-8")
    (folder / interpreter / "hazzat_interpreter.out.json").write_text(chain.model_dump_json(), encoding="utf-8")
    return folder


def reading_packet(tmp_path):
    packet = tmp_path / "packet"
    packet.mkdir()
    for name in ("phrase-p1.png", "phrase-p2.png", "phrase-p1.svg", "phrase-p2.svg", "syllables.json", "phrases.json"):
        (packet / name).write_text("x", encoding="utf-8")
    return packet


def keys(chain1, chain2):
    a, b = disagreeing()
    out = {}
    for name, chain in (("k1", chain1), ("k2", chain2)):
        shown = proposals(chain, a, b, TEXT, SOUNDS)
        out[name] = settling_key(shown)
    return out["k1"], out["k2"]


@pytest.fixture
def case(tmp_path):
    chain1, chain2 = make_chain(), make_chain(p2=P2_RUN2)
    a, b = disagreeing()
    packet = reading_packet(tmp_path)
    run1, run2 = write_run(tmp_path / "run1", chain1), write_run(tmp_path / "run2", chain2)
    k1 = tmp_path / "c" / "key1.json"
    write_settling_packet(chain1, a, b, TEXT, SOUNDS, packet, tmp_path / "c" / "settling", k1)
    shown1 = proposals(chain1, a, b, TEXT, SOUNDS)
    old_key = json.loads(k1.read_text(encoding="utf-8"))
    label1 = shown1["p1"][0].label
    label2 = shown1["p2"][0].label
    old = decision_file(tmp_path, [{"phrase_id": "p1", "choice": label1, "note": "p1 ok"},
                                   {"phrase_id": "p2", "choice": label2, "note": "p2 ok"}], "old.json")
    return dict(tmp_path=tmp_path, chain1=chain1, chain2=chain2, a=a, b=b, packet=packet, run1=run1, run2=run2,
                old_key=old_key, old=old, shown1=shown1)


def run2_packet(c):
    t = c["tmp_path"]
    return write_run2_packet(c["run2"], "claude", c["packet"], c["a"], c["b"], c["old_key"], [c["old"]],
                             t / "s2", t / "keys" / "k2.json", t / "keys" / "reused.json")


def test_unchanged_proposals_reuse_cs_decision_and_changed_ones_are_asked():
    k1, k2 = keys(make_chain(), make_chain(p2=P2_RUN2))
    assert split_by_key(k1, k2) == (("p1",), ("p2",))
    assert split_by_key({}, k2) == ((), ("p1", "p2"))


def test_run2_packet_shows_only_the_asked_phrases_and_keeps_the_full_key(case):
    t = case["tmp_path"]
    got = run2_packet(case)
    assert got == Run2Packet(reused=("p1",), ask=("p2",))
    out = t / "s2"
    assert list(json.loads((out / "proposals.json").read_text(encoding="utf-8"))) == ["p2"]
    assert set(json.loads((t / "keys" / "k2.json").read_text(encoding="utf-8"))) == {"p1", "p2"}
    names = {p.name for p in out.iterdir() if p.name.startswith("phrase-")}
    assert names == {"phrase-p2.png", "phrase-p2.svg"}
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["files"]) == {p.name for p in out.iterdir() if p.name != "manifest.json"}


def test_reused_file_holds_cs_old_entries_verbatim_and_is_labelled(case):
    run2_packet(case)
    reused = json.loads((case["tmp_path"] / "keys" / "reused.json").read_text(encoding="utf-8"))
    old = json.loads(case["old"].read_text(encoding="utf-8"))
    assert reused["label"] == STAND_IN and reused["adjudicator"] == "C"
    assert reused["decisions"] == [old["decisions"][0]]
    assert reused["reused_from"] == [str(case["old"])]
    with pytest.raises(SliceDError, match="p9"):
        reused_decisions([case["old"]], ["p9"])


def test_settle_accepts_reused_and_new_decisions(case):
    t = case["tmp_path"]
    run2_packet(case)
    a, b, chain1, chain2 = case["a"], case["b"], case["chain1"], case["chain2"]
    shown2 = proposals(chain2, a, b, TEXT, SOUNDS)
    key2 = json.loads((t / "keys" / "k2.json").read_text(encoding="utf-8"))
    new = decision_file(t, [{"phrase_id": "p2", "choice": shown2["p2"][0].label, "note": "new"}], "c2.json")
    got = read_decisions([t / "keys" / "reused.json", new], TEXT, shown2)
    settled2 = settle(chain2, a, b, shown2, got, TEXT, SOUNDS, key=key2)
    shown1 = case["shown1"]
    old_decisions = read_decisions([case["old"]], TEXT, shown1)
    settled1 = settle(chain1, a, b, shown1, old_decisions, TEXT, SOUNDS, key=case["old_key"])
    assert settled2["p1"] == settled1["p1"]


def test_a_reused_phrase_answered_again_is_refused(case):
    t = case["tmp_path"]
    run2_packet(case)
    shown2 = proposals(case["chain2"], case["a"], case["b"], TEXT, SOUNDS)
    again = decision_file(t, [{"phrase_id": "p1", "choice": "none", "note": ""},
                              {"phrase_id": "p2", "choice": "none", "note": ""}], "again.json")
    with pytest.raises(ReadingError, match="p1"):
        read_decisions([t / "keys" / "reused.json", again], TEXT, shown2)


def test_nothing_changed_is_refused(case):
    t = case["tmp_path"]
    same = write_run(t / "same", case["chain1"])
    with pytest.raises(SliceDError, match="nothing"):
        write_run2_packet(same, "claude", case["packet"], case["a"], case["b"], case["old_key"], [case["old"]],
                          t / "s2", t / "keys" / "k2.json", t / "keys" / "reused.json")
    assert not (t / "s2").exists()


def test_outputs_inside_slice_c_are_refused(case, monkeypatch):
    t = case["tmp_path"]
    monkeypatch.setenv("HYMNSTRING_WORK", str(t / "work"))
    protected = work_dir() / "slice-c"
    for out, key, reused in ((protected / "s", t / "k.json", t / "r.json"), (t / "s", protected / "k.json", t / "r.json"),
                             (t / "s", t / "k.json", protected / "r.json")):
        with pytest.raises(SliceDError, match="slice-c"):
            write_run2_packet(case["run2"], "claude", case["packet"], case["a"], case["b"], case["old_key"],
                              [case["old"]], out, key, reused)
    with pytest.raises(SliceDError, match="slice-c"):
        write_retest_packet(case["run1"], "claude", case["packet"], case["a"], case["b"], case["old_key"], ["p1"],
                            protected / "s", t / "k.json")


def test_retest_packet_matches_the_old_key_or_is_refused(case):
    t = case["tmp_path"]
    got = write_retest_packet(case["run1"], "claude", case["packet"], case["a"], case["b"], case["old_key"],
                              ["p2", "p1"], t / "rt", t / "keys" / "rt.json")
    assert got == ("p1", "p2")
    assert set(json.loads((t / "rt" / "proposals.json").read_text(encoding="utf-8"))) == {"p1", "p2"}
    a2, b2 = readings(a_spec1=edited(P1, 4, length=3), b_spec1=edited(P1, 3, length=3), a_spec2=A_SPEC2,
                      b_spec2=B_SPEC2)
    with pytest.raises(SliceDError, match="p1"):
        write_retest_packet(case["run1"], "claude", case["packet"], a2, b2, case["old_key"], ["p1"],
                            t / "rt2", t / "keys" / "rt2.json")
    assert not (t / "rt2").exists()


def test_only_none_is_todays_packet(case):
    t = case["tmp_path"]
    chain, a, b = case["chain1"], case["a"], case["b"]
    write_settling_packet(chain, a, b, TEXT, SOUNDS, case["packet"], t / "x", t / "kx.json")
    write_settling_packet(chain, a, b, TEXT, SOUNDS, case["packet"], t / "y", t / "ky.json", only=None)
    assert (t / "kx.json").read_bytes() == (t / "ky.json").read_bytes()
    assert sorted(p.name for p in (t / "x").iterdir()) == sorted(p.name for p in (t / "y").iterdir())
    for p in (t / "x").iterdir():
        assert p.read_bytes() == (t / "y" / p.name).read_bytes()


def test_stand_in_label_has_one_definition():
    assert readings_module.STAND_IN is reviewers.STAND_IN
    assert reviewers.STAND_IN == "stand-in (Claude readers A, B and C), not a cantor"


def test_cli_settle_packet_and_retest_packet(case, capsys, monkeypatch):
    monkeypatch.setenv("HYMNSTRING_WORK", str(case["tmp_path"] / "work"))
    t = case["tmp_path"]
    monkeypatch.setattr(cli, "read_reading", lambda paths, text: case["a"] if Path(paths[0]).name == "a.json" else case["b"])
    key1 = t / "key1.json"
    key1.write_text(json.dumps(case["old_key"]), encoding="utf-8")
    base = ["--packet", str(case["packet"]), "--a", str(t / "a.json"), "--b", str(t / "b.json"),
            "--old-key", str(key1)]
    assert cli.main(["settle-packet", "--run", str(case["run2"]), *base, "--old-decisions", str(case["old"]),
                     "--out", str(t / "o2"), "--key", str(t / "k2.json"), "--reused", str(t / "r.json")]) == 0
    line = capsys.readouterr().out
    assert "reused 1 decisions (proposals unchanged): p1" in line and "ask C about 1 phrases: p2" in line
    assert cli.main(["retest-packet", "--run", str(case["run1"]), *base, "--phrases", "p1", "p2",
                     "--out", str(t / "o3"), "--key", str(t / "k3.json")]) == 0
    assert "p1 p2" in capsys.readouterr().out
    assert cli.main(["retest-packet", "--run", str(case["run1"]), *base, "--phrases", "p1",
                     "--out", str(work_dir() / "slice-c" / "o"), "--key", str(t / "k4.json")]) == 2
    assert "slice-c" in capsys.readouterr().err


def test_settle_packet_refuses_a_reused_path_inside_out(case):
    t = case["tmp_path"]
    with pytest.raises(SliceDError, match="--reused"):
        write_run2_packet(case["run2"], "claude", case["packet"], case["a"], case["b"], case["old_key"], [case["old"]],
                          t / "s3", t / "keys" / "k3.json", t / "s3" / "reused.json")
    assert not (t / "s3" / "reused.json").exists()
